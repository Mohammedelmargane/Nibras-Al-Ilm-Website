"""Admin order management service — the staff write surface over orders (SPEC §8, §10, §11).

The admin counterpart to the T9 customer read: a filterable queue, a full detail view (including
§11's personalisation table — every graduate on a class line with the folder their artefacts are
filed under, and §9's artwork block on an upload line), verifying a bank-transfer payment (§10),
and driving the §8 status machine.
Web-agnostic — the router owns HTTP, maps these domain errors to ``{"code": …}`` and commits once.
Nothing here recomputes money; the queue/detail read the **frozen** totals + itemised breakdown
already on the order (Rule 2).

Two data-driven tables encode the policy (Rule 4):

* :data:`_STANDARD_TRANSITIONS` — the legal §8 edges for a **standard** order (Q3). All Phase-2
  orders are standard; configured/upload compositions add the dormant proof/production edges in
  Phase 3/4, which is why :func:`_allowed_targets` takes the whole order (composition-awareness has
  a home). ``payment_confirmed`` is deliberately **not** a generic-transition target — it is reached
  only through :func:`verify_payment`, so an order's status can't claim "payment confirmed" without
  the payment actually being verified.
* :data:`_STATUS_TEMPLATES` — the customer-visible transitions and the T7 notification template each
  fires (§8 "notifications on every customer-visible transition"). Bodies live in the backend
  template registry (Rule 5), not here.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import whatsapp
from app.core.storage import reissue_url
from app.models.asset import UploadedAsset
from app.models.configurator import PrintMethod
from app.models.order import (
    Order,
    OrderEvent,
    OrderItem,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
)
from app.models.user import UserRole
from app.schemas.admin_order import (
    AdminOrderArtworkOut,
    AdminOrderBriefOut,
    AdminOrderBriefSideOut,
    AdminOrderDesignOut,
    AdminOrderDetailOut,
    AdminOrderItemOut,
    AdminOrderListItem,
    AdminPaymentOut,
    AdminPersonalizationOut,
    AdminUnitOut,
)
from app.schemas.order import OrderArtworkOut, OrderEventOut
from app.schemas.pricing import CurrencyOut
from app.services import admin_design, preflight, production, reports, virusscan
from app.services import proof as proof_service
from app.services.notifications import NotificationChannelKind, enqueue_notification
from app.services.orders import _item_detail
from app.services.payments import PaymentContext, get_payment_provider
from app.services.render.settings import load_setting_values

# Legal §8 transitions for a standard order (Q3). Keyed by current status → the set of allowed
# targets. Terminal states map to the empty set. `payment_confirmed` is reached via verify_payment
# only (payment integrity), so it is never a generic-transition target.
_STANDARD_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.awaiting_payment: frozenset({OrderStatus.cancelled}),
    OrderStatus.payment_confirmed: frozenset(
        {
            OrderStatus.ready_for_pickup,
            OrderStatus.shipped,
            OrderStatus.cancelled,
            OrderStatus.refunded,
        }
    ),
    OrderStatus.ready_for_pickup: frozenset(
        {OrderStatus.completed, OrderStatus.cancelled, OrderStatus.refunded}
    ),
    OrderStatus.shipped: frozenset({OrderStatus.completed, OrderStatus.refunded}),
    OrderStatus.completed: frozenset({OrderStatus.refunded}),
    OrderStatus.cancelled: frozenset(),
    OrderStatus.refunded: frozenset(),
}

# The §8 graph for a **configured** order (Phase-4 T11): the proof/production edges the standard
# graph skips. Two states are deliberately absent as generic targets: * `payment_confirmed` —
# reached only through `verify_payment` (the Phase-2 rule, unchanged); * `proof_approved` — set
# **only** by the customer's tokenised approval (`services/proof.approve`), never by staff, or the
# §8 hard gate would be a formality staff could click past. `proof_sent → payment_confirmed` is the
# re-proof/withdraw edge (a rejection takes the same path, via `services/proof.reject`).
_CONFIGURED_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.awaiting_payment: frozenset({OrderStatus.cancelled}),
    OrderStatus.payment_confirmed: frozenset(
        {OrderStatus.proof_sent, OrderStatus.cancelled, OrderStatus.refunded}
    ),
    OrderStatus.proof_sent: frozenset({OrderStatus.payment_confirmed, OrderStatus.cancelled}),
    OrderStatus.proof_approved: frozenset({OrderStatus.in_production, OrderStatus.cancelled}),
    OrderStatus.in_production: frozenset({OrderStatus.quality_check, OrderStatus.cancelled}),
    OrderStatus.quality_check: frozenset(
        {OrderStatus.ready_for_pickup, OrderStatus.shipped, OrderStatus.cancelled}
    ),
    OrderStatus.ready_for_pickup: frozenset(
        {OrderStatus.completed, OrderStatus.cancelled, OrderStatus.refunded}
    ),
    OrderStatus.shipped: frozenset({OrderStatus.completed, OrderStatus.refunded}),
    OrderStatus.completed: frozenset({OrderStatus.refunded}),
    OrderStatus.cancelled: frozenset(),
    OrderStatus.refunded: frozenset(),
}

# Customer-visible transitions → the T7 notification template fired on entry (§8/§10/Q4).
_STATUS_TEMPLATES: dict[OrderStatus, str] = {
    OrderStatus.payment_confirmed: "payment_confirmed",
    OrderStatus.ready_for_pickup: "order_ready_for_pickup",
    OrderStatus.shipped: "order_shipped",
    OrderStatus.completed: "order_completed",
    OrderStatus.cancelled: "order_cancelled",
    OrderStatus.refunded: "order_refunded",
}


class AdminOrderError(Exception):
    """Base class for admin-order domain errors."""


class OrderNotFound(AdminOrderError):
    """No order with the given number (admins may know existence — a real 404, not anti-enum)."""


class IllegalTransition(AdminOrderError):
    """The requested status transition is not legal from the order's current state (§8)."""


class CancellationNoteRequired(AdminOrderError):
    """A cancellation was requested without the mandatory note (§11)."""


class WaybillNotShippable(AdminOrderError):
    """A waybill number was supplied on a transition that is not ``shipped`` (§10).

    Refused rather than ignored: a number the operator typed and the order did not keep is worse
    than an error, because nothing on the screen afterwards says it was dropped.
    """


class PaymentNotVerifiable(AdminOrderError):
    """The order has no payment awaiting verification (not a bank-transfer pending-admin state)."""


class ArtworkNotScanned(AdminOrderError):
    """§9's staff-access gate: artwork on this order has not cleared the virus scan (T4).

    Carries ``services/virusscan``'s own code, so this refusal and the production-render one read as
    the same condition to a staff member, because they are.
    """

    code = virusscan.VIRUS_SCAN_PENDING


class ArtworkInfected(AdminOrderError):
    """§9's staff-access gate: artwork on this order was found infected and is quarantined (T4)."""

    code = virusscan.VIRUS_SCAN_INFECTED


class ArtworkNotFound(AdminOrderError):
    """This order names no such artwork, or the object behind it is gone (phase-7 T7).

    One error for four situations on purpose — the order has no upload line, the id belongs to
    *another* order, the ``UploadedAsset`` row has been swept, or the bytes are unreadable — because
    they are one answer to staff: *this file is not there*. The ``production_files`` download says
    the same thing the same way, and for the same reason: a staff member does not need to be told
    which of the four it was, and a distinguishing answer would let a guessed id confirm that some
    other order owns it.
    """


async def load_order(db: AsyncSession, order_number: str) -> Order | None:
    """Load an order by number with items, the ordered event timeline, and the payment sidecar.

    ``design_revisions`` rides along because :func:`build_detail` counts them (T37) and a lazy load
    there would be IO in an async context — the `MissingGreenlet` this codebase has met before.
    """
    return await db.scalar(
        select(Order)
        .where(Order.order_number == order_number)
        .options(
            selectinload(Order.items).selectinload(OrderItem.design_revisions),
            selectinload(Order.events),
            selectinload(Order.payment),
        )
    )


def _has_print_method(method: PrintMethod) -> ColumnElement[bool]:
    """Orders carrying at least one configured line frozen for ``method`` (§11 Q16).

    Print method is not a column: checkout freezes it per line into ``OrderItem.design_json``, which
    is the *same* field ``services/production._render_item`` renders from — so the operator's filter
    and the renderer can never disagree about what a job is. A standard catalogue line has
    ``design_json = NULL``, so the JSON path yields NULL and the row is excluded, which is right: it
    is not a print job at all. An EXISTS over the relationship, not a join, so an order with two
    vinyl lines is still one queue row.
    """
    return Order.items.any(OrderItem.design_json["method"].astext == method.value)


def _entered_production_on(start: datetime, end: datetime) -> ColumnElement[bool]:
    """Orders whose §8 ``in_production`` transition happened inside ``[start, end)``.

    §11's *"production-day view"*, read as the shop floor reads it: **the jobs that went onto the
    bench that day**, not the orders that happened to be placed that day. The two diverge as soon
    as anything takes more than an afternoon — an order taken Monday and pressed Thursday belongs
    to Thursday's sheet — and it is the press schedule this screen exists to serve.

    Derived from the ``OrderEvent`` audit log rather than a column, because the log already records
    exactly this and a denormalised ``production_started_at`` would be a second copy of a fact with
    nothing keeping the two in step. An order that never reached production has no such row and so
    appears on no day, which is correct.
    """
    return Order.id.in_(
        select(OrderEvent.order_id).where(
            OrderEvent.to_status == OrderStatus.in_production,
            OrderEvent.created_at >= start,
            OrderEvent.created_at < end,
        )
    )


async def list_orders(
    db: AsyncSession,
    *,
    status: OrderStatus | None = None,
    payment_method: PaymentMethod | None = None,
    print_method: PrintMethod | None = None,
    production_day: date | None = None,
    needs_design: bool | None = None,
) -> tuple[Sequence[Order], dict[str, int]]:
    """Return the filtered queue plus per-status counts for the grouped view (§11).

    ``payment_method``, ``print_method`` and ``production_day`` (if given) narrow both the list and
    the counts; ``status`` narrows only the list, so the counts show the full status breakdown
    within the chosen filters. ``print_method`` is §11's "filterable by method (so the vinyl
    operator sees only vinyl jobs)" and ``production_day`` its "production-day view" — the two
    compose, which is the pairing §11 names in one sentence: today's vinyl jobs.

    The day is a **calendar day in the shop's own timezone** (``reports.timezone``, D30), resolved
    to a half-open UTC range — a Libyan evening's work files under the day the shop worked it, not
    the UTC day that had already started.

    ``needs_design`` is the designer's worklist (T44): the orders still waiting on the shop to
    finish artwork it generated from a customer's answers. It narrows list and counts like the two
    above, and composes with them — today's vinyl jobs that still need drawing is one query. The
    predicate is ``admin_design.needs_design_clause``, the SQL twin of the badge's own rule; the two
    must agree and ``test_admin_orders`` is what makes sure they do.
    """
    filters = []
    if payment_method is not None:
        filters.append(Order.payment_method == payment_method)
    if print_method is not None:
        filters.append(_has_print_method(print_method))
    if production_day is not None:
        zone, _ = await reports.shop_timezone(db)
        filters.append(_entered_production_on(*reports.day_bounds(production_day, zone)))
    if needs_design is not None:
        clause = admin_design.needs_design_clause()
        filters.append(clause if needs_design else ~clause)

    counts_stmt = select(Order.status, func.count()).where(*filters).group_by(Order.status)
    counts_by_status = {s.value: n for s, n in (await db.execute(counts_stmt)).all()}

    list_stmt = (
        select(Order)
        .where(*filters)
        .options(
            # `design_revisions` rides along for the same reason `load_order` carries it: the queue
            # row's `needs_design` reads that collection, and an unloaded relationship here would be
            # IO in an async context — the `MissingGreenlet` this codebase has met twice (T38, T43).
            selectinload(Order.items).selectinload(OrderItem.design_revisions),
            selectinload(Order.events),
        )
        .order_by(Order.created_at.desc())
    )
    if status is not None:
        list_stmt = list_stmt.where(Order.status == status)
    orders = (await db.scalars(list_stmt)).all()
    return orders, counts_by_status


def _print_methods(order: Order) -> list[str]:
    """The distinct print methods this order needs, read off the frozen per-line snapshots (Q16).

    Sorted so the queue row is stable between reads, and empty for a standard order. Read, never
    recomputed and never looked up from the live stole (Rule 3) — the snapshot is what the shop
    will manufacture.
    """
    return sorted(
        {
            str(method)
            for item in order.items
            if (method := (item.design_json or {}).get("method")) is not None
        }
    )


def _list_item(order: Order) -> AdminOrderListItem:
    return AdminOrderListItem(
        order_number=order.order_number,
        status=order.status.value,
        payment_status=order.payment_status.value,
        payment_method=order.payment_method.value,
        customer_name=order.customer_name,
        grand_total=order.grand_total,
        created_at=order.created_at,
        print_methods=_print_methods(order),
        is_rush=order.is_rush,
        needs_design=admin_design.needs_design(order),
    )


def build_queue_items(orders: Sequence[Order]) -> list[AdminOrderListItem]:
    """Map loaded orders to the lean queue rows (§11)."""
    return [_list_item(order) for order in orders]


def _payment_out(order: Order) -> AdminPaymentOut | None:
    payment = order.payment
    if payment is None:
        return None
    return AdminPaymentOut(
        method=payment.method.value,
        status=order.payment_status.value,
        amount=payment.amount,
        receipt_url=reissue_url(payment.receipt_url),
        provider_reference=payment.provider_reference,
        verified_by=payment.verified_by,
        verified_at=payment.verified_at,
    )


# --- §9 artwork on a staff order line (phase-7 T7) ----------------------------------------------


async def artwork_scan_states(db: AsyncSession, order: Order) -> dict[uuid.UUID, str]:
    """The **live** virus-scan status of every §9 artwork this order's lines name (T4, T7).

    The one thing on the staff artwork block that is not read off the frozen snapshot, and it is
    read separately rather than through a relationship because ``OrderItem.uploaded_asset_id``
    carries no FK by design (T5: an order is a record of what was bought and outlives every row it
    names). An id the table no longer has is simply absent from the mapping, which the block reports
    as ``None`` rather than inventing a status for.

    Kept out of :func:`build_detail` so that stays synchronous over an already-loaded graph.
    """
    ids = {item.uploaded_asset_id for item in order.items if item.uploaded_asset_id is not None}
    if not ids:
        return {}
    rows = await db.execute(
        select(UploadedAsset.id, UploadedAsset.virus_scan_status).where(UploadedAsset.id.in_(ids))
    )
    return {asset_id: state.value for asset_id, state in rows.all()}


def _thumbnail(snapshot: object) -> dict:
    """The §9 preview record inside a frozen artwork snapshot, or an empty dict.

    Walked defensively at every hop: this is a JSONB column written by a task that may have shipped
    a different shape, and a staff panel is not the place to raise on one.
    """
    record = snapshot.get("preflight") if isinstance(snapshot, dict) else None
    thumbnail = record.get("thumbnail") if isinstance(record, dict) else None
    return thumbnail if isinstance(thumbnail, dict) else {}


def preview_key(item: OrderItem) -> str | None:
    """Where this line's §9 preview PNG is stored, or ``None`` if it has none (T3's D11).

    Read off the **frozen** snapshot, not the live asset row, which is what lets the preview keep
    answering after the row is swept — and is the same Rule-3 reason the rest of the block is
    frozen. A PDF or an EPS has no preview at all: T3 declined to take Ghostscript or poppler as a
    dependency, and records ``status: unavailable`` with its reason instead.
    """
    thumbnail = _thumbnail(item.artwork_snapshot)
    if thumbnail.get("status") != preflight.THUMBNAIL_STORED:
        return None
    key = thumbnail.get("storage_key")
    return key if isinstance(key, str) and key else None


def _admin_artwork(
    base: OrderArtworkOut, item: OrderItem, *, scan_states: Mapping[uuid.UUID, str]
) -> AdminOrderArtworkOut:
    """The customer's §9 block widened for the shop — see :class:`AdminOrderArtworkOut`.

    Built **on top of** the customer's block (``services.orders._artwork_detail``) rather than
    beside it, so there stays exactly one reader of ``OrderItem.artwork_snapshot`` and the staff
    panel can never describe a different report than the customer's tracking page does.
    """
    snapshot = item.artwork_snapshot if isinstance(item.artwork_snapshot, dict) else {}
    record = snapshot.get("preflight")
    label = record.get("label", "") if isinstance(record, dict) else ""
    asset_id = item.uploaded_asset_id
    return AdminOrderArtworkOut(
        **base.model_dump(),
        asset_id=str(asset_id) if asset_id is not None else None,
        label=label if isinstance(label, str) else "",
        size_bytes=snapshot.get("size_bytes") or 0,
        virus_scan_status=scan_states.get(asset_id) if asset_id is not None else None,
        preview_available=preview_key(item) is not None,
    )


def find_artwork_item(order: Order, asset_id: uuid.UUID) -> OrderItem:
    """The line of **this order** that names ``asset_id``, or raise :class:`ArtworkNotFound`.

    Resolved within the named order rather than by id alone — the ``production_files`` precedent —
    so a guessed id cannot reach across to another order's artwork, and a mismatch answers exactly
    what a missing one does.
    """
    item = next((row for row in order.items if row.uploaded_asset_id == asset_id), None)
    if item is None:
        raise ArtworkNotFound(str(asset_id))
    return item


async def load_downloadable_artwork(
    db: AsyncSession, order: Order, asset_id: uuid.UUID
) -> UploadedAsset:
    """The live artwork row for one of this order's lines, **only if staff may open it** (§9).

    §9's last sentence — *"run a virus scan (ClamAV) before the file is accessible to staff"* — and
    the seam :func:`app.services.virusscan.assert_clean` was written for. ``assert_clean`` refuses
    ``pending`` as well as ``infected``, which is the whole point: a box with no scanner configured
    leaves every asset ``pending`` and therefore serves nothing, rather than serving unscanned bytes
    with no signal that anything was wrong (D15).

    **The absent row is checked explicitly**, because ``assert_clean([])`` succeeds vacuously and
    would turn "the row is gone" into "you may open it". An order whose asset has been swept cannot
    be proved clean, so it answers :class:`ArtworkNotFound` — the same wall, failing the same way.

    The **preview** does not come through here (D18): it is a PNG this server rendered, never the
    customer's bytes, and gating it would empty the admin view in exactly the window §9 asked for a
    preview to fill.
    """
    # Raises if this order does not name it — checked before the row is loaded, so a valid id
    # belonging to somebody else's order cannot be probed for its scan status either.
    find_artwork_item(order, asset_id)
    asset = await db.scalar(select(UploadedAsset).where(UploadedAsset.id == asset_id))
    if asset is None:
        raise ArtworkNotFound(str(asset_id))
    try:
        virusscan.assert_clean([asset])
    except virusscan.AssetInfected as exc:
        raise ArtworkInfected(str(exc)) from exc
    except virusscan.AssetNotScanned as exc:
        raise ArtworkNotScanned(str(exc)) from exc
    return asset


def _admin_brief(frozen: dict) -> AdminOrderBriefOut | None:
    """The customer's answers on a guided line, or ``None`` on a design drawn in the editor (T44).

    Every field comes from the one frozen snapshot: the answers from ``brief`` and each side's place
    on the garment from the ``panels`` list ``stole_layout.freeze_style`` wrote beside them. Frozen
    read against frozen — a style re-cut since the sale can move neither the ink nor the label over
    it (Rule 3).
    """
    brief = frozen.get("brief")
    if not isinstance(brief, dict):
        return None
    panels = frozen.get("panels")
    roles = [
        str(panel.get("role")) if isinstance(panel, dict) and panel.get("role") else None
        for panel in (panels if isinstance(panels, list) else [])
    ]
    sides = []
    for side in brief.get("sides") or []:
        if not isinstance(side, dict):
            continue
        index = int(side.get("panel_index") or 0)
        sides.append(
            AdminOrderBriefSideOut(
                panel_index=index,
                role=roles[index] if 0 <= index < len(roles) else None,
                text=str(side.get("text") or ""),
                font_family=str(side.get("font_family") or ""),
                fill=str(side.get("fill") or ""),
                personalise=bool(side.get("personalise")),
            )
        )
    note = brief.get("note")
    return AdminOrderBriefOut(sides=sides, note=str(note) if note else None)


def _admin_design(item: OrderItem) -> AdminOrderDesignOut | None:
    """The editable artwork on a configured line, or ``None`` if the line has none (T37).

    The **frozen** canvas, not the live ``Design`` row: the customer may have gone on editing the
    design they saved, and what this order prints is what it froze at checkout (Rule 3). That is
    also what makes it the right thing to open in the correction editor — the shop is fixing the
    thing that will actually be pressed.
    """
    if item.design_id is None or not item.design_json:
        return None
    frozen = item.design_json
    return AdminOrderDesignOut(
        item_id=item.id,
        stole_base_id=int(frozen.get("stole_base_id") or 0),
        method=str(frozen.get("method") or ""),
        canvas_json=frozen.get("canvas_json") or {},
        # `design_revisions` is lazy; the callers that build a detail load it explicitly. An
        # unloaded relationship here would be a lazy IO in an async context, so it is read off the
        # loaded collection only.
        revision_count=len(item.design_revisions),
        last_corrected_at=max(
            (revision.created_at for revision in item.design_revisions), default=None
        ),
        brief=_admin_brief(frozen),
    )


def _admin_item(
    item: OrderItem, *, locale: str, scan_states: Mapping[uuid.UUID, str]
) -> AdminOrderItemOut:
    """One frozen line as staff read it — the customer's line plus §11's personalisation table.

    Built **on top of** ``services.orders._item_detail`` rather than beside it, so there stays
    exactly one reader of ``design_json["personalization"]`` and the staff table can never describe
    a different roster than the customer's tracking page does. What staff get on top is the folder
    name: §7 item 6's ``{index}_{name}`` directory each graduate's artefacts are filed under, so a
    row here can be matched against a directory in the ZIP.

    The folder is composed through ``services.production``'s own helpers — the same primary-field
    rule, sanitiser and padding width the renderer files by (phase-6 Q14) — and is derived here
    rather than read off ``ProductionFile`` rows, because the table has to name the folder
    **before** anything is generated, and after a regeneration it must still say the same thing.
    """
    base = _item_detail(item, locale=locale)
    # §9's block, widened. An upload line and a class line never co-occur — a class order prints
    # designs the customer configured, an upload order prints a file they sent — so this is set on
    # exactly one of the two branches below and `None` on the other.
    artwork = (
        None
        if base.artwork is None
        else _admin_artwork(base.artwork, item, scan_states=scan_states)
    )
    shared = base.model_dump(exclude={"personalization", "artwork"})
    design = _admin_design(item)

    roster = base.personalization
    if roster is None:
        return AdminOrderItemOut(**shared, artwork=artwork, design=design)

    width = production.folder_width(max((unit.unit_index for unit in roster.units), default=0))
    return AdminOrderItemOut(
        **shared,
        artwork=artwork,
        design=design,
        personalization=AdminPersonalizationOut(
            fields=roster.fields,
            unit_count=roster.unit_count,
            units=[
                AdminUnitOut(
                    unit_index=unit.unit_index,
                    folder=production.unit_folder(
                        unit.unit_index,
                        production.folder_label(roster.fields, unit.field_values),
                        width=width,
                    ),
                    field_values=unit.field_values,
                )
                for unit in roster.units
            ],
        ),
    )


def build_detail(
    order: Order,
    *,
    locale: str,
    currency: CurrencyOut,
    role: str | None = None,
    scan_states: Mapping[uuid.UUID, str] | None = None,
) -> AdminOrderDetailOut:
    """Assemble the staff detail from the frozen order graph (Rule 2 — nothing recomputed).

    The exception to "nothing recomputed" is deliberate: ``allowed_transitions`` and
    ``is_configured`` are *derived* here rather than stored, so the §8 graph the UI renders and the
    graph :func:`transition` enforces are the same object (Phase-4 T12).

    ``role`` is the caller's role, and it decides one field: **``customer_email`` is admin-only**
    (Phase-7 D7, resolving Q24). Everything else this response carries — the name, the phone, the
    delivery address, and the graduates' names on a class line — stays visible to
    ``production_staff``, because dispatching a parcel and matching a press-floor row against a
    directory are the work the role exists to do. The email is the one contact detail no shop-floor
    task uses, so it is the one that goes. Passing ``role=None`` redacts, which is the safe
    direction for a caller that forgot to say who is asking.

    ``scan_states`` is :func:`artwork_scan_states`' answer — the one value on an §9 upload line that
    is read live rather than off the frozen snapshot (T7). Omitting it reports every artwork's scan
    status as ``None``, which the panel shows as "this file is not available", so a caller that
    forgets it under-promises rather than claiming a file has cleared.
    """
    return AdminOrderDetailOut(
        order_number=order.order_number,
        status=order.status.value,
        payment_status=order.payment_status.value,
        payment_method=order.payment_method.value,
        customer_name=order.customer_name,
        customer_email=order.customer_email if role == UserRole.admin.value else None,
        customer_phone=order.customer_phone,
        customer_phone_alt=order.customer_phone_alt,
        language=order.language,
        shipping_method=order.shipping_method,
        shipping_address=order.shipping_address,
        waybill_number=order.waybill_number,
        is_rush=order.is_rush,
        subtotal=order.subtotal,
        discount=order.discount,
        tax=order.tax,
        shipping_total=order.shipping_total,
        grand_total=order.grand_total,
        currency=currency,
        payment=_payment_out(order),
        is_configured=is_configured(order),
        proof_sent_at=order.proof_sent_at,
        proof_approved_at=order.proof_approved_at,
        # Only while a token is live: `send_proof` mints one and approval/rejection clears it, so a
        # link is offered exactly when it can still be used (T32).
        proof_url=(
            proof_service.proof_url(order.proof_token, locale=order.language)
            if order.proof_token
            else None
        ),
        # Sorted for a stable dropdown order; the set itself is the authority (§8).
        allowed_transitions=sorted(target.value for target in _allowed_targets(order)),
        # Whether the artwork may still be corrected (T37) — false once the §8 gate has opened.
        design_editable=admin_design.is_editable(order),
        needs_design=admin_design.needs_design(order),
        created_at=order.created_at,
        items=[
            _admin_item(item, locale=locale, scan_states=scan_states or {}) for item in order.items
        ],
        events=[
            OrderEventOut(
                from_status=event.from_status.value if event.from_status is not None else None,
                to_status=event.to_status.value,
                actor=event.actor,
                note=event.note,
                created_at=event.created_at,
            )
            for event in order.events
        ],
    )


def is_configured(order: Order) -> bool:
    """Whether the order carries a configured-design line — i.e. something to manufacture (§6)."""
    return any(item.design_id is not None for item in order.items)


#: Payment methods where the money arrives **at handover**, not before it — §10's two cash options.
#: Card is not among them: the stub is inert, so a card order has no payment path at all and must
#: not be given a fulfilment one either.
_PAYS_ON_HANDOVER: frozenset[PaymentMethod] = frozenset(
    {PaymentMethod.cash_on_delivery, PaymentMethod.cash_on_pickup}
)


def pays_on_handover(order: Order) -> bool:
    """Whether this order's money arrives when the goods do (§10 cash on delivery / on pickup)."""
    return order.payment_method in _PAYS_ON_HANDOVER


def _allowed_targets(order: Order) -> frozenset[OrderStatus]:
    """The legal next statuses from the order's current state, per its composition (§8).

    A standard order keeps the Phase-2 graph and never reaches the proof/production states; an
    order with a configured design walks the full §8 pipeline (Phase-4 T11).

    **A cash order may leave ``awaiting_payment`` without being paid** (T33, decided with the
    product owner 2026-09-12). The graph was written around bank transfer, where the money lands
    first: ``payment_confirmed`` is reachable only through `verify_payment`, which requires the
    bank-transfer ``awaiting_verification`` state. For cash on delivery or on pickup the money
    arrives *at handover* — after production — so those orders could reach no status but
    ``cancelled``, and **every COD and pickup order was undeliverable**, standard ones included.

    So an unpaid cash order may do whatever a paid one may do, **except be refunded** — there is
    nothing to refund yet. Payment is recorded separately when the cash actually arrives
    (:func:`record_cash_payment`), which is the shop's real sequence rather than a fiction about it.
    """
    graph = _CONFIGURED_TRANSITIONS if is_configured(order) else _STANDARD_TRANSITIONS
    if order.status is OrderStatus.awaiting_payment and pays_on_handover(order):
        return graph.get(OrderStatus.payment_confirmed, frozenset()) - {OrderStatus.refunded}
    return graph.get(order.status, frozenset())


def _apply_transition(
    order: Order, to_status: OrderStatus, *, actor: str, note: str | None = None
) -> None:
    """Write the §8 audit event then advance the status.

    The event is appended with the *current* status as ``from_status`` before ``order.status`` is
    mutated, and while the order graph is loaded (``events`` is eager-loaded) so the append does not
    trigger a lazy load.
    """
    order.events.append(
        OrderEvent(from_status=order.status, to_status=to_status, actor=actor, note=note)
    )
    order.status = to_status


async def _notify(order: Order, status: OrderStatus) -> None:
    """Fire the T7 notification for a customer-visible transition (§8/§10/§12).

    WhatsApp is the §10 primary channel (consistent with T8 checkout). The template body comes from
    the backend registry (Rule 5); an absent ``waybill_number`` degrades to empty (T7 formatter).
    Delivery is enqueued onto the RQ worker (T3) and runs off the request path.
    """
    template = _STATUS_TEMPLATES.get(status)
    if template is None:
        return
    # A shipped order with no waybill gets the sentence that does not promise one. The registry
    # renders a missing key as empty (`templates._SafeFormatDict`), which is graceful for a value
    # inside a clause but not for the clause itself — "Waybill number: ." is what that produced for
    # every shipped customer while the column had no write path at all.
    if status == OrderStatus.shipped and order.waybill_number:
        template = "order_shipped_with_waybill"
    enqueue_notification(
        channel=NotificationChannelKind.whatsapp,
        template=template,
        recipient=order.customer_phone,
        context={
            "order_number": order.order_number,
            "customer_name": order.customer_name,
            "waybill_number": order.waybill_number or "",
        },
        locale=order.language,
    )


async def verify_payment(
    db: AsyncSession, order: Order, *, actor: str, reference: str | None = None
) -> Order:
    """Mark a bank-transfer payment verified and advance the order to ``payment_confirmed`` (§10).

    Only an order with a payment **awaiting verification** (the bank-transfer pending-admin state)
    can be verified here, else :class:`PaymentNotVerifiable`. Verifying drives the §10 flow:
    ``payment_status`` → ``paid`` via the provider, then a §8 ``payment_confirmed`` transition (with
    its ``OrderEvent``) and the confirmation notification.
    """
    if order.payment is None or order.payment_status != PaymentStatus.awaiting_verification:
        raise PaymentNotVerifiable(order.order_number)

    provider = get_payment_provider(order.payment_method)
    await provider.verify(
        db,
        PaymentContext(order=order, payment=order.payment),
        actor=actor,
        reference=reference,
    )
    _apply_transition(order, OrderStatus.payment_confirmed, actor=actor)
    await _notify(order, OrderStatus.payment_confirmed)
    return order


@dataclass(frozen=True)
class OutgoingMessage:
    """One message the shop can send the customer right now, composed and ready to go (T35)."""

    #: The template registry key, so the UI labels it without owning any copy (Rule 5).
    template: str
    #: The rendered body, in the customer's own language — shown so the shop can read what it is
    #: about to send rather than trusting a label.
    body: str
    #: A `wa.me` link that opens WhatsApp with ``body`` already written, or ``None`` when the
    #: customer's phone number yields no usable digits.
    wa_url: str | None


async def outgoing_messages(db: AsyncSession, order: Order) -> list[OutgoingMessage]:
    """The messages worth sending this customer now, rendered and linked (§10 click-to-send, T35).

    **Why this exists.** §10 makes WhatsApp the shop's primary channel and the platform's own
    delivery is a stub, so every notification the system composes reaches nobody. Click-to-send is
    the version that needs no provider: the shop opens a link with the message already written and
    presses send. It cannot report delivery — we hand a message to a person — so nothing here
    pretends to; what it removes is retyping the message and looking up the number.

    Three messages, chosen because each answers a question the shop actually gets asked:

    * **The confirmation**, always. This is the fix for the complaint that began the thread — a
      customer cannot remember `NB-2026-0001`, and order lookup needs it (§13.8 requires the
      number *plus* the phone). Re-sendable at any time, so "what was my order number" is one click.
    * **The message for the order's current status**, when there is one — the same template
      `_notify` would have sent, including the waybill variant when a waybill is recorded.
    * **The proof link**, while a proof is live and unapproved, which is the T32 link in the form
      the customer can act on.

    Rendered through the bilingual registry in the order's own language (Rule 5: no copy leaves the
    registry), so what the shop sends is what the platform would have sent.
    """
    from app.services.notifications.templates import render

    country_code = (await load_setting_values(db, (whatsapp.COUNTRY_CODE_SETTING,))).get(
        whatsapp.COUNTRY_CODE_SETTING
    ) or ""

    wanted: list[tuple[str, dict[str, object]]] = [
        (
            "order_confirmation",
            {"order_number": order.order_number, "customer_name": order.customer_name},
        )
    ]

    status_template = _STATUS_TEMPLATES.get(order.status)
    if status_template is not None:
        if order.status is OrderStatus.shipped and order.waybill_number:
            status_template = "order_shipped_with_waybill"
        wanted.append(
            (
                status_template,
                {
                    "order_number": order.order_number,
                    "customer_name": order.customer_name,
                    "waybill_number": order.waybill_number or "",
                    # A cancellation's reason lives on the event, not the order; the shop can add it
                    # in WhatsApp, and an invented one would be worse than an absent one.
                    "note": "",
                },
            )
        )

    if order.proof_token and order.proof_approved_at is None:
        wanted.append(
            (
                proof_service.TEMPLATE_PROOF_SENT,
                {
                    "order_number": order.order_number,
                    "customer_name": order.customer_name,
                    "proof_url": proof_service.proof_url(order.proof_token, locale=order.language),
                },
            )
        )

    messages: list[OutgoingMessage] = []
    for template, context in wanted:
        _subject, body = render(template, order.language, context)
        try:
            url = whatsapp.wa_me_url(order.customer_phone, body, country_code=country_code)
        except whatsapp.UnusableNumber:
            # No link rather than a link to nowhere: a staff member would click it, WhatsApp would
            # open on an empty chat, and they would reasonably assume the message had gone.
            url = None
        messages.append(OutgoingMessage(template=template, body=body, wa_url=url))
    return messages


async def record_cash_payment(db: AsyncSession, order: Order, *, actor: str) -> Order:
    """Record that the cash for a §10 cash order has been received (T33).

    The counterpart to letting a cash order into production unpaid: this is how the money gets
    written down when the courier remits or the customer pays at the counter.

    **Deliberately not a status transition.** By the time the cash arrives the order is wherever
    fulfilment left it — ``shipped``, ``ready_for_pickup``, sometimes ``completed`` — and dragging
    it back to ``payment_confirmed`` would rewrite its history to say the money came first.
    ``Order.payment_status`` is the authoritative payment column (§3, the T6 sidecar rule), so this
    moves that and the `Payment` row and leaves §8's lifecycle alone. The two axes are independent
    for a cash order, which is exactly what "cash on delivery" means.

    Refuses anything that is not a cash order awaiting its money: bank transfer has its own route
    (`verify_payment`, which checks a receipt), and a card order has no payment path at all.
    """
    if (
        order.payment is None
        or not pays_on_handover(order)
        or order.payment_status is not PaymentStatus.pending
    ):
        raise PaymentNotVerifiable(order.order_number)

    provider = get_payment_provider(order.payment_method)
    await provider.verify(
        db,
        PaymentContext(order=order, payment=order.payment),
        actor=actor,
        reference=None,
    )
    # The §8 log still records it, because "when did the money arrive" is an auditable fact about
    # the order even though it moved no status. `from_status` and `to_status` are the same on
    # purpose: nothing about the lifecycle changed.
    order.events.append(
        OrderEvent(
            from_status=order.status,
            to_status=order.status,
            actor=actor,
            note="cash payment received",
        )
    )
    return order


async def transition_order(
    db: AsyncSession,
    order: Order,
    *,
    to_status: OrderStatus,
    actor: str,
    note: str | None = None,
    waybill_number: str | None = None,
) -> Order:
    """Apply a §8 status transition, validating legality and the mandatory cancellation note (§11).

    Raises :class:`IllegalTransition` for an edge not in the order's graph,
    :class:`CancellationNoteRequired` when cancelling without a note, and
    :class:`WaybillNotShippable` for a waybill on any edge but ``shipped``. Writes the
    ``OrderEvent`` and fires the customer-visible notification.

    §10's waybill is recorded **here**, before ``_notify``, because the ``order_shipped`` message is
    sent from this call and is the thing that carries the number to the customer.
    """
    if to_status not in _allowed_targets(order):
        raise IllegalTransition(f"{order.status.value} -> {to_status.value}")
    if to_status == OrderStatus.cancelled and not (note and note.strip()):
        raise CancellationNoteRequired(order.order_number)
    waybill = (waybill_number or "").strip()
    if waybill and to_status != OrderStatus.shipped:
        raise WaybillNotShippable(f"{to_status.value} carries no waybill")
    # §9's staff-access gate (T4): production is where the shop floor picks the job up, so an order
    # whose artwork has not cleared the scan does not start. Checked **before** the event is written
    # and before `consume_for_order`, so a refused transition consumes no material and leaves no
    # audit row claiming production began.
    if to_status == OrderStatus.in_production:
        try:
            await virusscan.assert_order_assets_clean(db, order)
        except virusscan.AssetInfected as exc:
            raise ArtworkInfected(str(exc)) from exc
        except virusscan.AssetNotScanned as exc:
            raise ArtworkNotScanned(str(exc)) from exc

    # `proof_sent` is not a plain status change: it renders the proof, mints the token and sends the
    # §8 link. The proof service owns the event + notification for that edge (T11).
    if to_status == OrderStatus.proof_sent:
        from app.services import proof as proof_service

        await proof_service.send_proof(db, order, actor=actor)
        return order

    # §10: the courier's number, recorded on the order before the event and the notification, so
    # the shipped message can name it and the customer's own order page shows it.
    if waybill:
        order.waybill_number = waybill

    _apply_transition(order, to_status, actor=actor, note=note)

    # §11 inventory: material is consumed when production starts and given back if the order is
    # cancelled. Same transaction as the transition, so stock and status can never disagree.
    if is_configured(order):
        from app.services import inventory

        if to_status == OrderStatus.in_production:
            await inventory.consume_for_order(db, order)
        elif to_status == OrderStatus.cancelled:
            await inventory.restock_for_order(db, order)

    await _notify(order, to_status)
    return order
