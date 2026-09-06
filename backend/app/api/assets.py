"""Customer image upload + the §5.7 DPI report (SPEC §5.7, §13.3, §13.4, §13.6).

Session-scoped exactly like ``/designs``: an asset belongs to a registered user or a guest session
(phase-5 Q11 / Phase-3 Q6). The router is CSRF-guarded (``require_csrf``), the upload is Redis
rate-limited by client IP (§13.4), and the business logic lives in ``services/assets`` — this layer
resolves the owner, bounds the request body, and maps domain errors to machine ``{"code": …}`` keys.

Ownership scoping is the anti-enumeration boundary: ``GET /assets/{id}`` on an asset this session
does not own returns the same generic ``404`` as a missing one. There is no shared-token path here
— an asset is not shareable content; the design that references it is (§3).

``GET /assets/{id}/dpi-report`` answers §5.7's actual question, which is stated at **placed** size:
a 1200 px image is sharp at 100 mm and unprintable at 250 mm, so scaling up in the editor is what
makes it fail. Read-only and cheap, so the editor can re-ask it live as the customer drags a handle.
The **enforcing** copy of this check is the T10 validator on every quote — a client that never calls
this route cannot thereby submit an under-resolution design (Rule 3).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_session_required, get_redis_client, require_csrf
from app.core.config import settings
from app.core.ratelimit import RateLimiter
from app.core.session import SessionData
from app.core.storage import get_storage
from app.db.session import get_session
from app.models.asset import UploadedAsset
from app.schemas.design import DpiReportOut, UploadedAssetOut
from app.services import assets as asset_service
from app.services import virusscan
from app.services.assets import AssetOwner

router = APIRouter(prefix="/assets", tags=["assets"], dependencies=[Depends(require_csrf)])

# The HTTP status each domain refusal maps to. The service owns *what* is wrong; the router owns
# only how that reads over the wire.
_ERROR_STATUS = {
    asset_service.ASSET_TOO_LARGE: status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
    asset_service.ASSET_UNSUPPORTED_TYPE: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    asset_service.ASSET_UNREADABLE: status.HTTP_422_UNPROCESSABLE_CONTENT,
    asset_service.ASSET_NOT_FOUND: status.HTTP_404_NOT_FOUND,
    # A shop that has not switched the feature on is a *state* conflict, not a bad request: the
    # asset and the request are both fine, the capability is off (Rule 4).
    asset_service.ASSET_BACKGROUND_REMOVAL_DISABLED: status.HTTP_409_CONFLICT,
}


async def get_asset_owner(
    request: Request,
    session: SessionData = Depends(get_current_session_required),
) -> AssetOwner:
    """Resolve the asset owner: a registered ``user_id`` or the guest ``session_id`` (Q6)."""
    return asset_service.owner_from_session(
        user_id=session.user_id,
        is_guest=session.is_guest,
        session_cookie=request.cookies.get(settings.session_cookie_name),
    )


def _http_error(exc: asset_service.AssetError) -> HTTPException:
    return HTTPException(
        status_code=_ERROR_STATUS.get(exc.code, status.HTTP_422_UNPROCESSABLE_CONTENT),
        detail={"code": exc.code},
    )


async def enforce_upload_rate_limit(
    request: Request, redis: Redis, *, bucket: str = "asset_upload", code: str | None = None
) -> None:
    """Fixed-window rate limit uploads by client IP (§13.4).

    Shared with ``api/uploads`` (Phase-7 T5) rather than copied: the §9 artwork upload is the same
    kind of request against the same budget, and two limiters drifting apart is how one of them
    quietly stops being a limit. ``bucket`` keeps the two counters separate so a customer placing
    images in the editor and a customer sending a print file do not spend each other's allowance;
    ``code`` is the machine key the refusal carries, defaulting to the §5.7 one.
    """
    client_ip = request.client.host if request.client else "unknown"
    limiter = RateLimiter(redis)
    allowed = await limiter.hit(
        f"ratelimit:{bucket}:{client_ip}",
        limit=settings.asset_upload_rate_limit_max,
        window_seconds=settings.asset_upload_rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": code or asset_service.ASSET_RATE_LIMITED},
        )


def _to_out(asset: UploadedAsset) -> UploadedAssetOut:
    """The asset as the editor sees it, with a **freshly signed** ``stored_url`` (§13.5, T10).

    ``assets/`` is a signed prefix, so the URL on the row — which ``save()`` deliberately persists
    unsigned (D20) — is a 403 if handed out as it stands. It is minted here from ``storage_key``
    rather than re-signed from ``stored_url``, which is stronger: a key cannot be defeated by the
    shop moving ``STORAGE_LOCAL_BASE_URL`` underneath it. The credential is issued at read time and
    never written back.
    """
    return UploadedAssetOut(
        id=asset.id,
        original_filename=asset.original_filename,
        stored_url=get_storage().url_for(asset.storage_key),
        mime=asset.mime,
        size_bytes=asset.size_bytes,
        preflight_result=asset.preflight_result,
        virus_scan_status=asset.virus_scan_status.value,
        created_at=asset.created_at,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_asset(
    file: UploadFile,
    request: Request,
    owner: AssetOwner = Depends(get_asset_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> UploadedAssetOut:
    """Accept one customer image (§5.7). Type is decided by magic bytes, never the name (§13.6)."""
    await enforce_upload_rate_limit(request, redis)
    cap = await asset_service.max_image_bytes(db)
    # Read one byte past the cap: enough to know it was exceeded, without buffering the rest
    # (the admin product-image upload takes the same shape).
    data = await file.read(cap + 1)
    try:
        asset = await asset_service.create_asset(
            db,
            owner,
            filename=file.filename or "",
            data=data,
            storage=get_storage(),
        )
    except asset_service.AssetError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    # §9's scan, off the request path (T4). Enqueued **after** the commit and from the route rather
    # than the service, because the job opens its own session and would not see an uncommitted row
    # — the same reason `admin/production` places the render job here rather than in the service.
    virusscan.enqueue_scan(asset.id)
    return _to_out(asset)


@router.get("/{asset_id}")
async def get_asset(
    asset_id: uuid.UUID,
    owner: AssetOwner = Depends(get_asset_owner),
    db: AsyncSession = Depends(get_session),
) -> UploadedAssetOut:
    try:
        asset = await asset_service.get_asset(db, owner, asset_id)
    except asset_service.AssetError as exc:
        raise _http_error(exc) from exc
    return _to_out(asset)


@router.post("/{asset_id}/remove-background", status_code=status.HTTP_201_CREATED)
async def remove_background(
    asset_id: uuid.UUID,
    request: Request,
    owner: AssetOwner = Depends(get_asset_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> UploadedAssetOut:
    """§5.7 background removal: return a **new** asset with the white field knocked out to alpha.

    The original is never touched — the customer keeps what they uploaded, and any design already
    referencing it keeps rendering. The result is an ordinary asset, so it is owned, preflighted and
    validated exactly like an upload.

    Rate-limited on the upload bucket (§13.4): this decodes and re-encodes an image, so it is the
    most expensive thing a session can ask this router to do. ``409`` when the shop has not enabled
    ``configurator.background_removal`` (Rule 4 — the capability is a row).
    """
    await enforce_upload_rate_limit(request, redis)
    try:
        asset = await asset_service.get_asset(db, owner, asset_id)
        derived = await asset_service.create_background_removed_asset(
            db, owner, asset, storage=get_storage()
        )
    except asset_service.AssetError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    # The derived copy is an ordinary asset (see the service docstring), so it is scanned like one:
    # the knock-out reads and re-encodes the bytes, it does not vouch for them.
    virusscan.enqueue_scan(derived.id)
    return _to_out(derived)


@router.get("/{asset_id}/dpi-report")
async def get_dpi_report(
    asset_id: uuid.UUID,
    width_mm: float = Query(..., gt=0),
    height_mm: float = Query(..., gt=0),
    owner: AssetOwner = Depends(get_asset_owner),
    db: AsyncSession = Depends(get_session),
) -> DpiReportOut:
    """The §5.7 verdict for this asset at a placed size: ``ok`` / ``warn`` / ``fail``."""
    try:
        asset = await asset_service.get_asset(db, owner, asset_id)
        report = asset_service.report_for(
            asset,
            width_mm,
            height_mm,
            thresholds=await asset_service.dpi_thresholds(db),
        )
    except asset_service.AssetError as exc:
        raise _http_error(exc) from exc
    return DpiReportOut(
        status=report.status,
        effective_dpi=report.effective_dpi,
        dpi_x=report.dpi_x,
        dpi_y=report.dpi_y,
        placed_width_mm=report.placed_width_mm,
        placed_height_mm=report.placed_height_mm,
        min_dpi=report.min_dpi,
        warn_dpi=report.warn_dpi,
    )
