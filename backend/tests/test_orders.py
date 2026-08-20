"""Order tracking + guest lookup over the ASGI transport (SPEC §8, §11, §13.8).

Exercises ``POST /orders/lookup`` and ``GET /orders/{order_number}`` against the throwaway
``nibras_test`` database (rolled back per test). An order is placed through the real T8 checkout so
the tracked data is genuinely frozen, then read back. Coverage: correct number+phone returns the
order with its itemised breakdown + status timeline; a wrong phone and an unknown number both return
the **same** generic 404 (no enumeration leak); the lookup grants the session ``GET`` access while a
fresh session is denied; a registered customer reads their own order without a lookup; the response
leaks no phone/email; and the lookup is rate-limited.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core.config import settings
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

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
