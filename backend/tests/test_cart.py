"""Cart API over the ASGI transport (SPEC §3, §4, §13).

Exercises the session-scoped cart against the throwaway ``nibras_test`` database (rolled back
per test). Coverage: add / merge / update / remove; **totals come from the PricingService, not
the request** (Rule 2); server-side re-validation rejecting out-of-stock, non-purchasable and
unknown variants with specific codes (§13.1); coupon apply/remove reflected in the breakdown and
an invalid coupon rejected without being stored; guest-cart persistence across requests in one
session; the CSRF guard; and the no-session 401. Phase-6 T7 adds the **personalised** line — a class
roster sold once per graduate (§7 item 5) — whose quantity is the roster's row count and never the
client's (phase-6 Q5).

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
from app.models.configurator import StoleBase
from app.models.setting import Setting
from app.services import pricing
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.personalization_factory import (
    OVERFLOWS,
    cairo_font,
    create_master,
    create_set,
    personalization_settings,
    put_rows,
    roster,
    sixty_names,
)
from tests.stole_factory import colour, three_place_style

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name


@dataclass
class CartSeed:
    """Ids the cart tests act on."""

    navy_variant_id: int  # stole, delta 0, tiers 75/68/60, stock 40
    gold_variant_id: int  # stole, delta +5000, stock 3
    conf_variant_id: int  # non-standard (configurable) product
    coupon_code: str  # a live 10%-off coupon
    stole_base_id: int  # three-place configurator stole, base_price 120_000 (the §7 master's)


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

    # A three-place configurator stole so a §7 master can be drawn on its 450 x 450 back yoke.
    style = three_place_style()
    fabric = colour("Yoke", allowed_methods=["sublimation", "vinyl"])
    db.add_all([style, fabric])
    await db.flush()
    stole_base = StoleBase(
        stole_colour_id=fabric.id,
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=100,
        is_active=True,
    )
    db.add_all([stole_base, cairo_font()])

    db.add_all(
        [
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
            Setting(key="tax.rate_percent", value="0"),
            # The §7 per-unit fee (Rule 4, T6) — a round number so a 60-name line is legible.
            Setting(key=pricing.PERSONALIZATION_FEE_SETTING, value="5000"),
            Coupon(code="SAVE10", discount_type=DiscountType.percent, value=10, is_active=True),
            *personalization_settings(),
        ]
    )
    await db.flush()

    return CartSeed(
        navy_variant_id=navy.id,
        gold_variant_id=gold.id,
        conf_variant_id=conf.id,
        coupon_code="SAVE10",
        stole_base_id=stole_base.id,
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


# --- The personalised line (§7 item 5, Phase-6 T7) ----------------------------------------------


async def test_sixty_names_are_one_line_of_quantity_sixty(cart_client, seed):
    """§7 item 5: *"a single line item referencing a PersonalizationSet"*, priced N times."""
    headers = await _guest(cart_client)
    built = await roster(cart_client, headers, seed.stole_base_id, sixty_names())

    resp = await cart_client.post(
        "/cart/items",
        json={"personalization_set_id": built["set"]["id"]},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()

    assert len(body["items"]) == 1
    line = body["items"][0]
    assert line["item_type"] == "personalized"
    assert line["personalization_set_id"] == built["set"]["id"]
    # The quantity was never sent. It is the roster's row count (phase-6 Q5).
    assert line["quantity"] == 60
    assert line["design_id"] == built["master"]["id"]  # the master is read off the set
    # T6's per-unit fee, itemised, on every one of the sixty (phase-6 Q4).
    fee = next(c for c in line["components"] if c["code"] == pricing.COMPONENT_PERSONALIZATION)
    assert fee["amount"] == 5_000
    assert line["line_total"] == line["unit_price"] * 60


async def test_quantity_is_not_the_clients_to_send(cart_client, seed):
    """A quantity beside a roster is refused, not overwritten (§13.1, phase-6 Q5)."""
    headers = await _guest(cart_client)
    built = await roster(cart_client, headers, seed.stole_base_id, sixty_names())
    resp = await cart_client.post(
        "/cart/items",
        json={"personalization_set_id": built["set"]["id"], "quantity": 2},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text


async def test_update_quantity_on_a_personalised_line_is_refused(cart_client, seed):
    headers = await _guest(cart_client)
    built = await roster(cart_client, headers, seed.stole_base_id, list(OVERFLOWS))
    add = await cart_client.post(
        "/cart/items", json={"personalization_set_id": built["set"]["id"]}, headers=headers
    )
    item_id = add.json()["items"][0]["id"]

    resp = await cart_client.patch(f"/cart/items/{item_id}", json={"quantity": 2}, headers=headers)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == {"code": "cart.quantity_derived"}
    # …and the line is untouched.
    assert (await cart_client.get("/cart")).json()["items"][0]["quantity"] == 3


async def test_quantity_follows_the_roster(cart_client, seed):
    """The count moves after the add (a classmate submits, a name is removed) — Q5's sync."""
    headers = await _guest(cart_client)
    built = await roster(cart_client, headers, seed.stole_base_id, sixty_names())
    add = await cart_client.post(
        "/cart/items", json={"personalization_set_id": built["set"]["id"]}, headers=headers
    )
    assert add.json()["items"][0]["quantity"] == 60
    priced_at_sixty = add.json()["items"][0]["line_total"]

    await put_rows(cart_client, headers, built["set"]["id"], sixty_names()[:58])

    resp = await cart_client.get("/cart")
    line = resp.json()["items"][0]
    assert line["quantity"] == 58
    assert line["line_total"] < priced_at_sixty


async def test_adding_the_same_roster_twice_is_still_one_line(cart_client, seed):
    headers = await _guest(cart_client)
    built = await roster(cart_client, headers, seed.stole_base_id, sixty_names())
    payload = {"personalization_set_id": built["set"]["id"]}
    await cart_client.post("/cart/items", json=payload, headers=headers)
    resp = await cart_client.post("/cart/items", json=payload, headers=headers)

    assert len(resp.json()["items"]) == 1
    assert resp.json()["items"][0]["quantity"] == 60  # not 120


async def test_the_master_can_still_be_bought_on_its_own(cart_client, seed):
    """Phase-6 Q19: a design with marked fields is an ordinary design, and a separate line."""
    headers = await _guest(cart_client)
    built = await roster(cart_client, headers, seed.stole_base_id, sixty_names())
    await cart_client.post(
        "/cart/items", json={"personalization_set_id": built["set"]["id"]}, headers=headers
    )
    resp = await cart_client.post(
        "/cart/items",
        json={"design_id": built["master"]["id"], "quantity": 1},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()

    assert len(body["items"]) == 2
    by_type = {line["item_type"]: line for line in body["items"]}
    assert by_type["personalized"]["quantity"] == 60  # not folded into, and not 61
    assert by_type["design"]["quantity"] == 1
    assert by_type["design"]["personalization_set_id"] is None


async def test_a_roster_in_a_cart_cannot_be_emptied(cart_client, seed):
    """The invariant is defended at the input that would break it (§13.1, T7 decision)."""
    headers = await _guest(cart_client)
    built = await roster(cart_client, headers, seed.stole_base_id, sixty_names())
    await cart_client.post(
        "/cart/items", json={"personalization_set_id": built["set"]["id"]}, headers=headers
    )

    resp = await cart_client.put(
        f"/personalization-sets/{built['set']['id']}/rows",
        json={"source": "inline", "rows": []},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == {"code": "personalization.set_in_cart"}
    # Neither the roster nor the line moved.
    rows_resp = await cart_client.get(f"/personalization-sets/{built['set']['id']}/rows")
    assert rows_resp.json()["row_count"] == 60
    assert (await cart_client.get("/cart")).json()["items"][0]["quantity"] == 60


async def test_a_roster_not_in_a_cart_may_be_emptied(cart_client, seed):
    headers = await _guest(cart_client)
    built = await roster(cart_client, headers, seed.stole_base_id, sixty_names())
    resp = await cart_client.put(
        f"/personalization-sets/{built['set']['id']}/rows",
        json={"source": "inline", "rows": []},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["row_count"] == 0


async def test_an_empty_roster_cannot_be_added(cart_client, seed):
    """Its line would have to be quantity zero, which is neither a purchase nor a valid row."""
    headers = await _guest(cart_client)
    master = await create_master(cart_client, headers, seed.stole_base_id)
    created = await create_set(cart_client, headers, master["id"])

    resp = await cart_client.post(
        "/cart/items", json={"personalization_set_id": created["id"]}, headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == {"code": "personalization.set_empty"}
    assert (await cart_client.get("/cart")).json()["items"] == []


async def test_another_sessions_roster_is_a_404(cart_client, seed, db_session):
    """A foreign roster is indistinguishable from a missing one (anti-enumeration)."""
    owner_headers = await _guest(cart_client)
    built = await roster(cart_client, owner_headers, seed.stole_base_id, sixty_names())

    async with _make_second_client(db_session) as other:
        stranger_headers = await _guest(other)
        resp = await other.post(
            "/cart/items",
            json={"personalization_set_id": built["set"]["id"]},
            headers=stranger_headers,
        )
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == {"code": "personalization.set_not_found"}


def _make_second_client(db_session: AsyncSession) -> AsyncClient:
    """A second ASGI client on the same DB session, with its own guest session and cookie jar."""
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
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


# --- Rush turnaround, the cart's other order-level modifier (§4) ---------------------------------
# `rush_fee(if requested)` is the last term of §4's formula. It lives on the **cart** beside the
# coupon rather than travelling on the checkout request, and these tests are about why: the total
# the customer is looking at and the total checkout re-computes have to be the same number, or
# every rush order trips the §4 409 re-confirm.


async def _design_line(client: AsyncClient, headers: dict[str, str], stole_base_id: int) -> dict:
    """A configured-stole line in the cart — the only line shape §4 puts a rush fee on."""
    built = await roster(client, headers, stole_base_id, sixty_names()[:1])
    resp = await client.post(
        "/cart/items", json={"design_id": built["master"]["id"], "quantity": 2}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_rush_defaults_off_and_toggles_both_ways(cart_client, seed):
    headers = await _guest(cart_client)
    await cart_client.post(
        "/cart/items", json={"variant_id": seed.navy_variant_id, "quantity": 1}, headers=headers
    )
    assert (await cart_client.get("/cart")).json()["is_rush"] is False

    on = await cart_client.put("/cart/rush", json={"rush": True}, headers=headers)
    assert on.status_code == 200, on.text
    assert on.json()["is_rush"] is True
    # It persists on the cart row, not just in the response that set it.
    assert (await cart_client.get("/cart")).json()["is_rush"] is True

    off = await cart_client.put("/cart/rush", json={"rush": False}, headers=headers)
    assert off.status_code == 200 and off.json()["is_rush"] is False


async def test_setting_rush_reprices_the_cart_in_the_same_round_trip(cart_client, seed, db_session):
    """The fee is never sent (Rule 2) — it is read off `pricing.rush_fee` on the re-price."""
    db_session.add(Setting(key=pricing.RUSH_FEE_SETTING, value="25000"))
    await db_session.flush()
    headers = await _guest(cart_client)
    before = await _design_line(cart_client, headers, seed.stole_base_id)
    unit = before["items"][0]["unit_price"]
    assert before["items"][0]["line_total"] == unit * 2

    resp = await cart_client.put("/cart/rush", json={"rush": True}, headers=headers)
    assert resp.status_code == 200, resp.text
    line = resp.json()["items"][0]
    # One-off: the unit price is untouched and the fee is added to the line once, not twice.
    assert line["unit_price"] == unit
    assert line["line_total"] == unit * 2 + 25_000
    assert line["line_components"] == [{"code": pricing.COMPONENT_RUSH, "amount": 25_000}]
    assert resp.json()["grand_total"] == unit * 2 + 25_000


async def test_clearing_rush_takes_the_fee_back_off(cart_client, seed, db_session):
    db_session.add(Setting(key=pricing.RUSH_FEE_SETTING, value="25000"))
    await db_session.flush()
    headers = await _guest(cart_client)
    added = await _design_line(cart_client, headers, seed.stole_base_id)
    plain_total = added["grand_total"]

    await cart_client.put("/cart/rush", json={"rush": True}, headers=headers)
    cleared = await cart_client.put("/cart/rush", json={"rush": False}, headers=headers)
    assert cleared.json()["grand_total"] == plain_total
    assert cleared.json()["items"][0]["line_components"] == []


async def test_rush_on_an_empty_cart_is_a_flag_and_not_an_error(cart_client, seed):
    """The empty cart has its own response shape; the flag has to survive it.

    A customer who ticks rush before adding anything must not lose the tick — the flag is on the
    cart row, and the empty-cart branch reports it like any other.
    """
    headers = await _guest(cart_client)
    resp = await cart_client.put("/cart/rush", json={"rush": True}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == [] and resp.json()["is_rush"] is True
    assert resp.json()["grand_total"] == 0


async def test_rush_requires_csrf(cart_client, seed):
    await _guest(cart_client)
    resp = await cart_client.put("/cart/rush", json={"rush": True})
    assert resp.status_code == 403
