"""Public pricing quote route (SPEC §4, §13.4).

``POST /pricing/quote`` is the frontend's single source of prices (Rule 2) — unauthenticated,
idempotent, and side-effect-free (it writes no DB state, so it carries no CSRF requirement). It is
Redis rate-limited because it is public and cheap to abuse (§13.4). Business logic lives in
``services/pricing``; this handler only enforces the limit and maps domain errors to machine
``{"code": …}`` keys the client localizes.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_session, get_redis_client
from app.core.config import settings
from app.core.ratelimit import RateLimiter
from app.core.session import SessionData
from app.db.session import get_session
from app.schemas.pricing import PriceBreakdown, QuoteRequest
from app.services import assets as asset_service
from app.services import design_validation
from app.services import personalization as personalization_service
from app.services import pricing as pricing_service

router = APIRouter(prefix="/pricing", tags=["pricing"])


async def _enforce_quote_rate_limit(request: Request, redis: Redis) -> None:
    """Fixed-window rate limit the quote endpoint by client IP (§13.4)."""
    client_ip = request.client.host if request.client else "unknown"
    limiter = RateLimiter(redis)
    allowed = await limiter.hit(
        f"ratelimit:quote:{client_ip}",
        limit=settings.quote_rate_limit_max,
        window_seconds=settings.quote_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "pricing.rate_limited"},
        )


def _asset_owner(request: Request, session: SessionData | None) -> asset_service.AssetOwner | None:
    """Who is asking, for the §5.7 image-asset check only (Phase-5 T10).

    The session is **optional** here and stays so: this route is deliberately unauthenticated, and
    pricing a stole with text on it is not something a customer should need an account or even a
    cookie for. It is resolved only because a design carrying a customer image must be checked
    against whoever uploaded it, and ``None`` simply means such a design cannot be quoted — which
    is the safe direction, and unreachable from the editor, which always has a session.
    """
    if session is None:
        return None
    return asset_service.owner_from_session(
        user_id=session.user_id,
        is_guest=session.is_guest,
        session_cookie=request.cookies.get(settings.session_cookie_name),
    )


@router.post("/quote")
async def create_quote(
    payload: QuoteRequest,
    request: Request,
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
    session: SessionData | None = Depends(get_current_session),
) -> PriceBreakdown:
    await _enforce_quote_rate_limit(request, redis)
    try:
        return await pricing_service.quote(
            db, redis, payload, asset_owner=_asset_owner(request, session)
        )
    except design_validation.DesignValidationError as exc:
        # An invalid configured design (§13.1 / §5.8) — the client localizes the specific code.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    except personalization_service.SetNotFound as exc:
        # A design line naming a set that does not exist, or belongs to someone else: the same
        # generic 404 `/personalization-sets` gives, so a quote cannot be used to enumerate
        # rosters — and never a quote that silently drops the per-unit fee (§13.1, Rule 3).
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": exc.code},
        ) from exc
    except pricing_service.VariantNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "pricing.variant_not_found"},
        ) from exc
    except pricing_service.ItemNotPurchasable as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "pricing.item_not_purchasable"},
        ) from exc
    except pricing_service.CouponError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
