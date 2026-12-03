"""Order tracking + guest lookup over the ASGI transport (SPEC §8, §11, §13.8).

Exercises ``POST /orders/lookup`` and ``GET /orders/{order_number}`` against the throwaway
``nibras_test`` database (rolled back per test). An order is placed through the real T8 checkout so
the tracked data is genuinely frozen, then read back. Coverage: correct number+phone returns the
order with its itemised breakdown + status timeline; a wrong phone and an unknown number both return
the **same** generic 404 (no enumeration leak); the lookup grants the session ``GET`` access while a
fresh session is denied; a registered customer reads their own order without a lookup; the response
leaks no phone/email; and the lookup is rate-limited.

Phase-6 T14 adds §7's **group order status page**: a class order tracks as one line carrying the
list of graduates it froze, read out of the order's own snapshot and never out of the live roster.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlsplit

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core import storage
from app.core.config import settings
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.order import Order
from app.models.payment import Payment
from app.models.personalization import PersonalizationEntry
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.personalization_factory import roster, sixty_names
from tests.test_checkout import CheckoutSeed, _add_navy, _checkout_body, _seed

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name
_PHONE = "0910000000"  # the phone _checkout_body sends


@pytest.fixture
async def seed(db_session: AsyncSession) -> CheckoutSeed:
    return await _seed(db_session)


@pytest.fixture
async def orders_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """ASGI client sharing one fakeredis so session cookies + lookup grants round-trip."""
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


async def _place_order(
    client: AsyncClient,
    headers: dict[str, str],
    seed: CheckoutSeed,
    *,
    method: str = "bank_transfer",
) -> str:
    """Run the T8 checkout as the current session; return the order number."""
    await _add_navy(client, headers, seed.navy_variant_id, 10)
    resp = await client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=695_000,
            method=method,
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["order_number"]


# A valid PNG magic-byte prefix — the receipt validator sniffs content, not the extension (§13.6).
_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


# --- Guest lookup (§13.8) ---------------------------------------------------------------------


async def test_lookup_with_correct_number_and_phone_returns_order(orders_client, seed):
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)

    resp = await orders_client.post(
        "/orders/lookup", json={"order_number": order_number, "phone": _PHONE}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["order_number"] == order_number
    assert body["status"] == "awaiting_payment"
    # Frozen totals read off the order (Rule 2) — not recomputed.
    assert body["subtotal"] == 680_000
    assert body["shipping_total"] == 15_000
    assert body["grand_total"] == 695_000
    assert body["currency"] == {"code": "LYD", "minor_unit_scale": 1000}

    # Itemised breakdown (§4): the frozen line + its per-unit components.
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["product_name"] == "وشاح"  # ar locale default, from the frozen snapshot
    assert (item["quantity"], item["unit_price"], item["line_total"]) == (10, 68_000, 680_000)
    assert any(c["code"] == "pricing.component.base" for c in item["components"])

    # Status timeline (§8): the initial draft→awaiting_payment transition, with actor + timestamp.
    assert len(body["events"]) == 1
    event = body["events"][0]
    assert event["from_status"] == "draft"
    assert event["to_status"] == "awaiting_payment"
    assert event["actor"] == "customer"
    assert event["created_at"]


async def test_lookup_response_leaks_no_pii(orders_client, seed):
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)

    resp = await orders_client.post(
        "/orders/lookup", json={"order_number": order_number, "phone": _PHONE}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # §13.7 — the account/lookup credentials (the stored customer phone + email) are never echoed
    # back as top-level fields. The recipient phone inside the frozen `shipping_address` is the
    # customer's own delivery data, shown only to this authorised caller — expected on a tracking
    # page, not a leak. §13.3 — no base64 anywhere.
    assert "customer_phone" not in body
    assert "customer_email" not in body
    assert "base64" not in resp.text


async def test_wrong_phone_is_generic_not_found(orders_client, seed):
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)

    resp = await orders_client.post(
        "/orders/lookup", json={"order_number": order_number, "phone": "0000000000"}
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "orders.not_found"


async def test_unknown_order_number_is_same_generic_not_found(orders_client, seed):
    await _guest(orders_client)
    resp = await orders_client.post(
        "/orders/lookup", json={"order_number": "NB-2026-9999", "phone": _PHONE}
    )
    # Identical to the wrong-phone case → a caller cannot tell which order numbers exist.
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "orders.not_found"


# --- GET gating -------------------------------------------------------------------------------


async def test_get_after_lookup_is_authorised_same_session(orders_client, seed):
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)

    lookup = await orders_client.post(
        "/orders/lookup", json={"order_number": order_number, "phone": _PHONE}
    )
    assert lookup.status_code == 200, lookup.text

    resp = await orders_client.get(f"/orders/{order_number}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["order_number"] == order_number


async def test_get_without_grant_is_not_found(orders_client, seed):
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)

    # A brand-new guest session: no lookup grant, not the owner → generic 404 (no existence leak).
    await orders_client.post("/auth/logout")
    await _guest(orders_client)
    resp = await orders_client.get(f"/orders/{order_number}")
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "orders.not_found"


async def test_get_requires_a_session(orders_client, seed):
    resp = await orders_client.get("/orders/NB-2026-0001")
    assert resp.status_code == 401, resp.text
    assert resp.json()["detail"]["code"] == "auth.not_authenticated"


# --- Registered customer ----------------------------------------------------------------------


async def test_registered_customer_reads_own_order_without_lookup(orders_client, seed):
    reg = await orders_client.post(
        "/auth/register",
        json={
            "email": "buyer@example.com",
            "password": "password123",
            "full_name": "Buyer",
            "phone": _PHONE,
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {_CSRF: reg.json()["csrf_token"]}

    order_number = await _place_order(orders_client, headers, seed)

    # No prior lookup — the owner sees their own order directly.
    resp = await orders_client.get(f"/orders/{order_number}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["order_number"] == order_number


# --- Receipt upload (§10 bank-transfer proof, §13.3/§13.6) ------------------------------------


async def test_receipt_upload_persists_url(orders_client, seed):
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)  # bank_transfer

    resp = await orders_client.post(
        f"/orders/{order_number}/receipt",
        files={"file": ("receipt.png", _PNG_BYTES, "image/png")},
        data={"phone": _PHONE},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # §13.3 — only a URL is persisted/returned, never the bytes/base64. The order still awaits an
    # admin's verification (§10) — the upload doesn't self-confirm the payment.
    assert body["receipt_url"].startswith("http")
    assert "receipts/" in body["receipt_url"]
    assert body["payment_status"] == "awaiting_verification"
    assert "base64" not in resp.text


async def test_receipt_upload_wrong_phone_is_generic_not_found(orders_client, seed):
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)

    resp = await orders_client.post(
        f"/orders/{order_number}/receipt",
        files={"file": ("receipt.png", _PNG_BYTES, "image/png")},
        data={"phone": "0000000000"},
    )
    # Same generic 404 as the lookup — a wrong phone never reveals the order exists (§13.8).
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "orders.not_found"


async def test_receipt_upload_non_image_is_unsupported(orders_client, seed):
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)

    resp = await orders_client.post(
        f"/orders/{order_number}/receipt",
        files={"file": ("receipt.png", b"this is not an image", "image/png")},
        data={"phone": _PHONE},
    )
    # Validated by magic bytes, not the .png name/content-type (§13.6).
    assert resp.status_code == 415, resp.text
    assert resp.json()["detail"]["code"] == "orders.receipt_unsupported_type"


async def test_receipt_upload_rejected_for_non_bank_order(orders_client, seed):
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed, method="cash_on_delivery")

    resp = await orders_client.post(
        f"/orders/{order_number}/receipt",
        files={"file": ("receipt.png", _PNG_BYTES, "image/png")},
        data={"phone": _PHONE},
    )
    # Only a bank-transfer order awaiting verification accepts a receipt.
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "orders.receipt_not_accepted"


# --- Rate limit -------------------------------------------------------------------------------


async def test_lookup_is_rate_limited(orders_client, seed):
    await _guest(orders_client)
    limit = settings.order_lookup_rate_limit_max

    last_status = None
    for _ in range(limit + 1):
        resp = await orders_client.post(
            "/orders/lookup", json={"order_number": "NB-2026-9999", "phone": _PHONE}
        )
        last_status = resp.status_code
    assert last_status == 429, last_status
    assert resp.json()["detail"]["code"] == "orders.rate_limited"


# --- §7's group order status page (Phase-6 T14) -------------------------------------------------


async def _place_class_order(
    client: AsyncClient, headers: dict[str, str], seed: CheckoutSeed, names: list[str]
) -> str:
    """Build a §7 roster, buy it as one line, and return the order number."""
    built = await roster(client, headers, seed.yoke_stole_base_id, names)
    added = await client.post(
        "/cart/items", json={"personalization_set_id": built["set"]["id"]}, headers=headers
    )
    assert added.status_code == 201, added.text
    cart = added.json()
    resp = await client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=cart["grand_total"] + 15_000,
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["order_number"]


async def test_tracked_class_order_lists_its_units(orders_client, seed):
    """§7 supporting: the customer reads back every graduate the order was frozen against."""
    headers = await _guest(orders_client)
    names = sixty_names()
    order_number = await _place_class_order(orders_client, headers, seed, names)

    resp = await orders_client.post(
        "/orders/lookup", json={"order_number": order_number, "phone": _PHONE}
    )
    assert resp.status_code == 200, resp.text
    (item,) = resp.json()["items"]

    personalization = item["personalization"]
    assert personalization is not None
    # The field keys are the master's, read off the frozen snapshot (Rule 4 — never a list here).
    assert personalization["fields"] == ["name"]
    # Q5: the line's quantity *is* the roster's row count, and the unit list is that long.
    assert personalization["unit_count"] == len(names) == item["quantity"]
    # 1-based and in order — the same numbering §7 item 6 pads into the ZIP's folder names.
    assert [unit["unit_index"] for unit in personalization["units"]] == list(
        range(1, len(names) + 1)
    )
    assert [unit["field_values"]["name"] for unit in personalization["units"]] == names


async def test_tracked_class_order_carries_no_canvas(orders_client, seed):
    """§13.3 in a new place: sixty substituted canvases stay in the snapshot, off the wire."""
    headers = await _guest(orders_client)
    order_number = await _place_class_order(orders_client, headers, seed, list(sixty_names()[:3]))

    resp = await orders_client.post(
        "/orders/lookup", json={"order_number": order_number, "phone": _PHONE}
    )
    assert resp.status_code == 200, resp.text
    (item,) = resp.json()["items"]

    assert set(item["personalization"]["units"][0]) == {"unit_index", "field_values"}
    # Nothing anywhere in the response carries the artwork, under any key.
    assert "canvas" not in resp.text
    assert "objects" not in resp.text


async def test_tracked_ordinary_line_has_no_personalization(orders_client, seed):
    """A variant line is unchanged: the field is present and null, never an empty roster."""
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)

    resp = await orders_client.post(
        "/orders/lookup", json={"order_number": order_number, "phone": _PHONE}
    )
    assert resp.status_code == 200, resp.text
    (item,) = resp.json()["items"]
    assert item["personalization"] is None


async def test_class_units_come_from_the_frozen_snapshot_not_the_live_roster(
    orders_client, seed, db_session
):
    """Rule 3: correcting a graduate's name after the order does not change what was bought."""
    headers = await _guest(orders_client)
    names = list(sixty_names()[:3])
    order_number = await _place_class_order(orders_client, headers, seed, names)

    # The roster stays editable in the database; the order must not follow it.
    entry = await db_session.scalar(
        select(PersonalizationEntry).order_by(PersonalizationEntry.row_index)
    )
    entry.field_values = {"name": "اسم آخر"}
    await db_session.flush()

    resp = await orders_client.post(
        "/orders/lookup", json={"order_number": order_number, "phone": _PHONE}
    )
    assert resp.status_code == 200, resp.text
    (item,) = resp.json()["items"]
    assert [unit["field_values"]["name"] for unit in item["personalization"]["units"]] == names


async def test_the_receipt_url_returned_is_signed_and_the_stored_one_is_not(
    orders_client, db_session, seed
):
    """§13.5 on the one public object here that is unambiguously customer PII (phase-7 T10).

    Until this commit a receipt was fetchable forever by anyone holding the URL. Now the column
    keeps the plain address — ``save()`` never persists a credential (D20) — and every read mints
    one with a deadline.
    """
    headers = await _guest(orders_client)
    order_number = await _place_order(orders_client, headers, seed)

    resp = await orders_client.post(
        f"/orders/{order_number}/receipt",
        files={"file": ("receipt.png", _PNG_BYTES, "image/png")},
        data={"phone": _PHONE},
    )
    assert resp.status_code == 200, resp.text
    served = resp.json()["receipt_url"]

    params = parse_qs(urlsplit(served).query)
    assert set(params) == {"exp", "sig"}
    key = storage.key_for_url(served)
    assert key is not None and key.startswith("receipts/")
    assert (
        storage.check_signature(key, expires=params["exp"][0], signature=params["sig"][0]) is None
    )

    payment = (
        await db_session.execute(
            select(Payment).join(Order).where(Order.order_number == order_number)
        )
    ).scalar_one()
    assert payment.receipt_url is not None
    assert "?" not in payment.receipt_url, "a stored URL must never be a stored credential"
    assert served.startswith(payment.receipt_url + "?")
