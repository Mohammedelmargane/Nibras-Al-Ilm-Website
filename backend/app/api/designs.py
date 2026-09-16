"""Design save / resume / share routes (SPEC §3, §5.3, §13).

Session-scoped like the cart: a design belongs to a registered user or a guest session (Q6). The
router is CSRF-guarded (``require_csrf`` — a session on every method, the token on state-changing
ones). ``POST``/``PUT`` are design **saves** and are Redis rate-limited by client IP (§13.4). The
business logic lives in ``services/design``; this layer resolves the owner, handles thumbnail
storage (decode the ``data:`` URL → validate by magic bytes → persist the **URL only**, never
base64, §13.3), rate-limits, and maps domain errors to machine ``{"code": …}`` keys.

Ownership scoping is the anti-enumeration boundary: ``GET /designs/{id}`` on a design this session
does not own returns the same generic ``404`` as a missing one. Resume-by-``share_token`` is the
one path that crosses sessions — that token is the credential (§3).

``POST /from-template`` (§5.7) is the one create that supplies no canvas: it names a shop template
and the server copies that row's stole, method and canvas into a **new** design this session owns,
re-validated like any other save (Rule 3).
"""

from __future__ import annotations

import base64
import binascii
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_session_required, get_redis_client, require_csrf
from app.core.config import settings
from app.core.imagetype import sniff_image
from app.core.ratelimit import RateLimiter
from app.core.session import SessionData
from app.core.storage import get_storage
from app.db.session import get_session
from app.models.design import Design
from app.schemas.design import (
    DesignCreateRequest,
    DesignFromTemplateRequest,
    DesignOut,
    DesignUpdateRequest,
)
from app.schemas.guided import GuidedOrderRequest
from app.services import design as design_service
from app.services import design_validation, guided
from app.services.design import DesignOwner

router = APIRouter(prefix="/designs", tags=["designs"], dependencies=[Depends(require_csrf)])

# A thumbnail is a small preview; cap the decoded bytes so a crafted data URL can't exhaust memory.
_MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024


async def get_design_owner(
    request: Request,
    session: SessionData = Depends(get_current_session_required),
) -> DesignOwner:
    """Resolve the design owner: a registered ``user_id`` or the guest ``session_id`` (Q6)."""
    if session.user_id is not None and not session.is_guest:
        return DesignOwner(user_id=uuid.UUID(session.user_id), session_id=None)
    session_id = request.cookies.get(settings.session_cookie_name)
    return DesignOwner(user_id=None, session_id=session_id)


async def _enforce_save_rate_limit(request: Request, redis: Redis) -> None:
    """Fixed-window rate limit design saves by client IP (§13.4)."""
    client_ip = request.client.host if request.client else "unknown"
    limiter = RateLimiter(redis)
    allowed = await limiter.hit(
        f"ratelimit:design_save:{client_ip}",
        limit=settings.design_save_rate_limit_max,
        window_seconds=settings.design_save_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "design.rate_limited"},
        )


def _store_thumbnail(data_url: str | None) -> str | None:
    """Decode a ``data:`` URL, validate it by magic bytes, store it, and return its public URL.

    ``None`` in → ``None`` out (no thumbnail). The base64 payload is decoded and the **bytes** are
    stored via the ``StorageBackend``; base64 is never persisted or returned (§13.3). The image is
    validated by content, not the declared type (§13.6).
    """
    if data_url is None:
        return None
    # Accept a full ``data:<type>;base64,<payload>`` URL or a bare base64 payload.
    payload = (
        data_url.split(",", 1)[1] if data_url.startswith("data:") and "," in data_url else data_url
    )
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={"code": "design.thumbnail_unsupported_type"},
        ) from exc
    if len(data) > _MAX_THUMBNAIL_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={"code": "design.thumbnail_too_large"},
        )
    sniffed = sniff_image(data)
    if sniffed is None:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={"code": "design.thumbnail_unsupported_type"},
        )
    content_type, extension = sniffed
    storage = get_storage()
    return storage.save(f"designs/{uuid.uuid4()}.{extension}", data, content_type=content_type)


async def _to_out(db: AsyncSession, design: Design) -> DesignOut:
    """The design as a client sees it — the **one** place a stored canvas leaves this router.

    Every route below returns through here, which is what lets T10's single change cover resume by
    id, resume by ``share_token``, a template load and both saves: each image object's ``src`` is
    re-minted from its ``UploadedAsset`` because ``assets/`` is a signed prefix and the address
    Fabric serialized months ago no longer opens anything (§13.5,
    ``services.design.with_live_image_sources``).

    ``thumbnail_url`` is handed back as stored: ``designs/`` is deliberately **not** a signed prefix
    (D21) — a thumbnail is generated rather than uploaded, and it is the one public object rendered
    on a page with no session at all, the §7 class link.
    """
    return DesignOut(
        id=design.id,
        stole_base_id=design.stole_base_id,
        method=design.method.value,
        canvas_json=await design_service.with_live_image_sources(db, design.canvas_json),
        thumbnail_url=design.thumbnail_url,
        share_token=design.share_token,
        created_at=design.created_at,
        updated_at=design.updated_at,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_design(
    payload: DesignCreateRequest,
    request: Request,
    owner: DesignOwner = Depends(get_design_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> DesignOut:
    await _enforce_save_rate_limit(request, redis)
    thumbnail_url = _store_thumbnail(payload.thumbnail_data_url)
    try:
        design = await design_service.create_design(
            db,
            owner,
            stole_base_id=payload.stole_base_id,
            method=payload.method,
            canvas_json=payload.canvas_json,
            thumbnail_url=thumbnail_url,
        )
    except design_validation.DesignValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    await db.commit()
    return await _to_out(db, design)


@router.post("/from-brief", status_code=status.HTTP_201_CREATED)
async def create_design_from_brief(
    payload: GuidedOrderRequest,
    request: Request,
    owner: DesignOwner = Depends(get_design_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> DesignOut:
    """Build a design from the guided steps (T43) — the customer answers, the server lays it out.

    The same rate limit and the same validation as any other design save: what comes back is an
    ordinary design, which is what lets a guided order use the cart, the §4 pricing, the §8 proof
    gate and the §6 production pipeline unchanged. ``guided.*`` codes are what this flow alone can
    refuse (a side the stole does not have, a brief with nothing on it); ``design.*`` codes are the
    shared validator's, and mean the same here as in the editor.
    """
    await _enforce_save_rate_limit(request, redis)
    brief = guided.Brief(
        sides=tuple(
            guided.SideBrief(
                panel_index=side.panel_index,
                text=side.text,
                font_family=side.font_family,
                fill=side.fill,
                personalise=side.personalise,
            )
            for side in payload.sides
        ),
        note=payload.note,
        reference_asset_id=payload.reference_asset_id,
    )
    try:
        design = await guided.create_guided_design(
            db,
            owner,
            stole_base_id=payload.stole_base_id,
            method=payload.method,
            brief=brief,
        )
    except guided.GuidedError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    except design_validation.DesignValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    await db.commit()
    return await _to_out(db, design)


@router.post("/from-template", status_code=status.HTTP_201_CREATED)
async def create_design_from_template(
    payload: DesignFromTemplateRequest,
    request: Request,
    owner: DesignOwner = Depends(get_design_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> DesignOut:
    """Start a design from a shop template (§5.7) — the copy is made server-side.

    Declared **before** ``GET /designs/{design_id}`` for readability only; the two cannot collide
    (different methods). Rate-limited on the same budget as any other design save, because it
    writes a row (§13.4). A retired or unknown template answers one uniform 404 — shop content that
    is no longer offered, with nothing to learn from the difference.
    """
    await _enforce_save_rate_limit(request, redis)
    try:
        design = await design_service.create_design_from_template(
            db, owner, template_id=payload.template_id
        )
    except design_service.TemplateNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "design.template_not_found"},
        ) from exc
    except design_validation.DesignValidationError as exc:
        # A stale template fails exactly as the customer's own design would, with its own code.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    await db.commit()
    return await _to_out(db, design)


@router.get("/shared/{share_token}")
async def get_shared_design(
    share_token: str,
    db: AsyncSession = Depends(get_session),
) -> DesignOut:
    """Resume a design by its share credential (§3) — any session with the token."""
    try:
        design = await design_service.get_design_by_token(db, share_token)
    except design_service.DesignNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "design.not_found"},
        ) from exc
    return await _to_out(db, design)


@router.get("/{design_id}")
async def get_design(
    design_id: uuid.UUID,
    owner: DesignOwner = Depends(get_design_owner),
    db: AsyncSession = Depends(get_session),
) -> DesignOut:
    try:
        design = await design_service.get_design(db, owner, design_id)
    except design_service.DesignNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "design.not_found"},
        ) from exc
    return await _to_out(db, design)


@router.put("/{design_id}")
async def update_design(
    design_id: uuid.UUID,
    payload: DesignUpdateRequest,
    request: Request,
    owner: DesignOwner = Depends(get_design_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> DesignOut:
    await _enforce_save_rate_limit(request, redis)
    thumbnail_url = _store_thumbnail(payload.thumbnail_data_url)
    try:
        design = await design_service.update_design(
            db,
            owner,
            design_id,
            stole_base_id=payload.stole_base_id,
            method=payload.method,
            canvas_json=payload.canvas_json,
            thumbnail_url=thumbnail_url,
        )
    except design_service.DesignNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "design.not_found"},
        ) from exc
    except design_validation.DesignValidationError as exc:
        # Only a stole that does not exist reaches here: an autosave is not otherwise validated.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code},
        ) from exc
    await db.commit()
    # ``updated_at`` is server-computed via ``onupdate`` and expired at flush; refresh it inside the
    # async context so the sync serializer doesn't trigger a lazy load (MissingGreenlet).
    await db.refresh(design)
    return await _to_out(db, design)
