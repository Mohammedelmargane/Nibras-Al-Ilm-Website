"""Cart API over the ASGI transport (SPEC §3, §4, §13).

Exercises the session-scoped cart against the throwaway ``nibras_test`` database (rolled back
per test). Coverage: add / merge / update / remove; **totals come from the PricingService, not
the request** (Rule 2); server-side re-validation rejecting out-of-stock, non-purchasable and
unknown variants with specific codes (§13.1); coupon apply/remove reflected in the breakdown and
an invalid coupon rejected without being stored; guest-cart persistence across requests in one
session; the CSRF guard; and the no-session 401.

A guest session is established over HTTP (``POST /auth/guest``) so the cookie + CSRF token round-
trip exactly as a browser's would; ``get_redis_client`` and ``get_session_store`` share one
``fakeredis`` (distinct key namespaces).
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
from app.models.commerce import Coupon, DiscountType
from app.models.setting import Setting
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name


@dataclass
class CartSeed:
    """Ids the cart tests act on."""

    navy_variant_id: int  # stole, delta 0, tiers 75/68/60, stock 40
    gold_variant_id: int  # stole, delta +5000, stock 3
    conf_variant_id: int  # non-standard (configurable) product
    coupon_code: str  # a live 10%-off coupon


async def _seed(db: AsyncSession) -> CartSeed:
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
    configurable = Product(
        category_id=category.id,
        slug="configurable",
        name_ar="قابل للتصميم",
        name_en="Configurable",
        type=ProductType.configurable,
        base_price=120_000,
        is_active=True,
    )
    db.add_all([stole, configurable])
    await db.flush()

    for min_qty, max_qty, unit_price in [(1, 9, 75_000), (10, 49, 68_000), (50, None, 60_000)]:
        db.add(
            PriceTier(product_id=stole.id, min_qty=min_qty, max_qty=max_qty, unit_price=unit_price)
        )

    navy = ProductVariant(product_id=stole.id, sku="STOLE-NAVY", price_delta=0, stock_qty=40)
    gold = ProductVariant(product_id=stole.id, sku="STOLE-GOLD", price_delta=5_000, stock_qty=3)
    conf = ProductVariant(product_id=configurable.id, sku="CONF", price_delta=0, stock_qty=5)
    db.add_all([navy, gold, conf])

    db.add_all(
        [
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
            Setting(key="tax.rate_percent", value="0"),
            Coupon(code="SAVE10", discount_type=DiscountType.percent, value=10, is_active=True),
        ]
    )
    await db.flush()

    return CartSeed(
        navy_variant_id=navy.id,
        gold_variant_id=gold.id,
        conf_variant_id=conf.id,
        coupon_code="SAVE10",
    )


@pytest.fixture
async def seed(db_session: AsyncSession) -> CartSeed:
    return await _seed(db_session)


@pytest.fixture
async def cart_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """ASGI client with DB, session store and Redis client all overridden onto one fakeredis."""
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
    """Establish a guest session (cookie set on ``client``) and return the CSRF header dict."""
    resp = await client.post("/auth/guest")
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


# --- Adding, merging, re-pricing --------------------------------------------------------------


async def test_add_item_totals_come_from_pricing_service(cart_client, seed):
    headers = await _guest(cart_client)
    resp = await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 10}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert len(body["items"]) == 1
    line = body["items"][0]
    # Qty-10 resolves the 68_000 tier — server-computed, no client price was sent.
    assert line["unit_price"] == 68_000
    assert line["line_total"] == 680_000
    assert body["subtotal"] == 680_000
    assert body["grand_total"] == 680_000
    assert body["currency"] == {"code": "LYD", "minor_unit_scale": 1000}


async def test_add_same_variant_merges_quantity(cart_client, seed):
    headers = await _guest(cart_client)
    await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 2}, headers=headers
    )
    resp = await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 3}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["quantity"] == 5


async def test_update_quantity_requotes_tier(cart_client, seed):
    headers = await _guest(cart_client)
    add = await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 1}, headers=headers
    )
    assert add.json()["items"][0]["unit_price"] == 75_000
    item_id = add.json()["items"][0]["id"]

    resp = await cart_client.patch(f"/cart/items/{item_id}", json={"quantity": 10}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"][0]["unit_price"] == 68_000  # crossed the tier boundary


async def test_remove_item(cart_client, seed):
    headers = await _guest(cart_client)
    add = await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 1}, headers=headers
    )
    item_id = add.json()["items"][0]["id"]
    resp = await cart_client.request("DELETE", f"/cart/items/{item_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []
    assert resp.json()["grand_total"] == 0


# --- Server-side re-validation (§13.1) --------------------------------------------------------


async def test_out_of_stock_rejected(cart_client, seed):
    headers = await _guest(cart_client)
    resp = await cart_client.post(
        "/cart/items", json={"variant_id": seed.gold_variant_id, "quantity": 4}, headers=headers
    )
    assert resp.status_code == 409
    assert resp.json()["detail"] == {"code": "cart.insufficient_stock"}


async def test_merge_past_stock_rejected(cart_client, seed):
    headers = await _guest(cart_client)
    await cart_client.post(
        "/cart/items", json={"variant_id": seed.gold_variant_id, "quantity": 2}, headers=headers
    )
    # 2 + 2 = 4 > stock 3 — the merged quantity is what gets validated.
    resp = await cart_client.post(
        "/cart/items", json={"variant_id": seed.gold_variant_id, "quantity": 2}, headers=headers
    )
    assert resp.status_code == 409
    assert resp.json()["detail"] == {"code": "cart.insufficient_stock"}


async def test_non_standard_product_rejected(cart_client, seed):
    headers = await _guest(cart_client)
    resp = await cart_client.post(
        "/cart/items", json={"variant_id": seed.conf_variant_id, "quantity": 1}, headers=headers
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == {"code": "cart.item_not_purchasable"}


async def test_unknown_variant_rejected(cart_client, seed):
    headers = await _guest(cart_client)
    resp = await cart_client.post(
        "/cart/items", json={"variant_id": 9_999_999, "quantity": 1}, headers=headers
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == {"code": "cart.variant_unavailable"}


async def test_update_unknown_item_not_found(cart_client, seed):
    headers = await _guest(cart_client)
    missing = "00000000-0000-0000-0000-000000000000"
    resp = await cart_client.patch(f"/cart/items/{missing}", json={"quantity": 2}, headers=headers)
    assert resp.status_code == 404
    assert resp.json()["detail"] == {"code": "cart.item_not_found"}


# --- Coupons ----------------------------------------------------------------------------------


async def test_coupon_apply_and_remove_reflected_in_totals(cart_client, seed):
    headers = await _guest(cart_client)
    await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 1}, headers=headers
    )  # subtotal 75_000

    applied = await cart_client.post(
        "/cart/coupon", json={"code": seed.coupon_code}, headers=headers
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["coupon_code"] == "SAVE10"
    assert body["discount"] == 7_500  # 10% of 75_000
    assert body["grand_total"] == 67_500

    removed = await cart_client.request("DELETE", "/cart/coupon", headers=headers)
    assert removed.status_code == 200, removed.text
    assert removed.json()["discount"] == 0
    assert removed.json()["coupon_code"] is None
    assert removed.json()["grand_total"] == 75_000


async def test_invalid_coupon_rejected_and_not_stored(cart_client, seed):
    headers = await _guest(cart_client)
    await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 1}, headers=headers
    )
    resp = await cart_client.post("/cart/coupon", json={"code": "NOPE"}, headers=headers)
    assert resp.status_code == 422
    assert resp.json()["detail"] == {"code": "pricing.coupon_not_found"}

    # The rejected coupon must not have been stored on the cart.
    cart = await cart_client.get("/cart")
    assert cart.json()["coupon_code"] is None


# --- Session, persistence, guards -------------------------------------------------------------


async def test_guest_cart_persists_across_requests(cart_client, seed):
    headers = await _guest(cart_client)
    await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 2}, headers=headers
    )
    # A later, independent GET on the same session (cookie) returns the same cart.
    resp = await cart_client.get("/cart")
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"][0]["quantity"] == 2


async def test_locale_resolves_product_name(cart_client, seed):
    headers = await _guest(cart_client)
    await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 1}, headers=headers
    )
    ar = await cart_client.get("/cart", params={"locale": "ar"})
    en = await cart_client.get("/cart", params={"locale": "en"})
    assert ar.json()["items"][0]["product_name"] == "وشاح"
    assert en.json()["items"][0]["product_name"] == "Stole"


async def test_mutation_without_csrf_rejected(cart_client, seed):
    await _guest(cart_client)  # session exists, but we omit the CSRF header
    resp = await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 1}
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "auth.csrf_invalid"}


async def test_no_session_is_unauthenticated(cart_client, seed):
    resp = await cart_client.get("/cart")  # never established a session
    assert resp.status_code == 401
    assert resp.json()["detail"] == {"code": "auth.not_authenticated"}
