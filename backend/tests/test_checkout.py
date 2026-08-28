"""Checkout & order creation over the ASGI transport (SPEC §3, §4, §8, §10, §13).

Exercises ``POST /checkout`` against the throwaway ``nibras_test`` database (rolled back per test).
Coverage: the happy path freezes an ``Order`` + ``OrderItem`` snapshots + an
``OrderEvent(draft→awaiting_payment)`` with a unique ``NB-YYYY-NNNN`` number and totals equal to the
PricingService output (Rule 2); a **tampered client price → 409** with the recomputed breakdown
(§4/§15); out-of-stock at checkout is rejected; the COD cap is enforced; pickup stores no address
and costs zero; order numbers increment; the card stub is inert; the CSRF guard holds; and the
confirmation notification fires (§10). A guest session is established over HTTP so the cookie + CSRF
token round-trip exactly as a browser's would.
"""

from __future__ import annotations

import re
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
from app.models.configurator import StoleBase
from app.models.order import Order, OrderStatus, PaymentStatus
from app.models.setting import Setting
from app.services import checkout as checkout_service
from app.services.notifications.base import NotificationChannelKind
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from tests.stole_factory import uniform_style

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name
_ORDER_NUMBER_RE = re.compile(r"^NB-\d{4}-\d{4}$")


@dataclass
class CheckoutSeed:
    navy_variant_id: int  # stole, delta 0, tiers 75/68/60, stock 40
    tripoli_flat_rate_id: int  # flat 15_000, city Tripoli
    tripoli_pickup_rate_id: int  # pickup 0
    lowcap_flat_rate_id: int  # flat 5_000, city Lowcap, tiny COD cap
    stole_base_id: int  # White stole, allows sublimation+vinyl, base_price 120_000


async def _seed(db: AsyncSession) -> CheckoutSeed:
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
    navy = ProductVariant(
        product_id=stole.id,
        sku="STOLE-NAVY",
        price_delta=0,
        stock_qty=40,
        attributes={"color": "navy"},
    )
    db.add(navy)

    tripoli = ShippingZone(
        code="tripoli",
        name_ar="طرابلس",
        name_en="Tripoli",
        regions=["Tripoli", "طرابلس"],
        is_default=False,
        cod_surcharge=3_000,
        cod_max_total=2_000_000,
        is_active=True,
    )
    lowcap = ShippingZone(
        code="lowcap",
        name_ar="منطقة",
        name_en="Lowcap",
        regions=["Lowcap"],
        is_default=False,
        cod_surcharge=1_000,
        cod_max_total=1_000,  # tiny cap → any real order is over it
        is_active=True,
    )
    db.add_all([tripoli, lowcap])
    await db.flush()

    tripoli_flat = ShippingRate(
        shipping_zone_id=tripoli.id,
        name_ar="توصيل",
        name_en="Delivery",
        rate_type=ShippingRateType.flat,
        price=15_000,
        sort_order=0,
        is_active=True,
    )
    tripoli_pickup = ShippingRate(
        shipping_zone_id=tripoli.id,
        name_ar="استلام",
        name_en="Pickup",
        rate_type=ShippingRateType.pickup,
        price=0,
        sort_order=1,
        is_active=True,
    )
    lowcap_flat = ShippingRate(
        shipping_zone_id=lowcap.id,
        name_ar="توصيل",
        name_en="Delivery",
        rate_type=ShippingRateType.flat,
        price=5_000,
        sort_order=0,
        is_active=True,
    )
    db.add_all([tripoli_flat, tripoli_pickup, lowcap_flat])

    # A configurator stole so a configured-design line can be checked out (Phase-4 T1). No pricing
    # Settings for the method surcharge / setup fee → they default to 0 (Rule 4), so a sublimation
    # design with an empty canvas prices at its base_price.
    style = uniform_style()
    db.add(style)
    await db.flush()
    stole_base = StoleBase(
        name_ar="أبيض",
        name_en="White",
        hex="#FFFFFF",
        fabric_type="polyester",
        allowed_methods=["sublimation", "vinyl"],
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=50,
        is_active=True,
    )
    db.add(stole_base)

    db.add_all(
        [
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
            Setting(key="tax.rate_percent", value="0"),
            Setting(key="payment.bank_transfer.bank_name", value="Bank X"),
            Setting(key="payment.bank_transfer.account_name", value="Nibras"),
            Setting(key="payment.bank_transfer.account_number", value="123456"),
            Setting(key="payment.bank_transfer.iban", value="LY00123456"),
        ]
    )
    await db.flush()

    return CheckoutSeed(
        navy_variant_id=navy.id,
        tripoli_flat_rate_id=tripoli_flat.id,
        tripoli_pickup_rate_id=tripoli_pickup.id,
        lowcap_flat_rate_id=lowcap_flat.id,
        stole_base_id=stole_base.id,
    )


@pytest.fixture
async def seed(db_session: AsyncSession) -> CheckoutSeed:
    return await _seed(db_session)


@pytest.fixture
async def checkout_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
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


async def _add_navy(
    client: AsyncClient, headers: dict[str, str], variant_id: int, qty: int
) -> None:
    resp = await client.post(
        "/cart/items", json={"variant_id": variant_id, "quantity": qty}, headers=headers
    )
    assert resp.status_code == 201, resp.text


async def _create_design(
    client: AsyncClient,
    headers: dict[str, str],
    stole_base_id: int,
    *,
    method: str = "sublimation",
    canvas_json: dict | None = None,
) -> str:
    resp = await client.post(
        "/designs",
        json={
            "stole_base_id": stole_base_id,
            "method": method,
            "canvas_json": canvas_json or {},
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def _add_design(
    client: AsyncClient, headers: dict[str, str], design_id: str, qty: int = 1
) -> None:
    resp = await client.post(
        "/cart/items", json={"design_id": design_id, "quantity": qty}, headers=headers
    )
    assert resp.status_code == 201, resp.text


def _checkout_body(
    *,
    rate_id: int,
    city: str,
    region: str,
    grand_total: int,
    method: str = "bank_transfer",
) -> dict:
    return {
        "customer_name": "سيف",
        "customer_email": "buyer@example.com",
        "customer_phone": "0910000000",
        "language": "ar",
        "shipping_address": {
            "recipient_name": "سيف",
            "phone": "0910000000",
            "line1": "شارع 1",
            "city": city,
            "region": region,
        },
        "shipping_rate_id": rate_id,
        "payment_method": method,
        "expected_grand_total": grand_total,
    }


# --- Happy path -------------------------------------------------------------------------------


async def test_checkout_creates_order_with_frozen_snapshots(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    # qty 10 → 68_000 tier → subtotal 680_000; flat shipping 15_000; grand 695_000.
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, city="Tripoli", region="Tripoli", grand_total=695_000
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()

    assert _ORDER_NUMBER_RE.match(body["order_number"]), body["order_number"]
    assert body["subtotal"] == 680_000
    assert body["shipping_total"] == 15_000
    assert body["grand_total"] == 695_000
    assert body["payment_status"] == PaymentStatus.awaiting_verification.value
    assert body["payment_method"] == "bank_transfer"
    assert body["amount_due"] == 695_000  # no COD surcharge on bank transfer
    # Bank account details surfaced from Setting rows (Rule 4), never hardcoded.
    assert body["payment_instructions"]["account_number"] == "123456"
    assert body["currency"] == {"code": "LYD", "minor_unit_scale": 1000}

    order = await db_session.scalar(
        select(Order)
        .where(Order.order_number == body["order_number"])
        .options(selectinload(Order.items), selectinload(Order.events))
    )
    assert order is not None
    # §13.8 — the phone used at checkout is stored for guest lookup.
    assert order.customer_phone == "0910000000"
    assert order.status == OrderStatus.awaiting_payment
    # Totals equal the PricingService output (Rule 2).
    assert (order.subtotal, order.shipping_total, order.grand_total) == (680_000, 15_000, 695_000)
    # Frozen item snapshot (§3): bilingual product data + itemised breakdown, no live deref.
    assert len(order.items) == 1
    item = order.items[0]
    assert item.product_snapshot["name_en"] == "Stole"
    assert item.design_json is None
    assert item.price_breakdown["unit_price"] == 68_000
    assert (item.quantity, item.unit_price, item.line_total) == (10, 68_000, 680_000)
    # Initial lifecycle transition recorded (§8).
    assert len(order.events) == 1
    assert order.events[0].from_status == OrderStatus.draft
    assert order.events[0].to_status == OrderStatus.awaiting_payment


async def test_checkout_empties_the_cart(checkout_client, seed):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, city="Tripoli", region="Tripoli", grand_total=695_000
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    cart = await checkout_client.get("/cart", headers=headers)
    assert cart.status_code == 200, cart.text
    assert cart.json()["items"] == []


# --- §4 price-conflict (the §15 tamper clause) ------------------------------------------------


async def test_tampered_price_returns_409_with_fresh_breakdown(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=1,  # tampered — nowhere near the real total
        ),
        headers=headers,
    )
    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "checkout.price_changed"
    assert detail["grand_total"] == 695_000
    assert detail["breakdown"]["subtotal"] == 680_000
    assert detail["breakdown"]["shipping"] == 15_000

    # A rejected checkout writes no order.
    assert await db_session.scalar(select(Order)) is None


# --- Re-validation at checkout ----------------------------------------------------------------


async def test_out_of_stock_at_checkout_rejected(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 5)

    # Stock drops below the cart quantity between add and checkout.
    variant = await db_session.get(ProductVariant, seed.navy_variant_id)
    variant.stock_qty = 2
    await db_session.flush()

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, city="Tripoli", region="Tripoli", grand_total=390_000
        ),
        headers=headers,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "checkout.insufficient_stock"


# --- COD cap + pickup + card ------------------------------------------------------------------


async def test_cod_over_cap_rejected(checkout_client, seed):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    # Lowcap zone: subtotal 680_000 + flat 5_000 = 685_000, way over the 1_000 COD cap.
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.lowcap_flat_rate_id,
            city="Lowcap",
            region="Lowcap",
            grand_total=685_000,
            method="cash_on_delivery",
        ),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "checkout.cod_over_cap"


async def test_cod_applies_surcharge_to_amount_due(checkout_client, seed):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=695_000,
            method="cash_on_delivery",
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    # Tripoli zone COD surcharge is 3_000; grand_total is unchanged, amount_due adds the surcharge.
    assert body["cod_surcharge"] == 3_000
    assert body["grand_total"] == 695_000
    assert body["amount_due"] == 698_000
    assert body["payment_status"] == PaymentStatus.pending.value


async def test_pickup_stores_no_address_and_is_free(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_pickup_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=680_000,  # pickup is free
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["shipping_total"] == 0

    order = await db_session.scalar(
        select(Order).where(Order.order_number == resp.json()["order_number"])
    )
    assert order.shipping_address is None  # §3 — pickup freezes no delivery address


async def test_card_method_is_inert(checkout_client, seed):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=695_000,
            method="card",
        ),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "checkout.card_unavailable"


# --- Order numbers, notification, guard -------------------------------------------------------


async def test_order_numbers_increment_uniquely(checkout_client, seed):
    headers = await _guest(checkout_client)

    async def _place() -> str:
        await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)
        resp = await checkout_client.post(
            "/checkout",
            json=_checkout_body(
                rate_id=seed.tripoli_flat_rate_id,
                city="Tripoli",
                region="Tripoli",
                grand_total=695_000,
            ),
            headers=headers,
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["order_number"]

    first = await _place()
    second = await _place()
    assert first != second
    # Same year, sequential counter.
    assert int(second.split("-")[-1]) == int(first.split("-")[-1]) + 1


async def test_confirmation_notification_fires(checkout_client, seed, monkeypatch):
    # Dispatch is enqueued onto the RQ worker (T3); assert the enqueue, not delivery.
    enqueued: list[dict] = []

    monkeypatch.setattr(
        checkout_service, "enqueue_notification", lambda **kwargs: enqueued.append(kwargs)
    )

    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, city="Tripoli", region="Tripoli", grand_total=695_000
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    assert len(enqueued) == 1
    call = enqueued[0]
    assert call["channel"] is NotificationChannelKind.whatsapp
    assert call["template"] == "order_confirmation"
    assert call["recipient"] == "0910000000"
    assert call["context"]["order_number"] == resp.json()["order_number"]
    assert call["locale"] == "ar"


async def test_checkout_requires_csrf(checkout_client, seed):
    await _guest(checkout_client)  # session cookie set, but no CSRF header sent
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, city="Tripoli", region="Tripoli", grand_total=695_000
        ),
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "auth.csrf_invalid"


# --- Configured-design lines (Phase-4 T1) -----------------------------------------------------


async def test_checkout_freezes_configured_design_snapshot(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    design_id = await _create_design(checkout_client, headers, seed.stole_base_id)
    await _add_design(checkout_client, headers, design_id, qty=1)

    # base 120_000; sublimation surcharge / setup fee default 0 → subtotal 120_000; flat 15_000.
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, city="Tripoli", region="Tripoli", grand_total=135_000
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    order = await db_session.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.order_number == resp.json()["order_number"])
    )
    assert len(order.items) == 1
    item = order.items[0]
    # The frozen design snapshot the Phase-4 renderer reads (§6 / Rule 1).
    assert item.product_variant_id is None
    assert str(item.design_id) == design_id
    assert item.design_json == {
        "canvas_json": {},
        "stole_base_id": seed.stole_base_id,
        "method": "sublimation",
        # The panel geometry the design was validated against, frozen so a later edit to the
        # style — or re-cutting this stole in another one — cannot move ink on a placed order
        # (Rule 3, Phase-4 T10). Self-contained: dimensions, roles and text behaviour, no live row.
        "style_code": "STANDARD",
        "panel_gap_mm": 40,
        "cross_align": "TOP",
        "panels": [
            {
                "role": "LEFT",
                "print_area_width_mm": 250,
                "print_area_height_mm": 1600,
                "orientation": "ALONG_LENGTH",
                "line_policy": "SINGLE_LINE_AUTOFIT",
                "default_align": "start",
            },
            {
                "role": "RIGHT",
                "print_area_width_mm": 250,
                "print_area_height_mm": 1600,
                "orientation": "ALONG_LENGTH",
                "line_policy": "SINGLE_LINE_AUTOFIT",
                "default_align": "start",
            },
        ],
    }
    assert item.product_snapshot["type"] == "configured_stole"
    assert item.product_snapshot["stole_name_en"] == "White"
    assert item.unit_price == 120_000


async def test_checkout_rejects_design_invalidated_after_add(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    design_id = await _create_design(checkout_client, headers, seed.stole_base_id)
    await _add_design(checkout_client, headers, design_id, qty=1)

    # The stole is deactivated after the design is in the cart — Rule 3 re-validates at checkout.
    stole = await db_session.get(StoleBase, seed.stole_base_id)
    stole.is_active = False
    await db_session.flush()

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, city="Tripoli", region="Tripoli", grand_total=135_000
        ),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "design.stole_inactive"
    # No order written (the transaction rolled back — the §13.1 cart-boundary parity).
    assert await db_session.scalar(select(Order.id)) is None


async def test_checkout_mixed_variant_and_design_cart(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 1)  # qty 1 → 75_000 tier
    design_id = await _create_design(checkout_client, headers, seed.stole_base_id)
    await _add_design(checkout_client, headers, design_id, qty=1)  # 120_000

    # subtotal 75_000 + 120_000 = 195_000; flat 15_000 → 210_000.
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, city="Tripoli", region="Tripoli", grand_total=210_000
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    order = await db_session.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.order_number == resp.json()["order_number"])
    )
    assert len(order.items) == 2
    kinds = {(i.product_variant_id is not None, i.design_id is not None) for i in order.items}
    assert kinds == {(True, False), (False, True)}
    design_item = next(i for i in order.items if i.design_id is not None)
    assert design_item.design_json["method"] == "sublimation"
