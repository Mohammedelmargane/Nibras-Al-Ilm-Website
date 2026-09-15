"""The whole journey: a customer places an order, the shop makes it (SPEC §8, §10, §6; T36).

**Why this file exists.** Four manual test passes found four defects (T31–T34), and every one had
the same shape: each component was correct, covered by its own passing test, and **nothing walked
the journey**. `test_production` seeds orders *already at* ``proof_approved``, so the gate's
downstream is thoroughly tested and "can a shop reach the gate at all?" was never asked. The
transition graph was tested edge by edge and never "can a cash order get anywhere from checkout".
More unit tests would not have closed any of them; none of those tests was wrong.

So this file owns exactly one question, which no other test in the suite asks:

    starting from a real checkout, can the shop actually produce the goods?

Every step goes through the surface the shop or customer really uses — ``POST /checkout``,
``transition_order``, the proof token, ``generate_for_order`` — and the assertions in between are
deliberately thin. **The walk is the test.** T32 and T33 would both have failed here on the first
run: under T32 no route reached ``proof_approved``, and under T33 a cash order could reach no status
but ``cancelled``.

One journey per **placeable** payment method. Card is not among them, which is the point of
:func:`test_a_card_order_cannot_be_placed_at_all`.
"""

from __future__ import annotations

import io

import pytest
from app.core.config import settings
from app.models.order import Order, OrderStatus, PaymentMethod, PaymentStatus
from app.models.production import ProductionFileKind
from app.services import admin_orders, production
from app.services import proof as proof_service
from httpx import AsyncClient
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from tests.test_checkout import (
    CheckoutSeed,
    _add_design,
    _add_navy,
    _checkout_body,
    _create_design,
    _guest,
    _seed,
)
from tests.test_checkout import checkout_client as _checkout_client

pytestmark = pytest.mark.db

# The shop this journey happens in, borrowed whole from the checkout suite: the same catalogue,
# zones, rates and configurator stole a customer really checks out against. Re-exported rather than
# re-seeded so a journey can never quietly diverge from the fixture checkout is tested on.
checkout_client = _checkout_client


@pytest.fixture
async def seed(db_session: AsyncSession) -> CheckoutSeed:
    return await _seed(db_session)


#: The methods a customer can actually choose. ``card`` is deliberately absent — see the last test.
PLACEABLE = ["bank_transfer", "cash_on_delivery", "cash_on_pickup"]

#: The two §10 methods whose money arrives at handover, so fulfilment must precede payment (T33).
PAYS_ON_HANDOVER = {"cash_on_delivery", "cash_on_pickup"}

#: A configured stole, delivered: base 120_000 + the flat Tripoli rate 15_000. No payment method
#: adds a surcharge, so bank transfer and cash on delivery quote the same number.
CONFIGURED_TOTAL = 135_000

#: The same stole collected in store. Pickup is free — and cash on pickup is only accepted with it.
CONFIGURED_PICKUP_TOTAL = 120_000

#: A one-off navy variant: tier price 75_000 + the same flat rate.
STANDARD_TOTAL = 90_000

#: Where the second panel of the seeded STANDARD cut begins (250mm panel + 40mm gap).
SECOND_PANEL_LEFT_MM = 290


def _two_sided_canvas() -> dict:
    """Ink on **both** panels of the stole, in the seeded Cairo, at in-bounds millimetres.

    Two objects rather than one because a real stole is printed on both sides, and T34 was the bug
    where the shop pressed two sides after showing the customer a proof of one.
    """
    return {
        "objects": [
            {
                "type": "textbox",
                "text": "خريج 2026",
                "fontFamily": "Cairo",
                "fontSize": 40,
                "fill": "#ffffff",
                "left": 20,
                "top": 20,
            },
            {
                "type": "textbox",
                "text": "Class of 2026",
                "fontFamily": "Cairo",
                "fontSize": 40,
                "fill": "#ffffff",
                "left": SECOND_PANEL_LEFT_MM + 20,
                "top": 20,
            },
        ]
    }


@pytest.fixture
def media_root(tmp_path, monkeypatch) -> None:
    """Point the *configured* storage backend at a temporary root.

    The journey walks `transition_order`, which calls `send_proof` without a ``storage`` argument —
    it resolves `get_storage()` exactly as the admin route does in production. Overriding the
    setting keeps that real resolution intact rather than threading a test backend past it.
    """
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path / "media"))


async def _load(db: AsyncSession, order_number: str) -> Order:
    """The order with everything the §8 services touch already loaded (no lazy IO mid-journey)."""
    order = await db.scalar(
        select(Order)
        .where(Order.order_number == order_number)
        .options(
            selectinload(Order.items),
            selectinload(Order.events),
            selectinload(Order.payment),
        )
    )
    assert order is not None
    return order


async def _place_configured_order(
    client: AsyncClient, headers: dict[str, str], seed, *, method: str
) -> str:
    """A real configured-stole order, placed the way a customer places one."""
    design_id = await _create_design(
        client, headers, seed.stole_base_id, canvas_json=_two_sided_canvas()
    )
    await _add_design(client, headers, design_id, qty=1)
    # Cash on pickup is paid at the counter of an order collected there (§10), so it takes the
    # pickup rate and sends no address; checkout refuses it with a delivery.
    pickup = method == "cash_on_pickup"
    resp = await client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_pickup_rate_id if pickup else seed.tripoli_flat_rate_id,
            grand_total=CONFIGURED_PICKUP_TOTAL if pickup else CONFIGURED_TOTAL,
            method=method,
            with_address=not pickup,
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["order_number"]


@pytest.mark.parametrize("method", PLACEABLE)
async def test_a_customer_can_order_and_the_shop_can_make_it(
    checkout_client: AsyncClient,
    db_session: AsyncSession,
    seed,
    media_root,
    method: str,
) -> None:
    """Checkout → payment → proof → approval → production files, for one payment method.

    A step that cannot be *reached* fails here even when every piece of it has its own passing unit
    test, which is exactly how T32 and T33 escaped into a manual test pass.
    """
    headers = await _guest(checkout_client)
    order_number = await _place_configured_order(checkout_client, headers, seed, method=method)
    order = await _load(db_session, order_number)
    assert order.status is OrderStatus.awaiting_payment

    # --- Payment, which for cash arrives at the *end* and must not block the work (T33) ----------
    if method in PAYS_ON_HANDOVER:
        assert order.payment_status is PaymentStatus.pending
    else:
        await admin_orders.verify_payment(db_session, order, actor="admin")
        assert order.status is OrderStatus.payment_confirmed

    # --- The proof, through the transition the admin screen actually performs (T32, T34) --------
    assert OrderStatus.proof_sent in admin_orders._allowed_targets(order), (
        f"a {method} order must be able to start the proof flow"
    )
    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.proof_sent, actor="admin"
    )
    assert order.status is OrderStatus.proof_sent
    assert order.proof_token, "the shop needs a link it can send (T32)"

    # The customer is shown the goods they are approving: one page per pressed side, not one
    # page for a two-sided stole (T34).
    proof_row = await _latest_proof(db_session, order)
    pdf = PdfReader(io.BytesIO(production.get_storage().read(proof_row.storage_key)))
    assert len(pdf.pages) == 2, "the approved document must describe both sides of the stole"

    # --- Approval, by the customer's own click, which is the gate this was designed around ------
    await proof_service.approve(db_session, order.proof_token)
    assert order.status is OrderStatus.proof_approved
    assert order.proof_approved_at is not None, "the §6 gate is still shut"

    # --- Production: the goods -------------------------------------------------------------------
    await db_session.flush()
    created = await production.generate_for_order(db_session, order.id)
    assert created, "the journey ended with nothing to press"

    kinds = [row.kind for row in created]
    # Sublimation, two inked panels: a transfer, a proof and a job sheet for each side.
    assert kinds.count(ProductionFileKind.sublimation_transfer) == 2
    assert kinds.count(ProductionFileKind.job_sheet) == 2, "the operator works from these"
    assert ProductionFileKind.vinyl_cut not in kinds

    # --- And for a cash order, the money is written down when it finally arrives (T33) -----------
    if method in PAYS_ON_HANDOVER:
        await admin_orders.record_cash_payment(db_session, order, actor="admin")
        assert order.payment_status is PaymentStatus.paid
        assert order.status is OrderStatus.proof_approved, "paying must move no status"


async def _latest_proof(db: AsyncSession, order: Order):
    """The proof row `send_proof` just wrote — the document the customer is asked to approve."""
    from app.models.order import OrderItem
    from app.models.production import ProductionFile

    rows = await db.execute(
        select(ProductionFile)
        .join(OrderItem, ProductionFile.order_item_id == OrderItem.id)
        .where(OrderItem.order_id == order.id, ProductionFile.kind == ProductionFileKind.proof)
        .order_by(ProductionFile.generated_at.desc())
    )
    row = rows.scalars().first()
    assert row is not None, "no proof was stored"
    return row


async def test_the_shop_can_open_the_gate_when_the_customer_will_not_click(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """T32's second door, walked: a customer who approves on WhatsApp instead of clicking a link.

    §10 makes WhatsApp the shop's primary channel, so this is an ordinary case, not an edge one.
    Before T32 there was no route to ``proof_approved`` but the token, and this journey stopped at
    the proof with the stole unmade.
    """
    headers = await _guest(checkout_client)
    order_number = await _place_configured_order(
        checkout_client, headers, seed, method="cash_on_pickup"
    )
    order = await _load(db_session, order_number)

    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.proof_sent, actor="admin"
    )
    await proof_service.record_staff_approval(
        db_session, order, actor="admin@nibras.test", note="confirmed on WhatsApp 19:40"
    )
    await db_session.flush()

    assert await production.generate_for_order(db_session, order.id)

    # The attestation survives into the §8 log, which is what keeps the second door honest: the
    # audit answers "who said so, and on what basis" long after the material is pressed.
    approval = next(e for e in order.events if e.to_status is OrderStatus.proof_approved)
    assert approval.actor == "admin@nibras.test"
    assert approval.note


async def test_a_standard_order_reaches_fulfilment_without_a_proof(
    checkout_client: AsyncClient, db_session: AsyncSession, seed
) -> None:
    """The shop's other journey, so "reachable" is never mistaken for "reaches the same places".

    A catalogue order has nothing to proof and nothing to manufacture, so §8 takes it from payment
    straight to fulfilment. Asserted here because the T33 fix widened what an unpaid order may do,
    and a standard order must not have gained a proof step on the way.
    """
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 1)
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=STANDARD_TOTAL,
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    order = await _load(db_session, resp.json()["order_number"])

    await admin_orders.verify_payment(db_session, order, actor="admin")
    targets = admin_orders._allowed_targets(order)
    assert OrderStatus.proof_sent not in targets
    assert {OrderStatus.shipped, OrderStatus.ready_for_pickup} <= targets

    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.shipped, actor="admin", waybill_number="LY-1"
    )
    assert order.status is OrderStatus.shipped


async def test_a_card_order_is_refused_and_would_be_given_no_path_anyway(
    checkout_client: AsyncClient, db_session: AsyncSession, seed
) -> None:
    """Why there are three journeys and not four, checked from both ends.

    The card stub raises at ``initiate``, so checkout refuses the method outright and no card order
    is ever committed — which is why card was never part of T33's deadlock. That is the first half.

    The second half is the one that could regress. T33 widened what an order sitting unpaid at
    ``awaiting_payment`` may do, and it widened it **only** for the two cash methods. Card must stay
    outside that: its money never arrives, so a fulfilment path would be a promise to hand over
    goods that will not be paid for. This asserts the widening did not catch it.
    """
    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 1)
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=STANDARD_TOTAL,
            method="card",
        ),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "checkout.card_unavailable"

    # The refused checkout flushed an `Order` before the provider raised. In the application it is
    # never committed — `get_session` closes the session without one, so the row dies with the
    # request. It survives *here* only because the test overrides that dependency with a session
    # the test itself owns, which makes it a convenient hand-built card order to interrogate.
    stranded = await db_session.scalar(
        select(Order)
        .where(Order.payment_method == PaymentMethod.card)
        .options(selectinload(Order.items))
    )
    assert stranded is not None and stranded.status is OrderStatus.awaiting_payment
    assert not admin_orders.pays_on_handover(stranded)
    assert admin_orders._allowed_targets(stranded) == frozenset({OrderStatus.cancelled}), (
        "T33 widened `awaiting_payment` for cash only; a card order must still go nowhere but out"
    )
