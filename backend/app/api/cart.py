"""Cart routes (SPEC §3, §4, §13).

Session-scoped cart for guests and registered users. The router is CSRF-guarded — ``require_csrf``
requires a session on every method and enforces the CSRF token on the state-changing ones (the
safe ``GET`` passes through), mirroring ``api/admin/products.py``. Business logic lives in
``services/cart``; this layer resolves the cart owner, maps domain errors to machine ``{"code": …}``
keys the client localizes, and returns the freshly re-priced cart (Rule 2 — prices are never taken
from the request).

Four line shapes reach ``POST /items``: a variant, a configured design, a **class roster** (§7
item 5, Phase 6) which names a ``personalization_set_id`` and carries no quantity of its own
because that is the roster's row count (phase-6 Q5), and — since Phase-7 T5 — an §9 **upload** line,
a variant plus the artwork it prints (D3). Each of the upload line's refusals has its own code and
its own status: a file that is not this session's answers the same 404 a foreign design does, a
file already found infected is a ``409``, and warnings that were never acknowledged are a ``422``
naming that specific failure (§13.1 — reject, never silently correct).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_session_required, get_redis_client, require_csrf
from app.core.config import settings
from app.core.session import SessionData
from app.db.session import get_session
from app.models.cart import Cart
from app.schemas.cart import (
    AddItemRequest,
    ApplyCouponRequest,
    CartOut,
    SetRushRequest,
    UpdateItemRequest,
)
from app.schemas.catalogue import Locale
from app.services import cart as cart_service
from app.services import design_validation, personalization, pricing, virusscan
from app.services.cart import CartOwner

router = APIRouter(prefix="/cart", tags=["cart"], dependencies=[Depends(require_csrf)])


async def get_cart_owner(
    request: Request,
    session: SessionData = Depends(get_current_session_required),
) -> CartOwner:
    """Resolve the cart owner: a registered ``user_id`` or the guest ``session_id`` (Q12)."""
    if session.user_id is not None and not session.is_guest:
        return CartOwner(user_id=uuid.UUID(session.user_id), session_id=None)
    session_id = request.cookies.get(settings.session_cookie_name)
    return CartOwner(user_id=None, session_id=session_id)


async def _respond(
    db: AsyncSession,
    redis: Redis,
    locale: Locale,
    load_cart: Awaitable[Cart],
) -> CartOut:
    """Await a cart-producing coroutine, re-price it, and map domain errors to HTTP codes.

    Commits once per request — a single transaction covering the mutation (if any) and the
    persisted per-line price caches. On a mapped error nothing is committed (the request-scoped
    session rolls back at close), so a rejected add leaves no partial cart behind.
    """
    try:
        cart = await load_cart
        result = await cart_service.price_cart(db, redis, cart, locale=locale)
        await db.commit()
        return result
    except (cart_service.VariantUnavailable, pricing.VariantNotFound) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "cart.variant_unavailable"},
        ) from exc
    except (cart_service.ItemNotPurchasable, pricing.ItemNotPurchasable) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "cart.item_not_purchasable"},
        ) from exc
    except cart_service.InsufficientStock as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "cart.insufficient_stock"},
        ) from exc
    except cart_service.DesignUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "cart.design_unavailable"},
        ) from exc
    except cart_service.ArtworkUnavailable as exc:
        # Missing or another session's — indistinguishable on purpose (anti-enumeration), exactly
        # as `cart.design_unavailable` above.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "cart.artwork_unavailable"},
        ) from exc
    except cart_service.ArtworkUnreadable as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "cart.artwork_unreadable"},
        ) from exc
    except cart_service.ArtworkRequired as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "cart.artwork_required"},
        ) from exc
    except cart_service.ArtworkNotAllowed as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "cart.artwork_not_allowed"},
        ) from exc
    except cart_service.WarningsNotAcknowledged as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "cart.artwork_warnings_unacknowledged"},
        ) from exc
    except virusscan.AssetInfected as exc:
        # A state conflict, not a bad request: the line is well-formed and the file is the problem
        # (§9). The scan's own code, so the staff surfaces and this one say the same thing.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code},
        ) from exc
    except personalization.SetNotFound as exc:
        # A roster that does not exist, or belongs to another session: the same generic 404
        # `/personalization-sets` and `/pricing/quote` give, so the cart cannot enumerate rosters.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": exc.code},
        ) from exc
    except personalization.PersonalizationError as exc:
        # An empty roster (`personalization.set_empty`) — a specific refusal carrying its own code,
        # never a line silently created at some quantity nobody chose (§13.1).
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    except cart_service.QuantityDerived as exc:
        # Phase-6 Q5: a personalised line's quantity is its roster's row count.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "cart.quantity_derived"},
        ) from exc
    except design_validation.DesignValidationError as exc:
        # Rule 3 at the cart boundary: a saved design re-validated at add-time can be rejected even
        # if it was valid when saved (the stole/colours/DB state may have changed since, §13.1).
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    except cart_service.CartItemNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "cart.item_not_found"},
        ) from exc
    except cart_service.EmptyCart as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "cart.empty"},
        ) from exc
    except pricing.CouponError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc


@router.get("")
async def get_cart(
    locale: Locale = Query("ar"),
    owner: CartOwner = Depends(get_cart_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> CartOut:
    return await _respond(db, redis, locale, cart_service.get_or_create_cart(db, owner))


@router.post("/items", status_code=status.HTTP_201_CREATED)
async def add_item(
    payload: AddItemRequest,
    locale: Locale = Query("ar"),
    owner: CartOwner = Depends(get_cart_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> CartOut:
    # Exactly one of variant_id / design_id / personalization_set_id is set (AddItemRequest).
    if payload.personalization_set_id is not None:
        # No quantity: it is the roster's row count, derived server-side (phase-6 Q5).
        load_cart = cart_service.add_personalization_item(db, owner, payload.personalization_set_id)
    elif payload.design_id is not None:
        load_cart = cart_service.add_design_item(db, owner, payload.design_id, payload.quantity)
    else:
        load_cart = cart_service.add_item(
            db,
            owner,
            payload.variant_id,
            payload.quantity,
            uploaded_asset_id=payload.uploaded_asset_id,
            acknowledged_warnings=payload.acknowledged_warnings,
        )
    return await _respond(db, redis, locale, load_cart)


@router.patch("/items/{item_id}")
async def update_item(
    item_id: uuid.UUID,
    payload: UpdateItemRequest,
    locale: Locale = Query("ar"),
    owner: CartOwner = Depends(get_cart_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> CartOut:
    return await _respond(
        db, redis, locale, cart_service.update_item(db, owner, item_id, payload.quantity)
    )


@router.delete("/items/{item_id}")
async def remove_item(
    item_id: uuid.UUID,
    locale: Locale = Query("ar"),
    owner: CartOwner = Depends(get_cart_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> CartOut:
    return await _respond(db, redis, locale, cart_service.remove_item(db, owner, item_id))


@router.post("/coupon")
async def apply_coupon(
    payload: ApplyCouponRequest,
    locale: Locale = Query("ar"),
    owner: CartOwner = Depends(get_cart_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> CartOut:
    return await _respond(
        db, redis, locale, cart_service.apply_coupon(db, redis, owner, payload.code)
    )


@router.delete("/coupon")
async def remove_coupon(
    locale: Locale = Query("ar"),
    owner: CartOwner = Depends(get_cart_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> CartOut:
    return await _respond(db, redis, locale, cart_service.remove_coupon(db, owner))


@router.put("/rush")
async def set_rush(
    payload: SetRushRequest,
    locale: Locale = Query("ar"),
    owner: CartOwner = Depends(get_cart_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> CartOut:
    """§4's ``rush_fee(if requested)`` — set or clear the request, then re-price (Rule 2).

    Returns the whole re-priced cart like every other mutation here, so the customer sees the new
    total in the same round trip that set the flag; nothing about the fee travels in the request.
    """
    return await _respond(db, redis, locale, cart_service.set_rush(db, owner, payload.rush))
