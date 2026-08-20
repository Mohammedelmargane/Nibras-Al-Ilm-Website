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

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_session_required, get_redis_client
from app.core.config import settings
from app.core.ratelimit import RateLimiter
from app.core.session import SessionData
from app.db.session import get_session
from app.schemas.catalogue import Locale
from app.schemas.order import OrderDetailOut, OrderLookupRequest
from app.services import orders as orders_service
from app.services import pricing

router = APIRouter(prefix="/orders", tags=["orders"])

_NOT_FOUND = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND,
    detail={"code": "orders.not_found"},
)


async def _enforce_lookup_rate_limit(request: Request, redis: Redis) -> None:
    """Fixed-window rate limit the guest lookup by client IP (§13.4/§13.8)."""
    client_ip = request.client.host if request.client else "unknown"
    limiter = RateLimiter(redis)
    allowed = await limiter.hit(
        f"ratelimit:order_lookup:{client_ip}",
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
    await _enforce_lookup_rate_limit(request, redis)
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
