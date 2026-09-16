"""Staff correction of the artwork on a **placed** order (SPEC §8, §11; T37).

**The dead end this exists to end.** A customer who rejects a proof sends the order back to a
pre-proof state, where the only action §8 offers is "send the proof again". But the proof renders
from ``OrderItem.design_json``, frozen at checkout, and until this module **nothing in the codebase
wrote that column after the order was placed** — so re-sending produced a byte-identical proof of
the design the customer had just rejected. The shop could loop forever, and every rejection was
effectively an order lost. (Found by the product owner, 2026-09-13, on the fifth manual pass; the
shape is T31–T34's exactly — each piece worked, nothing walked the path.)

**What may change, and what may not.** Exactly one thing is editable: the artwork,
``design_json["canvas_json"]``. The stole, the print method, the frozen panel geometry, the
personalisation units, the quantity and the price are **not** — they are what was sold. The shop is
correcting a design, not re-selling an order; a change to any of the rest is a different sale, and
the honest route for that is cancel and re-order. This boundary is what keeps the correction from
becoming an unaudited price edit on a paid order.

**The price does not move, and the shop is told what it would have been.** An artwork edit can move
three of §4's terms — the printed area, the vinyl press passes and the font licensing — and
:func:`recompute_delta` reports that number, but the order keeps the price it was sold at. Freezing
it is consistent with every other snapshot on a placed order (§3), and re-pricing an order the
customer has already paid for, without them seeing it, would be the worse failure by far. The delta
is written into the audit note, so a correction that quietly enlarged the job is visible afterwards
rather than merely absorbed.

**Measured against the frozen geometry, not the live style.** Object coordinates are absolute canvas
millimetres, so validating a correction against the stole's *current* style would move the goalposts
under an order already paid for — the same reason the renderer reads
``stole_layout.layout_from_frozen``. Everything else is re-validated live (Rule 3): a font that has
since left the catalogue, a vinyl colour now out of stock, and a mark that has been retired all
refuse the correction with their own specific ``design.*`` code.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import ColumnElement, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.configurator import PrintMethod
from app.models.order import (
    Order,
    OrderEvent,
    OrderItem,
    OrderItemDesignRevision,
    OrderStatus,
)
from app.services import design_validation, pricing, stole_layout

#: The statuses in which a design may still be corrected: everything before the §8 gate opens.
#: ``proof_approved`` and beyond are excluded on purpose — past the gate the customer has approved a
#: specific document and material may already be committed, so an edit there would break the one
#: promise the gate exists to make. A correction after approval is a cancellation, not an edit.
EDITABLE_STATUSES: frozenset[OrderStatus] = frozenset(
    {OrderStatus.awaiting_payment, OrderStatus.payment_confirmed, OrderStatus.proof_sent}
)


class DesignNotEditable(Exception):
    """This order's design may no longer be corrected (§8 — the proof gate has opened)."""


class ItemNotConfigured(Exception):
    """The named line carries no configured design, so it has no artwork to correct."""


class NoteRequired(Exception):
    """A correction must say why (§8 audit) — an unexplained edit is indefensible later."""


@dataclass(frozen=True)
class CorrectionResult:
    """What a correction did, and what it would have cost if the order were being sold today."""

    item: OrderItem
    #: The line's frozen unit price, unchanged by this correction.
    unit_price: int
    #: What the three artwork-sensitive §4 terms would add up to now, minus what they were frozen
    #: at. Positive means the shop is absorbing a larger job than it sold; zero is the ordinary
    #: case for a text fix. Reported, never applied.
    price_delta: int
    #: The proof link that was invalidated by this edit, if one was live.
    invalidated_proof: bool


def is_editable(order: Order) -> bool:
    """Whether this order's artwork may still be corrected (§8).

    Both halves are required and they are not the same question: the status says where §8 thinks
    the order is, and ``proof_approved_at`` says whether a customer has ever approved a document
    for it. An order re-sent after an approval would satisfy the first and must still fail here.
    """
    return (
        order.status in EDITABLE_STATUSES
        and order.proof_approved_at is None
        and any(item.design_id is not None for item in order.items)
    )


def editable_items(order: Order) -> list[OrderItem]:
    """The configured lines a correction may touch — the ones with artwork to correct."""
    return [item for item in order.items if item.design_id is not None]


# --- "Nobody has designed this yet" (T44) -----------------------------------
#
# **What the flag means.** A guided order (T43) arrives with artwork the *server* laid out from the
# customer's answers — a real design, priced and manufacturable, but a draft no human has looked at.
# Every other order arrives with artwork its customer drew. §11's queue showed them identically, so
# the one kind that is waiting on the shop was invisible in it, and the customer's own words sat in
# `design_json["brief"]` with no reader.
#
# **Why it is derived and not a column.** The fact the flag is about — *has a person touched this
# artwork* — is already recorded, by the presence of an `OrderItemDesignRevision` row. A
# `needs_design` column would be a second copy of that with nothing keeping the two in step, and a
# staff button to clear it would be a third. This is the `_entered_production_on` argument again:
# the log already records exactly this.
#
# **Where it ends.** :func:`is_editable` is the pre-gate half, unchanged and not re-derived — past
# ``proof_approved`` the customer has signed off on a specific document, so whether anyone adjusted
# it first is a settled question rather than an outstanding one. A customer who *rejects* an
# untouched draft flips the flag back on, which is right: nobody has designed it yet, and now the
# shop knows that is what the rejection is about.


def _is_unworked_guided_item(item: OrderItem) -> bool:
    """A line laid out from a brief that no correction has touched since (T44).

    Reads the **frozen** ``design_json["brief"]`` rather than the live ``Design.brief`` (Rule 3):
    the customer may go on editing their design row after checkout, and what this order is waiting
    for is work on what it froze.
    """
    return bool((item.design_json or {}).get("brief")) and not item.design_revisions


def needs_design(order: Order) -> bool:
    """Whether this order is waiting on the shop to finish artwork it generated (T44).

    The twin of :func:`needs_design_clause` — see the note there, because the two must agree.
    """
    return is_editable(order) and any(_is_unworked_guided_item(item) for item in order.items)


def needs_design_clause() -> ColumnElement[bool]:
    """:func:`needs_design` as SQL, for §11's queue filter.

    **One rule with two spellings, and that is a cost worth naming.** The queue badge is computed in
    Python off loaded rows and the filter has to run in the database over rows it has not loaded, so
    the predicate exists twice. They are kept in one module, next to each other, and
    ``test_admin_orders`` asserts the filtered set is exactly the badged set — that test is the only
    thing holding them together, so it is not an optional one.

    ``design_json["brief"]`` yields SQL ``NULL`` both for a line with no design at all and for a
    design drawn in the editor, so ``IS NOT NULL`` is the same question ``.get("brief")`` asks. The
    status and approval terms are :data:`EDITABLE_STATUSES` and ``proof_approved_at`` spelled out —
    :func:`is_editable`'s third term (the order carries a design) is implied by having a brief.
    """
    return and_(
        Order.status.in_(EDITABLE_STATUSES),
        Order.proof_approved_at.is_(None),
        Order.items.any(
            and_(
                OrderItem.design_json["brief"].is_not(None),
                ~OrderItem.design_revisions.any(),
            )
        ),
    )


def _component(breakdown: dict, code: str) -> int:
    """One §4 term out of a frozen ``price_breakdown``; absent means it was zero and omitted."""
    for component in breakdown.get("components") or []:
        if component.get("code") == code:
            return int(component.get("amount") or 0)
    return 0


async def recompute_delta(
    db: AsyncSession, item: OrderItem, validated: design_validation.ValidatedDesign
) -> int:
    """What the corrected artwork would move §4's unit price by, if the order were being sold now.

    Only the three terms an **artwork** edit can reach are compared — the printed area, the vinyl
    press passes and the font licensing. The others (base, quantity tier, method surcharge,
    personalisation) are invariant under an edit that may not change the garment, the method or the
    roster, so recomputing them would mean re-deriving values that cannot have moved, and would drag
    the cart's owner context into a staff action that has none.
    """
    area_rate = await pricing._printed_area_rate(db)
    new_area = pricing._round_half_even(Decimal(str(validated.printed_area_mm2)) * area_rate)

    breakdown = item.price_breakdown or {}
    old = (
        _component(breakdown, pricing.COMPONENT_PRINTED_AREA)
        + _component(breakdown, pricing.COMPONENT_PRESS_PASS)
        + _component(breakdown, pricing.COMPONENT_FONT_LICENSING)
    )
    new = new_area + sum(validated.press_pass_prices) + sum(validated.font_licensing_fees)
    return new - old


async def correct_design(
    db: AsyncSession,
    order: Order,
    item: OrderItem,
    *,
    canvas_json: dict,
    actor: str,
    note: str,
) -> CorrectionResult:
    """Replace one line's artwork on a placed order, audited (§8, §11).

    Raises :class:`DesignNotEditable` past the §8 gate, :class:`ItemNotConfigured` for a line with
    no design, :class:`NoteRequired` for a correction with no reason, and the validator's own
    specific ``design.*`` :class:`~app.services.design_validation.DesignValidationError` for artwork
    that cannot be manufactured — the same codes a customer's own save gets, because it is the same
    check against the same rows.

    **A live proof is killed by this.** If the order is sitting at ``proof_sent`` the customer is
    looking at a link to the *old* artwork, and leaving it live would let them approve a document
    the shop has already replaced — §8's gate turning on the wrong page again, which is T34 in
    another costume. The token is cleared and the order falls back to its pre-proof status, so the
    shop must deliberately send the corrected proof rather than the customer silently approving a
    stale one.
    """
    if not is_editable(order):
        raise DesignNotEditable(order.order_number)
    if item.design_id is None or not item.design_json:
        raise ItemNotConfigured(str(item.id))
    if not note.strip():
        raise NoteRequired(order.order_number)

    frozen = item.design_json
    # Re-validated against the **frozen** panels (see the module docstring) but live everything
    # else, so a font or colour that has left the catalogue since the sale refuses the correction.
    validated = await design_validation.validate_design(
        db,
        stole_base_id=int(frozen["stole_base_id"]),
        method=PrintMethod(frozen["method"]),
        canvas_json=canvas_json,
        layout=stole_layout.layout_from_frozen(frozen),
    )
    delta = await recompute_delta(db, item, validated)

    # The audit half: what it said before, who changed it, and why (T37's revision table).
    db.add(
        OrderItemDesignRevision(
            order_item_id=item.id,
            canvas_json=copy.deepcopy(frozen.get("canvas_json") or {}),
            actor=actor,
            note=note.strip(),
        )
    )

    # JSONB is mutable-unaware in SQLAlchemy unless the whole value is reassigned, so the snapshot
    # is rebuilt rather than mutated in place — the same reason checkout deep-copies into it.
    item.design_json = {**frozen, "canvas_json": copy.deepcopy(canvas_json)}

    invalidated = order.status is OrderStatus.proof_sent
    if invalidated:
        order.proof_token = None
        order.proof_sent_at = None
        order.proof_reminder_sent_at = None

    # A correction moves no status — it changes what the order *is*, not where it is — so
    # `from_status` and `to_status` are the same, exactly as `record_cash_payment` does it. When a
    # live proof was killed the order does fall back, and that is a real edge the log must show.
    to_status = order.status
    if invalidated:
        to_status = (
            OrderStatus.awaiting_payment
            if order.payment_status is not None and _unpaid_cash(order)
            else OrderStatus.payment_confirmed
        )
    order.events.append(
        OrderEvent(
            from_status=order.status,
            to_status=to_status,
            actor=actor,
            note=_audit_note(note.strip(), delta),
        )
    )
    order.status = to_status

    return CorrectionResult(
        item=item,
        unit_price=item.unit_price,
        price_delta=delta,
        invalidated_proof=invalidated,
    )


def _unpaid_cash(order: Order) -> bool:
    """Whether this order's money is still to come at handover (§10, T33)."""
    from app.models.order import PaymentStatus
    from app.services import admin_orders

    return admin_orders.pays_on_handover(order) and order.payment_status is PaymentStatus.pending


def _audit_note(note: str, delta: int) -> str:
    """The staff reason, with the absorbed price difference appended when there is one.

    Recorded in the note rather than in a column because it is a fact *about this correction*, not
    a property of the order: the order's price did not change, and a column saying otherwise would
    invite someone to sum them later as if it had.
    """
    if delta == 0:
        return note
    return f"{note} [design corrected; repriced today would be {delta:+d}, not charged]"
