"""Staff correction of the artwork on a placed order — `services/admin_design` (SPEC §8, §11; T37).

The rejection loop this closes was found by hand on the fifth manual pass and had T31–T34's shape
exactly: rejecting a proof returns the order to a pre-proof state whose only offered action is "send
the proof again", and the proof renders from the **frozen** `OrderItem.design_json`, which nothing
could write after checkout. So the re-send was byte-identical to the proof just rejected and the
shop could loop forever.

The tests are about the boundary, because that is where this feature is dangerous: it writes the
render source of an order the customer has already paid for. What may change (the artwork), what may
not (everything that was sold), when (before the §8 gate opens, never after), and what is left
behind (the previous canvas, who changed it, and why).
"""

from __future__ import annotations

import pytest
from app.models.order import Order, OrderItemDesignRevision, OrderStatus, PaymentStatus
from app.services import admin_design, admin_orders
from app.services import design_validation as validation
from app.services import proof as proof_service
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_checkout import CheckoutSeed, _guest, _seed
from tests.test_checkout import checkout_client as _checkout_client
from tests.test_order_journey import (
    _load,
    _place_configured_order,
    _two_sided_canvas,
)
from tests.test_order_journey import media_root as _media_root

pytestmark = pytest.mark.db

checkout_client = _checkout_client
media_root = _media_root


@pytest.fixture
async def seed(db_session: AsyncSession) -> CheckoutSeed:
    return await _seed(db_session)


def _corrected_canvas(text: str = "خريج 2027") -> dict:
    """The same design with the year fixed — the ordinary correction, and a price-neutral one."""
    canvas = _two_sided_canvas()
    canvas["objects"][0]["text"] = text
    return canvas


async def _rejected_order(
    client: AsyncClient, db: AsyncSession, seed, *, method: str = "bank_transfer"
) -> Order:
    """An order sitting exactly where a rejection leaves it: proofed, refused, awaiting a fix."""
    headers = await _guest(client)
    number = await _place_configured_order(client, headers, seed, method=method)
    order = await _load(db, number)
    if method == "bank_transfer":
        await admin_orders.verify_payment(db, order, actor="admin")
    await admin_orders.transition_order(db, order, to_status=OrderStatus.proof_sent, actor="admin")
    await proof_service.reject(db, order.proof_token, note="the year is wrong")
    return order


# --- The loop, closed -----------------------------------------------------------------------


async def test_a_rejected_order_can_be_corrected_and_the_proof_then_differs(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """The whole point: after a correction, the re-sent proof is **not** the rejected one.

    Before T37 this assertion was impossible to satisfy — the proof rendered from a snapshot no
    code path could write, so `send_proof` produced identical bytes however many times it ran.
    """
    from app.services import production

    order = await _rejected_order(checkout_client, db_session, seed)
    item = admin_design.editable_items(order)[0]

    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.proof_sent, actor="admin"
    )
    before = production.get_storage().read((await _proof_row(db_session, order)).storage_key)
    await proof_service.reject(db_session, order.proof_token, note="still wrong")

    await admin_design.correct_design(
        db_session,
        order,
        item,
        canvas_json=_corrected_canvas(),
        actor="admin@nibras.test",
        note="fixed the year per WhatsApp",
    )
    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.proof_sent, actor="admin"
    )
    after = production.get_storage().read((await _proof_row(db_session, order)).storage_key)

    assert before != after, "a correction that does not change the proof has fixed nothing"


async def _proof_row(db: AsyncSession, order: Order):
    from app.models.order import OrderItem
    from app.models.production import ProductionFile, ProductionFileKind

    rows = await db.execute(
        select(ProductionFile)
        .join(OrderItem, ProductionFile.order_item_id == OrderItem.id)
        .where(OrderItem.order_id == order.id, ProductionFile.kind == ProductionFileKind.proof)
        .order_by(ProductionFile.generated_at.desc())
    )
    return rows.scalars().first()


# --- What the correction may and may not touch --------------------------------------------


async def test_the_correction_replaces_the_artwork_and_nothing_else(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """The frozen sale is invariant: only ``canvas_json`` moves (Rule 3)."""
    order = await _rejected_order(checkout_client, db_session, seed)
    item = admin_design.editable_items(order)[0]
    before = dict(item.design_json)

    await admin_design.correct_design(
        db_session,
        order,
        item,
        canvas_json=_corrected_canvas(),
        actor="admin",
        note="fixed the year",
    )

    after = item.design_json
    assert after["canvas_json"] != before["canvas_json"]
    for key in set(before) | set(after):
        if key != "canvas_json":
            assert after[key] == before[key], f"{key} is part of the sale and must not move"
    assert item.unit_price == 120_000 and item.line_total == 120_000
    assert order.grand_total == 135_000


async def test_a_correction_is_refused_once_the_proof_has_been_approved(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """§8's gate is the boundary: past it the customer has approved a specific document.

    Editing after approval would press material the customer never saw, which is the one thing the
    gate exists to prevent — so it is refused even though the order has not entered production.
    """
    headers = await _guest(checkout_client)
    number = await _place_configured_order(checkout_client, headers, seed, method="cash_on_pickup")
    order = await _load(db_session, number)
    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.proof_sent, actor="admin"
    )
    await proof_service.approve(db_session, order.proof_token)

    assert not admin_design.is_editable(order)
    with pytest.raises(admin_design.DesignNotEditable):
        await admin_design.correct_design(
            db_session,
            order,
            admin_design.editable_items(order)[0],
            canvas_json=_corrected_canvas(),
            actor="admin",
            note="too late",
        )


async def test_a_correction_must_say_why(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """An unexplained edit to a paid order's render source is the record nobody can defend."""
    order = await _rejected_order(checkout_client, db_session, seed)
    with pytest.raises(admin_design.NoteRequired):
        await admin_design.correct_design(
            db_session,
            order,
            admin_design.editable_items(order)[0],
            canvas_json=_corrected_canvas(),
            actor="admin",
            note="   ",
        )


async def test_unmanufacturable_artwork_is_refused_with_the_customers_own_code(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """Staff get the same §13.1 answer a customer would — it is the same check on the same rows."""
    order = await _rejected_order(checkout_client, db_session, seed)
    off_the_stole = _corrected_canvas()
    off_the_stole["objects"][0]["left"] = 9_000  # far outside every print area

    with pytest.raises(validation.DesignValidationError) as exc:
        await admin_design.correct_design(
            db_session,
            order,
            admin_design.editable_items(order)[0],
            canvas_json=off_the_stole,
            actor="admin",
            note="moved it off the stole",
        )
    assert exc.value.code.startswith("design.")


# --- The audit trail ------------------------------------------------------------------------


async def test_the_previous_artwork_is_kept_with_who_changed_it_and_why(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """`order_event` records that it happened; the revision records **what it was before**.

    That second half is what answers "this is not what I approved" months later.
    """
    order = await _rejected_order(checkout_client, db_session, seed)
    item = admin_design.editable_items(order)[0]
    original = dict(item.design_json["canvas_json"])

    await admin_design.correct_design(
        db_session,
        order,
        item,
        canvas_json=_corrected_canvas(),
        actor="admin@nibras.test",
        note="fixed the year per WhatsApp",
    )
    await db_session.flush()

    revisions = (
        await db_session.scalars(
            select(OrderItemDesignRevision).where(OrderItemDesignRevision.order_item_id == item.id)
        )
    ).all()
    assert len(revisions) == 1
    assert revisions[0].canvas_json == original, "the superseded artwork, verbatim"
    assert revisions[0].actor == "admin@nibras.test"
    assert "WhatsApp" in revisions[0].note

    correction = order.events[-1]
    assert correction.actor == "admin@nibras.test"
    assert correction.from_status is correction.to_status, "a correction moves no status"


async def test_a_live_proof_link_is_killed_by_a_correction(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """T34 in another costume: the gate must never turn on a document the shop has replaced.

    Correcting while a proof is out leaves the customer holding a link to the **old** artwork, so
    the token dies and the order falls back — the shop must deliberately send the corrected proof.
    """
    headers = await _guest(checkout_client)
    number = await _place_configured_order(checkout_client, headers, seed, method="cash_on_pickup")
    order = await _load(db_session, number)
    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.proof_sent, actor="admin"
    )
    assert order.proof_token

    result = await admin_design.correct_design(
        db_session,
        order,
        admin_design.editable_items(order)[0],
        canvas_json=_corrected_canvas(),
        actor="admin",
        note="corrected while the proof was out",
    )

    assert result.invalidated_proof is True
    assert order.proof_token is None
    assert order.status is not OrderStatus.proof_sent


# --- The price, reported and not charged ----------------------------------------------------


async def test_the_order_keeps_the_price_it_was_sold_at(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """A correction is not a re-sale.

    The customer agreed a number and, for cash orders, may not even have paid yet — silently
    re-pricing on a staff edit they never see would be the worse failure. The recomputed difference
    is reported instead, and lands in the audit note when it is non-zero.
    """
    order = await _rejected_order(checkout_client, db_session, seed)
    item = admin_design.editable_items(order)[0]
    sold_at = item.unit_price

    bigger = _corrected_canvas()
    bigger["objects"].append(
        {
            "type": "textbox",
            "text": "جامعة",
            "fontFamily": "Cairo",
            "fontSize": 40,
            "fill": "#ffffff",
            "left": 20,
            "top": 600,
        }
    )
    result = await admin_design.correct_design(
        db_session, order, item, canvas_json=bigger, actor="admin", note="added the university"
    )

    assert item.unit_price == sold_at, "the sale is frozen; the correction is not a re-sale"
    assert isinstance(result.price_delta, int)


# --- The rejection bug this task also fixed -------------------------------------------------


async def test_rejecting_an_unpaid_cash_order_does_not_mark_it_paid(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """`reject` hardcoded ``payment_confirmed``, written when bank transfer was the only route.

    T33 then let a cash order reach the proof unpaid, so a rejection stamped "payment confirmed" on
    an order whose money had not arrived and the admin queue showed a paid order that was not paid.
    """
    order = await _rejected_order(checkout_client, db_session, seed, method="cash_on_pickup")

    assert order.payment_status is PaymentStatus.pending
    assert order.status is OrderStatus.awaiting_payment, "it went back where it came from"
    # And it can still start the proof flow again, which is what makes the correction useful.
    assert OrderStatus.proof_sent in admin_orders._allowed_targets(order)


async def test_rejecting_a_paid_order_still_returns_it_to_payment_confirmed(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """The bank-transfer case is unchanged — the money really did arrive first."""
    order = await _rejected_order(checkout_client, db_session, seed, method="bank_transfer")
    assert order.payment_status is PaymentStatus.paid
    assert order.status is OrderStatus.payment_confirmed


# --- What the admin screen is given ---------------------------------------------------------


async def test_the_detail_carries_the_frozen_artwork_and_says_it_is_editable(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """The editor opens the frozen canvas, not the live `Design` the customer may have edited on."""
    from app.services import pricing

    order = await _rejected_order(checkout_client, db_session, seed)
    await db_session.flush()
    loaded = await admin_orders.load_order(db_session, order.order_number)
    detail = admin_orders.build_detail(
        loaded, locale="ar", currency=await pricing.resolve_currency(db_session)
    )

    assert detail.design_editable is True
    design = detail.items[0].design
    assert design is not None
    assert design.canvas_json == loaded.items[0].design_json["canvas_json"]
    assert design.method == "sublimation"
    assert design.revision_count == 0


async def test_a_standard_line_carries_no_editable_artwork(
    checkout_client: AsyncClient, db_session: AsyncSession, seed
) -> None:
    """A catalogue order has no design, so there is nothing to correct and no editor to offer."""
    from app.services import pricing

    from tests.test_checkout import _add_navy, _checkout_body

    headers = await _guest(checkout_client)
    await _add_navy(checkout_client, headers, seed.navy_variant_id, 1)
    resp = await checkout_client.post(
        "/checkout",
        json=_checkout_body(
            rate_id=seed.tripoli_flat_rate_id,
            city="Tripoli",
            region="Tripoli",
            grand_total=90_000,
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    loaded = await admin_orders.load_order(db_session, resp.json()["order_number"])
    detail = admin_orders.build_detail(
        loaded, locale="ar", currency=await pricing.resolve_currency(db_session)
    )

    assert detail.design_editable is False
    assert detail.items[0].design is None


# --- The route, as the admin screen calls it -------------------------------------------------


async def test_the_correction_route_saves_and_returns_the_corrected_order(
    checkout_client: AsyncClient, db_session: AsyncSession, seed, media_root
) -> None:
    """Every test above drives the service; this one drives the HTTP route the editor posts to.

    Found on the sixth manual pass: the correction **committed** and then the route answered 500,
    so staff saw an error on every save while revision rows piled up behind it. The service was
    right — the response was built from an order whose relationships the post-commit refresh had
    expired, which is a lazy load in an async context.
    """
    from tests.test_admin_orders import _login_admin

    order = await _rejected_order(checkout_client, db_session, seed)
    item_id = str(admin_design.editable_items(order)[0].id)
    headers = await _login_admin(db_session, checkout_client)

    resp = await checkout_client.post(
        f"/admin/orders/{order.order_number}/design-correction",
        json={
            "item_id": item_id,
            "canvas_json": _corrected_canvas(),
            "note": "fixed the year per WhatsApp",
        },
        headers=headers,
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    design = body["order"]["items"][0]["design"]
    assert design["canvas_json"]["objects"][0]["text"] == "خريج 2027"
    assert design["revision_count"] == 1
    # T39: what the panel reads to retire the rejection banner and offer the send button.
    assert design["last_corrected_at"] is not None
    assert body["order"]["design_editable"] is True
    assert body["order"]["events"][-1]["note"] == "fixed the year per WhatsApp"
