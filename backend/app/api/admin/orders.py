"""Admin order management routes (SPEC §8, §10, §11).

The staff write surface over orders: a filterable queue, order detail, verifying a bank-transfer
payment (§10), and driving the §8 status machine. Every route is guarded at the router level by
``require_role(admin | production_staff)`` (§11 — customers and guests excluded) + ``require_csrf``
(a no-op on the read GETs). Business logic lives in ``services/admin_orders``; these handlers bind
requests, resolve the display currency/locale, translate domain errors into machine ``{"code": …}``
responses the client localizes (no user-facing literals, Rule 5), and commit once per mutation.

No pricing math (Rule 2): the queue/detail read the frozen totals + itemised breakdown already on
the order.

**One field differs by role.** ``customer_email`` is admin-only (Phase-7 D7, resolving Q24); the
name, phone, delivery address and the graduates' names on a class line stay visible to
``production_staff``, which is why the three detail routes pass the caller's role down to
``build_detail`` instead of building the same response for everyone.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_csrf, require_role
from app.core.session import SessionData
from app.db.session import get_session
from app.models.configurator import PrintMethod
from app.models.order import OrderStatus, PaymentMethod
from app.models.user import UserRole
from app.schemas.admin_order import (
    AdminOrderDetailOut,
    AdminOrderQueue,
    PaymentVerifyRequest,
    StatusTransitionRequest,
)
from app.schemas.catalogue import Locale
from app.services import admin_orders as service
from app.services import pricing, virusscan

# One guard object, referenced both at the router level and by the handlers that need to know
# *which* staff role is asking. FastAPI caches a dependency by the callable's identity, so reusing
# this instance means the guard runs once per request; calling `require_role(...)` a second time
# would build a second closure and run it again.
_staff = require_role(UserRole.admin, UserRole.production_staff)

router = APIRouter(
    prefix="/admin/orders",
    tags=["admin"],
    dependencies=[
        Depends(_staff),
        Depends(require_csrf),
    ],
)


# --- Error mapping ----------------------------------------------------------

_ERROR_STATUS: dict[type[service.AdminOrderError], tuple[int, str]] = {
    service.OrderNotFound: (status.HTTP_404_NOT_FOUND, "admin_orders.not_found"),
    service.IllegalTransition: (status.HTTP_409_CONFLICT, "admin_orders.illegal_transition"),
    service.CancellationNoteRequired: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "admin_orders.cancellation_note_required",
    ),
    service.PaymentNotVerifiable: (
        status.HTTP_409_CONFLICT,
        "admin_orders.payment_not_verifiable",
    ),
    # §9's staff-access gate (T4). The codes come from `services/virusscan`, not from this module's
    # `admin_orders.*` namespace: the same condition refuses the production render, and staff should
    # not have to learn that one wall has two names.
    service.ArtworkNotScanned: (status.HTTP_409_CONFLICT, virusscan.VIRUS_SCAN_PENDING),
    service.ArtworkInfected: (status.HTTP_409_CONFLICT, virusscan.VIRUS_SCAN_INFECTED),
}


def _http_error(exc: service.AdminOrderError) -> HTTPException:
    code, detail = _ERROR_STATUS[type(exc)]
    return HTTPException(status_code=code, detail={"code": detail})


async def _load_or_404(db: AsyncSession, order_number: str) -> object:
    order = await service.load_order(db, order_number)
    if order is None:
        raise _http_error(service.OrderNotFound(order_number))
    return order


# --- Queue + detail ---------------------------------------------------------


@router.get("")
async def list_orders(
    status_filter: OrderStatus | None = Query(default=None, alias="status"),
    payment_method: PaymentMethod | None = Query(default=None),
    # §11's "filterable by method (so the vinyl operator sees only vinyl jobs)" — the **print**
    # method frozen on the order's configured lines, not how the customer paid (Q16). Typed as the
    # enum, so an unknown value is a 422 rather than a silently empty queue.
    print_method: PrintMethod | None = Query(default=None),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderQueue:
    orders, counts = await service.list_orders(
        db, status=status_filter, payment_method=payment_method, print_method=print_method
    )
    currency = await pricing.resolve_currency(db)
    return AdminOrderQueue(
        orders=service.build_queue_items(orders),
        counts_by_status=counts,
        currency=currency,
    )


@router.get("/{order_number}")
async def get_order(
    order_number: str,
    locale: Locale = "ar",
    # The same guard object the router already applies, named here only so the handler can read
    # *which* role is asking — `build_detail` withholds `customer_email` from staff (D7).
    staff: SessionData = Depends(_staff),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderDetailOut:
    order = await _load_or_404(db, order_number)
    currency = await pricing.resolve_currency(db)
    return service.build_detail(order, locale=locale, currency=currency, role=staff.role)


# --- Payment verification (§10) ---------------------------------------------


@router.post("/{order_number}/verify-payment")
async def verify_payment(
    order_number: str,
    payload: PaymentVerifyRequest,
    locale: Locale = "ar",
    session: SessionData = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderDetailOut:
    order = await _load_or_404(db, order_number)
    try:
        await service.verify_payment(
            db, order, actor=session.user_id or "system", reference=payload.reference
        )
    except service.AdminOrderError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    currency = await pricing.resolve_currency(db)
    return service.build_detail(order, locale=locale, currency=currency, role=session.role)


# --- Status transitions (§8, §11) -------------------------------------------


@router.post("/{order_number}/transition")
async def transition_order(
    order_number: str,
    payload: StatusTransitionRequest,
    locale: Locale = "ar",
    session: SessionData = Depends(require_csrf),
    db: AsyncSession = Depends(get_session),
) -> AdminOrderDetailOut:
    order = await _load_or_404(db, order_number)
    try:
        await service.transition_order(
            db,
            order,
            to_status=payload.to_status,
            actor=session.user_id or "system",
            note=payload.note,
        )
    except service.AdminOrderError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    currency = await pricing.resolve_currency(db)
    return service.build_detail(order, locale=locale, currency=currency, role=session.role)
