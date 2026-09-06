"""Order tracking routes (SPEC §8, §11, §13.8).

The read surface over T8's orders. ``POST /orders/lookup`` authorises a **guest** by order number
**plus** the phone used at checkout (§13.8) and returns the order + itemised breakdown + status
timeline; a successful lookup also grants this session read access so ``GET /orders/{order_number}``
works on a refresh without re-entering the phone. Registered customers read their own orders
directly. Both require a session (like the cart/checkout flow); neither mutates DB state, so there
is no CSRF requirement.

Unauthorised access — a wrong phone, an unknown number, or a ``GET`` on an order this session
neither owns nor has looked up — always returns the **same** generic ``404
{"code": "orders.not_found"}``, so a caller cannot enumerate which order numbers exist (§13.8). The
lookup is rate-limited by client IP to blunt phone brute-forcing (§13.4).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, UploadFile, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_session_required, get_redis_client
from app.core.config import settings
from app.core.ratelimit import RateLimiter
from app.core.session import SessionData
from app.core.storage import get_storage, reissue_url
from app.db.session import get_session
from app.models.order import PaymentMethod, PaymentStatus
from app.schemas.catalogue import Locale
from app.schemas.order import OrderDetailOut, OrderLookupRequest, ReceiptUploadResponse
from app.services import orders as orders_service
from app.services import pricing
from app.services.payments import ReceiptTooLarge, UnsupportedReceiptType
from app.services.payments.bank_transfer import BankTransferProvider

router = APIRouter(prefix="/orders", tags=["orders"])

# Receipt uploads are proof-of-transfer images; cap the read so a huge body can't exhaust memory
# before the service's own size guard rejects it (§13.6). Kept in step with the provider's limit.
_MAX_RECEIPT_BYTES = 10 * 1024 * 1024

_NOT_FOUND = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND,
    detail={"code": "orders.not_found"},
)


async def _enforce_rate_limit(request: Request, redis: Redis, *, bucket: str) -> None:
    """Fixed-window rate limit a phone-gated route by client IP (§13.4/§13.8).

    Shared by the guest lookup and the receipt upload — both take the checkout phone as a
    credential, so both are brute-forceable and reuse the same limiter budget under distinct keys.
    """
    client_ip = request.client.host if request.client else "unknown"
    limiter = RateLimiter(redis)
    allowed = await limiter.hit(
        f"ratelimit:{bucket}:{client_ip}",
        limit=settings.order_lookup_rate_limit_max,
        window_seconds=settings.order_lookup_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "orders.rate_limited"},
        )


def _owns(session: SessionData, order_user_id: uuid.UUID | None) -> bool:
    """Whether an authenticated (non-guest) session owns this order."""
    if order_user_id is None or session.is_guest or session.user_id is None:
        return False
    return uuid.UUID(session.user_id) == order_user_id


@router.post("/lookup")
async def lookup_order(
    payload: OrderLookupRequest,
    request: Request,
    locale: Locale = Query("ar"),
    session: SessionData = Depends(get_current_session_required),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> OrderDetailOut:
    await _enforce_rate_limit(request, redis, bucket="order_lookup")
    try:
        order = await orders_service.lookup_order(
            db, order_number=payload.order_number, phone=payload.phone
        )
    except orders_service.OrderNotFound as exc:
        raise _NOT_FOUND from exc

    session_id = request.cookies.get(settings.session_cookie_name)
    if session_id:
        await orders_service.grant_lookup_access(redis, session_id, order.order_number)

    currency = await pricing.resolve_currency(db)
    return orders_service.build_detail(order, locale=locale, currency=currency)


@router.get("/{order_number}")
async def get_order(
    order_number: str,
    request: Request,
    locale: Locale = Query("ar"),
    session: SessionData = Depends(get_current_session_required),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> OrderDetailOut:
    order = await orders_service.load_order(db, order_number)
    if order is None:
        raise _NOT_FOUND

    authorised = _owns(session, order.user_id)
    if not authorised:
        session_id = request.cookies.get(settings.session_cookie_name)
        authorised = bool(session_id) and await orders_service.has_lookup_access(
            redis, session_id, order_number
        )
    if not authorised:
        # Same generic 404 as a missing order — never reveal existence to an unauthorised caller.
        raise _NOT_FOUND

    currency = await pricing.resolve_currency(db)
    return orders_service.build_detail(order, locale=locale, currency=currency)


@router.post("/{order_number}/receipt")
async def upload_receipt(
    order_number: str,
    request: Request,
    file: UploadFile,
    phone: str = Form(..., min_length=1),
    session: SessionData = Depends(get_current_session_required),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> ReceiptUploadResponse:
    """Attach a bank-transfer proof-of-payment to an order (§10 receipt upload, §13.3/§13.6).

    Gated by **order number + phone** exactly like the guest lookup (§13.8) so a guest can upload
    immediately after checkout without a prior session grant; a wrong phone or unknown order returns
    the same generic ``404`` (no enumeration). Rate-limited by IP (the phone is a credential). Only
    bank-transfer orders awaiting verification accept a receipt. The image is validated by magic
    bytes and stored as a **URL only** — never base64.
    """
    await _enforce_rate_limit(request, redis, bucket="receipt_upload")

    order = await orders_service.load_order_with_payment(db, order_number)
    if order is None or order.customer_phone.strip() != phone.strip():
        # Same generic 404 as the lookup — never reveal which order numbers exist (§13.8).
        raise _NOT_FOUND

    if (
        order.payment is None
        or order.payment_method != PaymentMethod.bank_transfer
        or order.payment_status != PaymentStatus.awaiting_verification
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "orders.receipt_not_accepted"},
        )

    data = await file.read(_MAX_RECEIPT_BYTES + 1)
    try:
        url = BankTransferProvider.save_receipt(get_storage(), order.payment, data=data)
    except ReceiptTooLarge as exc:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={"code": "orders.receipt_too_large"},
        ) from exc
    except UnsupportedReceiptType as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={"code": "orders.receipt_unsupported_type"},
        ) from exc

    await db.commit()
    # `receipts/` is a signed prefix (§13.5, T10): the payment row keeps the unsigned URL and the
    # response carries a credential with a deadline, minted here and never stored.
    return ReceiptUploadResponse(
        receipt_url=reissue_url(url) or url, payment_status=order.payment_status
    )
