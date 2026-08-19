"""PricingService — the sole server-side pricing formula (SPEC §4, Rule 2).

The frontend calls ``POST /pricing/quote`` for live display and holds **no** duplicate formula;
checkout (T8) re-prices every line from scratch through this same service. All arithmetic stays in
integer minor units (dirham); rounding happens once per fractional step (coupon percent, tax) with
banker's rounding (``ROUND_HALF_EVEN``, §2/§4). Every business input — quantity tiers, coupon
fields, the tax rate, and the money scale — comes from database rows (Rule 4), never a literal.

Phase 2 prices the **standard-product** path only (Q7): a variant's unit price is the resolved
quantity-tier price (``PriceTier.unit_price``, else the product's ``base_price``) plus the
variant's ``price_delta``. The itemised breakdown is architected so the §4 configured-stole
surcharges join as extra per-unit components in Phase 3 without a rewrite.

Reads are cached in Redis for the cheap, idempotent quote endpoint (§4). Checkout passes
``use_cache=False`` so the money-committing step always re-prices from the authoritative DB.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.catalogue import Product, ProductType, ProductVariant
from app.models.commerce import Coupon, DiscountType
from app.models.setting import Setting
from app.schemas.pricing import (
    CurrencyOut,
    PriceBreakdown,
    PriceComponent,
    QuoteLineOut,
    QuoteRequest,
)

# Setting keys — the authoritative backend money/tax source (Rule 4). ``core.config`` keeps the
# frontend-mirror/build-time defaults used as a fallback when a row is absent (Phase-2 Q2).
CURRENCY_SCALE_SETTING = "currency.minor_unit_scale"
CURRENCY_CODE_SETTING = "currency.code"
TAX_RATE_SETTING = "tax.rate_percent"

# Redis key prefix for the per-variant pricing cache.
_VARIANT_CACHE_PREFIX = "pricing:variant:"

# Itemised-component message keys (the client resolves them to labels — no literals, Rule 5).
COMPONENT_BASE = "pricing.component.base"
COMPONENT_VARIANT = "pricing.component.variant"


class PricingError(Exception):
    """Base class for pricing domain errors."""


class VariantNotFound(PricingError):
    """The requested variant does not exist, or its product is inactive."""


class ItemNotPurchasable(PricingError):
    """The variant's product cannot be bought in Phase 2 (not a ``standard`` product, Q7)."""


class CouponError(PricingError):
    """A supplied coupon is not applicable; ``code`` is the machine error key."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class VariantPricing:
    """The pricing-relevant snapshot of a variant + its product (cacheable)."""

    variant_id: int
    product_id: int
    base_price: int
    price_delta: int
    is_active: bool
    item_type: str
    stock_qty: int
    # Sorted (min_qty, max_qty, unit_price); max_qty None = open-ended top tier.
    tiers: list[tuple[int, int | None, int]]

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> VariantPricing:
        data = json.loads(raw)
        # JSON turns the tier tuples into lists; normalise back to tuples.
        data["tiers"] = [tuple(t) for t in data["tiers"]]
        return cls(**data)


def _round_half_even(value: Decimal) -> int:
    """Round a dirham amount to a whole minor unit using banker's rounding (§4)."""
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


async def _setting(db: AsyncSession, key: str) -> str | None:
    return await db.scalar(select(Setting.value).where(Setting.key == key))


async def _minor_unit_scale(db: AsyncSession) -> int:
    """The money scale from the ``currency.minor_unit_scale`` Setting (Rule 4, Q2).

    Falls back to ``core.config`` when the row is absent/unparseable — the config value is the
    build-time frontend mirror; the Setting is the authoritative backend source.
    """
    raw = await _setting(db, CURRENCY_SCALE_SETTING)
    if raw is None:
        return settings.currency_minor_unit_scale
    try:
        return int(raw)
    except ValueError:
        return settings.currency_minor_unit_scale


async def _currency_code(db: AsyncSession) -> str:
    return await _setting(db, CURRENCY_CODE_SETTING) or settings.currency_code


async def resolve_currency(db: AsyncSession) -> CurrencyOut:
    """The active currency (code + minor-unit scale) from the ``currency.*`` Setting rows, with a
    ``core.config`` fallback (Rule 4, Q2). The single authoritative reader shared by the quote
    breakdown and ``GET /meta`` so the two surfaces can never disagree on the money scale."""
    return CurrencyOut(
        code=await _currency_code(db),
        minor_unit_scale=await _minor_unit_scale(db),
    )


async def _tax_rate_percent(db: AsyncSession) -> Decimal:
    """The tax rate as a percentage from the ``tax.rate_percent`` Setting; 0 when unset (Rule 4)."""
    raw = await _setting(db, TAX_RATE_SETTING)
    if raw is None:
        return Decimal(0)
    try:
        return Decimal(raw)
    except InvalidOperation:
        return Decimal(0)


async def _load_variant_from_db(db: AsyncSession, variant_id: int) -> VariantPricing | None:
    variant = await db.scalar(
        select(ProductVariant)
        .where(ProductVariant.id == variant_id)
        .options(selectinload(ProductVariant.product).selectinload(Product.price_tiers))
    )
    if variant is None:
        return None
    product = variant.product
    tiers = sorted(
        ((t.min_qty, t.max_qty, t.unit_price) for t in product.price_tiers),
        key=lambda t: t[0],
    )
    return VariantPricing(
        variant_id=variant.id,
        product_id=product.id,
        base_price=product.base_price,
        price_delta=variant.price_delta,
        is_active=product.is_active,
        item_type=product.type.value,
        stock_qty=variant.stock_qty,
        tiers=tiers,
    )


async def load_variant_pricing(
    db: AsyncSession,
    redis: Redis,
    variant_id: int,
    *,
    use_cache: bool,
) -> VariantPricing | None:
    """Read-through Redis cache for a variant's pricing snapshot (§4 "cache inventory lookups").

    The cache serves the cheap, idempotent quote endpoint; it may be stale by up to the TTL after
    an admin edit, which is acceptable for a display hint. Misses are not cached. Checkout passes
    ``use_cache=False`` to bypass the cache entirely.
    """
    cache_key = f"{_VARIANT_CACHE_PREFIX}{variant_id}"
    if use_cache:
        cached = await redis.get(cache_key)
        if cached is not None:
            return VariantPricing.from_json(cached)

    pricing = await _load_variant_from_db(db, variant_id)
    if pricing is None:
        return None

    if use_cache:
        await redis.set(cache_key, pricing.to_json(), ex=settings.pricing_cache_ttl_seconds)
    return pricing


def _resolve_unit_base(pricing: VariantPricing, quantity: int) -> int:
    """The per-unit tier price for ``quantity`` (Rule 4), or ``base_price`` when no tier matches.

    Tiers are absolute per-unit prices for their quantity band; a tier-less product, or a quantity
    that falls in a gap between tiers, falls back to the product's ``base_price``.
    """
    for min_qty, max_qty, unit_price in pricing.tiers:
        if quantity >= min_qty and (max_qty is None or quantity <= max_qty):
            return unit_price
    return pricing.base_price


async def _apply_coupon(
    db: AsyncSession,
    code: str | None,
    subtotal: int,
    *,
    now: datetime,
) -> tuple[int, str | None]:
    """Validate a coupon and return ``(discount_dirham, normalised_code)``; ``(0, None)`` if none.

    All coupon rules live here (Rule 4): existence, active flag, validity window, usage cap,
    minimum-order gate and the 0–100 percent range. An inapplicable coupon is rejected with a
    specific ``CouponError`` code — never silently dropped (§13.1). The discount never exceeds the
    goods subtotal.
    """
    if not code or not code.strip():
        return 0, None

    normalised = code.strip().upper()
    coupon = await db.scalar(select(Coupon).where(Coupon.code == normalised))
    if coupon is None:
        raise CouponError("pricing.coupon_not_found")
    if not coupon.is_active:
        raise CouponError("pricing.coupon_inactive")
    if coupon.starts_at is not None and now < coupon.starts_at:
        raise CouponError("pricing.coupon_not_yet_valid")
    if coupon.expires_at is not None and now > coupon.expires_at:
        raise CouponError("pricing.coupon_expired")
    if coupon.max_uses is not None and coupon.used_count >= coupon.max_uses:
        raise CouponError("pricing.coupon_usage_exceeded")
    if coupon.min_order_total is not None and subtotal < coupon.min_order_total:
        raise CouponError("pricing.coupon_min_order_not_met")

    if coupon.discount_type == DiscountType.percent:
        # The DB only guards value >= 0; the 0–100 percent range is validated here (Rule 4).
        # A malformed percent is rejected outright, never silently capped at the subtotal (§13.1).
        if coupon.value > 100:
            raise CouponError("pricing.coupon_invalid_value")
        discount = _round_half_even(Decimal(coupon.value * subtotal) / Decimal(100))
    else:  # fixed_amount — canonical dirham (Q6)
        discount = coupon.value

    return min(discount, subtotal), normalised


async def quote(
    db: AsyncSession,
    redis: Redis,
    request: QuoteRequest,
    *,
    use_cache: bool = True,
    shipping_total: int = 0,
) -> PriceBreakdown:
    """Price a request's lines into an itemised breakdown (SPEC §4).

    Raises :class:`VariantNotFound` / :class:`ItemNotPurchasable` / :class:`CouponError`; the
    router maps these to machine error codes.
    """
    lines: list[QuoteLineOut] = []
    subtotal = 0

    for line in request.lines:
        pricing = await load_variant_pricing(db, redis, line.variant_id, use_cache=use_cache)
        if pricing is None or not pricing.is_active:
            raise VariantNotFound(str(line.variant_id))
        if pricing.item_type != ProductType.standard.value:
            raise ItemNotPurchasable(pricing.item_type)

        unit_base = _resolve_unit_base(pricing, line.quantity)
        unit_price = unit_base + pricing.price_delta
        line_total = unit_price * line.quantity
        subtotal += line_total

        components = [PriceComponent(code=COMPONENT_BASE, amount=unit_base)]
        if pricing.price_delta != 0:
            components.append(PriceComponent(code=COMPONENT_VARIANT, amount=pricing.price_delta))

        lines.append(
            QuoteLineOut(
                variant_id=pricing.variant_id,
                product_id=pricing.product_id,
                quantity=line.quantity,
                unit_price=unit_price,
                line_total=line_total,
                components=components,
            )
        )

    discount, coupon_code = await _apply_coupon(
        db, request.coupon_code, subtotal, now=datetime.now(UTC)
    )

    taxable = subtotal - discount
    rate = await _tax_rate_percent(db)
    tax = 0
    if taxable > 0 and rate > 0:
        tax = _round_half_even(Decimal(taxable) * rate / Decimal(100))

    grand_total = subtotal - discount + tax + shipping_total

    return PriceBreakdown(
        lines=lines,
        subtotal=subtotal,
        discount=discount,
        coupon_code=coupon_code,
        tax=tax,
        shipping=shipping_total,
        grand_total=grand_total,
        currency=await resolve_currency(db),
    )
