"""Admin order management service — the staff write surface over orders (SPEC §8, §10, §11).

The admin counterpart to the T9 customer read: a filterable queue, a full detail view (including
§11's personalisation table — every graduate on a class line with the folder their artefacts are
filed under), verifying a bank-transfer payment (§10), and driving the §8 status machine.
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

from collections.abc import Sequence

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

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
    AdminOrderDetailOut,
    AdminOrderItemOut,
    AdminOrderListItem,
    AdminPaymentOut,
    AdminPersonalizationOut,
    AdminUnitOut,
)
from app.schemas.order import OrderEventOut
from app.schemas.pricing import CurrencyOut
from app.services import production, virusscan
from app.services.notifications import NotificationChannelKind, enqueue_notification
from app.services.orders import _item_detail
from app.services.payments import PaymentContext, get_payment_provider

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


async def load_order(db: AsyncSession, order_number: str) -> Order | None:
    """Load an order by number with items, the ordered event timeline, and the payment sidecar."""
    return await db.scalar(
        select(Order)
        .where(Order.order_number == order_number)
        .options(
            selectinload(Order.items),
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


async def list_orders(
    db: AsyncSession,
    *,
    status: OrderStatus | None = None,
    payment_method: PaymentMethod | None = None,
    print_method: PrintMethod | None = None,
) -> tuple[Sequence[Order], dict[str, int]]:
    """Return the filtered queue plus per-status counts for the grouped view (§11).

    ``payment_method`` and ``print_method`` (if given) narrow both the list and the counts;
    ``status`` narrows only the list, so the counts show the full status breakdown within the chosen
    payment/print methods. ``print_method`` is §11's "filterable by method (so the vinyl operator
    sees only vinyl jobs)".
    """
    filters = []
    if payment_method is not None:
        filters.append(Order.payment_method == payment_method)
    if print_method is not None:
        filters.append(_has_print_method(print_method))

    counts_stmt = select(Order.status, func.count()).where(*filters).group_by(Order.status)
    counts_by_status = {s.value: n for s, n in (await db.execute(counts_stmt)).all()}

    list_stmt = (
        select(Order)
        .where(*filters)
        .options(selectinload(Order.items), selectinload(Order.events))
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
        surcharge=payment.surcharge,
        receipt_url=payment.receipt_url,
        provider_reference=payment.provider_reference,
        verified_by=payment.verified_by,
        verified_at=payment.verified_at,
    )


def _admin_item(item: OrderItem, *, locale: str) -> AdminOrderItemOut:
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
    roster = base.personalization
    if roster is None:
        return AdminOrderItemOut(**base.model_dump(exclude={"personalization"}))

    width = production.folder_width(max((unit.unit_index for unit in roster.units), default=0))
    return AdminOrderItemOut(
        **base.model_dump(exclude={"personalization"}),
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
    order: Order, *, locale: str, currency: CurrencyOut, role: str | None = None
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
    """
    return AdminOrderDetailOut(
        order_number=order.order_number,
        status=order.status.value,
        payment_status=order.payment_status.value,
        payment_method=order.payment_method.value,
        customer_name=order.customer_name,
        customer_email=order.customer_email if role == UserRole.admin.value else None,
        customer_phone=order.customer_phone,
        language=order.language,
        shipping_method=order.shipping_method,
        shipping_address=order.shipping_address,
        waybill_number=order.waybill_number,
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
        # Sorted for a stable dropdown order; the set itself is the authority (§8).
        allowed_transitions=sorted(target.value for target in _allowed_targets(order)),
        created_at=order.created_at,
        items=[_admin_item(item, locale=locale) for item in order.items],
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


def _allowed_targets(order: Order) -> frozenset[OrderStatus]:
    """The legal next statuses from the order's current state, per its composition (§8).

    A standard order keeps the Phase-2 graph and never reaches the proof/production states; an
    order with a configured design walks the full §8 pipeline (Phase-4 T11).
    """
    graph = _CONFIGURED_TRANSITIONS if is_configured(order) else _STANDARD_TRANSITIONS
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


async def transition_order(
    db: AsyncSession,
    order: Order,
    *,
    to_status: OrderStatus,
    actor: str,
    note: str | None = None,
) -> Order:
    """Apply a §8 status transition, validating legality and the mandatory cancellation note (§11).

    Raises :class:`IllegalTransition` for an edge not in the order's graph, and
    :class:`CancellationNoteRequired` when cancelling without a note. Writes the ``OrderEvent`` and
    fires the customer-visible notification.
    """
    if to_status not in _allowed_targets(order):
        raise IllegalTransition(f"{order.status.value} -> {to_status.value}")
    if to_status == OrderStatus.cancelled and not (note and note.strip()):
        raise CancellationNoteRequired(order.order_number)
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
