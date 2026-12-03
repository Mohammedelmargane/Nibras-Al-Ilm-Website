"""Shipping service + POST /shipping/options tests (SPEC §10, §13).

Service-level coverage (against the throwaway ``nibras_test`` DB, rolled back per test): zone
resolution by city/region, the national default fallback for an unmatched address (Q9), the
``NoShippingZone`` error when no zone and no default exist, the per-rate cost of flat /
free-above-threshold (with the subtotal boundary), pickup offered apart from delivery and without an
address, COD cap precedence (per-zone over the global Setting, Q10), locale-resolved names, and
active-only ordered rates.

API-level coverage (ASGI, over a real guest session like ``test_cart``): the endpoint prices the
session cart server-side (Rule 2) and returns options for the resolved zone; a missing CSRF token
is rejected. Prices are written directly in dirham (integer minor units).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core.config import settings
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.catalogue import Category, PriceTier, Product, ProductType, ProductVariant
from app.models.commerce import ShippingRate, ShippingRateType, ShippingZone
from app.models.setting import Setting
from app.services import shipping as shipping_service
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name

# Money in dirham (minor units): 15 LYD delivery, 500 LYD free-shipping threshold, COD caps.
FLAT_TRIPOLI = 15_000
FREE_THRESHOLD = 500_000
FLAT_NATIONAL = 25_000
COD_CAP_ZONE = 1_000_000  # tripoli's per-zone cap
COD_CAP_GLOBAL = 2_000_000  # the shipping.cod_max_total Setting fallback


@dataclass
class ShippingSeed:
    navy_variant_id: int  # standard stole, tiers 75/68/60, stock 40


async def _seed(db: AsyncSession) -> ShippingSeed:
    category = Category(slug="cat", name_ar="فئة", name_en="Cat", sort_order=0)
    db.add(category)
    await db.flush()

    stole = Product(
        category_id=category.id,
        slug="stole",
        name_ar="وشاح",
        name_en="Stole",
        type=ProductType.standard,
        base_price=75_000,
        is_active=True,
    )
    db.add(stole)
    await db.flush()
    for min_qty, max_qty, unit_price in [(1, 9, 75_000), (10, 49, 68_000), (50, None, 60_000)]:
        db.add(
            PriceTier(product_id=stole.id, min_qty=min_qty, max_qty=max_qty, unit_price=unit_price)
        )
    navy = ProductVariant(product_id=stole.id, sku="STOLE-NAVY", price_delta=0, stock_qty=40)
    db.add(navy)

    # Regional zone (matched by city/region) with all three rate types + a per-zone COD cap.
    tripoli = ShippingZone(
        code="tripoli",
        name_ar="طرابلس",
        name_en="Tripoli",
        regions=["Tripoli", "طرابلس"],
        is_default=False,
        cod_max_total=COD_CAP_ZONE,
        is_active=True,
    )
    # National default fallback (empty regions) — no per-zone cap, so it uses the global Setting.
    national = ShippingZone(
        code="national",
        name_ar="شحن وطني",
        name_en="National",
        regions=[],
        is_default=True,
        is_active=True,
    )
    db.add_all([tripoli, national])
    await db.flush()

    db.add_all(
        [
            ShippingRate(
                shipping_zone_id=tripoli.id,
                name_ar="استلام",
                name_en="Pickup",
                rate_type=ShippingRateType.pickup,
                price=0,
                sort_order=0,
            ),
            ShippingRate(
                shipping_zone_id=tripoli.id,
                name_ar="توصيل",
                name_en="Delivery",
                rate_type=ShippingRateType.flat,
                price=FLAT_TRIPOLI,
                sort_order=1,
            ),
            ShippingRate(
                shipping_zone_id=tripoli.id,
                name_ar="مجاني",
                name_en="Free over threshold",
                rate_type=ShippingRateType.free_above_threshold,
                price=FLAT_TRIPOLI,
                free_above_threshold=FREE_THRESHOLD,
                sort_order=2,
            ),
            # Inactive — must never appear in the options.
            ShippingRate(
                shipping_zone_id=tripoli.id,
                name_ar="قديم",
                name_en="Retired",
                rate_type=ShippingRateType.flat,
                price=99_000,
                sort_order=3,
                is_active=False,
            ),
            ShippingRate(
                shipping_zone_id=national.id,
                name_ar="وطني",
                name_en="National courier",
                rate_type=ShippingRateType.flat,
                price=FLAT_NATIONAL,
                sort_order=0,
            ),
        ]
    )

    db.add_all(
        [
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
            Setting(key="tax.rate_percent", value="0"),
            Setting(key=shipping_service.COD_MAX_TOTAL_SETTING, value=str(COD_CAP_GLOBAL)),
        ]
    )
    await db.flush()

    return ShippingSeed(navy_variant_id=navy.id)


@pytest.fixture
async def seed(db_session: AsyncSession) -> ShippingSeed:
    return await _seed(db_session)


# --- Service: zone resolution ------------------------------------------------------------------


async def test_resolve_zone_by_region(db_session: AsyncSession, seed: ShippingSeed) -> None:
    zone = await shipping_service.resolve_zone(db_session, city="Tripoli", region="Tripoli")
    assert zone.code == "tripoli"
    # Case-insensitive match against ShippingZone.regions.
    zone2 = await shipping_service.resolve_zone(db_session, city="tripoli", region="anything")
    assert zone2.code == "tripoli"


async def test_a_city_alone_resolves_its_zone(db_session: AsyncSession, seed: ShippingSeed) -> None:
    # The checkout picks the city from a list and sends no region (T42).
    zone = await shipping_service.resolve_zone(db_session, city="طرابلس")
    assert zone.code == "tripoli"


async def test_the_city_list_names_each_city_with_its_delivery_fee(
    db_session: AsyncSession, seed: ShippingSeed
) -> None:
    result = await shipping_service.delivery_cities(db_session, locale="en")
    # The fee is the first active delivery rate — pickup and the retired rate are not fees.
    assert [(c.name, c.fee) for c in result.cities] == [("Tripoli", FLAT_TRIPOLI)]
    # The default zone is "any other city", not a named city.
    assert result.other is not None and result.other.fee == FLAT_NATIONAL


async def test_unknown_region_falls_back_to_default(
    db_session: AsyncSession, seed: ShippingSeed
) -> None:
    zone = await shipping_service.resolve_zone(db_session, city="Sabha", region="Sabha")
    assert zone.code == "national" and zone.is_default


async def test_no_zone_and_no_default_raises(db_session: AsyncSession, seed: ShippingSeed) -> None:
    # Retire the only default so an unmatched address has nothing to fall back to.
    national = await shipping_service.resolve_zone(db_session, city="Sabha", region="Sabha")
    national.is_active = False
    await db_session.flush()
    with pytest.raises(shipping_service.NoShippingZone):
        await shipping_service.resolve_zone(db_session, city="Sabha", region="Sabha")


# --- Service: rate costs -----------------------------------------------------------------------


async def test_delivery_options_charge_and_leave_pickup_out(
    db_session: AsyncSession, seed: ShippingSeed
) -> None:
    result = await shipping_service.shipping_options(
        db_session, city="Tripoli", region="Tripoli", subtotal=100_000, locale="en"
    )
    by_type = {o.rate_type: o for o in result.options}
    # Pickup is its own choice, asked without an address — never a row among the deliveries.
    assert "pickup" not in by_type
    assert by_type["flat"].cost == FLAT_TRIPOLI
    # Below the threshold the free-above rate still charges its price.
    assert by_type["free_above_threshold"].cost == FLAT_TRIPOLI


async def test_pickup_options_need_no_address_and_are_free(
    db_session: AsyncSession, seed: ShippingSeed
) -> None:
    result = await shipping_service.pickup_options(db_session, subtotal=100_000, locale="en")
    assert [(o.rate_type, o.cost) for o in result.options] == [("pickup", 0)]
    # No zone was resolved, and cash on delivery is not offered for an order nobody delivers.
    assert result.zone is None
    assert result.cod is None


async def test_a_switched_off_zone_takes_its_pickup_rate_with_it(
    db_session: AsyncSession, seed: ShippingSeed
) -> None:
    tripoli = await shipping_service.resolve_zone(db_session, city="Tripoli", region="Tripoli")
    tripoli.is_active = False
    await db_session.flush()
    result = await shipping_service.pickup_options(db_session, subtotal=0, locale="en")
    assert result.options == []


async def test_free_above_threshold_boundary(db_session: AsyncSession, seed: ShippingSeed) -> None:
    async def free_cost(subtotal: int) -> int:
        result = await shipping_service.shipping_options(
            db_session, city="Tripoli", region="Tripoli", subtotal=subtotal, locale="en"
        )
        return next(o.cost for o in result.options if o.rate_type == "free_above_threshold")

    assert await free_cost(FREE_THRESHOLD - 1) == FLAT_TRIPOLI
    assert await free_cost(FREE_THRESHOLD) == 0  # at the threshold it becomes free
    assert await free_cost(FREE_THRESHOLD + 1) == 0


async def test_only_active_rates_returned_and_ordered(
    db_session: AsyncSession, seed: ShippingSeed
) -> None:
    result = await shipping_service.shipping_options(
        db_session, city="Tripoli", region="Tripoli", subtotal=0, locale="en"
    )
    # The inactive 99_000 rate is excluded; the active delivery rates come back in sort order.
    assert [o.rate_type for o in result.options] == ["flat", "free_above_threshold"]
    assert all(o.cost != 99_000 for o in result.options)


# --- Service: COD precedence + locale ----------------------------------------------------------


async def test_cod_cap_per_zone_overrides_global(
    db_session: AsyncSession, seed: ShippingSeed
) -> None:
    tripoli = await shipping_service.shipping_options(
        db_session, city="Tripoli", region="Tripoli", subtotal=0, locale="en"
    )
    assert tripoli.cod is not None
    assert tripoli.cod.max_total == COD_CAP_ZONE  # per-zone value wins
    national = await shipping_service.shipping_options(
        db_session, city="Sabha", region="Sabha", subtotal=0, locale="en"
    )
    assert national.cod is not None
    assert national.cod.max_total == COD_CAP_GLOBAL  # falls back to the global Setting


async def test_names_are_locale_resolved(db_session: AsyncSession, seed: ShippingSeed) -> None:
    ar = await shipping_service.shipping_options(
        db_session, city="Tripoli", region="Tripoli", subtotal=0, locale="ar"
    )
    en = await shipping_service.shipping_options(
        db_session, city="Tripoli", region="Tripoli", subtotal=0, locale="en"
    )
    assert ar.zone.name == "طرابلس" and en.zone.name == "Tripoli"
    assert {o.method for o in ar.options} == {"توصيل", "مجاني"}


# --- API: over a guest session -----------------------------------------------------------------


@pytest.fixture
async def shipping_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """ASGI client with DB, session store and Redis client overridden onto one fakeredis."""
    fake_redis = fake_aioredis.FakeRedis(decode_responses=True)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _override_store() -> AsyncIterator[SessionStore]:
        yield SessionStore(fake_redis)

    async def _override_redis() -> AsyncIterator[object]:
        yield fake_redis

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_session_store] = _override_store
    app.dependency_overrides[get_redis_client] = _override_redis
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()


async def _guest(client: AsyncClient) -> dict[str, str]:
    resp = await client.post("/auth/guest")
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


async def test_options_endpoint_prices_the_session_cart(shipping_client, seed) -> None:
    headers = await _guest(shipping_client)
    add = await shipping_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 10}, headers=headers
    )
    assert add.status_code == 201, add.text

    resp = await shipping_client.post(
        "/shipping/options", json={"city": "Tripoli", "region": "Tripoli"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["zone"]["code"] == "tripoli"
    # Subtotal is recomputed server-side from the cart (qty 10 → 68_000 tier).
    assert body["subtotal"] == 680_000
    assert body["currency"] == {"code": "LYD", "minor_unit_scale": 1000}
    by_type = {o["rate_type"]: o for o in body["options"]}
    assert "pickup" not in by_type
    # 680_000 ≥ 500_000 threshold → free shipping kicks in.
    assert by_type["free_above_threshold"]["cost"] == 0
    assert body["cod"] == {"max_total": COD_CAP_ZONE}


async def test_cities_endpoint_lists_the_cities_in_the_customers_language(
    shipping_client, seed
) -> None:
    headers = await _guest(shipping_client)
    resp = await shipping_client.get("/shipping/cities", params={"locale": "ar"}, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["cities"] == [{"name": "طرابلس", "fee": FLAT_TRIPOLI}]
    assert body["other"] == {"fee": FLAT_NATIONAL}


async def test_options_endpoint_offers_pickup_without_an_address(shipping_client, seed) -> None:
    headers = await _guest(shipping_client)
    resp = await shipping_client.post(
        "/shipping/options", json={"fulfilment": "pickup"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [(o["rate_type"], o["cost"]) for o in body["options"]] == [("pickup", 0)]
    assert body["zone"] is None
    assert body["cod"] is None


async def test_options_endpoint_refuses_a_delivery_without_an_address(
    shipping_client, seed
) -> None:
    headers = await _guest(shipping_client)
    resp = await shipping_client.post(
        "/shipping/options", json={"fulfilment": "delivery"}, headers=headers
    )
    assert resp.status_code == 422, resp.text


async def test_options_endpoint_requires_csrf(shipping_client, seed) -> None:
    await _guest(shipping_client)  # session cookie set, but no CSRF header sent
    resp = await shipping_client.post(
        "/shipping/options", json={"city": "Tripoli", "region": "Tripoli"}
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "auth.csrf_invalid"}
