"""Configured-order lifecycle + §11 inventory movement (SPEC §8, §11, Phase-4 T11).

A configured order walks the full §8 pipeline, a standard one still does not, and the two states no
admin can reach by clicking — `payment_confirmed` and `proof_approved` — stay unreachable. The
inventory half asserts what "no material is consumed" means in rows: stock moves when production
starts and comes back on cancellation.
"""

from __future__ import annotations

import pytest
from app.models.configurator import StoleBase, VinylColor
from app.models.order import Order, OrderEvent, OrderStatus
from app.schemas.pricing import CurrencyOut
from app.services import admin_orders, inventory
from app.services import proof as proof_service
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_production import _canvas, _seed_fonts, _seed_order

pytestmark = pytest.mark.db

GOLD = "#c9a227"


@pytest.fixture
def storage(tmp_path):
    from app.core.storage import LocalStorageBackend

    return LocalStorageBackend(str(tmp_path / "media"), "http://testserver/media")


@pytest.fixture(autouse=True)
def _no_network_notifications(monkeypatch):
    """Capture enqueued notifications instead of reaching Redis (the T3 test pattern)."""
    sent: list[dict] = []
    monkeypatch.setattr(
        "app.services.proof.enqueue_notification",
        lambda **kwargs: sent.append(kwargs),
    )
    monkeypatch.setattr(
        "app.services.admin_orders.enqueue_notification",
        lambda **kwargs: sent.append(kwargs),
    )
    return sent


async def _vinyl(db: AsyncSession, hex_value: str = GOLD, length_mm: int = 12_000) -> VinylColor:
    color = VinylColor(
        name_ar="ذهبي",
        name_en="Gold",
        hex=hex_value,
        finish="metallic",
        price_per_press=7_000,
        stock_length_mm=length_mm,
        is_active=True,
    )
    db.add(color)
    await db.flush()
    return color


def _events(order: Order) -> list[tuple[str | None, str]]:
    return [
        (e.from_status.value if e.from_status else None, e.to_status.value) for e in order.events
    ]


async def test_a_configured_order_walks_the_full_section_8_pipeline(
    db_session: AsyncSession, storage
) -> None:
    await _seed_fonts(db_session)
    await _vinyl(db_session)
    order = await _seed_order(db_session, method="vinyl", approved=False)
    order.status = OrderStatus.payment_confirmed
    await db_session.flush()

    # proof_sent goes through the proof service (renders, mints, notifies).
    await proof_service.send_proof(db_session, order, actor="admin", storage=storage)
    assert order.status == OrderStatus.proof_sent

    # Only the customer's token can approve (§8) — see the proof API tests.
    await proof_service.approve(db_session, order.proof_token)
    assert order.status == OrderStatus.proof_approved

    for target in (
        OrderStatus.in_production,
        OrderStatus.quality_check,
        OrderStatus.shipped,
        OrderStatus.completed,
    ):
        await admin_orders.transition_order(db_session, order, to_status=target, actor="admin")
    assert order.status == OrderStatus.completed

    # §8: every transition wrote an event, in order, with an actor.
    assert _events(order) == [
        ("payment_confirmed", "proof_sent"),
        ("proof_sent", "proof_approved"),
        ("proof_approved", "in_production"),
        ("in_production", "quality_check"),
        ("quality_check", "shipped"),
        ("shipped", "completed"),
    ]
    assert {e.actor for e in order.events} == {"admin", "customer"}


async def test_staff_cannot_transition_an_order_to_proof_approved(
    db_session: AsyncSession, storage
) -> None:
    """§8's gate would be a formality if staff could click past the customer's approval."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl", approved=False)
    order.status = OrderStatus.payment_confirmed
    await db_session.flush()
    await proof_service.send_proof(db_session, order, actor="admin", storage=storage)

    with pytest.raises(admin_orders.IllegalTransition):
        await admin_orders.transition_order(
            db_session, order, to_status=OrderStatus.proof_approved, actor="admin"
        )
    assert order.proof_approved_at is None


async def test_production_states_are_unreachable_for_a_standard_order(
    db_session: AsyncSession,
) -> None:
    """The Phase-2 graph is untouched: a mug never has a proof to approve."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, approved=False)
    items = await db_session.execute(select(Order).where(Order.id == order.id))
    assert items  # keep the session busy; the point is the item edit below
    for item in order.items:
        item.design_id = None
    order.status = OrderStatus.payment_confirmed
    await db_session.flush()

    assert not admin_orders.is_configured(order)
    with pytest.raises(admin_orders.IllegalTransition):
        await admin_orders.transition_order(
            db_session, order, to_status=OrderStatus.proof_sent, actor="admin"
        )


async def test_entering_production_consumes_stole_and_vinyl_stock(
    db_session: AsyncSession, storage
) -> None:
    """§11: automatic decrement on `in_production`."""
    await _seed_fonts(db_session)
    color = await _vinyl(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas=_canvas(fill=GOLD))
    order.status = OrderStatus.proof_approved
    await db_session.flush()

    stole = await db_session.scalar(select(StoleBase))
    stock_before, vinyl_before = stole.stock_qty, color.stock_length_mm

    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.in_production, actor="admin"
    )

    # The stole count is exact: three units ordered, three off the shelf.
    assert stole.stock_qty == stock_before - 3
    # The vinyl length is an estimate, but it must be a real, bounded decrement (Q7).
    consumed = vinyl_before - color.stock_length_mm
    assert consumed > 0
    assert consumed < vinyl_before


async def test_cancelling_after_production_restocks_exactly_what_was_taken(
    db_session: AsyncSession, storage
) -> None:
    await _seed_fonts(db_session)
    color = await _vinyl(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas=_canvas(fill=GOLD))
    order.status = OrderStatus.proof_approved
    await db_session.flush()
    stole = await db_session.scalar(select(StoleBase))
    before = (stole.stock_qty, color.stock_length_mm)

    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.in_production, actor="admin"
    )
    await admin_orders.transition_order(
        db_session,
        order,
        to_status=OrderStatus.cancelled,
        actor="admin",
        note="customer changed mind",
    )

    assert (stole.stock_qty, color.stock_length_mm) == before


async def test_cancelling_before_production_moves_no_stock(
    db_session: AsyncSession, storage
) -> None:
    """An order cancelled before production consumed nothing — restocking would invent material."""
    await _seed_fonts(db_session)
    color = await _vinyl(db_session)
    order = await _seed_order(db_session, method="vinyl", approved=False)
    order.status = OrderStatus.payment_confirmed
    await db_session.flush()
    stole = await db_session.scalar(select(StoleBase))
    before = (stole.stock_qty, color.stock_length_mm)

    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.cancelled, actor="admin", note="duplicate order"
    )

    assert (stole.stock_qty, color.stock_length_mm) == before


async def test_a_cancellation_still_requires_a_note(db_session: AsyncSession) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, approved=False)
    order.status = OrderStatus.payment_confirmed
    await db_session.flush()

    with pytest.raises(admin_orders.CancellationNoteRequired):
        await admin_orders.transition_order(
            db_session, order, to_status=OrderStatus.cancelled, actor="admin"
        )


async def test_inventory_movement_reads_the_frozen_design(
    db_session: AsyncSession, storage
) -> None:
    """Rule 3: what an order consumes is fixed at checkout, not by today's catalogue."""
    await _seed_fonts(db_session)
    color = await _vinyl(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas=_canvas(fill=GOLD))
    stoles, vinyl = await inventory._movements(db_session, order)

    assert sum(stoles.values()) == 3  # the frozen quantity
    assert set(vinyl) == {GOLD}
    assert vinyl[GOLD] > 0

    # Editing the live stole row afterwards changes nothing about this order's consumption.
    stole = await db_session.scalar(select(StoleBase))
    stole.print_area_height_mm = 400
    await db_session.flush()
    again_stoles, again_vinyl = await inventory._movements(db_session, order)
    assert (again_stoles, again_vinyl) == (stoles, vinyl)
    assert color.stock_length_mm > 0


async def test_stock_never_goes_negative(db_session: AsyncSession, storage) -> None:
    """A short roll must not wrap into a negative length — floor at zero and let staff reconcile."""
    await _seed_fonts(db_session)
    color = await _vinyl(db_session, length_mm=5)
    order = await _seed_order(db_session, method="vinyl", canvas=_canvas(fill=GOLD))
    order.status = OrderStatus.proof_approved
    await db_session.flush()

    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.in_production, actor="admin"
    )

    assert color.stock_length_mm == 0


async def test_every_transition_writes_an_event_with_its_actor(
    db_session: AsyncSession, storage
) -> None:
    await _seed_fonts(db_session)
    await _vinyl(db_session)
    order = await _seed_order(db_session, method="vinyl")
    order.status = OrderStatus.proof_approved
    await db_session.flush()

    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.in_production, actor="staff@nibras.ly"
    )

    rows = await db_session.execute(select(OrderEvent).where(OrderEvent.order_id == order.id))
    event = rows.scalars().all()[-1]
    assert (event.from_status, event.to_status) == (
        OrderStatus.proof_approved,
        OrderStatus.in_production,
    )
    assert event.actor == "staff@nibras.ly"


# --- What the §11 admin detail serves the T12 UI ----------------------------------------------


async def test_detail_never_offers_proof_approved_to_staff(
    db_session: AsyncSession, storage
) -> None:
    """The T12 staff dropdown is driven by ``allowed_transitions``, so the gate must not leak.

    Before T12 the dropdown listed every §8 status and the server answered 409 on the illegal
    ones. Now it lists exactly what ``_allowed_targets`` permits — which means this payload is the
    only thing standing between staff and a proof they could approve on the customer's behalf. It
    is asserted at *every* stage of the pipeline, not just the interesting one.
    """
    currency = CurrencyOut(code="LYD", minor_unit_scale=1000)
    await _seed_fonts(db_session)
    await _vinyl(db_session)
    order = await _seed_order(db_session, method="vinyl", approved=False)
    order.status = OrderStatus.payment_confirmed
    await db_session.flush()

    async def detail():
        # Through the route's own loader, so the payload is assembled from the same eager-loaded
        # graph the endpoint serves — not a half-loaded object that happens to work in a test.
        loaded = await admin_orders.load_order(db_session, order.order_number)
        return admin_orders.build_detail(loaded, locale="ar", currency=currency)

    # payment_confirmed: the proof can be sent, but never marked approved.
    first = await detail()
    assert first.is_configured is True
    assert first.proof_sent_at is None and first.proof_approved_at is None
    assert "proof_sent" in first.allowed_transitions
    assert "proof_approved" not in first.allowed_transitions

    await proof_service.send_proof(db_session, order, actor="admin", storage=storage)
    sent = await detail()
    assert sent.proof_sent_at is not None
    assert sent.proof_approved_at is None
    assert "proof_approved" not in sent.allowed_transitions

    await proof_service.approve(db_session, order.proof_token)
    approved = await detail()
    assert approved.proof_approved_at is not None
    # Only now is production reachable — and that is the gate, not the dropdown (§8).
    assert "in_production" in approved.allowed_transitions
    assert "proof_approved" not in approved.allowed_transitions

    for target in (OrderStatus.in_production, OrderStatus.quality_check, OrderStatus.shipped):
        await admin_orders.transition_order(db_session, order, to_status=target, actor="admin")
        assert "proof_approved" not in (await detail()).allowed_transitions
