"""PricingService + POST /pricing/quote tests (SPEC §4, §14 — non-negotiable).

Covers tier-boundary resolution, variant deltas, coupon validation + discount, banker's
rounding, the breakdown invariant, unknown/inactive/unpurchasable rejection, the Redis cache-hit
path, and the endpoint's rate limit. A **variant** line prices a ``standard`` product or an §9
``upload`` order off the same ladder (Phase-7 T5 / D3); a ``configurable`` product is refused here
and bought as a design line instead. Prices are written directly in dirham (integer minor units).
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from app.api.deps import get_redis_client
from app.core.config import settings
from app.core.ratelimit import RateLimiter
from app.db.session import get_session
from app.main import app
from app.models.catalogue import Category, PriceTier, Product, ProductType, ProductVariant
from app.models.commerce import Coupon, DiscountType
from app.models.configurator import DesignFont, PrintMethod, StoleBase, VinylColor, VinylFinish
from app.models.design import Design
from app.models.personalization import PersonalizationSet
from app.models.setting import Setting
from app.schemas.pricing import QuoteDesignLineRequest, QuoteLineRequest, QuoteRequest
from app.services import assets as asset_service
from app.services import design_validation
from app.services import personalization as personalization_service
from app.services import pricing as pricing_service
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, uniform_style

# The seeded Cairo binary's sha256 (assets/fonts/cairo.woff2) — the validator resolves and
# hash-verifies the real font to measure text exactly (§13.1, §5.8-6).
CAIRO_SHA256 = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"

# --- Fixtures ----------------------------------------------------------------------------


@dataclass
class PricingSeed:
    """Ids of the rows the pricing tests price against."""

    navy_variant_id: int  # stole, price_delta 0, tiers 75/68/60
    gold_variant_id: int  # stole, price_delta +5000
    cap_variant_id: int  # tier-less standard, base 45000
    tiny_variant_id: int  # tier-less standard, base 10 (banker's-rounding tax cases)
    configurable_variant_id: int  # a configurable product — bought as a design line, never here
    upload_variant_id: int  # an §9 upload product, delta +25_000, tiers 95/80 at 20+
    inactive_variant_id: int  # standard product, is_active=False


async def _seed(db: AsyncSession) -> PricingSeed:
    category = Category(slug="cat", name_ar="فئة", name_en="Cat", sort_order=0)
    db.add(category)
    await db.flush()

    def make_product(slug: str, type_: ProductType, base: int, active: bool = True) -> Product:
        p = Product(
            category_id=category.id,
            slug=slug,
            name_ar=slug,
            name_en=slug,
            type=type_,
            base_price=base,
            is_active=active,
        )
        db.add(p)
        return p

    stole = make_product("stole", ProductType.standard, 75_000)
    cap = make_product("cap", ProductType.standard, 45_000)
    tiny = make_product("tiny", ProductType.standard, 10)
    configurable = make_product("configurable", ProductType.configurable, 120_000)
    upload = make_product("print-your-design", ProductType.upload, 95_000)
    inactive = make_product("inactive", ProductType.standard, 30_000, active=False)
    await db.flush()

    for min_qty, max_qty, unit_price in [(1, 9, 75_000), (10, 49, 68_000), (50, None, 60_000)]:
        db.add(
            PriceTier(product_id=stole.id, min_qty=min_qty, max_qty=max_qty, unit_price=unit_price)
        )

    # The seeded §9 ladder (D3): 95_000 to 19, 80_000 from 20.
    for min_qty, max_qty, unit_price in [(1, 19, 95_000), (20, None, 80_000)]:
        db.add(
            PriceTier(product_id=upload.id, min_qty=min_qty, max_qty=max_qty, unit_price=unit_price)
        )

    navy = ProductVariant(product_id=stole.id, sku="STOLE-NAVY", price_delta=0, stock_qty=40)
    gold = ProductVariant(product_id=stole.id, sku="STOLE-GOLD", price_delta=5_000, stock_qty=3)
    cap_v = ProductVariant(product_id=cap.id, sku="CAP-BLACK", price_delta=0, stock_qty=60)
    tiny_v = ProductVariant(product_id=tiny.id, sku="TINY", price_delta=0, stock_qty=99)
    conf_v = ProductVariant(product_id=configurable.id, sku="CONF", price_delta=0, stock_qty=5)
    inact_v = ProductVariant(product_id=inactive.id, sku="INACT", price_delta=0, stock_qty=5)
    upload_v = ProductVariant(
        product_id=upload.id, sku="PRINT-UPLOAD-A3", price_delta=25_000, stock_qty=999
    )
    db.add_all([navy, gold, cap_v, tiny_v, conf_v, inact_v, upload_v])
    await db.flush()

    # Authoritative money/tax Settings (Rule 4); tax defaults to 0.
    db.add_all(
        [
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
            Setting(key="tax.rate_percent", value="0"),
        ]
    )
    await db.flush()

    return PricingSeed(
        navy_variant_id=navy.id,
        gold_variant_id=gold.id,
        cap_variant_id=cap_v.id,
        tiny_variant_id=tiny_v.id,
        configurable_variant_id=conf_v.id,
        upload_variant_id=upload_v.id,
        inactive_variant_id=inact_v.id,
    )


@pytest.fixture
async def seed(db_session: AsyncSession) -> PricingSeed:
    return await _seed(db_session)


@pytest.fixture
async def redis():
    client = fake_aioredis.FakeRedis(decode_responses=True)
    try:
        yield client
    finally:
        await client.aclose()


@pytest.fixture
async def pricing_client(db_session: AsyncSession, redis):
    async def _override_session():
        yield db_session

    async def _override_redis():
        yield redis

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_redis_client] = _override_redis
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()


def _one(variant_id: int, quantity: int, coupon: str | None = None) -> QuoteRequest:
    return QuoteRequest(
        lines=[QuoteLineRequest(variant_id=variant_id, quantity=quantity)],
        coupon_code=coupon,
    )


# --- Pure units (no DB) ------------------------------------------------------------------


def test_round_half_even_rounds_to_even():
    assert pricing_service._round_half_even(Decimal("0.5")) == 0
    assert pricing_service._round_half_even(Decimal("1.5")) == 2
    assert pricing_service._round_half_even(Decimal("2.5")) == 2
    assert pricing_service._round_half_even(Decimal("7500.5")) == 7500
    assert pricing_service._round_half_even(Decimal("7501.5")) == 7502


async def test_rate_limiter_fixed_window():
    client = fake_aioredis.FakeRedis(decode_responses=True)
    limiter = RateLimiter(client)
    assert await limiter.hit("k", limit=2, window_seconds=60) is True
    assert await limiter.hit("k", limit=2, window_seconds=60) is True
    assert await limiter.hit("k", limit=2, window_seconds=60) is False
    await client.aclose()


# --- Tier resolution ---------------------------------------------------------------------


@pytest.mark.db
@pytest.mark.parametrize(
    ("quantity", "expected_unit"),
    [(1, 75_000), (9, 75_000), (10, 68_000), (49, 68_000), (50, 60_000), (200, 60_000)],
)
async def test_tier_boundaries(db_session, redis, seed, quantity, expected_unit):
    breakdown = await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, quantity))
    assert breakdown.lines[0].unit_price == expected_unit
    assert breakdown.lines[0].line_total == expected_unit * quantity


@pytest.mark.db
async def test_tierless_product_uses_base_price(db_session, redis, seed):
    breakdown = await pricing_service.quote(db_session, redis, _one(seed.cap_variant_id, 5))
    assert breakdown.lines[0].unit_price == 45_000


@pytest.mark.db
async def test_variant_delta_folded_into_unit_price(db_session, redis, seed):
    breakdown = await pricing_service.quote(db_session, redis, _one(seed.gold_variant_id, 1))
    line = breakdown.lines[0]
    assert line.unit_price == 80_000  # tier 75_000 + delta 5_000
    codes = {c.code: c.amount for c in line.components}
    assert codes == {"pricing.component.base": 75_000, "pricing.component.variant": 5_000}
    assert sum(c.amount for c in line.components) == line.unit_price


@pytest.mark.db
async def test_no_variant_component_when_delta_zero(db_session, redis, seed):
    breakdown = await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1))
    assert [c.code for c in breakdown.lines[0].components] == ["pricing.component.base"]


# --- Rejections --------------------------------------------------------------------------


@pytest.mark.db
async def test_unknown_variant_rejected(db_session, redis, seed):
    with pytest.raises(pricing_service.VariantNotFound):
        await pricing_service.quote(db_session, redis, _one(9_999_999, 1))


@pytest.mark.db
async def test_inactive_product_rejected(db_session, redis, seed):
    with pytest.raises(pricing_service.VariantNotFound):
        await pricing_service.quote(db_session, redis, _one(seed.inactive_variant_id, 1))


@pytest.mark.db
async def test_a_configurable_product_is_not_a_variant_line(db_session, redis, seed):
    """It is bought as a **design** line, priced by the §4 formula — never as a bare variant."""
    with pytest.raises(pricing_service.ItemNotPurchasable):
        await pricing_service.quote(db_session, redis, _one(seed.configurable_variant_id, 1))


@pytest.mark.db
async def test_an_upload_product_prices_as_an_ordinary_variant_line(db_session, redis, seed):
    """Phase-7 T5 / D3: §9's upload order is a variant line, so it uses the same ladder + delta.

    No second pricing mechanism was introduced; what changed is one membership test
    (``PURCHASABLE_TYPES``). Requiring the artwork is ``services/cart``'s job, not this one's —
    pricing answers what a line costs, never what it may reference.
    """
    breakdown = await pricing_service.quote(db_session, redis, _one(seed.upload_variant_id, 1))
    line = breakdown.lines[0]
    assert line.item_type == "upload"
    assert line.unit_price == 120_000  # 95_000 tier + 25_000 variant delta


@pytest.mark.db
async def test_an_upload_line_crosses_its_quantity_break(db_session, redis, seed):
    breakdown = await pricing_service.quote(db_session, redis, _one(seed.upload_variant_id, 20))
    assert breakdown.lines[0].unit_price == 105_000  # 80_000 tier + 25_000 delta
    assert breakdown.subtotal == 2_100_000


# --- Coupons -----------------------------------------------------------------------------


async def _add_coupon(db: AsyncSession, **kwargs) -> None:
    db.add(Coupon(**kwargs))
    await db.flush()


@pytest.mark.db
async def test_coupon_percent(db_session, redis, seed):
    await _add_coupon(
        db_session, code="SAVE10", discount_type=DiscountType.percent, value=10, is_active=True
    )
    breakdown = await pricing_service.quote(
        db_session, redis, _one(seed.navy_variant_id, 2, coupon="save10")
    )
    assert breakdown.subtotal == 150_000
    assert breakdown.discount == 15_000  # 10% of 150_000
    assert breakdown.coupon_code == "SAVE10"
    assert breakdown.grand_total == 135_000


@pytest.mark.db
async def test_coupon_percent_100_applies(db_session, redis, seed):
    """A 100% coupon is the accepted upper bound — it zeroes the goods subtotal."""
    await _add_coupon(
        db_session, code="ALL", discount_type=DiscountType.percent, value=100, is_active=True
    )
    breakdown = await pricing_service.quote(
        db_session, redis, _one(seed.navy_variant_id, 2, coupon="ALL")
    )
    assert breakdown.subtotal == 150_000
    assert breakdown.discount == 150_000
    assert breakdown.grand_total == 0


@pytest.mark.db
async def test_coupon_percent_over_100_rejected(db_session, redis, seed):
    """A percent value above 100 is rejected outright, never silently capped at the subtotal."""
    await _add_coupon(
        db_session, code="TOOBIG", discount_type=DiscountType.percent, value=150, is_active=True
    )
    with pytest.raises(pricing_service.CouponError) as exc:
        await pricing_service.quote(
            db_session, redis, _one(seed.navy_variant_id, 1, coupon="TOOBIG")
        )
    assert exc.value.code == "pricing.coupon_invalid_value"


@pytest.mark.db
async def test_coupon_fixed_amount_capped_at_subtotal(db_session, redis, seed):
    await _add_coupon(
        db_session,
        code="FLAT",
        discount_type=DiscountType.fixed_amount,
        value=999_999,
        is_active=True,
    )
    breakdown = await pricing_service.quote(
        db_session, redis, _one(seed.navy_variant_id, 1, coupon="FLAT")
    )
    assert breakdown.discount == 75_000  # capped at subtotal, never negative goods
    assert breakdown.grand_total == 0


@pytest.mark.db
async def test_coupon_min_order_gate(db_session, redis, seed):
    await _add_coupon(
        db_session,
        code="MIN",
        discount_type=DiscountType.percent,
        value=10,
        min_order_total=100_000,
        is_active=True,
    )
    with pytest.raises(pricing_service.CouponError) as exc:
        await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1, coupon="MIN"))
    assert exc.value.code == "pricing.coupon_min_order_not_met"
    # Above the threshold it applies.
    breakdown = await pricing_service.quote(
        db_session, redis, _one(seed.navy_variant_id, 2, coupon="MIN")
    )
    assert breakdown.discount == 15_000


@pytest.mark.db
async def test_coupon_unknown_rejected(db_session, redis, seed):
    with pytest.raises(pricing_service.CouponError) as exc:
        await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1, coupon="NOPE"))
    assert exc.value.code == "pricing.coupon_not_found"


@pytest.mark.db
async def test_coupon_inactive_rejected(db_session, redis, seed):
    await _add_coupon(
        db_session, code="OFF", discount_type=DiscountType.percent, value=10, is_active=False
    )
    with pytest.raises(pricing_service.CouponError) as exc:
        await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1, coupon="OFF"))
    assert exc.value.code == "pricing.coupon_inactive"


@pytest.mark.db
async def test_coupon_expired_rejected(db_session, redis, seed):
    await _add_coupon(
        db_session,
        code="OLD",
        discount_type=DiscountType.percent,
        value=10,
        is_active=True,
        expires_at=datetime.now(UTC) - timedelta(days=1),
    )
    with pytest.raises(pricing_service.CouponError) as exc:
        await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1, coupon="OLD"))
    assert exc.value.code == "pricing.coupon_expired"


@pytest.mark.db
async def test_coupon_not_yet_valid_rejected(db_session, redis, seed):
    await _add_coupon(
        db_session,
        code="SOON",
        discount_type=DiscountType.percent,
        value=10,
        is_active=True,
        starts_at=datetime.now(UTC) + timedelta(days=1),
    )
    with pytest.raises(pricing_service.CouponError) as exc:
        await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1, coupon="SOON"))
    assert exc.value.code == "pricing.coupon_not_yet_valid"


@pytest.mark.db
async def test_coupon_usage_exceeded_rejected(db_session, redis, seed):
    await _add_coupon(
        db_session,
        code="USED",
        discount_type=DiscountType.percent,
        value=10,
        is_active=True,
        max_uses=1,
        used_count=1,
    )
    with pytest.raises(pricing_service.CouponError) as exc:
        await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1, coupon="USED"))
    assert exc.value.code == "pricing.coupon_usage_exceeded"


# --- Tax + invariant ---------------------------------------------------------------------


@pytest.mark.db
async def test_tax_banker_rounding_half_even(db_session, redis, seed):
    """5% on a 10-dirham unit gives 0.5 → 0 (even); on 30 gives 1.5 → 2 (even)."""
    await db_session.merge(Setting(key="tax.rate_percent", value="5"))
    await db_session.flush()

    b1 = await pricing_service.quote(db_session, redis, _one(seed.tiny_variant_id, 1, coupon=None))
    assert b1.subtotal == 10
    assert b1.tax == 0  # 10 * 5 / 100 = 0.5 → 0

    b3 = await pricing_service.quote(db_session, redis, _one(seed.tiny_variant_id, 3))
    assert b3.subtotal == 30
    assert b3.tax == 2  # 30 * 5 / 100 = 1.5 → 2


@pytest.mark.db
async def test_tax_on_discounted_base_not_shipping(db_session, redis, seed):
    await db_session.merge(Setting(key="tax.rate_percent", value="10"))
    await _add_coupon(
        db_session, code="TEN", discount_type=DiscountType.percent, value=10, is_active=True
    )
    await db_session.flush()

    breakdown = await pricing_service.quote(
        db_session, redis, _one(seed.cap_variant_id, 2, coupon="TEN"), shipping_total=7_000
    )
    # subtotal 90_000; discount 9_000; taxable 81_000; tax 8_100; +shipping 7_000.
    assert breakdown.subtotal == 90_000
    assert breakdown.discount == 9_000
    assert breakdown.tax == 8_100
    assert breakdown.shipping == 7_000
    # Shipping is not taxed; the invariant holds.
    assert (
        breakdown.subtotal - breakdown.discount + breakdown.tax + breakdown.shipping
        == breakdown.grand_total
    )


@pytest.mark.db
async def test_currency_from_settings(db_session, redis, seed):
    breakdown = await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1))
    assert breakdown.currency.code == "LYD"
    assert breakdown.currency.minor_unit_scale == 1000


# --- Redis cache -------------------------------------------------------------------------


@pytest.mark.db
async def test_cache_hit_serves_stale_price_until_bypassed(db_session, redis, seed):
    # First quote populates the cache.
    first = await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1))
    assert first.lines[0].unit_price == 75_000
    assert await redis.get(f"pricing:variant:{seed.navy_variant_id}") is not None

    # Mutate the underlying variant in the DB.
    variant = await db_session.get(ProductVariant, seed.navy_variant_id)
    variant.price_delta = 1_000
    await db_session.flush()

    # Cached read still returns the old price…
    cached = await pricing_service.quote(db_session, redis, _one(seed.navy_variant_id, 1))
    assert cached.lines[0].unit_price == 75_000

    # …while bypassing the cache reprices from the DB (the checkout path).
    fresh = await pricing_service.quote(
        db_session, redis, _one(seed.navy_variant_id, 1), use_cache=False
    )
    assert fresh.lines[0].unit_price == 76_000


# --- Endpoint ----------------------------------------------------------------------------


@pytest.mark.db
async def test_quote_endpoint_ok(pricing_client, seed):
    resp = await pricing_client.post(
        "/pricing/quote",
        json={"lines": [{"variant_id": seed.navy_variant_id, "quantity": 10}]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["subtotal"] == 680_000
    assert body["grand_total"] == 680_000
    assert body["currency"]["minor_unit_scale"] == 1000


@pytest.mark.db
async def test_quote_endpoint_unknown_variant_404(pricing_client, seed):
    resp = await pricing_client.post(
        "/pricing/quote", json={"lines": [{"variant_id": 9_999_999, "quantity": 1}]}
    )
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "pricing.variant_not_found"


@pytest.mark.db
async def test_quote_endpoint_bad_coupon_422(pricing_client, seed):
    resp = await pricing_client.post(
        "/pricing/quote",
        json={
            "lines": [{"variant_id": seed.navy_variant_id, "quantity": 1}],
            "coupon_code": "NOPE",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "pricing.coupon_not_found"


@pytest.mark.db
async def test_quote_endpoint_rate_limited_429(pricing_client, seed, monkeypatch):
    monkeypatch.setattr(settings, "quote_rate_limit_max", 2)
    payload = {"lines": [{"variant_id": seed.navy_variant_id, "quantity": 1}]}
    assert (await pricing_client.post("/pricing/quote", json=payload)).status_code == 200
    assert (await pricing_client.post("/pricing/quote", json=payload)).status_code == 200
    resp = await pricing_client.post("/pricing/quote", json=payload)
    assert resp.status_code == 429
    assert resp.json()["detail"]["code"] == "pricing.rate_limited"


# --- Configured-stole (design) pricing (SPEC §4, Phase-3 Q4) ------------------------------

_STOLE_BASE = 120_000
_WHITE, _BLACK, _GOLD = "#FFFFFF", "#111111", "#C9A227"
_VINYL_SURCHARGE = 5_000
_WHITE_PRESS, _BLACK_PRESS, _GOLD_PRESS = 5_000, 5_000, 7_000
_PERSONALIZATION_FEE = 5_000
# The configured line's quantity ladder (phase-6 Q2/Q3), mirroring the seeded one. Read as the
# *shape* of the break rather than as an absolute price (T6): the lowest band is the ladder's list
# price, so it discounts nothing, and the breaks are 15 LYD off at ten and 30 off at fifty.
_TIERS = [(1, 9, _STOLE_BASE), (10, 49, 105_000), (50, None, 90_000)]
# A pair priced above the ladder's list band — the seeded Maroon standard stole's 10 LYD colour
# premium, which is the case that made the ladder a delta rather than an absolute price.
_PREMIUM_BASE = 130_000
_OWNER_SESSION = "sess-class-rep"


@dataclass
class DesignSeed:
    stole_id: int  # STANDARD cut, tiered through its style's product (phase-6 Q2)
    premium_stole_id: int  # the same tiered cut in a colour that costs 10 LYD more
    untiered_stole_id: int  # same fabric, a cut whose style names no product → no tiers
    owner_session: str  # the guest session the personalisation set below belongs to


async def _seed_design(db: AsyncSession) -> DesignSeed:
    style = uniform_style()
    untiered_style = uniform_style(code="AMERICAN", panel_count=1)
    fabric = colour("Custom")
    premium_fabric = colour("Maroon", hex_="#7B1E3B")
    db.add_all([style, untiered_style, fabric, premium_fabric])
    await db.flush()

    # The tier source for a configured line (phase-6 Q2): a catalogue product whose `PriceTier`
    # ladder hangs off it, reached through `StoleStyle.product_id`. The ladder mirrors the seeded
    # one — its first band is the stole's list price, so a single stole is not silently re-priced
    # by the arrival of tiers, and the breaks bite at 10 and 50.
    category = Category(slug="stoles", name_ar="أوشحة", name_en="Stoles", sort_order=0)
    db.add(category)
    await db.flush()
    tier_product = Product(
        category_id=category.id,
        slug="custom-stole",
        name_ar="وشاح",
        name_en="Stole",
        type=ProductType.configurable,
        base_price=_STOLE_BASE,
    )
    db.add(tier_product)
    await db.flush()
    for min_qty, max_qty, unit_price in _TIERS:
        db.add(
            PriceTier(
                product_id=tier_product.id,
                min_qty=min_qty,
                max_qty=max_qty,
                unit_price=unit_price,
            )
        )
    style.product_id = tier_product.id

    stole = StoleBase(
        stole_colour_id=fabric.id,
        stole_style_id=style.id,
        base_price=_STOLE_BASE,
        stock_qty=10,
    )
    # The same tiered cut, a dearer colour: the pair carries the price, the ladder carries the cut.
    premium_stole = StoleBase(
        stole_colour_id=premium_fabric.id,
        stole_style_id=style.id,
        base_price=_PREMIUM_BASE,
        stock_qty=10,
    )
    untiered_stole = StoleBase(
        stole_colour_id=fabric.id,
        stole_style_id=untiered_style.id,
        base_price=_STOLE_BASE,
        stock_qty=10,
    )
    db.add_all([stole, premium_stole, untiered_stole])

    def vinyl(hex_: str, price: int) -> VinylColor:
        return VinylColor(
            name_ar=hex_,
            name_en=hex_,
            hex=hex_,
            finish=VinylFinish.standard,
            price_per_press=price,
            stock_length_mm=20_000,
        )

    db.add_all(
        [vinyl(_WHITE, _WHITE_PRESS), vinyl(_BLACK, _BLACK_PRESS), vinyl(_GOLD, _GOLD_PRESS)]
    )
    # file_sha256 is the font's two-tier identity (§5.8-6): the validator now resolves and
    # verifies the real binary, so a row without a hash is not a realistic row.
    db.add(
        DesignFont(
            family_name="Cairo",
            supports_arabic=True,
            file_path="fonts/cairo.woff2",
            file_sha256=CAIRO_SHA256,
        )
    )
    db.add_all(
        [
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
            Setting(key="tax.rate_percent", value="0"),
            Setting(key="pricing.method_surcharge.vinyl", value=str(_VINYL_SURCHARGE)),
            Setting(key="pricing.method_surcharge.sublimation", value="10000"),
            Setting(key="pricing.setup_fee", value="0"),
            Setting(key="configurator.max_vinyl_colors", value="4"),
            # Seeded **non-zero** so "no personalisation component" is a fact about the line
            # rather than about the rate being off (phase-6 Q4).
            Setting(
                key=pricing_service.PERSONALIZATION_FEE_SETTING,
                value=str(_PERSONALIZATION_FEE),
            ),
        ]
    )
    await db.flush()
    return DesignSeed(
        stole_id=stole.id,
        premium_stole_id=premium_stole.id,
        untiered_stole_id=untiered_stole.id,
        owner_session=_OWNER_SESSION,
    )


async def _seed_set(db: AsyncSession, stole_id: int, *, session_id: str | None) -> uuid.UUID:
    """A master design + the class roster hanging off it, owned by ``session_id``.

    Inserted rather than driven over HTTP: what pricing needs from a set is that it **exists and is
    the caller's**, and the T5 API tests already own the create/fill path.
    """
    master = Design(
        session_id=session_id,
        stole_base_id=stole_id,
        method=PrintMethod.vinyl,
        canvas_json={"version": "6.9.1", "objects": [_text_obj(_WHITE)]},
        share_token=secrets.token_urlsafe(16),
    )
    db.add(master)
    await db.flush()
    personalization_set = PersonalizationSet(
        master_design_id=master.id,
        session_id=session_id,
        share_token=secrets.token_urlsafe(16),
    )
    db.add(personalization_set)
    await db.flush()
    return personalization_set.id


def _owner(session_id: str | None) -> asset_service.AssetOwner:
    """The guest owner a quote is made as — what the set is scoped against (Rule 3)."""
    return asset_service.AssetOwner(user_id=None, session_id=session_id)


def _text_obj(fill: str, top: int = 10) -> dict:
    return {
        "type": "textbox",
        "text": "مبروك",
        "fontFamily": "Cairo",
        "fontSize": 40,
        "left": 10,
        "top": top,
        "fill": fill,
        "charSpacing": 0,
        "textAlign": "center",
        "styles": {},
        "angle": 0,
    }


def _design_request(
    stole_id: int,
    fills: list[str],
    quantity: int = 1,
    *,
    personalization_set_id: uuid.UUID | None = None,
) -> QuoteRequest:
    canvas = {
        "version": "6.9.1",
        "objects": [_text_obj(fill, top=10 + i * 100) for i, fill in enumerate(fills)],
    }
    return QuoteRequest(
        lines=[
            QuoteDesignLineRequest(
                quantity=quantity,
                stole_base_id=stole_id,
                method=PrintMethod.vinyl,
                canvas_json=canvas,
                personalization_set_id=personalization_set_id,
            )
        ]
    )


async def test_a_stale_design_is_refused_at_quote_time_with_an_actionable_code(
    db_session: AsyncSession, design_seed: DesignSeed
) -> None:
    """Phase-7 D4 (Q1): the placement fix migrates nothing, so the failure must be legible.

    A design saved under the old placement is not rewritten — it fails at its next quote, which is
    the moment the customer is standing in front of it. This asserts the code that reaches them
    **through the real quote path**, not through the validator in isolation: `pricing_service.quote`
    is what `POST /pricing/quote` calls.

    ``design.stale_placement`` rather than ``design.object_out_of_bounds`` is the whole point — the
    second tells them to move an object by a distance they cannot see and did not put there.
    """
    canvas = {
        "version": "6.9.1",
        # Inks from x = -0.4 against a panel starting at x = 0: sub-millimetre, so it reads as a
        # stale file rather than as an object the customer dragged out. Measured, see
        # test_design_validation.
        "objects": [{**_text_obj(_WHITE), "text": "اسم", "left": -2.4, "fontSize": 50}],
    }
    request = QuoteRequest(
        lines=[
            QuoteDesignLineRequest(
                quantity=1,
                stole_base_id=design_seed.stole_id,
                method=PrintMethod.vinyl,
                canvas_json=canvas,
            )
        ]
    )
    with pytest.raises(design_validation.DesignValidationError) as exc:
        await pricing_service.quote(db_session, None, request, use_cache=False)
    assert exc.value.code == design_validation.STALE_PLACEMENT


def _component(line, code: str) -> int | None:
    """One component's amount, or ``None`` when the line does not carry it."""
    return next((c.amount for c in line.components if c.code == code), None)


@pytest.fixture
async def design_seed(db_session: AsyncSession) -> DesignSeed:
    return await _seed_design(db_session)


@pytest.mark.db
async def test_design_line_prices_base_method_and_press(db_session, redis, design_seed):
    breakdown = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE], quantity=2)
    )
    line = breakdown.lines[0]
    assert line.item_type == "design" and line.stole_base_id == design_seed.stole_id
    # base 120000 + vinyl surcharge 5000 + one press pass 5000 = 130000.
    assert line.unit_price == _STOLE_BASE + _VINYL_SURCHARGE + _WHITE_PRESS == 130_000
    assert line.line_total == 130_000 * 2
    codes = {c.code for c in line.components}
    assert codes == {
        pricing_service.COMPONENT_BASE,
        pricing_service.COMPONENT_METHOD_SURCHARGE,
        pricing_service.COMPONENT_PRESS_PASS,
    }


@pytest.mark.db
async def test_printed_area_is_absent_until_the_shop_sets_a_rate(db_session, redis, design_seed):
    """§4's coverage term ships off: the rate row seeds at 0, so no component and no price change.

    This is what keeps every other expected total in this file unchanged — area pricing is opt-in.
    """
    breakdown = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )
    codes = {c.code for c in breakdown.lines[0].components}
    assert pricing_service.COMPONENT_PRINTED_AREA not in codes


@pytest.mark.db
async def test_printed_area_cost_is_charged_on_measured_ink(db_session, redis, design_seed):
    """§4 ``printed_area_cost`` = measured mm² of coverage × the shop's per-mm² rate (Rule 2/4)."""
    before = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )

    db_session.add(Setting(key=pricing_service.PRINTED_AREA_RATE_SETTING, value="10"))
    await db_session.flush()

    after = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )

    area_component = next(
        c for c in after.lines[0].components if c.code == pricing_service.COMPONENT_PRINTED_AREA
    )
    # Itemised (§4 "so the UI can show the customer *why*") and it accounts for the whole rise.
    assert area_component.amount > 0
    assert after.lines[0].unit_price == before.lines[0].unit_price + area_component.amount
    # Ink, not the bounding box: at 10 dirham/mm² the charge is the glyph-outline area, which for
    # one 40 mm line of "مبروك" is a small fraction of the ~250 × 60 mm box the text sits in.
    assert area_component.amount < 10 * 250 * 60


@pytest.mark.db
async def test_more_ink_costs_more(db_session, redis, design_seed):
    """The reason §4 wants an area term at all: coverage varies, so the price should follow it."""
    db_session.add(Setting(key=pricing_service.PRINTED_AREA_RATE_SETTING, value="10"))
    await db_session.flush()

    def request(text: str) -> QuoteRequest:
        return QuoteRequest(
            lines=[
                QuoteDesignLineRequest(
                    quantity=1,
                    stole_base_id=design_seed.stole_id,
                    method=PrintMethod.vinyl,
                    canvas_json={
                        "version": "6.9.1",
                        # 20 mm so the longer string still fits the 250 mm platen; the point here
                        # is the *difference* in coverage, not the absolute size.
                        "objects": [{**_text_obj(_WHITE), "text": text, "fontSize": 20}],
                    },
                )
            ]
        )

    short = await pricing_service.quote(db_session, redis, request("مبروك"))
    long = await pricing_service.quote(db_session, redis, request("مبروك للخريجين"))
    assert long.lines[0].unit_price > short.lines[0].unit_price


@pytest.mark.db
async def test_adding_a_colour_raises_the_quote(db_session, redis, design_seed):
    """Each distinct vinyl colour adds a press pass (§15 'price updates as colours are added')."""
    one = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )
    two = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE, _GOLD])
    )
    assert two.lines[0].unit_price == one.lines[0].unit_price + _GOLD_PRESS
    press = next(
        c.amount for c in two.lines[0].components if c.code == pricing_service.COMPONENT_PRESS_PASS
    )
    # N distinct colours → N press passes summed.
    assert press == _WHITE_PRESS + _GOLD_PRESS


@pytest.mark.db
async def test_design_breakdown_sums_to_grand_total(db_session, redis, design_seed):
    breakdown = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE, _BLACK], quantity=3)
    )
    assert breakdown.subtotal == sum(line.line_total for line in breakdown.lines)
    assert breakdown.grand_total == (
        breakdown.subtotal - breakdown.discount + breakdown.tax + breakdown.shipping
    )


@pytest.mark.db
async def test_setup_fee_added_once_per_line(db_session, redis, design_seed):
    setting = await db_session.get(Setting, "pricing.setup_fee")
    setting.value = "20000"
    await db_session.flush()
    breakdown = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE], quantity=2)
    )
    # unit 130000 × 2 + one-off setup 20000 (not per unit).
    assert breakdown.lines[0].line_total == 130_000 * 2 + 20_000
    # …and it is itemised in `line_components`, the list §4's one-off charges live in — never in
    # `components`, whose sum is the unit price.
    setup_component = next(
        c
        for c in breakdown.lines[0].line_components
        if c.code == pricing_service.COMPONENT_SETUP_FEE
    )
    assert setup_component.amount == 20_000
    assert pricing_service.COMPONENT_SETUP_FEE not in {
        c.code for c in breakdown.lines[0].components
    }


@pytest.mark.db
async def test_design_quote_endpoint_ok(pricing_client, design_seed):
    resp = await pricing_client.post(
        "/pricing/quote",
        json={
            "lines": [
                {
                    "item_type": "design",
                    "quantity": 1,
                    "stole_base_id": design_seed.stole_id,
                    "method": "vinyl",
                    "canvas_json": {"version": "6.9.1", "objects": [_text_obj(_WHITE)]},
                }
            ]
        },
    )
    assert resp.status_code == 200, resp.text
    line = resp.json()["lines"][0]
    assert line["item_type"] == "design"
    assert line["unit_price"] == 130_000
    assert line["variant_id"] is None and line["method"] == "vinyl"


@pytest.mark.db
async def test_design_quote_endpoint_invalid_returns_422(pricing_client, design_seed):
    # An object dragged past the 250 mm platen edge → the specific validator code (§13.1).
    bad = _text_obj(_WHITE)
    bad["left"] = 240
    resp = await pricing_client.post(
        "/pricing/quote",
        json={
            "lines": [
                {
                    "quantity": 1,
                    "stole_base_id": design_seed.stole_id,
                    "method": "vinyl",
                    "canvas_json": {"version": "6.9.1", "objects": [bad]},
                }
            ]
        },
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "design.object_out_of_bounds"


# --- Bulk pricing: quantity tiers + personalization_fee (SPEC §4, §7 item 5, Phase-6 T6) ---


@pytest.mark.db
async def test_configured_line_prices_at_three_tiers(db_session, redis, design_seed):
    """§4's `apply_quantity_tier` for a configured stole (Q2): the ladder is `PriceTier` rows.

    The same design, three quantities, three unit prices — and the ladder is reached through
    `StoleStyle.product_id`, so the shop edits a class order's volume break in the catalogue CRUD
    it already has rather than anywhere in this file (Rule 4).
    """
    prices = {}
    for quantity in (9, 49, 50):
        breakdown = await pricing_service.quote(
            db_session, redis, _design_request(design_seed.stole_id, [_WHITE], quantity=quantity)
        )
        prices[quantity] = breakdown.lines[0].unit_price

    surcharges = _VINYL_SURCHARGE + _WHITE_PRESS
    assert prices == {
        9: _STOLE_BASE + surcharges,  # first band = list price: tiers change nothing here
        49: 105_000 + surcharges,
        50: 90_000 + surcharges,
    }
    # The boundary, asserted the way the Phase-2 tier tests assert theirs: one more stole crosses.
    assert prices[50] < prices[49] < prices[9]


@pytest.mark.db
async def test_tier_moves_the_base_term_only(db_session, redis, design_seed):
    """Q3, and the part of this task a reader will doubt.

    A volume break is on the *garment*. The method surcharge, the inked area and the press passes
    are per-unit consumption — a vinyl colour is still cut, weeded and pressed sixty times — so
    they must be byte-identical at 1 and at 60, and the whole unit-price move must be the tier
    component. Asserted with the area term **on**, because that is the term most easily tiered by
    accident.
    """
    db_session.add(Setting(key=pricing_service.PRINTED_AREA_RATE_SETTING, value="10"))
    await db_session.flush()

    single = (
        await pricing_service.quote(
            db_session, redis, _design_request(design_seed.stole_id, [_WHITE, _GOLD], quantity=1)
        )
    ).lines[0]
    bulk = (
        await pricing_service.quote(
            db_session, redis, _design_request(design_seed.stole_id, [_WHITE, _GOLD], quantity=60)
        )
    ).lines[0]

    for code in (
        pricing_service.COMPONENT_BASE,
        pricing_service.COMPONENT_METHOD_SURCHARGE,
        pricing_service.COMPONENT_PRINTED_AREA,
        pricing_service.COMPONENT_PRESS_PASS,
    ):
        assert _component(single, code) == _component(bulk, code), code

    tier = _component(bulk, pricing_service.COMPONENT_QUANTITY_TIER)
    assert tier == 90_000 - _STOLE_BASE < 0
    assert bulk.unit_price == single.unit_price + tier
    assert _component(single, pricing_service.COMPONENT_QUANTITY_TIER) is None


@pytest.mark.db
async def test_tiered_components_still_sum_to_the_unit_price(db_session, redis, design_seed):
    """The breakdown invariant survives a signed component (§4 — itemised, and it must add up)."""
    line = (
        await pricing_service.quote(
            db_session, redis, _design_request(design_seed.stole_id, [_WHITE], quantity=60)
        )
    ).lines[0]
    assert sum(c.amount for c in line.components) == line.unit_price


@pytest.mark.db
async def test_a_colour_premium_survives_its_cut_getting_a_ladder(db_session, redis, design_seed):
    """The ladder is the *shape* of the break, not the absolute price (T6, refining Q3).

    A configured stole's price hangs on the **pair** and a ladder hangs on the **cut**, so an
    absolute tier band would overrule the more specific row: the seeded Maroon standard stole is
    10 LYD dearer than the plain cut the ladder was written against, and against an absolute
    ladder that premium disappeared *at quantity one*, where there is no volume at all. The pair
    keeps its price; only the break moves it, and by the same money whichever colour is chosen.
    """
    surcharges = _VINYL_SURCHARGE + _WHITE_PRESS

    async def unit_price(stole_id: int, quantity: int) -> int:
        breakdown = await pricing_service.quote(
            db_session, redis, _design_request(stole_id, [_WHITE], quantity=quantity)
        )
        return breakdown.lines[0].unit_price

    # Quantity one: no volume, so no break — the premium is intact and no component is emitted.
    assert await unit_price(design_seed.premium_stole_id, 1) == _PREMIUM_BASE + surcharges
    line = (
        await pricing_service.quote(
            db_session, redis, _design_request(design_seed.premium_stole_id, [_WHITE], quantity=1)
        )
    ).lines[0]
    assert _component(line, pricing_service.COMPONENT_QUANTITY_TIER) is None

    # At a break, both colours move by the same money and the premium is still 10 LYD.
    for quantity, discount in ((10, 15_000), (50, 30_000)):
        plain = await unit_price(design_seed.stole_id, quantity)
        premium = await unit_price(design_seed.premium_stole_id, quantity)
        assert plain == _STOLE_BASE - discount + surcharges
        assert premium == _PREMIUM_BASE - discount + surcharges
        assert premium - plain == _PREMIUM_BASE - _STOLE_BASE


@pytest.mark.db
async def test_the_list_band_is_the_ladders_lowest_band(db_session, redis, design_seed):
    """A ladder that does not start at one still discounts nothing in its own first band.

    The reference is the lowest band's price — the ladder's price *before* any break — not the
    band that happens to cover a single unit, which a shop selling only by the ten would not have.
    """
    first = await db_session.get(PriceTier, (await _tier_ids(db_session))[0])
    await db_session.delete(first)  # drop the 1–9 band: the ladder now starts at ten
    await db_session.flush()

    async def line_at(quantity: int):
        breakdown = await pricing_service.quote(
            db_session, redis, _design_request(design_seed.stole_id, [_WHITE], quantity=quantity)
        )
        return breakdown.lines[0]

    surcharges = _VINYL_SURCHARGE + _WHITE_PRESS
    # Below the ladder's floor: no band matches, so nothing is adjusted (the `_tier_for` rule).
    below = await line_at(1)
    assert below.unit_price == _STOLE_BASE + surcharges
    assert _component(below, pricing_service.COMPONENT_QUANTITY_TIER) is None
    # In the new lowest band: it is the list band now, so it discounts nothing.
    inside = await line_at(10)
    assert inside.unit_price == _STOLE_BASE + surcharges
    assert _component(inside, pricing_service.COMPONENT_QUANTITY_TIER) is None
    # The break above it is measured from that band: 105 -> 90 is 15 LYD, not 30.
    top = await line_at(50)
    assert _component(top, pricing_service.COMPONENT_QUANTITY_TIER) == 90_000 - 105_000


async def _tier_ids(db: AsyncSession) -> list[int]:
    """The seeded ladder's row ids in band order."""
    result = await db.execute(select(PriceTier.id).order_by(PriceTier.min_qty))
    return [row[0] for row in result.all()]


@pytest.mark.db
async def test_a_style_with_no_product_has_no_tiers(db_session, redis, design_seed):
    """Q2's "unset → no tiers, which is exactly today's behaviour" — the no-regression guarantee."""
    for quantity in (1, 60):
        line = (
            await pricing_service.quote(
                db_session,
                redis,
                _design_request(design_seed.untiered_stole_id, [_WHITE], quantity=quantity),
            )
        ).lines[0]
        assert line.unit_price == _STOLE_BASE + _VINYL_SURCHARGE + _WHITE_PRESS
        assert _component(line, pricing_service.COMPONENT_QUANTITY_TIER) is None


@pytest.mark.db
async def test_personalization_fee_is_charged_per_unit_and_itemised(db_session, redis, design_seed):
    """§4's `personalization_fee` + §7 item 5 (Q4): per unit, on any line carrying a set."""
    set_id = await _seed_set(db_session, design_seed.stole_id, session_id=design_seed.owner_session)
    owner = _owner(design_seed.owner_session)

    plain = (
        await pricing_service.quote(
            db_session,
            redis,
            _design_request(design_seed.stole_id, [_WHITE], quantity=60),
            asset_owner=owner,
        )
    ).lines[0]
    personalised = (
        await pricing_service.quote(
            db_session,
            redis,
            _design_request(
                design_seed.stole_id, [_WHITE], quantity=60, personalization_set_id=set_id
            ),
            asset_owner=owner,
        )
    ).lines[0]

    # Absent from the line carrying no set — and the rate row is non-zero, so that means something.
    assert _component(plain, pricing_service.COMPONENT_PERSONALIZATION) is None
    fee = _component(personalised, pricing_service.COMPONENT_PERSONALIZATION)
    assert fee == _PERSONALIZATION_FEE
    assert personalised.unit_price == plain.unit_price + _PERSONALIZATION_FEE
    # Per unit, not per line: sixty graduates is sixty designs to derive, render and file.
    assert personalised.line_total == plain.line_total + 60 * _PERSONALIZATION_FEE


@pytest.mark.db
async def test_raising_the_personalization_fee_setting_moves_the_quote(
    db_session, redis, design_seed
):
    """Rule 4: the fee is a row, so the shop changes it without a deploy."""
    set_id = await _seed_set(db_session, design_seed.stole_id, session_id=design_seed.owner_session)
    request = _design_request(design_seed.stole_id, [_WHITE], personalization_set_id=set_id)
    owner = _owner(design_seed.owner_session)

    before = await pricing_service.quote(db_session, redis, request, asset_owner=owner)

    setting = await db_session.get(Setting, pricing_service.PERSONALIZATION_FEE_SETTING)
    setting.value = str(_PERSONALIZATION_FEE * 2)
    await db_session.flush()

    after = await pricing_service.quote(db_session, redis, request, asset_owner=owner)
    assert after.lines[0].unit_price == before.lines[0].unit_price + _PERSONALIZATION_FEE


@pytest.mark.db
async def test_a_foreign_set_cannot_be_priced(db_session, redis, design_seed):
    """Rule 3: the set is re-resolved under the caller's ownership before it touches a price.

    Someone else's roster answers exactly as a missing one does — the anti-enumeration boundary the
    set API holds — and never as a quote that quietly drops the fee (§13.1).
    """
    foreign = await _seed_set(db_session, design_seed.stole_id, session_id="sess-someone-else")
    request = _design_request(design_seed.stole_id, [_WHITE], personalization_set_id=foreign)

    with pytest.raises(personalization_service.SetNotFound):
        await pricing_service.quote(
            db_session, redis, request, asset_owner=_owner(design_seed.owner_session)
        )

    unknown = _design_request(design_seed.stole_id, [_WHITE], personalization_set_id=uuid.uuid4())
    with pytest.raises(personalization_service.SetNotFound):
        await pricing_service.quote(
            db_session, redis, unknown, asset_owner=_owner(design_seed.owner_session)
        )


@pytest.mark.db
async def test_quote_endpoint_404s_an_unknown_set(pricing_client, design_seed):
    """The wire shape of the refusal above: the same generic 404 `/personalization-sets` gives."""
    resp = await pricing_client.post(
        "/pricing/quote",
        json={
            "lines": [
                {
                    "item_type": "design",
                    "quantity": 1,
                    "stole_base_id": design_seed.stole_id,
                    "method": "vinyl",
                    "canvas_json": {"version": "6.9.1", "objects": [_text_obj(_WHITE)]},
                    "personalization_set_id": str(uuid.uuid4()),
                }
            ]
        },
    )
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "personalization.set_not_found"


# --- The last two §4 terms: font_licensing_surcharge + rush_fee ---------------------------------
# §4's formula has always named both; neither was built until now. They are the two halves of the
# same distinction the breakdown has to keep straight: licensing is **per unit** (it is part of what
# one stole costs), rush is **per line** (it buys turnaround on the job, not material on the
# garment). Which list a component lands in is therefore the assertion that matters here, not only
# its amount — a renderer that folded `line_components` into `components` would multiply a one-off
# by the quantity, and the customer would be charged rush sixty times on a class roster.


async def _license_cairo(db: AsyncSession, fee: int) -> None:
    """Put a licence fee on the seeded family. Rule 4: a rate is a row, never a constant."""
    font = await db.scalar(select(DesignFont).where(DesignFont.family_name == "Cairo"))
    assert font is not None
    font.licensing_fee = fee
    await db.flush()


@pytest.mark.db
async def test_an_unlicensed_font_contributes_no_component(db_session, redis, design_seed):
    """§4 calls the term *"optional, usually zero"* — so zero must be silent, not an itemised 0."""
    breakdown = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )
    codes = {c.code for c in breakdown.lines[0].components}
    assert pricing_service.COMPONENT_FONT_LICENSING not in codes


@pytest.mark.db
async def test_a_licensed_font_adds_its_fee_to_the_unit_price(db_session, redis, design_seed):
    before = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )
    await _license_cairo(db_session, 8_000)
    after = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )

    line = after.lines[0]
    assert line.unit_price == before.lines[0].unit_price + 8_000
    fee = next(
        c.amount for c in line.components if c.code == pricing_service.COMPONENT_FONT_LICENSING
    )
    assert fee == 8_000
    # Per unit, so it multiplies with the quantity like every other `components` entry.
    at_three = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE], quantity=3)
    )
    assert at_three.lines[0].line_total == at_three.lines[0].unit_price * 3


@pytest.mark.db
async def test_a_licence_is_charged_once_however_often_the_family_is_used(
    db_session, redis, design_seed
):
    """A licence is bought for the design, not for each line of text set in it.

    This is the one place licensing and press passes diverge, and the divergence is physical: a
    second colour is a second **pressing**, so it costs again; a second textbox in a family the shop
    has already licensed for this design costs nothing more. Two objects in one family, one fee.
    """
    await _license_cairo(db_session, 8_000)
    # Two text objects — distinct fills, so each also adds a press pass — but one family.
    two_objects = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE, _GOLD])
    )
    fee = next(
        c.amount
        for c in two_objects.lines[0].components
        if c.code == pricing_service.COMPONENT_FONT_LICENSING
    )
    assert fee == 8_000
    press = next(
        c.amount
        for c in two_objects.lines[0].components
        if c.code == pricing_service.COMPONENT_PRESS_PASS
    )
    assert press == _WHITE_PRESS + _GOLD_PRESS  # the colour term did count twice


@pytest.mark.db
async def test_raising_the_licence_on_the_row_moves_the_quote(db_session, redis, design_seed):
    """Rule 4: a renegotiated licence is a row edit on the font, never a deploy."""
    await _license_cairo(db_session, 8_000)
    before = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )
    await _license_cairo(db_session, 12_000)
    after = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )
    assert after.lines[0].unit_price == before.lines[0].unit_price + 4_000


@pytest.mark.db
async def test_rush_is_not_charged_unless_it_is_asked_for(db_session, redis, design_seed):
    db_session.add(Setting(key=pricing_service.RUSH_FEE_SETTING, value="25000"))
    await db_session.flush()
    breakdown = await pricing_service.quote(
        db_session, redis, _design_request(design_seed.stole_id, [_WHITE])
    )
    assert breakdown.lines[0].line_components == []
    assert breakdown.lines[0].line_total == 130_000


@pytest.mark.db
async def test_rush_is_a_line_charge_never_a_unit_one(db_session, redis, design_seed):
    """§4 puts `rush_fee` inside `line_total`, beside `setup_fee` — not inside `unit_price`.

    Asserted at quantity two precisely because that is where the two readings diverge: per unit it
    would be 50 000, per line it is 25 000. The §4 line is the second.
    """
    db_session.add(Setting(key=pricing_service.RUSH_FEE_SETTING, value="25000"))
    await db_session.flush()
    request = _design_request(design_seed.stole_id, [_WHITE], quantity=2)
    request.rush = True

    line = (await pricing_service.quote(db_session, redis, request)).lines[0]
    assert line.unit_price == 130_000  # untouched
    assert line.line_total == 130_000 * 2 + 25_000
    rush = next(c for c in line.line_components if c.code == pricing_service.COMPONENT_RUSH)
    assert rush.amount == 25_000
    # And it is itemised **outside** `components`, whose sum is the unit price (§4).
    assert pricing_service.COMPONENT_RUSH not in {c.code for c in line.components}
    assert sum(c.amount for c in line.components) == line.unit_price


@pytest.mark.db
async def test_the_one_off_charges_are_itemised_together_and_sum_to_the_line(
    db_session, redis, design_seed
):
    """`line_total == unit_price × quantity + sum(line_components)` — the contract a renderer reads.

    Both one-offs on at once, because the invariant is what the cart and the checkout summary are
    built on: whatever §4 adds outside the unit price is in this list and nowhere else.
    """
    setup = await db_session.get(Setting, "pricing.setup_fee")
    setup.value = "20000"
    db_session.add(Setting(key=pricing_service.RUSH_FEE_SETTING, value="25000"))
    await db_session.flush()
    request = _design_request(design_seed.stole_id, [_WHITE], quantity=4)
    request.rush = True

    line = (await pricing_service.quote(db_session, redis, request)).lines[0]
    assert {c.code for c in line.line_components} == {
        pricing_service.COMPONENT_SETUP_FEE,
        pricing_service.COMPONENT_RUSH,
    }
    assert line.line_total == line.unit_price * 4 + sum(c.amount for c in line.line_components)


@pytest.mark.db
async def test_a_shop_that_does_not_sell_rush_charges_nothing_for_asking(
    db_session, redis, design_seed
):
    """No `pricing.rush_fee` row = the shop does not offer rush (Rule 4).

    The request is not refused: "requested but not offered" is a policy answer, and §4 gives the
    pricing service no vocabulary for one. It simply costs nothing and itemises nothing.
    """
    assert await db_session.get(Setting, pricing_service.RUSH_FEE_SETTING) is None
    request = _design_request(design_seed.stole_id, [_WHITE], quantity=2)
    request.rush = True

    line = (await pricing_service.quote(db_session, redis, request)).lines[0]
    assert line.line_total == 130_000 * 2
    assert line.line_components == []


@pytest.mark.db
async def test_rush_leaves_a_variant_line_alone(db_session, redis, seed):
    """A catalogue variant has neither one-off: §4 names both only in the configured-stole formula.

    A rush request on a cart of plain stock is therefore priced, not refused — and adds nothing.
    """
    db_session.add(Setting(key=pricing_service.RUSH_FEE_SETTING, value="25000"))
    await db_session.flush()
    breakdown = await pricing_service.quote(
        db_session,
        redis,
        QuoteRequest(
            lines=[QuoteLineRequest(variant_id=seed.navy_variant_id, quantity=2)], rush=True
        ),
    )
    assert breakdown.lines[0].line_components == []
    assert breakdown.lines[0].line_total == breakdown.lines[0].unit_price * 2


@pytest.mark.db
async def test_rush_quote_over_the_endpoint(pricing_client, db_session, design_seed):
    """The wire shape: `rush` is a request flag on the quote body, never an amount (Rule 2)."""
    db_session.add(Setting(key=pricing_service.RUSH_FEE_SETTING, value="25000"))
    await db_session.flush()
    body = {
        "rush": True,
        "lines": [
            {
                "item_type": "design",
                "quantity": 1,
                "stole_base_id": design_seed.stole_id,
                "method": "vinyl",
                "canvas_json": {"version": "6.9.1", "objects": [_text_obj(_WHITE)]},
            }
        ],
    }
    resp = await pricing_client.post("/pricing/quote", json=body)
    assert resp.status_code == 200, resp.text
    line = resp.json()["lines"][0]
    assert line["line_components"] == [{"code": pricing_service.COMPONENT_RUSH, "amount": 25_000}]
    assert line["line_total"] == 130_000 + 25_000
