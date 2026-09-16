"""Admin order management API over the ASGI transport (SPEC §8, §10, §11).

Exercises ``/admin/orders`` against the throwaway ``nibras_test`` database (rolled back per test).
Orders are placed through the real T8 checkout so the queue/detail read genuinely frozen data, then
driven by an admin. Coverage: the RBAC + CSRF guard; the queue filters by status **and** payment
method **and print method** with per-status counts; detail exposes the customer contact + itemised
breakdown + payment sidecar; verifying a bank-transfer receipt moves ``payment_status`` and writes
an event; an illegal transition and a note-less cancellation are rejected; and each transition fires
a notification.

Phase-7 T7 adds §9's staff half: the artwork block on an upload line, and the two routes that put
the customer's file and its preview in front of the shop. The group at the foot of this file is
where the §9 scan gate and D18 are pinned.

An admin session is established by inserting a ``role=admin`` user and logging in over HTTP (as in
``test_admin_products``); the guest checkout runs first on the same client, then the admin login
overwrites the session cookie.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core import storage
from app.core.config import settings
from app.core.security import hash_password
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.configurator import PrintMethod
from app.models.design import Design
from app.models.order import Order, OrderEvent, OrderStatus, PaymentMethod, PaymentStatus
from app.models.payment import Payment
from app.models.personalization import EntrySource, PersonalizationEntry, PersonalizationSet
from app.models.setting import Setting
from app.models.user import User, UserRole
from app.services import admin_orders as admin_orders_service
from app.services import preflight, virusscan
from app.services.notifications.base import NotificationChannelKind
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from tests.test_checkout import CheckoutSeed, _add_navy, _checkout_body, _seed
from tests.test_production import _graduate, _seed_class_order
from tests.test_production import _seed_order as _seed_configured_order
from tests.test_upload_orders import SOFT_PNG, UploadSeed, _add, _upload_soft, _warnings
from tests.test_upload_orders import _checkout_body as _upload_checkout_body
from tests.test_upload_orders import _seed as _seed_upload

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name
_PHONE = "0910000000"  # the phone _checkout_body sends

# A valid PNG magic-byte prefix — the receipt validator sniffs content, not the extension (§13.6).
_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
async def seed(db_session: AsyncSession) -> CheckoutSeed:
    return await _seed(db_session)


@pytest.fixture
async def admin_client(
    db_session: AsyncSession, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    """ASGI client sharing one fakeredis so the guest checkout + admin login round-trip.

    Storage is redirected to a temp dir because the §9 artwork tests below upload real files and
    store a rendered preview beside them; nothing this suite writes belongs in the working tree.
    """
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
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


async def _login_admin(
    db: AsyncSession, client: AsyncClient, *, role: UserRole = UserRole.admin
) -> dict[str, str]:
    """Create a staff user, log in (overwriting any guest cookie), return the CSRF header dict."""
    staff = User(
        email=f"{role.value}@nibras.test",
        full_name=role.value,
        phone=None,
        password_hash=hash_password("admin-pw-123"),
        role=role,
        is_active=True,
    )
    db.add(staff)
    await db.commit()

    resp = await client.post(
        "/auth/login", json={"email": f"{role.value}@nibras.test", "password": "admin-pw-123"}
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


# --- The designer's worklist (T44) --------------------------------------------------------------

_GUIDED_BRIEF = {
    "sides": [
        {
            "panel_index": 0,
            "text": "خريج 2026",
            "font_family": "Cairo",
            "fill": "#ffffff",
            "personalise": False,
        }
    ],
    "note": "شعار الجامعة فوق الاسم",
    "reference_asset_id": None,
}


async def test_the_needs_design_filter_returns_exactly_the_orders_the_queue_badges(
    admin_client, seed, db_session
):
    """§11's queue, for the person who has to draw the thing (T44).

    **This test is the only thing holding one rule's two spellings together.** The badge on a row is
    computed in Python off loaded relationships; the filter has to run in SQL over rows nobody has
    loaded. They can drift, silently, into a screen that badges four orders and filters to three —
    so the assertion here is set equality against the badge, not a hand-written expected list.
    """
    guided = await _seed_configured_order(db_session, approved=False, brief=_GUIDED_BRIEF)
    drawn = await _seed_configured_order(db_session, approved=False)
    headers = await _guest(admin_client)
    standard = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get("/admin/orders", headers=admin)
    assert resp.status_code == 200, resp.text
    rows = {o["order_number"]: o for o in resp.json()["orders"]}
    assert {guided.order_number, drawn.order_number, standard} <= set(rows)

    # The badge: only the order whose artwork the server generated and nobody has touched.
    assert rows[guided.order_number]["needs_design"] is True
    assert rows[drawn.order_number]["needs_design"] is False
    assert rows[standard]["needs_design"] is False

    badged = {number for number, row in rows.items() if row["needs_design"]}

    resp = await admin_client.get("/admin/orders", params={"needs_design": "true"}, headers=admin)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert {o["order_number"] for o in body["orders"]} == badged
    # The counts narrow with the list, as every other filter on this queue does.
    assert body["counts_by_status"] == {"payment_confirmed": 1}

    # `false` is the everything-else queue, not a synonym for "unfiltered".
    resp = await admin_client.get("/admin/orders", params={"needs_design": "false"}, headers=admin)
    unbadged = {o["order_number"] for o in resp.json()["orders"]}
    assert unbadged == set(rows) - badged

    # Omitting it means "don't care" — both halves come back.
    assert badged | unbadged == set(rows)


# --- §11's production-day view ------------------------------------------------------------------
# "Order queue grouped by status, filterable by method …, **with a production-day view**." The day
# is the one the job went onto the bench — the `in_production` transition — not the day the order
# was taken, because the two diverge as soon as anything takes longer than an afternoon, and it is
# the press schedule this screen serves. Bucketed in the shop's own timezone (D30).


async def _send_to_production(db_session: AsyncSession, order: Order, when: datetime) -> None:
    """Record the §8 ``in_production`` transition at a chosen instant.

    Written directly rather than driven through `transition_order` because the point under test is
    the *day* the event carries, and a real transition can only ever stamp "now".
    """
    db_session.add(
        OrderEvent(
            order_id=order.id,
            from_status=OrderStatus.proof_approved,
            to_status=OrderStatus.in_production,
            actor="admin",
            created_at=when,
        )
    )
    await db_session.flush()


async def test_the_queue_shows_the_jobs_that_went_to_the_bench_on_a_day(
    admin_client, seed, db_session
):
    monday = (await _seed_configured_order(db_session, method="vinyl")).order_number
    thursday = (await _seed_configured_order(db_session, method="sublimation")).order_number
    orders = {
        o.order_number: o
        for o in (
            await db_session.scalars(
                select(Order).where(Order.order_number.in_([monday, thursday]))
            )
        ).all()
    }
    await _send_to_production(db_session, orders[monday], datetime(2026, 9, 7, 9, 0, tzinfo=UTC))
    await _send_to_production(db_session, orders[thursday], datetime(2026, 9, 10, 9, 0, tzinfo=UTC))
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(
        "/admin/orders", params={"production_day": "2026-09-07"}, headers=admin
    )
    assert resp.status_code == 200, resp.text
    assert [o["order_number"] for o in resp.json()["orders"]] == [monday]

    resp = await admin_client.get(
        "/admin/orders", params={"production_day": "2026-09-10"}, headers=admin
    )
    assert [o["order_number"] for o in resp.json()["orders"]] == [thursday]


async def test_an_order_never_sent_to_production_is_on_no_day(admin_client, seed, db_session):
    """No such event, so it belongs to no production day — correct for a shop-floor screen."""
    headers = await _guest(admin_client)
    standard = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(
        "/admin/orders", params={"production_day": "2026-09-07"}, headers=admin
    )
    assert standard not in [o["order_number"] for o in resp.json()["orders"]]
    # …and it is still in the unfiltered queue, so the filter narrows rather than hides.
    resp = await admin_client.get("/admin/orders", headers=admin)
    assert standard in [o["order_number"] for o in resp.json()["orders"]]


async def test_the_day_is_the_shops_calendar_day_not_utcs(admin_client, seed, db_session):
    """D30's rule, applied to the bench: a Libyan evening files under the day the shop worked it.

    Libya is UTC+2, so 22:30 UTC on the 7th is 00:30 on the **8th** in Tripoli. Bucketing in UTC
    would put that job on the wrong sheet — the one the operator already finished.
    """
    db_session.add(Setting(key="reports.timezone", value="Africa/Tripoli"))
    await db_session.flush()
    late = (await _seed_configured_order(db_session, method="vinyl")).order_number
    order = await db_session.scalar(select(Order).where(Order.order_number == late))
    await _send_to_production(db_session, order, datetime(2026, 9, 7, 22, 30, tzinfo=UTC))
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(
        "/admin/orders", params={"production_day": "2026-09-08"}, headers=admin
    )
    assert [o["order_number"] for o in resp.json()["orders"]] == [late]
    resp = await admin_client.get(
        "/admin/orders", params={"production_day": "2026-09-07"}, headers=admin
    )
    assert resp.json()["orders"] == []


async def test_the_day_composes_with_the_method_filter(admin_client, seed, db_session):
    """§11 names both in one sentence, so the vinyl operator can ask for *today's* vinyl jobs."""
    vinyl = (await _seed_configured_order(db_session, method="vinyl")).order_number
    sublimation = (await _seed_configured_order(db_session, method="sublimation")).order_number
    rows = {
        o.order_number: o
        for o in (
            await db_session.scalars(
                select(Order).where(Order.order_number.in_([vinyl, sublimation]))
            )
        ).all()
    }
    day = datetime(2026, 9, 7, 9, 0, tzinfo=UTC)
    await _send_to_production(db_session, rows[vinyl], day)
    await _send_to_production(db_session, rows[sublimation], day)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(
        "/admin/orders",
        params={"production_day": "2026-09-07", "print_method": "vinyl"},
        headers=admin,
    )
    assert [o["order_number"] for o in resp.json()["orders"]] == [vinyl]
    # The counts narrow with the list, as they do for every other filter on this route.
    assert resp.json()["counts_by_status"] == {"proof_approved": 1}


async def test_a_malformed_day_is_refused_not_ignored(admin_client, seed, db_session):
    """A silently unfiltered queue is the dangerous answer: it looks like a quiet day."""
    admin = await _login_admin(db_session, admin_client)
    resp = await admin_client.get(
        "/admin/orders", params={"production_day": "last-tuesday"}, headers=admin
    )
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
    assert "surcharge" not in body["payment"]


async def test_a_rush_order_is_flagged_for_staff(admin_client, seed, db_session):
    """§4's rush request, as the shop sees it.

    The customer is told rush moves their order up the queue. Until the flag reached the staff
    surface, a rush order read in the queue and on its own page exactly like any other — so the
    request, and any fee paid for it, bought nothing.
    """
    headers = await _guest(admin_client)
    plain_number = await _place_order(admin_client, headers, seed)
    rushed = await admin_client.put("/cart/rush", json={"rush": True}, headers=headers)
    assert rushed.status_code == 200, rushed.text
    rush_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    queue = await admin_client.get("/admin/orders", headers=admin)
    assert queue.status_code == 200, queue.text
    flags = {o["order_number"]: o["is_rush"] for o in queue.json()["orders"]}
    assert flags[rush_number] is True
    assert flags[plain_number] is False

    for number, expected in ((rush_number, True), (plain_number, False)):
        detail = await admin_client.get(f"/admin/orders/{number}", headers=admin)
        assert detail.status_code == 200, detail.text
        assert detail.json()["is_rush"] is expected


async def test_staff_see_the_second_phone_the_customer_gave(admin_client, seed, db_session):
    """A backup number for dispatch (T42) — shown to production staff too, unlike the email."""
    headers = await _guest(admin_client)
    await _add_navy(admin_client, headers, seed.navy_variant_id, 10)
    body = _checkout_body(rate_id=seed.tripoli_flat_rate_id, grand_total=695_000)
    body["customer_phone_alt"] = "0920000000"
    placed = await admin_client.post("/checkout", json=body, headers=headers)
    assert placed.status_code == 201, placed.text
    staff = await _login_admin(db_session, admin_client, role=UserRole.production_staff)

    resp = await admin_client.get(f"/admin/orders/{placed.json()['order_number']}", headers=staff)
    assert resp.status_code == 200, resp.text
    assert resp.json()["customer_phone_alt"] == "0920000000"


async def test_the_staff_receipt_link_is_signed_and_expiring(admin_client, seed, db_session):
    """§13.5 on the staff side of the same object (phase-7 T10).

    The link the shop clicks is minted per read, from the plain URL on the row: `receipts/` is a
    signed prefix, so the address alone opens nothing and the credential goes stale on its own.
    """
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    receipt = await admin_client.post(
        f"/orders/{order_number}/receipt",
        files={"file": ("receipt.png", _PNG_BYTES, "image/png")},
        data={"phone": _PHONE},
    )
    assert receipt.status_code == 200, receipt.text
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    assert resp.status_code == 200, resp.text
    served = resp.json()["payment"]["receipt_url"]

    params = parse_qs(urlsplit(served).query)
    assert set(params) == {"exp", "sig"}
    key = storage.key_for_url(served)
    assert key is not None and key.startswith("receipts/")
    assert (
        storage.check_signature(key, expires=params["exp"][0], signature=params["sig"][0]) is None
    )


# --- D7 (Q24): which customer PII each staff role sees ------------------------------------------
#
# The rule these pin, so a later change cannot widen the staff surface without a red test:
# `production_staff` sees the name, the phone, the delivery address and the graduates' names —
# everything dispatch and the press floor actually use — and **not** the email. Written as
# assertions on named fields rather than a schema diff, because the point is *which* field, and a
# diff would pass just as happily if the redaction moved to the wrong one.


async def test_production_staff_does_not_see_the_customer_email(admin_client, seed, db_session):
    """D7: the email is admin-only. It is the one contact detail no shop-floor task uses."""
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    staff = await _login_admin(db_session, admin_client, role=UserRole.production_staff)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=staff)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # The order really does carry one — this is a redaction, not an absence.
    assert body["customer_email"] is None
    order = await admin_orders_service.load_order(db_session, order_number)
    assert order is not None
    assert order.customer_email == "buyer@example.com"


async def test_production_staff_still_sees_what_dispatch_needs(admin_client, seed, db_session):
    """D7's other half: §11 scopes the role to the queue, and a parcel needs a name and an address.

    Redacting these would stop the shop fulfilling orders, which is why D2 was scoped rather than
    applied whole.
    """
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    staff = await _login_admin(db_session, admin_client, role=UserRole.production_staff)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=staff)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["customer_name"]
    assert body["customer_phone"] == _PHONE
    assert body["shipping_address"] is not None


async def test_a_staff_transition_response_redacts_the_email_too(admin_client, seed, db_session):
    """The mutation routes return the same detail model, so they inherit the same rule.

    Worth its own test: the redaction is applied per call site, and a route that rebuilt the
    response without passing the role would leak on exactly this path.
    """
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    staff = await _login_admin(db_session, admin_client, role=UserRole.production_staff)

    resp = await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "cancelled", "note": "customer changed their mind"},
        headers=staff,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["customer_email"] is None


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


# --- §10's courier waybill ----------------------------------------------------------------------
# The column existed from Phase 2 and was read by two services, two UIs and the shipped
# notification — with **no write path anywhere**, so it was always NULL and every shipped customer
# was sent "Waybill number: ." (audit 2026-09-12).


async def test_shipping_records_the_waybill_and_names_it_in_the_message(
    admin_client, seed, db_session, monkeypatch
):
    enqueued: list[dict] = []
    monkeypatch.setattr(
        admin_orders_service, "enqueue_notification", lambda **kwargs: enqueued.append(kwargs)
    )
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    await admin_client.post(f"/admin/orders/{order_number}/verify-payment", json={}, headers=admin)
    resp = await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "shipped", "waybill_number": "LY-99812"},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["waybill_number"] == "LY-99812"

    order = await db_session.scalar(select(Order).where(Order.order_number == order_number))
    assert order.waybill_number == "LY-99812"

    # The number reaches the customer: the template that names one, carrying the value.
    shipped = [c for c in enqueued if c["template"].startswith("order_shipped")]
    assert [c["template"] for c in shipped] == ["order_shipped_with_waybill"]
    assert shipped[0]["context"]["waybill_number"] == "LY-99812"


async def test_shipping_without_a_waybill_sends_the_message_that_promises_none(
    admin_client, seed, db_session, monkeypatch
):
    """In-store pickup ships nothing and a courier does not always issue a number.

    The order still ships; what must not happen is the sentence with the empty clause in it.
    """
    enqueued: list[dict] = []
    monkeypatch.setattr(
        admin_orders_service, "enqueue_notification", lambda **kwargs: enqueued.append(kwargs)
    )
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
    assert resp.json()["waybill_number"] is None
    assert [c["template"] for c in enqueued if c["template"].startswith("order_shipped")] == [
        "order_shipped"
    ]


async def test_a_blank_waybill_is_not_a_waybill(admin_client, seed, db_session):
    """Whitespace is the empty case, not a number — an operator tabbing through the field."""
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    await admin_client.post(f"/admin/orders/{order_number}/verify-payment", json={}, headers=admin)
    resp = await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "shipped", "waybill_number": "   "},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["waybill_number"] is None


async def test_a_waybill_on_a_non_shipping_transition_is_refused(admin_client, seed, db_session):
    """Refused, never silently dropped (§13.1) — a number that vanished is worse than an error."""
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={
            "to_status": "cancelled",
            "note": "customer changed their mind",
            "waybill_number": "LY-99812",
        },
        headers=admin,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "admin_orders.waybill_not_shippable"
    # …and the order did not move.
    order = await db_session.scalar(select(Order).where(Order.order_number == order_number))
    assert order.status is not OrderStatus.cancelled and order.waybill_number is None


# --- §11's personalisation table (phase-6 T15) --------------------------------------------------

# A roster with the three shapes the folder rule has to survive, at fixed positions so each
# assertion below names the case it is about. Row 4 is a name that is *only* a right-to-left mark,
# row 7 carries a path separator, and rows 2 and 9 are the same graduate name twice.
_ROSTER = [
    "سارة الطرابلسي",
    "أحمد المصراتي",
    "فاطمة البنغازي",
    "‏",
    "زينب الزنتاني",
    "خالد السبهاوي",
    "../../etc/passwd",
    "مريم الدرناوي",
    "أحمد المصراتي",
    "عمر الأجدابي",
    "هدى الطرابلسي",
    "ياسين المصراتي",
]


async def _class_order(db: AsyncSession, names: list[str] | None = None, **kwargs) -> str:
    order = await _seed_class_order(db, names if names is not None else _ROSTER, **kwargs)
    return order.order_number


def _roster_of(body: dict) -> dict:
    """The one line carrying a §7 roster, of the order detail's items."""
    return next(item["personalization"] for item in body["items"] if item["personalization"])


async def test_detail_lists_every_graduate_with_their_folder_and_values(admin_client, db_session):
    """§11's "personalisation table": all N units, each with the folder they will be pressed in.

    The folder is the point of the table — it is what lets a staff member holding the ZIP open on
    the press-floor machine match a directory to a row. It is composed by the same
    ``services.production`` helpers the renderer files by, so the two can never name the same
    graduate differently, and it is available **before** anything has been generated.
    """
    order_number = await _class_order(db_session)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    roster = _roster_of(body)

    # The columns are the master's own field keys, in canvas order — the table names none (Rule 4).
    assert roster["fields"] == ["name"]
    assert roster["unit_count"] == len(_ROSTER)
    assert len(roster["units"]) == len(_ROSTER)
    # Phase-6 Q5: the line's quantity and the row count are two names for the same number.
    line = next(item for item in body["items"] if item["personalization"])
    assert line["quantity"] == len(_ROSTER)

    # In the order the ZIP's folders list, and zero-padded to the set's width so they sort.
    assert [unit["unit_index"] for unit in roster["units"]] == list(range(1, len(_ROSTER) + 1))
    assert roster["units"][0]["folder"] == "01_سارة_الطرابلسي"
    assert roster["units"][11]["folder"] == "12_ياسين_المصراتي"

    # The **values** are the full, unsanitised ones — the folder can lose information, the table
    # is where the graduate's name is written down as they gave it.
    assert [unit["field_values"]["name"] for unit in roster["units"]] == _ROSTER


async def test_the_table_names_the_folders_the_zip_will_actually_carry(admin_client, db_session):
    """The three cases a folder name has to survive (phase-6 Q14), read off the table."""
    order_number = await _class_order(db_session)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    folders = {unit["unit_index"]: unit["folder"] for unit in _roster_of(resp.json())["units"]}

    # A name that is only a right-to-left mark sanitises to nothing: the index alone is the folder.
    assert folders[4] == "04"
    # A name that is a path is filed as a name — no separator survives into the folder.
    assert "/" not in folders[7]
    assert "\\" not in folders[7]
    assert folders[7].startswith("07_")
    # Two graduates sharing a name are two folders, because the index is always there.
    assert folders[2] != folders[9]
    assert folders[2] == "02_أحمد_المصراتي"
    assert folders[9] == "09_أحمد_المصراتي"
    # Every folder is distinct, which is what makes the nested output openable at all (§7 item 6).
    assert len(set(folders.values())) == len(_ROSTER)


async def test_the_padding_width_follows_the_roster_size(admin_client, db_session):
    """One width for the whole order — three digits at 100 rows, so 100 sorts after 099."""
    order_number = await _class_order(db_session, [_graduate(i) for i in range(1, 101)])
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    units = _roster_of(resp.json())["units"]

    assert units[0]["folder"].startswith("001_")
    assert units[99]["folder"].startswith("100_")


async def test_the_table_is_the_frozen_roster_and_not_the_live_one(admin_client, db_session):
    """Rule 3: the class list stays editable after checkout; this table may not move with it.

    The same assertion T8 makes about the renderer, made about the surface staff read: what the
    shop is about to press is the snapshot checkout froze, so the table beside those files has to
    say the same thing. A staff table that dereferenced the live rows would show a roster that no
    longer matches the garments.
    """
    order_number = await _class_order(db_session)
    admin = await _login_admin(db_session, admin_client)

    before = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    frozen = _roster_of(before.json())

    # A live roster now exists for the same master, and every graduate on it has been renamed.
    order = await db_session.scalar(
        select(Order).where(Order.order_number == order_number).options(selectinload(Order.items))
    )
    item = next(item for item in order.items if item.design_id is not None)
    master = Design(
        session_id="rep-session",
        stole_base_id=item.design_json["stole_base_id"],
        method=PrintMethod.vinyl,
        canvas_json={"objects": []},
        share_token=f"master-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(master)
    await db_session.flush()
    roster_set = PersonalizationSet(
        master_design_id=master.id,
        session_id="rep-session",
        share_token=f"class-{uuid.uuid4().hex[:8]}",
    )
    db_session.add(roster_set)
    await db_session.flush()
    db_session.add_all(
        PersonalizationEntry(
            set_id=roster_set.id,
            row_index=index,
            field_values={"name": "VANDAL"},
            source=EntrySource.inline,
        )
        for index in range(len(_ROSTER))
    )
    await db_session.flush()

    after = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    assert _roster_of(after.json()) == frozen
    assert not any(unit["field_values"]["name"] == "VANDAL" for unit in frozen["units"])


async def test_a_line_with_no_roster_reports_no_table(admin_client, seed, db_session):
    """A configured stole and a catalogue mug are both single garments — there is no table."""
    configured = (await _seed_configured_order(db_session, method="vinyl")).order_number
    headers = await _guest(admin_client)
    standard = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    for order_number in (configured, standard):
        resp = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
        assert resp.status_code == 200, resp.text
        items = resp.json()["items"]
        assert items
        # Null, not an empty roster: "this line has no graduates" and "this line has zero
        # graduates" are different claims, and only the first one is true.
        assert all(item["personalization"] is None for item in items)


async def test_the_print_method_filter_still_works_with_a_class_order_in_the_queue(
    admin_client, seed, db_session
):
    """§11's operator filter, re-checked against the line T8 taught to manufacture sixty stoles.

    A class order is **one** row with one method however many graduates it carries — the queue
    filter is an EXISTS over the frozen per-line snapshot, and personalisation lives inside that
    same snapshot rather than beside it, so a sixty-name line is still one job in one method.
    """
    class_order = await _class_order(db_session, [_graduate(i) for i in range(1, 61)])
    sublimation = (await _seed_configured_order(db_session, method="sublimation")).order_number
    headers = await _guest(admin_client)
    standard = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get("/admin/orders", params={"print_method": "vinyl"}, headers=admin)
    assert resp.status_code == 200, resp.text
    rows = resp.json()["orders"]
    assert [row["order_number"] for row in rows] == [class_order]
    # One row, not sixty, and the method is read off the snapshot rather than defaulted.
    assert rows[0]["print_methods"] == ["vinyl"]

    resp = await admin_client.get(
        "/admin/orders", params={"print_method": "sublimation"}, headers=admin
    )
    assert [row["order_number"] for row in resp.json()["orders"]] == [sublimation]

    # And the catalogue order is in neither filtered queue — it is not a print job at all.
    unfiltered = await admin_client.get("/admin/orders", headers=admin)
    assert standard in {row["order_number"] for row in unfiltered.json()["orders"]}


# --- §9 artwork on the staff order detail (phase-7 T7) -----------------------------------------
#
# The gap this closes: T2–T6 built the file, the six checks, the scan, the line and the customer's
# widget, and the shop still opened an upload order to a price, a SKU and no way to reach the one
# artefact the job exists to print. What is pinned here is (a) that the staff block is the frozen
# report and not a fresh one, (b) that the one live field really is live, (c) §9's scan gate on the
# file, and (d) **D18** — the preview is not the file and is not gated with it.


@pytest.fixture
async def upload_seed(db_session: AsyncSession) -> UploadSeed:
    return await _seed_upload(db_session)


async def _place_upload_order(
    client: AsyncClient, headers: dict[str, str], seed: UploadSeed
) -> tuple[str, str]:
    """Upload the 96-DPI A4 fixture, acknowledge what it warns about, and buy it.

    Returns ``(order_number, asset_id)``. Deliberately the *soft* file: it warns on resolution and
    on colour mode, so the staff panel has a real acknowledgement to show rather than six passes.
    """
    resp = await _upload_soft(client, headers, seed.a4_variant_id)
    assert resp.status_code == 201, resp.text
    asset_id = resp.json()["id"]
    warnings = _warnings(resp.json())
    assert warnings, "the fixture is supposed to warn — otherwise this proves nothing"

    added = await _add(
        client,
        headers,
        variant_id=seed.a4_variant_id,
        asset_id=asset_id,
        acknowledged=warnings,
    )
    assert added.status_code == 201, added.text

    placed = await client.post(
        "/checkout",
        json=_upload_checkout_body(rate_id=seed.flat_rate_id, grand_total=110_000),
        headers=headers,
    )
    assert placed.status_code == 201, placed.text
    return placed.json()["order_number"], asset_id


def _artwork_of(body: dict) -> dict:
    """The one upload line's artwork block."""
    blocks = [item["artwork"] for item in body["items"] if item["artwork"] is not None]
    assert len(blocks) == 1, body["items"]
    return blocks[0]


async def _set_scan(db: AsyncSession, asset_id: str, state: VirusScanStatus) -> None:
    asset = await db.scalar(select(UploadedAsset).where(UploadedAsset.id == uuid.UUID(asset_id)))
    assert asset is not None
    asset.virus_scan_status = state
    await db.flush()


async def test_the_order_detail_carries_the_preflight_report_and_the_acknowledgement(
    admin_client, upload_seed, db_session
):
    """§9's review surface: every finding, what the customer accepted, and the handle to the file.

    Asserted **by field name**, the way the three D7 tests above are, so a later change to this
    response has to walk past a test that says what staff are supposed to see.
    """
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    staff = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=staff)
    assert resp.status_code == 200, resp.text
    artwork = _artwork_of(resp.json())

    assert artwork["asset_id"] == asset_id
    assert artwork["filename"] == "poster.png"
    assert artwork["label"]
    assert artwork["size_bytes"] > 0
    # Every check, not only the warnings (D11) — an operator has to know what could not be checked.
    assert len(artwork["findings"]) == len(preflight.ALL_CHECKS)
    assert [f["code"] for f in artwork["findings"]] == list(preflight.ALL_CHECKS)
    # §9's "record the customer's acknowledgement of each warning", read back by the shop.
    warned = [f["code"] for f in artwork["findings"] if f["severity"] == preflight.SEVERITY_WARN]
    assert warned
    assert sorted(artwork["acknowledged"]) == sorted(warned)
    assert artwork["acknowledged_at"] is not None
    # The size the DPI number is stated against (D12) — a report without it means nothing.
    assert artwork["ordered_size"] == {"width_mm": 210.0, "height_mm": 297.0}
    # A PNG rasterises, so §9's admin preview exists; the address does not travel (§13.5).
    assert artwork["preview_available"] is True
    assert "storage_key" not in resp.text
    assert "stored_url" not in resp.text


async def test_production_staff_sees_the_whole_artwork_block(admin_client, upload_seed, db_session):
    """D7's pattern applied, not re-litigated: **nothing** in this block is withheld from staff.

    The email is admin-only because no shop-floor task uses it. The artwork is the opposite case —
    opening the customer's file *is* the job — so this asserts the staff surface by field name in
    the same way, and from the other direction: a later redaction here would break this test.
    """
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    staff = await _login_admin(db_session, admin_client, role=UserRole.production_staff)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=staff)
    assert resp.status_code == 200, resp.text
    artwork = _artwork_of(resp.json())

    for field in (
        "asset_id",
        "filename",
        "label",
        "size_bytes",
        "findings",
        "acknowledged",
        "acknowledged_at",
        "ordered_size",
        "virus_scan_status",
        "preview_available",
    ):
        assert artwork[field] is not None, field
    assert artwork["asset_id"] == asset_id
    assert len(artwork["findings"]) == len(preflight.ALL_CHECKS)


async def test_the_report_is_the_frozen_one_and_not_a_fresh_read(
    admin_client, upload_seed, db_session
):
    """Rule 3 / D10: the asset row keeps changing; what the order was accepted under does not.

    Emptied the live record entirely — the strongest version of "re-preflighted since" — and the
    staff panel must still show the six findings the customer ticked.
    """
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)

    asset = await db_session.scalar(
        select(UploadedAsset).where(UploadedAsset.id == uuid.UUID(asset_id))
    )
    assert asset is not None
    asset.preflight_result = {"kind": "artwork_preflight", "findings": [], "label": "changed"}
    await db_session.flush()

    staff = await _login_admin(db_session, admin_client)
    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=staff)
    artwork = _artwork_of(resp.json())

    assert len(artwork["findings"]) == len(preflight.ALL_CHECKS)
    assert artwork["label"] != "changed"
    assert artwork["preview_available"] is True


async def test_the_scan_status_is_the_only_live_field(admin_client, upload_seed, db_session):
    """The one thing that must *not* be frozen: "may I open this now" is a question about today.

    A frozen ``pending`` would still read ``pending`` after the worker answered, and the panel would
    go on refusing a file the gate would now allow.
    """
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    staff = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=staff)
    assert _artwork_of(resp.json())["virus_scan_status"] == VirusScanStatus.pending.value

    await _set_scan(db_session, asset_id, VirusScanStatus.clean)
    resp = await admin_client.get(f"/admin/orders/{order_number}", headers=staff)
    assert _artwork_of(resp.json())["virus_scan_status"] == VirusScanStatus.clean.value


# --- The download and its §9 gate ---------------------------------------------------------------


async def test_the_artwork_download_is_refused_until_the_scan_clears(
    admin_client, upload_seed, db_session
):
    """§9's last sentence, enforced: *"before the file is accessible to staff"* (T4's gate, D15).

    ``pending`` is the refused state, not a neutral one — it also covers a box with no scanner
    configured, which is why fail-closed is what makes an unconfigured deployment serve nothing
    rather than serve unscanned bytes silently.
    """
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    staff = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}/artwork/{asset_id}", headers=staff)
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == virusscan.VIRUS_SCAN_PENDING


async def test_an_infected_file_is_refused_with_its_own_code(admin_client, upload_seed, db_session):
    """Terminal, and worded differently: staff must not read "wait" when the answer is "never"."""
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    await _set_scan(db_session, asset_id, VirusScanStatus.infected)
    staff = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}/artwork/{asset_id}", headers=staff)
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == virusscan.VIRUS_SCAN_INFECTED


async def test_a_clean_file_is_served_as_a_named_attachment(admin_client, upload_seed, db_session):
    """The bytes the shop prints, and the §13.6 headers they arrive under.

    An attachment with ``nosniff`` because §9 accepts SVG, which a browser would otherwise render
    as a document — and named after the order, so a folder of downloaded artwork is not twelve
    files called ``poster.png``.
    """
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    await _set_scan(db_session, asset_id, VirusScanStatus.clean)
    staff = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}/artwork/{asset_id}", headers=staff)
    assert resp.status_code == 200, resp.text
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-disposition"] == (
        f'attachment; filename="{order_number}-poster.png"'
    )
    # The customer's own file, byte for byte — not a re-encode and not the preview.
    assert resp.content == SOFT_PNG


async def test_the_download_cannot_reach_another_order(admin_client, upload_seed, db_session):
    """Resolved within the named order (``production_files``' precedent): a guessed id 404s."""
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    await _set_scan(db_session, asset_id, VirusScanStatus.clean)
    staff = await _login_admin(db_session, admin_client)

    stranger = uuid.uuid4()
    resp = await admin_client.get(f"/admin/orders/{order_number}/artwork/{stranger}", headers=staff)
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "admin_orders.artwork_not_found"


async def test_a_customer_cannot_reach_the_artwork_routes(admin_client, upload_seed, db_session):
    """§11's role check covers the byte-serving routes too — the guard is at the router."""
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    await _set_scan(db_session, asset_id, VirusScanStatus.clean)

    # Still the guest session that placed the order — its own file, and still not this surface.
    for path in (
        f"/admin/orders/{order_number}/artwork/{asset_id}",
        f"/admin/orders/{order_number}/artwork/{asset_id}/preview",
    ):
        resp = await admin_client.get(path, headers=headers)
        assert resp.status_code == 403, path


# --- The preview, and D18 -----------------------------------------------------------------------


async def test_the_preview_is_served_whatever_the_scan_says(admin_client, upload_seed, db_session):
    """**D18**: the scan gates *the file*; the preview is not the file.

    It is a PNG this server rendered with Pillow at upload, never the customer's bytes — so it shows
    while the scan is still running (which is exactly the window §9 asked for a preview to fill) and
    after an infected file is quarantined, which is what lets staff tell the customer what arrived.
    """
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    staff = await _login_admin(db_session, admin_client)
    path = f"/admin/orders/{order_number}/artwork/{asset_id}/preview"

    for state in (VirusScanStatus.pending, VirusScanStatus.infected, VirusScanStatus.clean):
        await _set_scan(db_session, asset_id, state)
        resp = await admin_client.get(path, headers=staff)
        assert resp.status_code == 200, f"{state}: {resp.text}"
        assert resp.headers["content-type"] == "image/png"
        assert resp.headers["x-content-type-options"] == "nosniff"
        # Rendered, not the original: a preview is capped on its longest edge.
        assert resp.content.startswith(b"\x89PNG")
        assert resp.content != SOFT_PNG


async def test_the_preview_survives_the_asset_row_going_away(admin_client, upload_seed, db_session):
    """Read off the frozen snapshot, which is why it keeps answering — and the download does not.

    The download needs the live row, because the live row is the only thing that can say the file
    has cleared the scan; with nothing to prove clean, it fails closed rather than serving bytes.
    """
    headers = await _guest(admin_client)
    order_number, asset_id = await _place_upload_order(admin_client, headers, upload_seed)
    await _set_scan(db_session, asset_id, VirusScanStatus.clean)
    staff = await _login_admin(db_session, admin_client)

    asset = await db_session.scalar(
        select(UploadedAsset).where(UploadedAsset.id == uuid.UUID(asset_id))
    )
    await db_session.delete(asset)
    await db_session.flush()

    preview = await admin_client.get(
        f"/admin/orders/{order_number}/artwork/{asset_id}/preview", headers=staff
    )
    assert preview.status_code == 200, preview.text

    download = await admin_client.get(
        f"/admin/orders/{order_number}/artwork/{asset_id}", headers=staff
    )
    assert download.status_code == 404, download.text
    assert download.json()["detail"]["code"] == "admin_orders.artwork_not_found"
    # And the panel says so rather than claiming a status it cannot know.
    detail = await admin_client.get(f"/admin/orders/{order_number}", headers=staff)
    assert _artwork_of(detail.json())["virus_scan_status"] is None


# --- §8's second door: an approval the customer gave out of band (T32) --------------------------
# The tokenised click was the *only* writer of `proof_approved_at`, which made the gate unforgeable
# and left an order whose customer would not click a link with no path to production at all. §10
# makes WhatsApp the shop's primary channel, so "yes, print it" in a chat is the ordinary case.
# These pin the thing that makes the second door safe: the two approvals stay told apart forever.


async def _awaiting_approval(db_session: AsyncSession, *, method: str = "vinyl") -> Order:
    """A configured order sitting at ``proof_sent`` with a live token, as `send_proof` leaves it."""
    order = await _seed_configured_order(db_session, method=method)
    order.status = OrderStatus.proof_sent
    order.proof_sent_at = datetime(2026, 9, 12, 17, 0, tzinfo=UTC)
    order.proof_token = "tok-t32-staff-approval"
    order.proof_approved_at = None
    await db_session.flush()
    return order


async def test_staff_can_record_an_out_of_band_approval_and_it_opens_the_gate(
    admin_client, seed, db_session
):
    order = await _awaiting_approval(db_session)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.post(
        f"/admin/orders/{order.order_number}/proof-approval",
        json={"note": "confirmed on WhatsApp 19:40"},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "proof_approved"
    # `proof_approved_at` is what `api/admin/production` checks, so this *is* the gate opening.
    assert body["proof_approved_at"] is not None

    await db_session.refresh(order)
    assert order.proof_approved_at is not None


async def test_the_audit_log_tells_a_staff_approval_from_the_customers_own(
    admin_client, seed, db_session
):
    """The whole reason the second door is safe: the distinction survives in the §8 log.

    A gate anyone may open is a weaker gate. A gate with a signature on it is not — and months
    later, a dispute about pressed material asks exactly this question.
    """
    order = await _awaiting_approval(db_session)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.post(
        f"/admin/orders/{order.order_number}/proof-approval",
        json={"note": "approved at the counter"},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text

    event = next(e for e in resp.json()["events"] if e["to_status"] == "proof_approved")
    assert event["actor"] != "customer", "a staff approval must never impersonate the customer"
    assert event["note"] == "approved at the counter"


@pytest.mark.parametrize("note", ["", "  ", "ok"])
async def test_a_note_is_mandatory_because_it_is_the_attestation(
    admin_client, seed, db_session, note: str
):
    """Without *how* the customer approved, this is a self-certifiable gate with no signature."""
    order = await _awaiting_approval(db_session)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.post(
        f"/admin/orders/{order.order_number}/proof-approval",
        json={"note": note},
        headers=admin,
    )
    assert resp.status_code == 422, resp.text
    await db_session.refresh(order)
    assert order.proof_approved_at is None, "a refused attestation must not open the gate"


async def test_staff_approval_cannot_skip_the_proof_being_sent(admin_client, seed, db_session):
    """The same precondition the customer's path has: approval presupposes a proof."""
    order = await _seed_configured_order(db_session)
    order.status = OrderStatus.payment_confirmed
    order.proof_approved_at = None
    await db_session.flush()
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.post(
        f"/admin/orders/{order.order_number}/proof-approval",
        json={"note": "customer said yes before we sent anything"},
        headers=admin,
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "admin_orders.proof_not_pending"


async def test_the_proof_link_is_exposed_so_the_shop_can_send_it_itself(
    admin_client, seed, db_session
):
    """§10 makes WhatsApp primary and the platform's own delivery is a stub, so without this the
    link the customer needs reaches them by no route at all.

    It stays available after approval, because `proof.approve` leaves the token alive on purpose —
    the customer can re-open the proof they signed off. Only a **rejection** kills the link.
    """
    order = await _awaiting_approval(db_session)
    admin = await _login_admin(db_session, admin_client)

    detail = await admin_client.get(f"/admin/orders/{order.order_number}", headers=admin)
    assert detail.status_code == 200, detail.text
    assert order.proof_token in detail.json()["proof_url"]

    await admin_client.post(
        f"/admin/orders/{order.order_number}/proof-approval",
        json={"note": "confirmed on WhatsApp"},
        headers=admin,
    )
    after = await admin_client.get(f"/admin/orders/{order.order_number}", headers=admin)
    assert order.proof_token in after.json()["proof_url"]


async def test_an_order_with_no_proof_yet_offers_no_link(admin_client, seed, db_session):
    order = await _seed_configured_order(db_session)
    order.status = OrderStatus.payment_confirmed
    order.proof_token = None
    await db_session.flush()
    admin = await _login_admin(db_session, admin_client)

    detail = await admin_client.get(f"/admin/orders/{order.order_number}", headers=admin)
    assert detail.json()["proof_url"] is None


# --- §10 cash orders: the money arrives at handover (T33) ---------------------------------------
# The §8 graph was written around bank transfer, where the money lands first — `payment_confirmed`
# is reachable only through `verify_payment`, which requires the bank-transfer
# `awaiting_verification` state. Cash on delivery and cash on pickup both sit at `pending`, so they
# could reach no status but `cancelled`: **every COD and pickup order was undeliverable**, standard
# ones included. Found by the product owner on the third manual pass.


async def _cash_order(
    db_session: AsyncSession, *, method: PaymentMethod, configured: bool
) -> Order:
    """A placed cash order sitting where checkout leaves it: awaiting_payment / pending."""
    if configured:
        order = await _seed_configured_order(db_session)
    else:
        order = Order(
            order_number=f"NB-2026-C{int(method is PaymentMethod.cash_on_pickup)}{configured:d}",
            customer_name="سيف",
            customer_phone=_PHONE,
            status=OrderStatus.awaiting_payment,
            payment_method=method,
            payment_status=PaymentStatus.pending,
            grand_total=120_000,
        )
        db_session.add(order)
        await db_session.flush()
        # Every real checkout writes one `Payment` sidecar per order (T6), and `stamp_status`
        # writes through it — a hand-built order without one is not a shape production can produce.
        db_session.add(Payment(order_id=order.id, method=method))
        await db_session.flush()
        return order
    order.status = OrderStatus.awaiting_payment
    order.payment_method = method
    order.payment_status = PaymentStatus.pending
    order.proof_approved_at = None
    # Queried, never read off the relationship: `_seed_configured_order` does not eager-load
    # `payment`, and touching it here would lazy-load outside the async context.
    existing = await db_session.scalar(select(Payment).where(Payment.order_id == order.id))
    if existing is None:
        db_session.add(Payment(order_id=order.id, method=method))
    else:
        existing.method = method
    await db_session.flush()
    return order


@pytest.mark.parametrize("method", [PaymentMethod.cash_on_delivery, PaymentMethod.cash_on_pickup])
async def test_a_cash_order_can_reach_production_without_being_paid_first(
    admin_client, seed, db_session, method: PaymentMethod
):
    """The deadlock, in the form the shop hit it: a cash order that could only be cancelled."""
    order = await _cash_order(db_session, method=method, configured=True)
    admin = await _login_admin(db_session, admin_client)

    detail = await admin_client.get(f"/admin/orders/{order.order_number}", headers=admin)
    allowed = detail.json()["allowed_transitions"]
    assert "proof_sent" in allowed, f"a cash order must be able to start the proof flow: {allowed}"
    # Nothing to refund yet — that is the one thing a paid order may do and this may not.
    assert "refunded" not in allowed


@pytest.mark.parametrize("method", [PaymentMethod.cash_on_delivery, PaymentMethod.cash_on_pickup])
async def test_an_unpaid_cash_catalogue_order_can_still_be_fulfilled(
    admin_client, seed, db_session, method: PaymentMethod
):
    """A standard order was stuck too — the graph's `awaiting_payment` row is shared."""
    order = await _cash_order(db_session, method=method, configured=False)
    admin = await _login_admin(db_session, admin_client)

    detail = await admin_client.get(f"/admin/orders/{order.order_number}", headers=admin)
    allowed = set(detail.json()["allowed_transitions"])
    assert {"shipped", "ready_for_pickup"} <= allowed, allowed


async def test_a_bank_transfer_order_still_has_to_be_verified_first(admin_client, seed, db_session):
    """The rule that was right: money before material, when the money is supposed to come first."""
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed, method="bank_transfer")
    admin = await _login_admin(db_session, admin_client)

    detail = await admin_client.get(f"/admin/orders/{order_number}", headers=admin)
    assert detail.json()["allowed_transitions"] == ["cancelled"]


@pytest.mark.parametrize("method", [PaymentMethod.cash_on_delivery, PaymentMethod.cash_on_pickup])
async def test_recording_the_cash_marks_it_paid_and_moves_no_status(
    admin_client, seed, db_session, method: PaymentMethod
):
    """By the time the cash arrives the order is already shipped or at the counter.

    Dragging it back to `payment_confirmed` would rewrite its history to say the money came first,
    so the two axes move independently — which is what "cash on delivery" means.
    """
    order = await _cash_order(db_session, method=method, configured=False)
    order.status = OrderStatus.shipped
    await db_session.flush()
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.post(
        f"/admin/orders/{order.order_number}/cash-payment", headers=admin
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["payment_status"] == "paid"
    assert body["status"] == "shipped", "recording cash must not move the lifecycle"
    # Still auditable: the §8 log records when the money arrived even though nothing moved.
    assert any(e["note"] == "cash payment received" for e in body["events"])


async def test_recording_cash_twice_is_refused(admin_client, seed, db_session):
    order = await _cash_order(db_session, method=PaymentMethod.cash_on_pickup, configured=False)
    admin = await _login_admin(db_session, admin_client)
    first = await admin_client.post(
        f"/admin/orders/{order.order_number}/cash-payment", headers=admin
    )
    assert first.status_code == 200, first.text
    again = await admin_client.post(
        f"/admin/orders/{order.order_number}/cash-payment", headers=admin
    )
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "admin_orders.payment_not_verifiable"


async def test_a_bank_transfer_order_cannot_be_paid_through_the_cash_route(
    admin_client, seed, db_session
):
    """Bank transfer has its own route, which checks a receipt. This one records a handover."""
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed, method="bank_transfer")
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.post(f"/admin/orders/{order_number}/cash-payment", headers=admin)
    assert resp.status_code == 409, resp.text


# --- §10 click-to-send WhatsApp (T35) -----------------------------------------------------------
# §10 makes WhatsApp the shop's primary channel and `whatsapp._deliver` is a logging stub, so every
# notification the system composes reaches nobody. Click-to-send needs no provider: the shop opens a
# link with the message already written. It reports no delivery — we hand a message to a person —
# so these assert what is composed, never that anything arrived.


async def test_the_confirmation_is_always_offered_so_the_order_number_can_be_resent(
    admin_client, seed, db_session
):
    """The fix for the complaint that began the thread: nobody remembers `NB-2026-0001`.

    Order lookup needs the number *plus* the phone (§13.8), so the number cannot be dropped — but
    re-sending it is one click.
    """
    # The seed ships this row; this fixture builds its own minimal settings, so it is added here.
    db_session.add(Setting(key="notifications.whatsapp_country_code", value="218"))
    await db_session.flush()
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}/messages", headers=admin)
    assert resp.status_code == 200, resp.text
    messages = resp.json()["messages"]

    confirmation = next(m for m in messages if m["template"] == "order_confirmation")
    assert order_number in confirmation["body"]
    # A local number becomes full international digits, and the message rides in the link.
    assert confirmation["wa_url"].startswith("https://wa.me/218910000000?text=")


async def test_without_a_country_code_row_the_number_is_passed_through_not_guessed(
    admin_client, seed, db_session
):
    """Being wrong out loud beats inventing a country on the shop's behalf.

    The seed ships `notifications.whatsapp_country_code`; a database without it still produces a
    link, built from the digits the customer gave, for WhatsApp to accept or reject.
    """
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}/messages", headers=admin)
    confirmation = next(m for m in resp.json()["messages"] if m["template"] == "order_confirmation")
    assert confirmation["wa_url"].startswith("https://wa.me/910000000?text=")


async def test_the_message_for_the_current_status_is_offered_with_its_waybill(
    admin_client, seed, db_session
):
    """The same template `_notify` would have sent, including the T26 waybill variant."""
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)
    await admin_client.post(f"/admin/orders/{order_number}/verify-payment", json={}, headers=admin)
    await admin_client.post(
        f"/admin/orders/{order_number}/transition",
        json={"to_status": "shipped", "waybill_number": "LY-99812"},
        headers=admin,
    )

    resp = await admin_client.get(f"/admin/orders/{order_number}/messages", headers=admin)
    shipped = next(
        m for m in resp.json()["messages"] if m["template"] == "order_shipped_with_waybill"
    )
    assert "LY-99812" in shipped["body"]


async def test_the_proof_link_message_is_offered_only_while_approval_is_pending(
    admin_client, seed, db_session
):
    """The T32 link in the form the customer can act on — and withdrawn once it is moot."""
    order = await _awaiting_approval(db_session)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order.order_number}/messages", headers=admin)
    proof = next(m for m in resp.json()["messages"] if m["template"] == "proof_sent")
    assert order.proof_token in proof["body"]

    await admin_client.post(
        f"/admin/orders/{order.order_number}/proof-approval",
        json={"note": "confirmed on WhatsApp"},
        headers=admin,
    )
    after = await admin_client.get(f"/admin/orders/{order.order_number}/messages", headers=admin)
    assert all(m["template"] != "proof_sent" for m in after.json()["messages"])


async def test_messages_are_rendered_in_the_customers_own_language(admin_client, seed, db_session):
    """Rule 5: the copy never leaves the bilingual registry, so what the shop sends is the real
    message rather than a label the UI invented."""
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}/messages", headers=admin)
    body = next(m["body"] for m in resp.json()["messages"] if m["template"] == "order_confirmation")
    # `_checkout_body` orders in Arabic, so the Arabic template is the one that must come back.
    assert any("؀" <= ch <= "ۿ" for ch in body), body


async def test_an_unusable_phone_number_yields_no_link_rather_than_a_broken_one(
    admin_client, seed, db_session
):
    """A link to nowhere is worse than none: the staff member clicks, an empty chat opens, and
    they reasonably assume the message went."""
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    order = await db_session.scalar(select(Order).where(Order.order_number == order_number))
    order.customer_phone = "no digits here"
    await db_session.flush()
    admin = await _login_admin(db_session, admin_client)

    resp = await admin_client.get(f"/admin/orders/{order_number}/messages", headers=admin)
    messages = resp.json()["messages"]
    assert messages, "the bodies are still worth showing so they can be copied by hand"
    assert all(m["wa_url"] is None for m in messages)


async def test_a_customer_cannot_read_the_orders_messages(admin_client, seed, db_session):
    """They carry the customer's own copy and ride on their phone number, so the whole router is
    `admin` — the same guard `test_queue_rejects_non_admin` pins for the queue."""
    headers = await _guest(admin_client)
    order_number = await _place_order(admin_client, headers, seed)
    reg = await admin_client.post(
        "/auth/register",
        json={"email": "msg-cust@nibras.test", "password": "customer-pw", "full_name": "Cust"},
    )
    assert reg.status_code == 201, reg.text
    resp = await admin_client.get(
        f"/admin/orders/{order_number}/messages",
        headers={_CSRF: reg.json()["csrf_token"]},
    )
    assert resp.status_code == 403
