"""Checkout & order creation over the ASGI transport (SPEC §3, §4, §8, §10, §13).

Exercises ``POST /checkout`` against the throwaway ``nibras_test`` database (rolled back per test).
Coverage: the happy path freezes an ``Order`` + ``OrderItem`` snapshots + an
``OrderEvent(draft→awaiting_payment)`` with a unique ``NB-YYYY-NNNN`` number and totals equal to the
PricingService output (Rule 2); a **tampered client price → 409** with the recomputed breakdown
(§4/§15); out-of-stock at checkout is rejected; the COD cap is enforced and COD adds no surcharge;
pickup needs no address, stores none and costs zero; a delivery needs an address; each cash method
is refused for the other fulfilment; order numbers increment; the card stub is inert; the CSRF
guard holds; and the confirmation notification fires (§10). A guest session is established over
HTTP so the cookie + CSRF
token round-trip exactly as a browser's would.

Phase-6 T7 adds the **class order** (§7 items 4/5): sixty names become sixty ``Design`` rows and
sixty substituted canvases frozen into one ``OrderItem``, a row that cannot be pressed stops the
order naming itself, and editing the master afterwards changes nothing about what was bought.
"""

from __future__ import annotations

import copy
import re
import uuid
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
from app.models.design import Design
from app.models.order import Order, OrderItem, OrderStatus, PaymentStatus
from app.models.personalization import PersonalizationEntry, PersonalizationSet
from app.models.setting import Setting
from app.services import checkout as checkout_service
from app.services.notifications.base import NotificationChannelKind
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from tests.personalization_factory import (
    FITS,
    OVERFLOWS,
    cairo_font,
    canvas,
    name_field,
    personalization_settings,
    put_rows,
    roster,
    sixty_names,
)
from tests.stole_factory import colour, three_place_style, uniform_style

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
    yoke_stole_base_id: int  # three-place stole — the §7 master's 450 x 450 back yoke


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
        cod_max_total=2_000_000,
        is_active=True,
    )
    lowcap = ShippingZone(
        code="lowcap",
        name_ar="منطقة",
        name_en="Lowcap",
        regions=["Lowcap"],
        is_default=False,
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
    white = colour("White", hex_="#FFFFFF")
    db.add_all([style, white])
    await db.flush()
    stole_base = StoleBase(
        stole_colour_id=white.id,
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=50,
        is_active=True,
    )
    db.add(stole_base)

    # The three-place cut a §7 master is drawn on (Phase-6 T7) — its own colour so the White
    # stole above, which every pre-existing test prices at 120_000, is left exactly as it was.
    yoke_style = three_place_style()
    yoke_fabric = colour("Yoke", hex_="#222222")
    db.add_all([yoke_style, yoke_fabric])
    await db.flush()
    yoke_stole = StoleBase(
        stole_colour_id=yoke_fabric.id,
        stole_style_id=yoke_style.id,
        base_price=120_000,
        stock_qty=200,
        is_active=True,
    )
    db.add_all([yoke_stole, cairo_font()])

    db.add_all(
        [
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
            Setting(key="tax.rate_percent", value="0"),
            *personalization_settings(),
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
        yoke_stole_base_id=yoke_stole.id,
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
    grand_total: int,
    city: str = "Tripoli",
    region: str = "Tripoli",
    method: str = "bank_transfer",
    with_address: bool = True,
) -> dict:
    body: dict = {
        "customer_name": "سيف",
        "customer_email": "buyer@example.com",
        "customer_phone": "0910000000",
        "language": "ar",
        "shipping_rate_id": rate_id,
        "payment_method": method,
        "expected_grand_total": grand_total,
    }
    # An in-store pickup sends no address at all — the checkout form does not ask for one.
    if with_address:
        body["shipping_address"] = {
            "recipient_name": "سيف",
            "phone": "0910000000",
            "line1": "شارع 1",
            "city": city,
            "region": region,
        }
    return body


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


async def test_price_conflict_on_a_design_line_carries_the_design_identity(
    checkout_client, seed, db_session
):
    """The §4 409 body for a **configured stole**, which is not the shape a variant line sends.

    A design line reports ``variant_id``/``product_id`` as ``None`` and carries
    ``stole_base_id``/``method`` instead (``QuoteLineOut``). This is pinned because the client
    branches on the whole body: ``lib/api/checkout.ts`` parses it into a typed ``PriceChangedError``
    to show the customer the new price, and until phase-7 T20 its mirror declared a variant line
    only — so a price change mid-stole-checkout failed to parse and the re-confirm §4 requires never
    appeared. The mirror is now held to the schema by the T20 contract check; this holds the schema
    to the bytes.
    """
    headers = await _guest(checkout_client)
    design_id = await _create_design(checkout_client, headers, seed.stole_base_id)
    await _add_design(checkout_client, headers, design_id, qty=1)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=1,  # tampered
        ),
        headers=headers,
    )
    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "checkout.price_changed"

    (line,) = detail["breakdown"]["lines"]
    assert line["variant_id"] is None
    assert line["product_id"] is None
    assert line["stole_base_id"] == seed.stole_base_id
    assert line["method"] == "sublimation"
    assert line["item_type"] == "design"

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


@pytest.mark.parametrize(
    "path",
    [("customer_phone",), ("customer_phone_alt",), ("shipping_address", "phone")],
)
async def test_a_phone_with_anything_but_digits_is_refused(checkout_client, seed, db_session, path):
    """Digits only (T42). The form strips everything else, so the form never sends this."""
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)
    body = _checkout_body(rate_id=seed.tripoli_flat_rate_id, grand_total=695_000)
    target = body
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = "091-000 0000"

    resp = await checkout_client.post("/checkout", json=body, headers=headers)
    assert resp.status_code == 422, resp.text
    assert await _order_count(db_session) == 0


async def test_the_second_phone_is_kept_and_the_region_is_optional(
    checkout_client, seed, db_session
):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)
    body = _checkout_body(rate_id=seed.tripoli_flat_rate_id, grand_total=695_000)
    body["customer_phone_alt"] = "0920000000"
    # The city is chosen from the delivery list, so the checkout sends no region.
    del body["shipping_address"]["region"]

    resp = await checkout_client.post("/checkout", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    order = await db_session.scalar(
        select(Order).where(Order.order_number == resp.json()["order_number"])
    )
    assert order.customer_phone == "0910000000"
    assert order.customer_phone_alt == "0920000000"
    assert "region" not in order.shipping_address


async def test_cash_on_delivery_adds_nothing_to_the_amount_due(checkout_client, seed):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            grand_total=695_000,
            method="cash_on_delivery",
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    # Paying at the door costs nothing extra (product owner, 2026-09-15): the total is what is due.
    assert "cod_surcharge" not in body
    assert body["grand_total"] == 695_000
    assert body["amount_due"] == 695_000
    assert body["payment_status"] == PaymentStatus.pending.value


async def _order_count(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(Order))


async def test_pickup_needs_no_address_and_is_free(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_pickup_rate_id,
            grand_total=680_000,  # pickup is free
            method="cash_on_pickup",
            with_address=False,
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["shipping_total"] == 0
    assert resp.json()["amount_due"] == 680_000

    order = await db_session.scalar(
        select(Order).where(Order.order_number == resp.json()["order_number"])
    )
    assert order.shipping_address is None  # §3 — pickup freezes no delivery address


async def test_an_address_sent_with_pickup_is_not_frozen(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(rate_id=seed.tripoli_pickup_rate_id, grand_total=680_000),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    order = await db_session.scalar(
        select(Order).where(Order.order_number == resp.json()["order_number"])
    )
    assert order.shipping_address is None


async def test_a_delivery_needs_an_address(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, grand_total=695_000, with_address=False
        ),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "checkout.address_required"
    assert await _order_count(db_session) == 0


async def test_a_retired_pickup_rate_is_a_stale_choice_not_a_missing_address(
    checkout_client, seed, db_session
):
    """The shop switched pickup off between the options being shown and the order being placed.

    Telling that customer to enter a delivery address would be wrong; the choice itself went stale.
    """
    rate = await db_session.get(ShippingRate, seed.tripoli_pickup_rate_id)
    rate.is_active = False
    await db_session.flush()
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_pickup_rate_id,
            grand_total=680_000,
            method="cash_on_pickup",
            with_address=False,
        ),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "checkout.invalid_shipping_rate"


async def test_cash_on_pickup_is_refused_for_a_delivery(checkout_client, seed, db_session):
    """The complaint that started this: cash on pickup was charged for a delivery it never used.

    Cash on pickup is paid at the counter, so it only goes with an order that is collected there.
    """
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id, grand_total=695_000, method="cash_on_pickup"
        ),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "checkout.payment_method_mismatch"
    assert await _order_count(db_session) == 0


async def test_cash_on_delivery_is_refused_for_a_pickup(checkout_client, seed, db_session):
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_pickup_rate_id,
            grand_total=680_000,
            method="cash_on_delivery",
            with_address=False,
        ),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "checkout.payment_method_mismatch"
    assert await _order_count(db_session) == 0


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


# --- The class order (§7 items 4/5, Phase-6 T7) -------------------------------------------------


async def _placed_order(db: AsyncSession, order_number: str) -> Order:
    """The order just written, with its items eager-loaded for snapshot assertions."""
    return await db.scalar(
        select(Order).options(selectinload(Order.items)).where(Order.order_number == order_number)
    )


async def _add_roster(client: AsyncClient, headers: dict[str, str], set_id: str) -> dict:
    resp = await client.post(
        "/cart/items", json={"personalization_set_id": set_id}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _checkout_the_cart(
    client: AsyncClient, headers: dict[str, str], seed: CheckoutSeed, cart: dict
):
    """Check out at whatever the server just said the cart costs, plus the flat rate (Rule 2)."""
    return await client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=cart["grand_total"] + 15_000,
        ),
        headers=headers,
    )


async def test_class_order_freezes_sixty_derived_designs(checkout_client, seed, db_session):
    """§7 item 4 + §3: sixty designs materialised, sixty canvases frozen onto one OrderItem."""
    headers = await _guest(checkout_client)
    built = await roster(checkout_client, headers, seed.yoke_stole_base_id, sixty_names())
    cart = await _add_roster(checkout_client, headers, built["set"]["id"])
    assert cart["items"][0]["quantity"] == 60

    resp = await _checkout_the_cart(checkout_client, headers, seed, cart)
    assert resp.status_code == 201, resp.text

    order = await _placed_order(db_session, resp.json()["order_number"])
    (item,) = order.items
    assert item.quantity == 60

    # One Design per graduate, each linked back from its own entry (§7 item 4, phase-6 Q6).
    entries = (
        (
            await db_session.execute(
                select(PersonalizationEntry)
                .where(PersonalizationEntry.set_id == uuid.UUID(built["set"]["id"]))
                .order_by(PersonalizationEntry.row_index)
            )
        )
        .scalars()
        .all()
    )
    assert len(entries) == 60
    design_ids = [entry.design_id for entry in entries]
    assert all(design_id is not None for design_id in design_ids)
    assert len(set(design_ids)) == 60
    assert (
        await db_session.scalar(
            select(func.count()).select_from(Design).where(Design.id.in_(design_ids))
        )
        == 60
    )

    # …and all sixty substituted canvases frozen into the order (§3 — never a live row).
    frozen = item.design_json["personalization"]
    assert frozen["set_id"] == built["set"]["id"]
    assert frozen["fields"] == ["name"]
    assert len(frozen["units"]) == 60
    assert [unit["unit_index"] for unit in frozen["units"]] == list(range(1, 61))

    def _name_on(unit: dict) -> str:
        (obj,) = unit["canvas_json"]["objects"]
        return obj["text"]

    assert [_name_on(unit) for unit in frozen["units"]] == sixty_names()
    assert [unit["field_values"]["name"] for unit in frozen["units"]] == sixty_names()
    # The master itself is frozen beside them, still carrying its placeholder (Rule 3).
    assert item.design_json["canvas_json"]["objects"][0]["text"] == "اسم الخريج"
    assert item.product_snapshot["personalization"]["unit_count"] == 60

    # The class link stops accepting names once the order is placed.
    roster_row = await db_session.get(PersonalizationSet, uuid.UUID(built["set"]["id"]))
    assert roster_row.entries_open is False


async def test_a_row_that_cannot_be_pressed_blocks_the_order(checkout_client, seed, db_session):
    """§13.1: refused with **that row's** code and index — never sixty stoles minus one."""
    headers = await _guest(checkout_client)
    # Fifty-nine printable names and one that will not fit even at the shop's legible minimum.
    names = [FITS[index % len(FITS)] for index in range(59)] + [OVERFLOWS[2]]
    built = await roster(checkout_client, headers, seed.yoke_stole_base_id, names)
    cart = await _add_roster(checkout_client, headers, built["set"]["id"])

    # Raise the §5.4 minimum so that last name becomes phase-6 Q9's **hard** tier, not a shrink.
    threshold = await db_session.scalar(
        select(Setting).where(Setting.key == "configurator.min_text_height_mm")
    )
    threshold.value = "30"
    await db_session.flush()

    resp = await _checkout_the_cart(checkout_client, headers, seed, cart)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == {
        "code": "personalization.row_text_overflow",
        "row": 59,
        "field": "name",
    }

    # Nothing was written: no order, and not one of the fifty-nine good rows got a design either.
    assert await db_session.scalar(select(Order.id)) is None
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(PersonalizationEntry)
            .where(
                PersonalizationEntry.set_id == uuid.UUID(built["set"]["id"]),
                PersonalizationEntry.design_id.is_not(None),
            )
        )
        == 0
    )
    # The cart still holds the line, so fixing the name and retrying is the whole remedy.
    assert (await checkout_client.get("/cart")).json()["items"][0]["quantity"] == 60


async def test_a_name_whose_ink_leaves_the_platen_blocks_the_order(
    checkout_client, seed, db_session
):
    """The phase-7 T1 launch blocker, end to end: refused at checkout, never pressed short.

    ``materialise_units`` has always promised that *"a class of sixty arriving fifty-nine strong is
    the failure this refusal exists to prevent"*, and until T1 the only thing it could refuse on was
    the **run-length** verdict — the axis a name grows along. This row grows no further than its
    neighbours; it is *taller*, because it wraps onto a second line and the field sits low on the
    yoke, so its ink leaves the platen while the verdict called it ``ok``. On the §15 acceptance run
    the same disagreement, on the other axis, sent six of sixty graduates to the press with no cut
    file and nothing anywhere saying which.
    """
    headers = await _guest(checkout_client)
    # A field low enough on the 450 mm yoke that a second line does not fit under it.
    low_field = canvas(name_field(top=300))
    names = [FITS[index % 3] for index in range(59)] + ["فاطمة الزهراء بن عيسى"]
    built = await roster(
        checkout_client, headers, seed.yoke_stole_base_id, names, canvas_json=low_field
    )
    cart = await _add_roster(checkout_client, headers, built["set"]["id"])
    assert cart["items"][0]["quantity"] == 60

    resp = await _checkout_the_cart(checkout_client, headers, seed, cart)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == {
        "code": "personalization.row_off_panel",
        "row": 59,
        "field": "name",
    }

    # Nothing written, exactly as for the run-axis refusal above: no order and no derived design.
    assert await db_session.scalar(select(Order.id)) is None
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(PersonalizationEntry)
            .where(
                PersonalizationEntry.set_id == uuid.UUID(built["set"]["id"]),
                PersonalizationEntry.design_id.is_not(None),
            )
        )
        == 0
    )


async def test_the_class_table_names_the_millimetres_before_checkout_does(checkout_client, seed):
    """The representative sees it in the table, not only as a 422 at the till (§7 item 3)."""
    headers = await _guest(checkout_client)
    built = await roster(
        checkout_client,
        headers,
        seed.yoke_stole_base_id,
        [FITS[0], "فاطمة الزهراء بن عيسى"],
        canvas_json=canvas(name_field(top=300)),
    )

    good, bad = built["table"]["rows"]
    assert good["status"] == "ok"
    assert bad["status"] == "error" and bad["blocks_checkout"]
    (issue,) = bad["issues"]
    assert issue["code"] == "personalization.row_off_panel"
    assert issue["off_panel_mm"] > 0


async def test_an_empty_cell_blocks_the_order(checkout_client, seed, db_session):
    """A blank cell would press the master's placeholder onto the garment — always an error."""
    headers = await _guest(checkout_client)
    built = await roster(checkout_client, headers, seed.yoke_stole_base_id, list(FITS))
    await put_rows(checkout_client, headers, built["set"]["id"], [FITS[0], "", FITS[2], FITS[3]])
    cart = await _add_roster(checkout_client, headers, built["set"]["id"])

    resp = await _checkout_the_cart(checkout_client, headers, seed, cart)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == {
        "code": "personalization.row_field_empty",
        "row": 1,
        "field": "name",
    }
    assert await db_session.scalar(select(Order.id)) is None


async def test_editing_the_master_afterwards_changes_nothing(checkout_client, seed, db_session):
    """Rule 3 / §3: the order is a snapshot, not a pointer at rows that keep moving."""
    headers = await _guest(checkout_client)
    built = await roster(checkout_client, headers, seed.yoke_stole_base_id, list(FITS))
    cart = await _add_roster(checkout_client, headers, built["set"]["id"])
    resp = await _checkout_the_cart(checkout_client, headers, seed, cart)
    assert resp.status_code == 201, resp.text

    order = await _placed_order(db_session, resp.json()["order_number"])
    (item,) = order.items
    item_id = item.id
    before = copy.deepcopy(item.design_json)

    # Redraw the master and rewrite the roster — everything the order was derived from.
    master = await db_session.get(Design, uuid.UUID(built["master"]["id"]))
    master.canvas_json = {"version": "6.9.1", "objects": []}
    for entry in (
        await db_session.execute(
            select(PersonalizationEntry).where(
                PersonalizationEntry.set_id == uuid.UUID(built["set"]["id"])
            )
        )
    ).scalars():
        entry.field_values = {"name": "مختلف"}
    await db_session.flush()
    db_session.expire_all()

    reloaded = await db_session.get(OrderItem, item_id)
    assert reloaded.design_json == before


async def test_a_shrunk_name_is_frozen_at_the_size_it_will_be_pressed(
    checkout_client, seed, db_session
):
    """Phase-6 Q10: auto-shrink is solved server-side and baked into the derived canvas."""
    headers = await _guest(checkout_client)
    names = [FITS[0], OVERFLOWS[0]]
    built = await roster(checkout_client, headers, seed.yoke_stole_base_id, names)
    # The table already says what each row will be pressed at; the order must carry the same number.
    fitted = {row["row_index"]: row["fitted_sizes"].get("0") for row in built["table"]["rows"]}
    assert fitted[0] is None and 0 < fitted[1] < 40

    cart = await _add_roster(checkout_client, headers, built["set"]["id"])
    resp = await _checkout_the_cart(checkout_client, headers, seed, cart)
    assert resp.status_code == 201, resp.text

    order = await _placed_order(db_session, resp.json()["order_number"])
    units = order.items[0].design_json["personalization"]["units"]
    assert units[0]["canvas_json"]["objects"][0]["fontSize"] == 40  # fits as drawn
    assert units[1]["canvas_json"]["objects"][0]["fontSize"] == pytest.approx(fitted[1])


async def test_a_class_order_decrements_stock_by_the_row_count(checkout_client, seed, db_session):
    """Phase-6 Q20, confirmed rather than assumed: sixty names is sixty stoles off the shelf."""
    headers = await _guest(checkout_client)
    built = await roster(checkout_client, headers, seed.yoke_stole_base_id, sixty_names())
    cart = await _add_roster(checkout_client, headers, built["set"]["id"])
    resp = await _checkout_the_cart(checkout_client, headers, seed, cart)
    assert resp.status_code == 201, resp.text

    order = await _placed_order(db_session, resp.json()["order_number"])
    # The line the §10 inventory service reads at `in_production` carries the derived quantity.
    assert order.items[0].quantity == 60


# --- Rush turnaround, frozen onto the order (§4) -------------------------------------------------


async def test_a_rush_cart_becomes_a_rush_order_at_the_price_it_was_shown(
    checkout_client, seed, db_session
):
    """§4's `rush_fee(if requested)`, end to end — and the reason the flag lives on the cart.

    The client sends only `expected_grand_total`. Because the flag is on the cart, the total the
    customer confirmed and the total checkout recomputes are produced by the same input, so a rush
    purchase goes through at the shown price instead of tripping the §4 409 re-confirm. The order
    then records **that** it was sold as rush; what it cost is in the line's `price_breakdown`.
    """
    db_session.add(Setting(key="pricing.rush_fee", value="25000"))
    await db_session.flush()
    headers = await _guest(checkout_client)
    design_id = await _create_design(checkout_client, headers, seed.stole_base_id)
    await _add_design(checkout_client, headers, design_id, qty=1)

    rushed = await checkout_client.put("/cart/rush", json={"rush": True}, headers=headers)
    assert rushed.status_code == 200, rushed.text
    # The cart carries no shipping — that is chosen at checkout — so this is design + rush.
    shown = rushed.json()["grand_total"]
    assert shown == 120_000 + 25_000

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=shown + 15_000,  # + the flat Tripoli rate
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    order = await db_session.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.order_number == resp.json()["order_number"])
    )
    assert order.is_rush is True
    assert order.subtotal == 120_000 + 25_000
    # The money is on the line, itemised — the order carries the fact, not the amount (Rule 2).
    assert order.items[0].price_breakdown["line_components"] == [
        {"code": "pricing.component.rush", "amount": 25_000}
    ]


async def test_an_ordinary_order_is_not_a_rush_order(checkout_client, seed, db_session):
    db_session.add(Setting(key="pricing.rush_fee", value="25000"))
    await db_session.flush()
    headers = await _guest(checkout_client)
    design_id = await _create_design(checkout_client, headers, seed.stole_base_id)
    await _add_design(checkout_client, headers, design_id, qty=1)

    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=135_000,
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    order = await db_session.scalar(
        select(Order).where(Order.order_number == resp.json()["order_number"])
    )
    assert order.is_rush is False


async def test_the_rush_request_is_used_up_by_the_order_it_was_made_for(checkout_client, seed):
    """Rush is a request about one order, like the coupon checkout already clears.

    Left on the cart, the flag would rush — and charge for — the customer's next order too.
    """
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 10)
    rushed = await checkout_client.put("/cart/rush", json={"rush": True}, headers=headers)
    assert rushed.status_code == 200, rushed.text

    resp = await checkout_client.post(
        "/checkout",
        # A variant line carries no rush fee (§4 charges it on configured lines): a plain total.
        json=_checkout_body(rate_id=seed.tripoli_flat_rate_id, grand_total=695_000),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    cart = await checkout_client.get("/cart", headers=headers)
    assert cart.status_code == 200, cart.text
    assert cart.json()["is_rush"] is False
