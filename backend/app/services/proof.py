"""The §8 proof gate — mint, send, approve, reject, remind (SPEC §8, §10, Rules 1/5).

T10 refuses to generate production files until ``Order.proof_approved_at`` is set. This module is
what sets it, and the only thing that can: §8 requires the customer to have "explicitly approved a
rendered proof", and approval "happens via a tokenised link requiring no login".

**The proof render is deliberately outside T10's gate.** The gate protects *production files* — the
artefacts that consume material. The proof is the gate's own **input**: gating it would deadlock the
pipeline (no proof → no approval → no proof). So :func:`send_proof` renders exactly one artefact,
the T9 customer proof, stores it as a ``ProductionFile(kind=proof)``, and touches no material.

**The token is a capability.** ``secrets.token_urlsafe(32)`` (the ``Design.share_token`` precedent),
unguessable, and the *only* credential the approval endpoints require. It is minted fresh on every
send — so a re-proof invalidates the previous link — and cleared on rejection, because a rejected
proof's link should stop working the moment it is rejected.

Every message the customer or the shop reads comes from the bilingual template registry (Rule 5);
nothing user-facing is written in this module.
"""

from __future__ import annotations

import secrets
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.storage import StorageBackend, get_storage
from app.models.order import Order, OrderEvent, OrderStatus, PaymentStatus
from app.models.production import ProductionFile, ProductionFileKind
from app.services.notifications import enqueue_notification
from app.services.notifications.base import NotificationChannelKind
from app.services.render.document import merge_pdfs
from app.services.render.settings import load_setting_values, to_float

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Byte length of the URL-safe token before base64 expansion (~43 chars, inside the VARCHAR(64)) —
# the same size as Design.share_token, and for the same reason: it is the whole credential.
_TOKEN_BYTES = 32

# How long a proof may sit unapproved before the §8 reminder fires. A Setting so the shop can tune
# the nag without a deploy (Rule 4); §8 names 24 hours as the default.
REMINDER_HOURS_SETTING = "notifications.proof_reminder_hours"
DEFAULT_REMINDER_HOURS = 24.0

# Notification templates (bodies live in the bilingual registry, Rule 5).
TEMPLATE_PROOF_SENT = "proof_sent"
TEMPLATE_PROOF_APPROVED = "proof_approved"
TEMPLATE_PROOF_REJECTED = "proof_rejected"
TEMPLATE_PROOF_REMINDER = "proof_reminder"


class ProofError(RuntimeError):
    """A proof operation failed; ``code`` is the machine error key (Rule 5)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ProofNotFound(ProofError):
    """No order holds this token — unknown, superseded, or already cleared.

    Deliberately the same answer for all three: the endpoint must not tell a caller whether a token
    ever existed, or the 404 becomes a token oracle.
    """

    def __init__(self) -> None:
        super().__init__("proof.not_found")


class ProofNotPending(ProofError):
    """The order is not awaiting approval (already decided, or never sent)."""

    def __init__(self) -> None:
        super().__init__("proof.not_pending")


class ProofRenderFailed(ProofError):
    """The proof could not be rendered — the order carries no configured design, or it is broken."""

    def __init__(self) -> None:
        super().__init__("proof.render_failed")


def proof_url(token: str, *, locale: str) -> str:
    """The §8 tokenised, no-login approval link the notification carries."""
    base = settings.public_web_base_url.rstrip("/")
    return f"{base}/{locale}/proof/{token}"


async def _render_and_store_proof(
    db: AsyncSession,
    order: Order,
    *,
    storage: StorageBackend | None = None,
    fonts_dir: str | Path | None = None,
) -> ProductionFile:
    """Render the T9 proof for the order's configured line and store it (§6 artefact, Rule 1)."""
    # Imported here so a standard order's transitions never pull in the render stack.
    from app.services import production

    item = next((item for item in order.items if item.design_id is not None), None)
    if item is None:
        raise ProofRenderFailed()

    backend = storage if storage is not None else get_storage()
    # **Every panel's proof, merged into one document** (T34). `_document_artefacts` renders one
    # proof per pressed panel, and this used to take the first and `break` — so the customer
    # approving a three-panel stole was shown one side of it, while T10 went on to manufacture all
    # three. The gate turned on a document that did not describe the goods.
    #
    # The class-order saving is kept and is now explicit rather than incidental: for a class order
    # `_item_artefacts` is a true generator that yields every document, then the master index, then
    # sixty graduates' manufacturing files — so stopping at the index means the §8 gate still never
    # renders a single cut file. (For an ordinary order `_single_unit_artefacts` returns a *list*
    # and interleaves manufacturing *before* each panel's documents, so nothing was ever saved
    # there; the old comment claiming "documents first" was true only of the class path.)
    proof_artefacts: list[production._Artefact] = []
    try:
        async for artefact in production._item_artefacts(
            db, order, item, storage=backend, fonts_dir=fonts_dir
        ):
            if artefact.kind == ProductionFileKind.proof:
                proof_artefacts.append(artefact)
            elif artefact.kind == ProductionFileKind.master_index and proof_artefacts:
                break
    except production.ProductionError as exc:
        raise ProofRenderFailed() from exc

    if not proof_artefacts:  # pragma: no cover - T9 always renders one
        raise ProofRenderFailed()

    # One row and one file, whatever the panel count: `api/proof._proof_row` serves the single most
    # recent proof, and the customer should be reading one document rather than choosing between
    # three links — which is the same failure as showing them one side.
    proof_artefact = replace(
        proof_artefacts[0],
        filename="proof.pdf",
        data=merge_pdfs([artefact.data for artefact in proof_artefacts]),
    )

    # Replace any previous proof for this item; the manufacturing artefacts are T10's business.
    previous = await db.execute(
        select(ProductionFile).where(
            ProductionFile.order_item_id == item.id,
            ProductionFile.kind == ProductionFileKind.proof,
        )
    )
    for row in previous.scalars().all():
        backend.delete(row.storage_key)
        await db.delete(row)
    await db.flush()

    key = f"production/{order.order_number}/proof/{proof_artefact.filename}"
    url = backend.save(key, proof_artefact.data, proof_artefact.content_type)
    row = ProductionFile(
        order_item_id=item.id,
        kind=ProductionFileKind.proof,
        color_hex=None,
        file_url=url,
        storage_key=key,
    )
    db.add(row)
    await db.flush()
    return row


async def send_proof(
    db: AsyncSession,
    order: Order,
    *,
    actor: str,
    storage: StorageBackend | None = None,
    fonts_dir: str | Path | None = None,
) -> ProductionFile:
    """Render + send the proof, minting a fresh token and moving the order to ``proof_sent`` (§8).

    A re-send mints a **new** token and clears any previous approval and reminder stamp: the
    customer must approve the proof they were last shown, not an earlier one.
    """
    proof_file = await _render_and_store_proof(db, order, storage=storage, fonts_dir=fonts_dir)

    order.proof_token = secrets.token_urlsafe(_TOKEN_BYTES)
    order.proof_sent_at = datetime.now(UTC)
    order.proof_approved_at = None
    order.proof_reminder_sent_at = None
    order.events.append(
        OrderEvent(from_status=order.status, to_status=OrderStatus.proof_sent, actor=actor)
    )
    order.status = OrderStatus.proof_sent

    enqueue_notification(
        channel=NotificationChannelKind.whatsapp,
        template=TEMPLATE_PROOF_SENT,
        recipient=order.customer_phone,
        context={
            "order_number": order.order_number,
            "customer_name": order.customer_name,
            "proof_url": proof_url(order.proof_token, locale=order.language),
        },
        locale=order.language,
    )
    return proof_file


async def load_by_token(db: AsyncSession, token: str) -> Order:
    """Resolve a proof token to its order, or raise :class:`ProofNotFound` (§8 capability)."""
    if not token:
        raise ProofNotFound()
    order = await db.scalar(
        select(Order)
        .where(Order.proof_token == token)
        .options(selectinload(Order.items), selectinload(Order.events))
    )
    if order is None:
        raise ProofNotFound()
    return order


async def approve(db: AsyncSession, token: str) -> Order:
    """The customer approves the proof — the one path that opens T10's gate (§8)."""
    order = await load_by_token(db, token)
    if order.status != OrderStatus.proof_sent:
        raise ProofNotPending()

    order.proof_approved_at = datetime.now(UTC)
    order.events.append(
        OrderEvent(
            from_status=order.status,
            to_status=OrderStatus.proof_approved,
            actor="customer",
        )
    )
    order.status = OrderStatus.proof_approved

    enqueue_notification(
        channel=NotificationChannelKind.whatsapp,
        template=TEMPLATE_PROOF_APPROVED,
        recipient=order.customer_phone,
        context={"order_number": order.order_number, "customer_name": order.customer_name},
        locale=order.language,
    )
    return order


async def record_staff_approval(db: AsyncSession, order: Order, *, actor: str, note: str) -> Order:
    """Record an approval the customer gave **out of band** — on WhatsApp, by phone, in person.

    **Why this exists, and why it is not simply :func:`approve` with a different caller.** The
    tokenised link is the approval this system was designed around, and it is the better one: the
    customer's own click is unforgeable and is what the §15 Phase-4 gate is *for*. But §10 names
    WhatsApp as the shop's primary channel, and a graduation-stole customer who confirms "yes, print
    it" in a chat — or over the counter — has genuinely approved. Before this, that order could not
    move: ``proof_approved`` was reachable only through the token, so an order whose customer would
    not click a link sat at ``proof_sent`` with **no path to production at all**.

    **The gate is opened, the distinction is kept.** ``actor`` is the staff member's own id, never
    ``"customer"``, and ``note`` is **mandatory** — it records *how* the customer approved. So the
    §8 audit log answers "who attested this, and on what basis" months later, which is exactly the
    question a dispute over pressed material asks. A self-certifiable gate with no attestation would
    be a weaker gate; this is a gate with a signature on it.

    Raises :class:`ProofNotPending` unless the order is sitting at ``proof_sent`` — the same
    precondition the customer's path has, so a staff approval cannot skip the proof being sent.
    """
    if order.status != OrderStatus.proof_sent:
        raise ProofNotPending()

    order.proof_approved_at = datetime.now(UTC)
    order.events.append(
        OrderEvent(
            from_status=order.status,
            to_status=OrderStatus.proof_approved,
            actor=actor,
            note=note,
        )
    )
    order.status = OrderStatus.proof_approved

    # The customer is told either way: they approved, so a confirmation is expected, and it is also
    # the thing that surfaces a staff approval the customer did not actually give.
    enqueue_notification(
        channel=NotificationChannelKind.whatsapp,
        template=TEMPLATE_PROOF_APPROVED,
        recipient=order.customer_phone,
        context={"order_number": order.order_number, "customer_name": order.customer_name},
        locale=order.language,
    )
    return order


def _pre_proof_status(order: Order) -> OrderStatus:
    """The status a rejected proof returns the order to (§8, T37).

    **Not always ``payment_confirmed``.** That was hardcoded when bank transfer was the only way to
    reach the proof at all, and T33 then let a cash order start the proof flow *unpaid* — so a
    rejection stamped `payment_confirmed` on an order whose money had not arrived, and the admin
    screen showed a paid order that was not paid. The order goes back where it actually came from:
    an unpaid cash order to ``awaiting_payment``, everything else to ``payment_confirmed``.
    """
    from app.services import admin_orders

    if admin_orders.pays_on_handover(order) and order.payment_status is PaymentStatus.pending:
        return OrderStatus.awaiting_payment
    return OrderStatus.payment_confirmed


async def reject(db: AsyncSession, token: str, *, note: str | None = None) -> Order:
    """The customer rejects the proof: back to a pre-proof state, and the link dies (Q9).

    The order returns to its pre-proof status (:func:`_pre_proof_status`) so staff can correct the
    design and re-send; the token is cleared, so the rejected proof's link cannot be used again.

    **Re-sending alone is not a fix**, which is what T37 exists to say: the proof renders from the
    frozen ``OrderItem.design_json``, so a re-send without a correction produces a byte-identical
    document and the customer rejects it again. `services/admin_design.correct_design` is the other
    half of this path.
    """
    order = await load_by_token(db, token)
    if order.status != OrderStatus.proof_sent:
        raise ProofNotPending()

    to_status = _pre_proof_status(order)
    order.events.append(
        OrderEvent(
            from_status=order.status,
            to_status=to_status,
            actor="customer",
            note=note,
        )
    )
    order.status = to_status
    order.proof_token = None
    order.proof_approved_at = None
    order.proof_reminder_sent_at = None

    enqueue_notification(
        channel=NotificationChannelKind.whatsapp,
        template=TEMPLATE_PROOF_REJECTED,
        recipient=order.customer_phone,
        context={
            "order_number": order.order_number,
            "customer_name": order.customer_name,
            "note": note or "",
        },
        locale=order.language,
    )
    return order


async def _reminder_hours(db: AsyncSession) -> float:
    values = await load_setting_values(db, (REMINDER_HOURS_SETTING,))
    return to_float(values.get(REMINDER_HOURS_SETTING), DEFAULT_REMINDER_HOURS)


async def due_reminders(db: AsyncSession, *, now: datetime | None = None) -> list[Order]:
    """Orders whose proof has sat unapproved past the configured window and not been chased yet."""
    hours = await _reminder_hours(db)
    cutoff = (now or datetime.now(UTC)) - timedelta(hours=hours)
    rows = await db.execute(
        select(Order).where(
            Order.status == OrderStatus.proof_sent,
            Order.proof_approved_at.is_(None),
            Order.proof_reminder_sent_at.is_(None),
            Order.proof_sent_at.is_not(None),
            Order.proof_sent_at < cutoff,
        )
    )
    return list(rows.scalars().all())


async def send_due_reminders(db: AsyncSession, *, now: datetime | None = None) -> int:
    """Fire the §8 unapproved-proof reminder once per proof; returns how many went out.

    Stamping ``proof_reminder_sent_at`` is what makes the sweep idempotent — the scheduler runs
    hourly, and §8 asks for a reminder, not a drip.
    """
    orders = await due_reminders(db, now=now)
    for order in orders:
        if not order.proof_token:  # defensive: a proof_sent order always has one
            continue
        enqueue_notification(
            channel=NotificationChannelKind.whatsapp,
            template=TEMPLATE_PROOF_REMINDER,
            recipient=order.customer_phone,
            context={
                "order_number": order.order_number,
                "customer_name": order.customer_name,
                "proof_url": proof_url(order.proof_token, locale=order.language),
            },
            locale=order.language,
        )
        order.proof_reminder_sent_at = now or datetime.now(UTC)
    await db.flush()
    return len(orders)
