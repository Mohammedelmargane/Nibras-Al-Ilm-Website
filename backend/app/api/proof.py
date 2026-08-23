"""Customer proof approval — the §8 tokenised, no-login gate (SPEC §8, §13).

"Proof approval happens via a tokenised link requiring no login." These three routes are that link's
server side: read the proof, approve it, or ask for a change. There is **no session, no CSRF and no
account** — the token *is* the capability, exactly like ``Design.share_token``.

Because the token is the only credential, two properties matter:

* **Uniform 404.** Unknown, superseded and cleared tokens all answer ``proof.not_found``. A distinct
  "expired" or "already used" response would turn the endpoint into an oracle for guessing tokens.
* **Rate limited per IP.** The one surface where a token could be brute-forced, limited like the
  guest order lookup (§13.8).

Approving here is the *only* way ``proof_approved_at`` is ever set, which is what makes §8's hard
gate real: staff cannot click past it (see ``services/admin_orders._CONFIGURED_TRANSITIONS``).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_redis_client
from app.core.config import settings
from app.core.ratelimit import RateLimiter
from app.db.session import get_session
from app.models.order import Order
from app.models.production import ProductionFile, ProductionFileKind
from app.schemas.proof import ProofOut, ProofRejectRequest
from app.services import proof as service

router = APIRouter(prefix="/proof", tags=["proof"])

RATE_LIMITED = "proof.rate_limited"


async def _enforce_rate_limit(request: Request, redis: Redis) -> None:
    """Fixed-window rate limit by client IP — blunts token guessing (§13.4)."""
    client_ip = request.client.host if request.client else "unknown"
    limiter = RateLimiter(redis)
    allowed = await limiter.hit(
        f"ratelimit:proof:{client_ip}",
        limit=settings.proof_rate_limit_max,
        window_seconds=settings.proof_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail={"code": RATE_LIMITED}
        )


def _http_error(exc: service.ProofError) -> HTTPException:
    code = (
        status.HTTP_404_NOT_FOUND
        if isinstance(exc, service.ProofNotFound)
        else status.HTTP_409_CONFLICT
    )
    return HTTPException(status_code=code, detail={"code": exc.code})


async def _proof_url(db: AsyncSession, order: Order) -> str | None:
    item_ids = [item.id for item in order.items if item.design_id is not None]
    if not item_ids:
        return None
    row = await db.scalar(
        select(ProductionFile)
        .where(
            ProductionFile.order_item_id.in_(item_ids),
            ProductionFile.kind == ProductionFileKind.proof,
        )
        .order_by(ProductionFile.generated_at.desc())
    )
    return row.file_url if row is not None else None


async def _out(db: AsyncSession, order: Order) -> ProofOut:
    item = next((item for item in order.items if item.design_id is not None), None)
    snapshot = (item.product_snapshot or {}) if item is not None else {}
    return ProofOut(
        order_number=order.order_number,
        status=order.status.value,
        proof_url=await _proof_url(db, order),
        proof_sent_at=order.proof_sent_at,
        proof_approved_at=order.proof_approved_at,
        is_pending=order.status.value == "proof_sent",
        quantity=item.quantity if item is not None else 0,
        method=snapshot.get("method"),
        stole_name_ar=snapshot.get("stole_name_ar"),
        stole_name_en=snapshot.get("stole_name_en"),
        stole_hex=snapshot.get("hex"),
    )


@router.get("/{token}")
async def read_proof(
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> ProofOut:
    """The proof under review — no login, the token is the capability (§8)."""
    await _enforce_rate_limit(request, redis)
    try:
        order = await service.load_by_token(db, token)
    except service.ProofError as exc:
        raise _http_error(exc) from exc
    return await _out(db, order)


@router.post("/{token}/approve")
async def approve_proof(
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> ProofOut:
    """The customer approves — the only path that opens the §8 production gate."""
    await _enforce_rate_limit(request, redis)
    try:
        order = await service.approve(db, token)
    except service.ProofError as exc:
        raise _http_error(exc) from exc
    # Build the response while the graph is still loaded, then commit: a refresh after commit would
    # expire the relationships and lazy-load them outside the async context.
    out = await _out(db, order)
    await db.commit()
    return out


@router.post("/{token}/reject")
async def reject_proof(
    token: str,
    request: Request,
    payload: ProofRejectRequest | None = None,
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> ProofOut:
    """The customer asks for a change: the order goes back to pre-proof, and this link dies."""
    await _enforce_rate_limit(request, redis)
    try:
        order = await service.reject(db, token, note=payload.note if payload else None)
    except service.ProofError as exc:
        raise _http_error(exc) from exc
    out = await _out(db, order)
    await db.commit()
    return out
