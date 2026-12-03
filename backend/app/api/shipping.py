"""Shipping options route (SPEC §10, §13).

``POST /shipping/options`` returns the shipping choices for the caller's session cart: the delivery
rates for a given address, or — with ``fulfilment: "pickup"`` and no address — the in-store pickup
rates. It is session-scoped and CSRF-guarded like ``api/cart.py`` (``require_csrf`` requires a
session on every method and enforces the token on this POST). Business logic lives in
``services/shipping``; this layer resolves the cart owner, recomputes the goods subtotal
server-side through the PricingService (Rule 2 — the free-above-threshold decision never trusts a
client price), and maps the domain error to a machine ``{"code": …}`` key the client localizes.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.cart import get_cart_owner
from app.api.deps import get_redis_client, require_csrf
from app.db.session import get_session
from app.schemas.catalogue import Locale
from app.schemas.shipping import (
    DeliveryCitiesOut,
    ShippingOptionsRequest,
    ShippingOptionsResponse,
)
from app.services import cart as cart_service
from app.services import shipping as shipping_service
from app.services.cart import CartOwner

router = APIRouter(prefix="/shipping", tags=["shipping"], dependencies=[Depends(require_csrf)])


@router.get("/cities")
async def delivery_cities(
    locale: Locale = Query("ar"),
    db: AsyncSession = Depends(get_session),
) -> DeliveryCitiesOut:
    """The cities the shop delivers to, each with its fee, plus the fee for any other city (T42).

    Read-only and cart-independent, but on the session-scoped router with the rest of checkout.
    """
    return await shipping_service.delivery_cities(db, locale=locale)


@router.post("/options")
async def shipping_options(
    payload: ShippingOptionsRequest,
    locale: Locale = Query("ar"),
    owner: CartOwner = Depends(get_cart_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> ShippingOptionsResponse:
    # Recompute the goods subtotal from the session cart (Rule 2); an empty cart prices to 0.
    cart = await cart_service.get_or_create_cart(db, owner)
    priced = await cart_service.price_cart(db, redis, cart, locale=locale)
    if payload.fulfilment == "pickup":
        return await shipping_service.pickup_options(db, subtotal=priced.subtotal, locale=locale)
    # The request validator guarantees a city for a delivery.
    assert payload.city is not None
    try:
        return await shipping_service.shipping_options(
            db,
            city=payload.city,
            region=payload.region,
            subtotal=priced.subtotal,
            locale=locale,
        )
    except shipping_service.NoShippingZone as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "shipping.no_zone"},
        ) from exc
