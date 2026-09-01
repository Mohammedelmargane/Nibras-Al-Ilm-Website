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

import mimetypes
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_redis_client
from app.core.config import settings
from app.core.ratelimit import RateLimiter
from app.core.storage import get_storage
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


async def _proof_row(db: AsyncSession, order: Order) -> ProductionFile | None:
    """The order's most recent proof artefact, or ``None`` while a re-proof is still in flight."""
    item_ids = [item.id for item in order.items if item.design_id is not None]
    if not item_ids:
        return None
    return await db.scalar(
        select(ProductionFile)
        .where(
            ProductionFile.order_item_id.in_(item_ids),
            ProductionFile.kind == ProductionFileKind.proof,
        )
        .order_by(ProductionFile.generated_at.desc())
    )


def _proof_file_url(token: str) -> str:
    """The address of :func:`read_proof_file` — the *only* way this PDF reaches the customer.

    Not ``ProductionFile.file_url``. That is the storage address, and a proof lives under the
    ``production/`` prefix, which §13.5 forbids from being publicly reachable and which
    ``app.main`` therefore does not serve. The customer gets a route behind the same capability
    token as the rest of this router, so reading the proof needs the link — not an order number.
    """
    base = settings.next_public_api_base_url.rstrip("/")
    return f"{base}/proof/{quote(token, safe='')}/file"


async def _out(db: AsyncSession, order: Order, token: str) -> ProofOut:
    item = next((item for item in order.items if item.design_id is not None), None)
    snapshot = (item.product_snapshot or {}) if item is not None else {}
    return ProofOut(
        order_number=order.order_number,
        status=order.status.value,
        proof_url=(_proof_file_url(token) if await _proof_row(db, order) is not None else None),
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
    return await _out(db, order, token)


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
    out = await _out(db, order, token)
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
    out = await _out(db, order, token)
    await db.commit()
    return out


@router.get("/{token}/file")
async def read_proof_file(
    token: str,
    request: Request,
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> Response:
    """Stream the rendered proof PDF to the token holder (§8, §13.5).

    The customer has no account, so the token is the credential here exactly as it is for the three
    routes above — and for the same reason: §8's link "requires no login". What changed is where the
    bytes come from. The proof is a ``ProductionFile`` under the ``production/`` prefix, which §13.5
    puts out of public reach, so it is read back through the storage backend and returned here
    rather than linked to at its storage address.

    Same two protections as the rest of the router: rate limited per IP, and a **uniform 404** for
    an unknown, superseded or cleared token — a distinct answer would make this an oracle. A valid
    token whose proof is missing answers the same way, so the endpoint cannot report on an order it
    has not been given the link to.

    Served ``inline``: the approval page embeds it, which is the whole point of the page. It is a
    PDF this codebase rendered, not user-uploaded bytes, so §13.6's attachment rule is not the
    control in play — ``nosniff`` is, pinning the browser to the type we declare.
    """
    await _enforce_rate_limit(request, redis)
    try:
        order = await service.load_by_token(db, token)
    except service.ProofError as exc:
        raise _http_error(exc) from exc

    row = await _proof_row(db, order)
    if row is None:
        raise _http_error(service.ProofNotFound())
    try:
        data = get_storage().read(row.storage_key)
    except (OSError, ValueError) as exc:
        # Row without bytes: the storage object was pruned, or the key does not resolve. The
        # customer gets the router's one answer rather than a 500 naming a storage path.
        raise _http_error(service.ProofNotFound()) from exc

    filename = f"{order.order_number}-proof.pdf"
    return Response(
        content=data,
        media_type=mimetypes.guess_type(row.storage_key)[0] or "application/octet-stream",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
