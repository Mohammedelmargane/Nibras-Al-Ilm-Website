"""PricingService + POST /pricing/quote tests (SPEC §4, §14 — non-negotiable).

Covers tier-boundary resolution, variant deltas, coupon validation + discount, banker's
rounding, the breakdown invariant, unknown/inactive/non-standard rejection, the Redis cache-hit
path, and the endpoint's rate limit. Prices are written directly in dirham (integer minor units).
"""

from __future__ import annotations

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
from app.models.setting import Setting
from app.schemas.pricing import QuoteLineRequest, QuoteRequest
from app.services import pricing as pricing_service
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

# --- Fixtures ----------------------------------------------------------------------------


@dataclass
class PricingSeed:
    """Ids of the rows the pricing tests price against."""

    navy_variant_id: int  # stole, price_delta 0, tiers 75/68/60
    gold_variant_id: int  # stole, price_delta +5000
    cap_variant_id: int  # tier-less standard, base 45000
    tiny_variant_id: int  # tier-less standard, base 10 (banker's-rounding tax cases)
    configurable_variant_id: int  # non-standard product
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
    inactive = make_product("inactive", ProductType.standard, 30_000, active=False)
    await db.flush()

    for min_qty, max_qty, unit_price in [(1, 9, 75_000), (10, 49, 68_000), (50, None, 60_000)]:
        db.add(
            PriceTier(product_id=stole.id, min_qty=min_qty, max_qty=max_qty, unit_price=unit_price)
        )

    navy = ProductVariant(product_id=stole.id, sku="STOLE-NAVY", price_delta=0, stock_qty=40)
    gold = ProductVariant(product_id=stole.id, sku="STOLE-GOLD", price_delta=5_000, stock_qty=3)
    cap_v = ProductVariant(product_id=cap.id, sku="CAP-BLACK", price_delta=0, stock_qty=60)
    tiny_v = ProductVariant(product_id=tiny.id, sku="TINY", price_delta=0, stock_qty=99)
    conf_v = ProductVariant(product_id=configurable.id, sku="CONF", price_delta=0, stock_qty=5)
    inact_v = ProductVariant(product_id=inactive.id, sku="INACT", price_delta=0, stock_qty=5)
    db.add_all([navy, gold, cap_v, tiny_v, conf_v, inact_v])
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
async def test_non_standard_product_rejected(db_session, redis, seed):
    with pytest.raises(pricing_service.ItemNotPurchasable):
        await pricing_service.quote(db_session, redis, _one(seed.configurable_variant_id, 1))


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
