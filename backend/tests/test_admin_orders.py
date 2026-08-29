"""Admin order management API over the ASGI transport (SPEC §8, §10, §11).

Exercises ``/admin/orders`` against the throwaway ``nibras_test`` database (rolled back per test).
Orders are placed through the real T8 checkout so the queue/detail read genuinely frozen data, then
driven by an admin. Coverage: the RBAC + CSRF guard; the queue filters by status **and** payment
method **and print method** with per-status counts; detail exposes the customer contact + itemised
breakdown + payment sidecar; verifying a bank-transfer receipt moves ``payment_status`` and writes
an event; an illegal transition and a note-less cancellation are rejected; and each transition fires
a notification.

An admin session is established by inserting a ``role=admin`` user and logging in over HTTP (as in
``test_admin_products``); the guest checkout runs first on the same client, then the admin login
overwrites the session cookie.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core.config import settings
from app.core.security import hash_password
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.user import User, UserRole
from app.services import admin_orders as admin_orders_service
from app.services.notifications.base import NotificationChannelKind
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_checkout import CheckoutSeed, _add_navy, _checkout_body, _seed
from tests.test_production import _seed_order as _seed_configured_order

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name
_PHONE = "0910000000"  # the phone _checkout_body sends


@pytest.fixture
async def seed(db_session: AsyncSession) -> CheckoutSeed:
    return await _seed(db_session)


@pytest.fixture
async def admin_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """ASGI client sharing one fakeredis so the guest checkout + admin login round-trip."""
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


async def _login_admin(db: AsyncSession, client: AsyncClient) -> dict[str, str]:
    """Create an admin, log in (overwriting any guest cookie), return the CSRF header dict."""
    admin = User(
        email="admin@nibras.test",
        full_name="Admin",
        phone=None,
        password_hash=hash_password("admin-pw-123"),
        role=UserRole.admin,
        is_active=True,
    )
    db.add(admin)
    await db.commit()

    resp = await client.post(
        "/auth/login", json={"email": "admin@nibras.test", "password": "admin-pw-123"}
    )
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


# --- RBAC + CSRF guards -----------------------------------------------------------------------


async def test_queue_requires_authentication(admin_client, seed):
    resp = await admin_client.get("/admin/orders")
    assert resp.status_code == 401, resp.text
    assert resp.json()["detail"]["code"] == "auth.not_authenticated"


async def test_queue_rejects_non_admin(admin_client, seed):
    reg = await admin_client.post(
        "/auth/register",
        json={"email": "cust@nibras.test", "password": "customer-pw", "full_name": "Cust"},
    )
    assert reg.status_code == 201, reg.text
    resp = await admin_client.get("/admin/orders")
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "auth.forbidden"


async def test_verify_rejects_missing_csrf(admin_client, seed, db_session):
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    await _login_admin(db_session, admin_client)  # cookie set, but omit the CSRF header
    resp = await admin_client.post(f"/admin/orders/{order_number}/verify-payment", json={})
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "auth.csrf_invalid"


# --- Queue (§11) ------------------------------------------------------------------------------


async def test_queue_lists_and_filters(admin_client, seed, db_session):
    headers = await _guest(admin_client)
    bank_number = await _place_order(admin_client, headers, seed, method="bank_transfer")
    cod_number = await _place_order(admin_client, headers, seed, method="cash_on_delivery")
    admin = await _login_admin(db_session, admin_client)

    # Unfiltered: both orders, with per-status counts.
    resp = await admin_client.get("/admin/orders", headers=admin)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    numbers = {o["order_number"] for o in body["orders"]}
    assert {bank_number, cod_number} <= numbers
    assert body["counts_by_status"]["awaiting_payment"] >= 2
    assert body["currency"] == {"code": "LYD", "minor_unit_scale": 1000}

    # Filter by payment method → only the matching order.
    resp = await admin_client.get(
        "/admin/orders", params={"payment_method": "bank_transfer"}, headers=admin
    )
    methods = {o["payment_method"] for o in resp.json()["orders"]}
    assert methods == {"bank_transfer"}

    # Filter by status → the awaiting_payment orders; a terminal status → empty.
    resp = await admin_client.get(
        "/admin/orders", params={"status": "awaiting_payment"}, headers=admin
    )
    assert {bank_number, cod_number} <= {o["order_number"] for o in resp.json()["orders"]}
    resp = await admin_client.get("/admin/orders", params={"status": "completed"}, headers=admin)
    assert resp.json()["orders"] == []


async def test_queue_filters_by_print_method_so_the_vinyl_operator_sees_only_vinyl(
    admin_client, seed, db_session
):
    """§11: "filterable by method (so the vinyl operator sees only vinyl jobs)" (phase-5 Q16).

    Print method is frozen per line on ``OrderItem.design_json``, so the orders here are seeded
    through the production helper — the same frozen shape checkout writes — rather than through the
    catalogue checkout, which produces no configured line at all.
    """
    vinyl = (await _seed_configured_order(db_session, method="vinyl")).order_number
    sublimation = (await _seed_configured_order(db_session, method="sublimation")).order_number
    headers = await _guest(admin_client)
    standard = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    # Unfiltered, all three are in the queue, and each row reports the method it must be made in.
    resp = await admin_client.get("/admin/orders", headers=admin)
    assert resp.status_code == 200, resp.text
    rows = {o["order_number"]: o for o in resp.json()["orders"]}
    assert {vinyl, sublimation, standard} <= set(rows)
    assert rows[vinyl]["print_methods"] == ["vinyl"]
    assert rows[sublimation]["print_methods"] == ["sublimation"]
    # A catalogue order is not a print job — it has no method, not a defaulted one.
    assert rows[standard]["print_methods"] == []

    # The operator's filter: only vinyl jobs, and the counts narrow with the list so the status
    # breakdown describes the filtered set rather than the whole shop.
    resp = await admin_client.get("/admin/orders", params={"print_method": "vinyl"}, headers=admin)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [o["order_number"] for o in body["orders"]] == [vinyl]
    assert body["counts_by_status"] == {"proof_approved": 1}

    # …and the sublimation operator sees the other one, never the vinyl job or the catalogue order.
    resp = await admin_client.get(
        "/admin/orders", params={"print_method": "sublimation"}, headers=admin
    )
    assert [o["order_number"] for o in resp.json()["orders"]] == [sublimation]

    # Print method composes with the other two filters rather than replacing them.
    resp = await admin_client.get(
        "/admin/orders",
        params={"print_method": "vinyl", "status": "awaiting_payment"},
        headers=admin,
    )
    assert resp.json()["orders"] == []

    # An unknown method is rejected by the enum, not served as an empty queue.
    resp = await admin_client.get("/admin/orders", params={"print_method": "screen"}, headers=admin)
    assert resp.status_code == 422, resp.text


# --- Detail (§11) -----------------------------------------------------------------------------


async def test_detail_exposes_customer_breakdown_and_payment(admin_client, seed, db_session):
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Admin is authorized to see the contact details the customer view redacts (§13.7 vs §11).
    assert body["customer_phone"] == _PHONE
    assert body["customer_email"] == "buyer@example.com"
    # Frozen itemised breakdown (§4) + timeline (§8).
    assert len(body["items"]) == 1
    assert any(c["code"] == "pricing.component.base" for c in body["items"][0]["components"])
    assert body["events"][0]["to_status"] == "awaiting_payment"
    # The T6 payment sidecar.
    assert body["payment"]["method"] == "bank_transfer"
    assert body["payment"]["status"] == "awaiting_verification"
    assert body["payment"]["amount"] == 695_000


async def test_detail_reports_composition_and_the_legal_transitions(admin_client, seed, db_session):
    """A standard order: no proof gate, and the Phase-2 edge set served rather than re-derived.

    The staff UI cannot tell a configured stole from a catalogue line without ``is_configured``
    (``items`` carries the frozen product identity, not the design FK), and re-deriving the §8
    graph in TypeScript would be a second copy free to drift from the one ``transition`` enforces.
    """
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    body = resp.json()

    # A mug has nothing to manufacture and no proof to approve (§6, §8).
    assert body["is_configured"] is False
    assert body["proof_sent_at"] is None
    assert body["proof_approved_at"] is None
    # awaiting_payment: the only way out by clicking is cancellation (the Phase-2 graph).
    assert body["allowed_transitions"] == ["cancelled"]

    await admin_client.post(f"/admin/orders/{order_number}/verify-payment", json={}, headers=admin)
    after = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    assert after.json()["allowed_transitions"] == [
        "cancelled",
        "ready_for_pickup",
        "refunded",
        "shipped",
    ]
    # The proof/production states stay off a standard order's menu entirely.
    assert "proof_sent" not in after.json()["allowed_transitions"]


async def test_detail_unknown_order_is_404(admin_client, seed, db_session):
    admin = await _login_admin(db_session, admin_client)
    resp = await admin_client.get("/admin/orders/NB-2026-9999", headers=admin)
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "admin_orders.not_found"


# --- Payment verification (§10) ---------------------------------------------------------------


async def test_verify_payment_advances_status_and_writes_event(admin_client, seed, db_session):
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.post(
        f"/admin/orders/{order_number}/verify-payment",
        json={"reference": "TXN-42"},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["payment_status"] == "paid"
    assert body["status"] == "payment_confirmed"
    assert body["payment"]["provider_reference"] == "TXN-42"
    assert body["payment"]["verified_by"]
    # A new §8 transition event was written on top of the checkout event.
    to_statuses = [e["to_status"] for e in body["events"]]
    assert to_statuses == ["awaiting_payment", "payment_confirmed"]

    # Verifying again is rejected — the payment is no longer awaiting verification.
    again = await admin_client.post(
        f"/admin/orders/{order_number}/verify-payment", json={}, headers=admin
    )
    assert again.status_code == 409, again.text
    assert again.json()["detail"]["code"] == "admin_orders.payment_not_verifiable"


# --- Status transitions (§8, §11) -------------------------------------------------------------


async def test_legal_transition_writes_event(admin_client, seed, db_session):
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    await admin_client.post(f"/admin/orders/{order_number}/verify-payment", json={}, headers=admin)
    resp = await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "shipped"},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "shipped"
    assert body["events"][-1]["from_status"] == "payment_confirmed"
    assert body["events"][-1]["to_status"] == "shipped"


async def test_illegal_transition_is_rejected(admin_client, seed, db_session):
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    # awaiting_payment → shipped skips payment confirmation → illegal (§8).
    resp = await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "shipped"},
        headers=admin,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "admin_orders.illegal_transition"


async def test_cancellation_requires_a_note(admin_client, seed, db_session):
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    # No note → rejected (§11).
    resp = await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "cancelled"},
        headers=admin,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "admin_orders.cancellation_note_required"

    # With a note → accepted, and the note is recorded on the event.
    resp = await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "cancelled", "note": "customer requested cancellation"},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "cancelled"
    assert body["events"][-1]["note"] == "customer requested cancellation"


async def test_unknown_status_is_422(admin_client, seed, db_session):
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "teleported"},
        headers=admin,
    )
    assert resp.status_code == 422, resp.text  # Pydantic rejects an unknown enum value


# --- Notifications (§8/§10) -------------------------------------------------------------------


async def test_transitions_fire_notifications(admin_client, seed, db_session, monkeypatch):
    # Dispatch is enqueued onto the RQ worker (T3); assert the enqueue, not delivery.
    enqueued: list[dict] = []

    monkeypatch.setattr(
        admin_orders_service, "enqueue_notification", lambda **kwargs: enqueued.append(kwargs)
    )

    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    await admin_client.post(f"/admin/orders/{order_number}/verify-payment", json={}, headers=admin)
    await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "shipped"},
        headers=admin,
    )

    templates = [call["template"] for call in enqueued]
    assert templates == ["payment_confirmed", "order_shipped"]
    # Each notification targets the order's phone + language via the primary channel.
    for call in enqueued:
        assert call["channel"] is NotificationChannelKind.whatsapp
        assert call["recipient"] == _PHONE
        assert call["context"]["order_number"] == order_number
        assert call["locale"] == "ar"
