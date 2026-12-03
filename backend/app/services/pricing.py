"""PricingService — the sole server-side pricing formula (SPEC §4, Rule 2).

The frontend calls ``POST /pricing/quote`` for live display and holds **no** duplicate formula;
checkout (T8) re-prices every line from scratch through this same service. All arithmetic stays in
integer minor units (dirham); rounding happens once per fractional step (coupon percent, tax) with
banker's rounding (``ROUND_HALF_EVEN``, §2/§4). Every business input — quantity tiers, coupon
fields, the tax rate, and the money scale — comes from database rows (Rule 4), never a literal.

A **variant** line's unit price is the resolved quantity-tier price (``PriceTier.unit_price``, else
the product's ``base_price``) plus the variant's ``price_delta``. Phase 2 admitted only ``standard``
products there (Q7); Phase-7 T5 admits ``upload`` beside it (:data:`PURCHASABLE_TYPES`), because an
§9 upload order *is* a variant line — same ladder, same delta, no second mechanism (D3). A
**design** line is the §4 configured-stole formula, added in Phase 3 as extra per-unit components
without a rewrite.

Reads are cached in Redis for the cheap, idempotent quote endpoint (§4). Checkout passes
``use_cache=False`` so the money-committing step always re-prices from the authoritative DB.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.catalogue import PriceTier, Product, ProductType, ProductVariant
from app.models.commerce import Coupon, DiscountType
from app.models.setting import Setting
from app.schemas.pricing import (
    CurrencyOut,
    PriceBreakdown,
    PriceComponent,
    QuoteDesignLineRequest,
    QuoteLineOut,
    QuoteRequest,
)
from app.services import assets, design_validation, personalization
from app.services.design import DesignOwner

# Setting keys — the authoritative backend money/tax source (Rule 4). ``core.config`` keeps the
# frontend-mirror/build-time defaults used as a fallback when a row is absent (Phase-2 Q2).
CURRENCY_SCALE_SETTING = "currency.minor_unit_scale"
CURRENCY_CODE_SETTING = "currency.code"
TAX_RATE_SETTING = "tax.rate_percent"

# Configured-stole rate Settings (Phase 3, Q4 — base + method_surcharge + press_pass_cost). Rates
# live as DB rows (Rule 4); a missing row means the term is 0, never a hardcoded price.
METHOD_SURCHARGE_PREFIX = "pricing.method_surcharge."  # + method value, e.g. ".vinyl"
SETUP_FEE_SETTING = "pricing.setup_fee"
# §4's `printed_area_cost`: dirham per mm² of ink/vinyl coverage. Fractional by nature (a stole
# platen is 400,000 mm²), so the row holds a Decimal string and the product is rounded once, with
# banker's rounding, like every other fractional term (§2/§4). Absent row = 0 = area pricing off.
PRINTED_AREA_RATE_SETTING = "pricing.printed_area_rate"
# §4's `personalization_fee` (Phase-6 Q4): a flat per-unit charge on every line carrying a
# personalisation set, in dirham. **Not** conditional on the names actually differing — sixty rows
# is sixty designs to derive, validate, render and file whether or not two graduates share a name.
# Absent row = 0 = the shop does not charge for it (Rule 4).
PERSONALIZATION_FEE_SETTING = "pricing.personalization_fee"
# §4's `rush_fee(if requested)`: a flat charge added to a configured line's **total**, beside
# `setup_fee`, when the cart asks for rush turnaround. Absent row = 0 = the shop does not sell rush.
# What "rush" *means* in days is shop policy the spec does not state and this module does not model
# — it prices the request, it does not promise a date.
RUSH_FEE_SETTING = "pricing.rush_fee"

# Redis key prefix for the per-variant pricing cache.
_VARIANT_CACHE_PREFIX = "pricing:variant:"

# Itemised-component message keys (the client resolves them to labels — no literals, Rule 5).
COMPONENT_BASE = "pricing.component.base"
COMPONENT_VARIANT = "pricing.component.variant"
COMPONENT_METHOD_SURCHARGE = "pricing.component.method_surcharge"
COMPONENT_PRESS_PASS = "pricing.component.press_pass"
COMPONENT_PRINTED_AREA = "pricing.component.printed_area"
# The §4 quantity break on a configured line (Phase-6 Q3): the **signed** move the ladder makes
# from its own list band to the band this quantity falls in — negative at a volume break, and 0
# (so, absent) at a quantity the ladder does not discount. Itemised rather than folded into `base`,
# because a breakdown whose job is to say *why* it costs what it costs should not hide the reason
# the price fell (§4).
COMPONENT_QUANTITY_TIER = "pricing.component.quantity_tier"
COMPONENT_PERSONALIZATION = "pricing.component.personalization"
COMPONENT_FONT_LICENSING = "pricing.component.font_licensing"
# The two **line-level** components (`QuoteLineOut.line_components`): §4's one-off charges, which
# sit outside `unit_price` because they are not multiplied by the quantity.
COMPONENT_SETUP_FEE = "pricing.component.setup_fee"
COMPONENT_RUSH = "pricing.component.rush"


class PricingError(Exception):
    """Base class for pricing domain errors."""


class VariantNotFound(PricingError):
    """The requested variant does not exist, or its product is inactive."""


class ItemNotPurchasable(PricingError):
    """The variant's product is not one a variant line may buy (see :data:`PURCHASABLE_TYPES`)."""


# Which product types a **variant** line may buy (§3's `type` column).
#
# `standard` since Phase 2. `upload` joins it at Phase-7 T5: §9's upload order is a variant line —
# the customer picks a size (`PRINT-UPLOAD-A4/A3/A2`) and supplies the artwork — so it prices
# through this identical path from the same `PriceTier` ladder, with no second pricing mechanism
# (D3). `configurable` stays out: a stole is bought as a **design** line, priced by the §4 formula
# below, and a bare variant reference to one is a client error.
#
# Admitting `upload` here is only half of what makes it purchasable, and deliberately so (D3): this
# module prices, it does not decide what a line may reference. `services/cart` is what refuses an
# upload line with no artwork, so no artwork-less line ever exists for this function to price.
PURCHASABLE_TYPES = frozenset({ProductType.standard.value, ProductType.upload.value})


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


async def _method_surcharge(db: AsyncSession, method: str) -> int:
    """The per-design surcharge for ``method`` from its ``pricing.method_surcharge.*`` Setting
    (dirham); 0 when the row is absent (Rule 4 — never a hardcoded price, §4)."""
    raw = await _setting(db, f"{METHOD_SURCHARGE_PREFIX}{method}")
    if raw is None:
        return 0
    try:
        return int(raw)
    except ValueError:
        return 0


async def _setup_fee(db: AsyncSession) -> int:
    """The flat per-configured-line setup fee from ``pricing.setup_fee`` (dirham); 0 when absent."""
    raw = await _setting(db, SETUP_FEE_SETTING)
    if raw is None:
        return 0
    try:
        return int(raw)
    except ValueError:
        return 0


async def _rush_fee(db: AsyncSession) -> int:
    """§4's ``rush_fee`` from ``pricing.rush_fee`` (dirham); 0 when absent.

    The same reader shape as :func:`_setup_fee`, and charged the same way — once per configured
    line, on the line total. A shop that does not sell rush turnaround simply has no row, and the
    flag then costs nothing rather than being refused: "requested but not offered" is a policy
    answer, and §4 gives this module no vocabulary for one.
    """
    raw = await _setting(db, RUSH_FEE_SETTING)
    if raw is None:
        return 0
    try:
        return int(raw)
    except ValueError:
        return 0


async def _printed_area_rate(db: AsyncSession) -> Decimal:
    """Dirham per mm² from ``pricing.printed_area_rate``; 0 when absent (Rule 4, §4)."""
    raw = await _setting(db, PRINTED_AREA_RATE_SETTING)
    if raw is None:
        return Decimal(0)
    try:
        return Decimal(raw)
    except InvalidOperation:
        return Decimal(0)


async def _personalization_fee(db: AsyncSession) -> int:
    """The per-unit §7 personalisation fee from ``pricing.personalization_fee``; 0 when absent.

    The same reader shape as :func:`_method_surcharge` and :func:`_setup_fee`: the amount is a
    shop rate and lives in a row, so raising it moves every quote with no deploy (Rule 4).
    """
    raw = await _setting(db, PERSONALIZATION_FEE_SETTING)
    if raw is None:
        return 0
    try:
        return int(raw)
    except ValueError:
        return 0


def _tier_for(tiers: Sequence[tuple[int, int | None, int]], quantity: int) -> int | None:
    """The unit price of the tier band ``quantity`` falls in, or ``None`` when none matches.

    The one place tier *band-matching* lives, shared by the standard path
    (:func:`_resolve_unit_base`) and the configured-stole path
    (:func:`_configured_tier_adjustment`), so "a quantity in a gap between tiers matches nothing"
    cannot come to mean two different things. ``max_qty`` ``None`` is the open-ended top band.
    What the matched price *means* differs by path, and that difference is
    :func:`_configured_tier_adjustment`'s docstring to justify.
    """
    for min_qty, max_qty, unit_price in tiers:
        if quantity >= min_qty and (max_qty is None or quantity <= max_qty):
            return unit_price
    return None


async def _configured_tier_adjustment(db: AsyncSession, product_id: int, quantity: int) -> int:
    """§4's ``apply_quantity_tier`` for a configured stole: the signed move a volume break makes.

    ``product_id`` is the ``StoleStyle.product_id`` the validator resolved (Phase-6 Q2) — the edge
    that makes "tiers come from ``PriceTier`` rows" literally true for a design, so a shop edits a
    configured line's volume breaks in the catalogue CRUD it already has (Rule 4).

    **The ladder is read as the shape of the break, not as the absolute price** — the one place
    this path departs from :func:`_resolve_unit_base`, where ``PriceTier.unit_price`` *is* the
    price. The reason is that a configured stole's price hangs on the **pair** (style x colour, the
    2026-08-28 "price on the pair" decision) while a ladder hangs on the **cut**, so an absolute
    band would silently overrule the more specific row: the seeded Maroon standard stole carries a
    10 LYD colour premium, and against a ladder whose first band is the plain cut's 120 LYD that
    premium vanished *at quantity one*, where there is no volume at all. Subtracting the ladder's
    own list band leaves the pair's price alone and moves only what the break is for::

        adjustment = tier_price(quantity) - tier_price(list band)

    so the break is the same money off whichever colour is chosen, and a quantity in the list band
    adjusts by nothing. The list band is the ladder's **lowest** band, which is its price before
    any discount, whether or not it happens to start at 1. A quantity matching no band at all
    (a gap, or below the ladder's floor) adjusts by nothing, which is :func:`_tier_for`'s rule
    unchanged. A refinement of phase-6 Q3, whose "the tier replaces the ``base`` term" was written
    before the pair/cut mismatch was visible; Q3's actual point — that the break moves the garment
    and never the ink, the passes or the labour — is untouched.

    Deliberately **not** Redis-cached, unlike the variant snapshot: a design line has already paid
    for a full re-validation and a harfbuzz shaping pass by the time it gets here, so one indexed
    read by ``product_id`` is not this endpoint's cost, and going to the database keeps a quote and
    the checkout re-price reading the same ladder.
    """
    result = await db.execute(
        select(PriceTier.min_qty, PriceTier.max_qty, PriceTier.unit_price)
        .where(PriceTier.product_id == product_id)
        .order_by(PriceTier.min_qty)
    )
    tiers = [tuple(row) for row in result.all()]
    if not tiers:
        return 0
    banded = _tier_for(tiers, quantity)
    if banded is None:
        return 0
    # Ordered by `min_qty`, so the first row is the ladder's undiscounted list band.
    return banded - tiers[0][2]


async def _price_design_line(
    db: AsyncSession,
    line: QuoteDesignLineRequest,
    asset_owner: assets.AssetOwner | None = None,
    *,
    rush: bool = False,
) -> QuoteLineOut:
    """Validate + price a configured-stole line (SPEC §4, Phase-3 Q4, Phase-6 T6).

    The design is re-validated against the DB first (Rule 3, §13.1) — the returned snapshot is the
    pricing input — then priced ``base_price + quantity_tier + method_surcharge + printed_area_cost
    + press_pass_cost + font_licensing_surcharge + personalization_fee``. The press-pass cost is the
    sum of each distinct vinyl colour's ``price_per_press`` (vinyl only), so adding a colour raises
    the quote (the §15 acceptance behaviour). ``printed_area_cost`` is §4's coverage term: the
    design's **measured** inked area (harfbuzz outlines, from the validator's snapshot — never
    re-measured here, so a quote shapes the design once) times the shop's per-mm² rate.
    ``font_licensing_surcharge`` is the sum of the ``DesignFont.licensing_fee`` of each distinct
    licensed family the design sets text in — also from the validator's snapshot, for the same
    reason, and 0 for the overwhelmingly common case of a design that uses only fonts the shop owns.

    **The one-off charges are added to the line total, not to the unit price** (§4): ``setup_fee``,
    and ``rush_fee`` when ``rush`` is set. They are reported in ``line_components`` rather than in
    ``components``, because ``components`` sum to ``unit_price`` and these two do not — a renderer
    that folded them in would multiply a per-order fee by the quantity. §4 writes both inside
    ``line_total`` for a configured stole, so a cart of three different designs is set up — and
    rushed — three times; that is the shop's own per-design work, not one charge for the visit.

    **The quantity tier moves the ``base`` term and nothing else** (Phase-6 Q3, a stated refinement
    of §4, whose ``apply_quantity_tier(unit_price, quantity)`` reads as if it applied to the whole
    computed unit price). The volume break is on the garment; the method surcharge, the inked area
    and the press passes are per-unit consumption that does not fall because sixty were ordered — a
    vinyl colour is still cut, weeded and pressed sixty times — so tiering them would hand the
    customer a volume discount on labour and material. It is expressed as a signed adjustment
    beside the pair's own list price rather than as a quieter ``base``, so the customer can see the
    break — and, per :func:`_configured_tier_adjustment`, it is a *move* the ladder describes
    rather than the ladder's absolute price, which is what keeps a colour premium from evaporating
    the moment its cut is given a ladder.

    **The personalisation fee needs a set that exists and is the caller's** (Q4, Rule 3). The set
    is re-resolved through :mod:`app.services.personalization`, which gives a foreign set the same
    generic 404 a missing one gets; a bad id is refused rather than quietly priced without the fee
    (§13.1). Nothing about the *rows* is read here — a personalised line's quantity is derived from
    the row count at the cart (Q5), not from a number this request could have made up.
    """
    validated = await design_validation.validate_design(
        db,
        stole_base_id=line.stole_base_id,
        method=line.method,
        canvas_json=line.canvas_json,
        asset_owner=asset_owner,
    )

    method_surcharge = await _method_surcharge(db, validated.method)
    press_pass_cost = sum(validated.press_pass_prices)
    # §4's `font_licensing_surcharge(fonts)`: one `DesignFont.licensing_fee` per distinct licensed
    # family, resolved by the validator off the same rows it verified the design against (Rule 3/4).
    font_licensing = sum(validated.font_licensing_fees)
    area_rate = await _printed_area_rate(db)
    printed_area_cost = _round_half_even(Decimal(str(validated.printed_area_mm2)) * area_rate)

    tier_adjustment = 0
    if validated.tier_product_id is not None:
        tier_adjustment = await _configured_tier_adjustment(
            db, validated.tier_product_id, line.quantity
        )

    personalization_fee = 0
    if line.personalization_set_id is not None:
        await personalization.get_set(
            db,
            # The set's owner type and the asset owner are structurally identical siblings; the
            # pair is restated at the boundary rather than shared, as `personalization.verdicts_for`
            # restates it in the other direction.
            DesignOwner(
                user_id=asset_owner.user_id if asset_owner else None,
                session_id=asset_owner.session_id if asset_owner else None,
            ),
            line.personalization_set_id,
        )
        personalization_fee = await _personalization_fee(db)

    unit_price = (
        validated.base_price
        + tier_adjustment
        + method_surcharge
        + printed_area_cost
        + press_pass_cost
        + font_licensing
        + personalization_fee
    )

    components = [PriceComponent(code=COMPONENT_BASE, amount=validated.base_price)]
    if tier_adjustment != 0:
        components.append(PriceComponent(code=COMPONENT_QUANTITY_TIER, amount=tier_adjustment))
    if method_surcharge != 0:
        components.append(PriceComponent(code=COMPONENT_METHOD_SURCHARGE, amount=method_surcharge))
    if printed_area_cost != 0:
        components.append(PriceComponent(code=COMPONENT_PRINTED_AREA, amount=printed_area_cost))
    if press_pass_cost != 0:
        components.append(PriceComponent(code=COMPONENT_PRESS_PASS, amount=press_pass_cost))
    if font_licensing != 0:
        components.append(PriceComponent(code=COMPONENT_FONT_LICENSING, amount=font_licensing))
    if personalization_fee != 0:
        components.append(
            PriceComponent(code=COMPONENT_PERSONALIZATION, amount=personalization_fee)
        )

    # The one-off charges: added once to the line total, never multiplied by the quantity, and
    # itemised separately from `components` for exactly that reason (see the docstring).
    setup_fee = await _setup_fee(db)
    rush_fee = await _rush_fee(db) if rush else 0
    line_components: list[PriceComponent] = []
    if setup_fee != 0:
        line_components.append(PriceComponent(code=COMPONENT_SETUP_FEE, amount=setup_fee))
    if rush_fee != 0:
        line_components.append(PriceComponent(code=COMPONENT_RUSH, amount=rush_fee))

    line_total = unit_price * line.quantity + setup_fee + rush_fee

    return QuoteLineOut(
        item_type="design",
        quantity=line.quantity,
        unit_price=unit_price,
        line_total=line_total,
        components=components,
        line_components=line_components,
        stole_base_id=validated.stole_base_id,
        method=validated.method,
    )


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
    tier_price = _tier_for(pricing.tiers, quantity)
    return pricing.base_price if tier_price is None else tier_price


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
    asset_owner: assets.AssetOwner | None = None,
) -> PriceBreakdown:
    """Price a request's lines into an itemised breakdown (SPEC §4).

    ``asset_owner`` is passed straight through to the design validator, which needs it to decide
    whether an image object may reference a given ``UploadedAsset`` (§5.7, Phase-5 T10). Pricing
    itself has no notion of ownership; it is carried here because the quote is where a design is
    re-validated.

    Raises :class:`VariantNotFound` / :class:`ItemNotPurchasable` / :class:`CouponError`; the
    router maps these to machine error codes.
    """
    lines: list[QuoteLineOut] = []
    subtotal = 0

    for line in request.lines:
        if isinstance(line, QuoteDesignLineRequest):
            priced = await _price_design_line(db, line, asset_owner, rush=request.rush)
            lines.append(priced)
            subtotal += priced.line_total
            continue

        pricing = await load_variant_pricing(db, redis, line.variant_id, use_cache=use_cache)
        if pricing is None or not pricing.is_active:
            raise VariantNotFound(str(line.variant_id))
        if pricing.item_type not in PURCHASABLE_TYPES:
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
                # The product's own type, so an §9 upload line reports "upload" and the cart can
                # render its artwork rather than guessing from the presence of a field.
                item_type=pricing.item_type,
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
