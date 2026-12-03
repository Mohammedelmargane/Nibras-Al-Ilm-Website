"""§9 artwork upload — the route an upload order starts at (SPEC §9, §13.3, §13.4, §13.6).

Session-scoped exactly like ``/assets`` and ``/designs``: a file belongs to a registered user or a
guest session, and asking for one this session does not own returns the same generic ``404`` a
missing one does (the anti-enumeration boundary the rest of the platform already holds). The router
is CSRF-guarded and Redis rate-limited by client IP (§13.4), on its own counter so a customer
sending print files and a customer placing images in the editor do not spend each other's budget.

**Why this is not ``POST /assets``.** They write the same table and nothing else about them is the
same. ``/assets`` takes a §5.7 *configurator image* — sniffed by ``core/imagetype``, measured for
DPI at a placed size, and stored under the **public** ``assets/`` prefix because Fabric fetches it
to draw the bitmap. This takes a §9 *finished print file* — sniffed by ``core/artworktype`` against
a shop-editable accepted-type row (Rule 4), preflighted by the six §9 checks, and stored under the
non-public ``artwork/`` prefix, because nobody should be able to fetch a stranger's print file, and
because at the moment it lands nothing has scanned it yet (§13.5).

**Only one thing here is a hard block** (§9): a file that will not open. Everything else is a
warning the customer may accept — print customers frequently know their files are unconventional
and want them printed anyway — and the acknowledgement is taken at cart-add, where the size is
known, not here.

The virus scan is enqueued **after** the commit and from the route rather than the service, because
the job opens its own session and would not see an uncommitted row (the shape ``/assets`` and
``admin/production`` already use).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, status
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.assets import enforce_upload_rate_limit, get_asset_owner
from app.api.deps import get_redis_client, require_csrf
from app.core.artworktype import UnsafeArtwork
from app.core.storage import get_storage
from app.db.session import get_session
from app.models.asset import UploadedAsset
from app.models.catalogue import ProductVariant
from app.schemas.upload import ArtworkAssetOut, PreflightFindingOut
from app.services import artwork as artwork_service
from app.services import assets as asset_service
from app.services import preflight, virusscan
from app.services.assets import AssetOwner

router = APIRouter(prefix="/uploads", tags=["uploads"], dependencies=[Depends(require_csrf)])

# The machine key an artwork upload is refused with, and the status it reads as over the wire. The
# service owns *what* is wrong; this owns only how it is reported.
_ERROR_STATUS = {
    artwork_service.ARTWORK_TOO_LARGE: status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
    artwork_service.ARTWORK_UNSUPPORTED_TYPE: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    # An SVG that can execute, animate or fetch: refused as a *content* problem, not a format one,
    # because the format is fine and the file is not (the `core/svgclipart` precedent).
    UnsafeArtwork.code: status.HTTP_422_UNPROCESSABLE_CONTENT,
    # §9's one hard block.
    preflight.PREFLIGHT_CORRUPT: status.HTTP_422_UNPROCESSABLE_CONTENT,
}

# Its own bucket, so the §5.7 editor uploads and the §9 print-file uploads are limited separately.
_RATE_BUCKET = "artwork_upload"


def _http_error(code: str) -> HTTPException:
    return HTTPException(
        status_code=_ERROR_STATUS.get(code, status.HTTP_422_UNPROCESSABLE_CONTENT),
        detail={"code": code},
    )


async def _ordered_size(db: AsyncSession, variant_id: int | None) -> tuple[float, float] | None:
    """The printed size of the chosen variant, in mm, or ``None`` when none was chosen (D12).

    An unknown variant, or one carrying no dimensions, is **not** an error: it answers ``None``, the
    DPI finding says ``not_checked`` with its reason, and the cart recomputes everything against the
    variant actually ordered. Nothing here is a gate — the gate is at cart-add.
    """
    if variant_id is None:
        return None
    variant = await db.scalar(select(ProductVariant).where(ProductVariant.id == variant_id))
    return preflight.ordered_size(variant)


def _stored_findings(record: dict) -> tuple[preflight.PreflightFinding, ...]:
    """The findings as the upload recorded them, read back off the JSONB."""
    return tuple(
        preflight.PreflightFinding(
            code=item.get("code", ""),
            severity=item.get("severity", ""),
            detail=item.get("detail") or {},
        )
        for item in record.get("findings") or []
        if isinstance(item, dict)
    )


def _to_out(
    asset: UploadedAsset,
    *,
    recomputed: tuple[preflight.PreflightFinding, ...] | None = None,
    ordered: tuple[float, float] | None = None,
) -> ArtworkAssetOut:
    """Shape one artwork row for its owner (see ``schemas/upload`` for what is withheld and why).

    ``recomputed`` replaces the stored findings — that is how a re-ask at a different ordered size
    answers for *that* size without rewriting the row — and ``ordered`` is the size it answered at,
    reported together so the numbers and the size they were measured against can never disagree.
    """
    record = asset.preflight_result or {}
    findings = _stored_findings(record) if recomputed is None else recomputed
    checked_at = (
        record.get("checked_at_size")
        if recomputed is None
        else ({"width_mm": ordered[0], "height_mm": ordered[1]} if ordered else None)
    )
    return ArtworkAssetOut(
        id=asset.id,
        original_filename=asset.original_filename,
        format=record.get("format", ""),
        label=record.get("label", ""),
        mime=asset.mime,
        size_bytes=asset.size_bytes,
        checked_at_size=checked_at,
        findings=[
            PreflightFindingOut(code=f.code, severity=f.severity, detail=f.detail) for f in findings
        ],
        acknowledged_warnings=(
            list(asset.acknowledged_warnings) if asset.acknowledged_warnings is not None else None
        ),
        acknowledged_at=asset.acknowledged_at,
        virus_scan_status=asset.virus_scan_status.value,
        created_at=asset.created_at,
    )


@router.post("/artwork", status_code=status.HTTP_201_CREATED)
async def upload_artwork(
    file: UploadFile,
    request: Request,
    variant_id: int | None = Query(default=None, ge=1),
    owner: AssetOwner = Depends(get_asset_owner),
    db: AsyncSession = Depends(get_session),
    redis: Redis = Depends(get_redis_client),
) -> ArtworkAssetOut:
    """Accept one §9 artwork file and return its preflight report.

    ``variant_id`` is the size the customer has chosen, if they have chosen one — §9's DPI check is
    stated *"at the ordered size"* (D12). Without it the DPI finding says ``not_checked`` and why,
    and cart-add recomputes every finding against the variant actually ordered.
    """
    await enforce_upload_rate_limit(
        request, redis, bucket=_RATE_BUCKET, code=artwork_service.ARTWORK_RATE_LIMITED
    )
    cap = await artwork_service.max_upload_bytes(db)
    # One byte past the cap: enough to know it was exceeded, without buffering the rest.
    data = await file.read(cap + 1)
    try:
        asset = await artwork_service.create_artwork_asset(
            db,
            owner,
            filename=file.filename or "",
            data=data,
            storage=get_storage(),
            ordered=await _ordered_size(db, variant_id),
        )
    except (artwork_service.ArtworkError, UnsafeArtwork) as exc:
        raise _http_error(exc.code) from exc
    except preflight.CorruptArtwork as exc:
        raise _http_error(preflight.PREFLIGHT_CORRUPT) from exc
    await db.commit()
    virusscan.enqueue_scan(asset.id)
    return _to_out(asset)


@router.get("/artwork/{asset_id}")
async def get_artwork(
    asset_id: uuid.UUID,
    variant_id: int | None = Query(default=None, ge=1),
    owner: AssetOwner = Depends(get_asset_owner),
    db: AsyncSession = Depends(get_session),
) -> ArtworkAssetOut:
    """Re-read one artwork file's report, optionally at a different ordered size.

    The §5.7 ``dpi-report`` precedent (``api/assets``), for the same reason: the verdict was never
    the file's property, it is the pairing of the file with a size, so a customer switching from A4
    to A3 must be able to re-ask without re-uploading. Read-only, and **not** the enforcing copy —
    cart-add and checkout recompute these findings whatever this route was asked.
    """
    try:
        asset = await asset_service.get_asset(db, owner, asset_id)
    except asset_service.AssetNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": asset_service.ASSET_NOT_FOUND},
        ) from exc
    ordered = await _ordered_size(db, variant_id)
    try:
        findings = await preflight.findings_for(db, asset, ordered=ordered)
    except preflight.CorruptArtwork as exc:
        # A §5.7 configurator image asked for as artwork. Refused rather than answered from a rule
        # written for something else — the same safe direction `assets.report_for` takes.
        raise _http_error(preflight.PREFLIGHT_CORRUPT) from exc
    return _to_out(asset, recomputed=findings, ordered=ordered)
