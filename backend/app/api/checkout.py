"""Checkout route (SPEC §3, §4, §8, §10, §13).

Turns the session cart into an order for guests and registered users. CSRF-guarded and owner-scoped
exactly like ``api/cart`` (it reuses ``get_cart_owner``). Business logic lives in
``services/checkout``; this layer maps domain errors to machine ``{"code": …}`` keys and commits
once per request — a single transaction covering the order, its items/events, the payment row, the
counter increment and the cart consumption. A mapped error commits nothing (the request-scoped
session rolls back at close), so a rejected checkout leaves no partial order.

The §4 price-conflict is a **409** carrying the freshly recomputed breakdown so the client can
re-confirm (Rule 2 — the client's displayed total is never trusted). A **class order** adds one more
refusal shape (§7 item 3): a row that cannot be pressed stops the order with that row's own code and
its index in the table, so the representative knows which name to fix.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.cart import get_cart_owner
from app.api.deps import get_redis_client, require_csrf
from app.db.session import get_session
from app.schemas.checkout import CheckoutRequest, CheckoutResponse, PriceChangedResponse
from app.services import cart as cart_service
from app.services import checkout as checkout_service
from app.services import design_validation, personalization, pricing, shipping
from app.services.cart import CartOwner
from app.services.payments import CardGatewayNotConfigured, OrderCapExceeded

router = APIRouter(prefix="/checkout", tags=["checkout"], dependencies=[Depends(require_csrf)])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_order(
    payload: CheckoutRequest,
    owner: CartOwner = Depends(get_cart_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> CheckoutResponse:
    try:
        response = await checkout_service.place_order(db, redis, owner, payload)
        await db.commit()
        return response
    except cart_service.EmptyCart as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "checkout.empty"},
        ) from exc
    except (cart_service.VariantUnavailable, pricing.VariantNotFound) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "checkout.variant_unavailable"},
        ) from exc
    except (cart_service.ItemNotPurchasable, pricing.ItemNotPurchasable) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "checkout.item_not_purchasable"},
        ) from exc
    except personalization.RowRejected as exc:
        # §7 item 3 at the order boundary: one row of the class table stops the order, and the
        # refusal says **which** row and why (§13.1 — reject, never silently drop a graduate). The
        # located shape `api/personalization` already uses for an import refusal.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code, "row": exc.row_index, "field": exc.field},
        ) from exc
    except personalization.SetNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": exc.code},
        ) from exc
    except personalization.PersonalizationError as exc:
        # A roster emptied between the cart and the checkout (`personalization.set_empty`).
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    except design_validation.DesignValidationError as exc:
        # A configured design that no longer validates at checkout (Rule 3, §13.1) — surface the
        # specific `design.*` code; the transaction rolls back with no order written.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    except cart_service.InsufficientStock as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "checkout.insufficient_stock"},
        ) from exc
    except shipping.NoShippingZone as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "checkout.no_shipping_zone"},
        ) from exc
    except checkout_service.InvalidShippingRate as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "checkout.invalid_shipping_rate"},
        ) from exc
    except pricing.CouponError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    except OrderCapExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "checkout.cod_over_cap"},
        ) from exc
    except CardGatewayNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "checkout.card_unavailable"},
        ) from exc
    except checkout_service.PriceChanged as exc:
        # §4: re-priced total differs from the client's → 409 + fresh breakdown to re-confirm.
        body = PriceChangedResponse(breakdown=exc.breakdown, grand_total=exc.grand_total)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=body.model_dump(),
        ) from exc
