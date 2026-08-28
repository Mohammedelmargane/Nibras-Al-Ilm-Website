"""Uploaded-asset service — customer image upload and the §5.7 DPI report (SPEC §5.7, §13).

Three jobs, all web-agnostic (the router does HTTP; this does the work):

1. **Accept an image safely.** The bytes are capped by a ``Setting`` row, identified by their
   **magic bytes** through the shared :mod:`app.core.imagetype` seam — never by the filename or the
   declared ``Content-Type``, both of which are trivially forged (§13.6) — and stored through the
   ``StorageBackend`` so only the URL is persisted, never base64 (§13.3).
2. **Measure it.** The intrinsic pixel dimensions come from the image *header*; see
   :func:`intrinsic_size` for why nothing is ever decoded.
3. **Report its DPI at a placed size** (§5.7). This is the manufacturing rule: a photograph printed
   below 150 DPI on a stole is a reprint, so **below the floor is a block, not a warning** (phase-5
   Q7) — the §5.4 principle that it must be impossible to submit an unmakeable design, applied to
   resolution. Between the floor and the warn level it prints, with a warning.

**The report is a function of the placed size, so it cannot be settled at upload.** A 1200 px image
is 305 DPI across 100 mm and 122 DPI across 250 mm; scaling it up in the editor is what makes it
unprintable. :func:`build_preflight` therefore records what the *file* is — its pixels, the
thresholds in force, and the largest placement each allows — and :func:`report_for` answers the
question for a given placement, on demand and again inside the T10 validator on every quote.

Rule 4: the floor, the warn level and the byte cap are all ``Setting`` rows, so a shop recalibrates
without a deploy. **A missing row falls back to the spec's number, it does not disable the check** —
unlike the §5.4 minimums in ``design_validation`` (which ship at 0 = off because what is too small
to press is measured on the shop's own press, and inventing a number would itself be a hardcoded
manufacturing rule). 150 and 300 are different: SPEC §5.7 states them, so the fallback mirrors the
seed exactly as ``configurator.max_vinyl_colors`` does.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.imagetype import sniff_image
from app.core.storage import StorageBackend
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.setting import Setting

# --- Error codes (machine keys the client localizes; no user-facing literals) ------------------

ASSET_TOO_LARGE = "asset.too_large"
ASSET_UNSUPPORTED_TYPE = "asset.unsupported_type"
ASSET_UNREADABLE = "asset.unreadable"
ASSET_NOT_FOUND = "asset.not_found"
ASSET_RATE_LIMITED = "asset.rate_limited"

# --- Rule-4 Setting keys ----------------------------------------------------------------------

# §5.7's two thresholds. Rows so the shop can recalibrate; the fallbacks are the spec's own numbers
# (see the module docstring on why these do not ship at 0 the way the §5.4 minimums do).
MIN_IMAGE_DPI_SETTING = "configurator.min_image_dpi"
WARN_IMAGE_DPI_SETTING = "configurator.warn_image_dpi"
_DEFAULT_MIN_IMAGE_DPI = 150.0
_DEFAULT_WARN_IMAGE_DPI = 300.0

# The upload cap (§13.6 — "max size configurable"). Not a §5.7 manufacturing limit: it is a
# resource bound, and the shop raises it when customers bring bigger files.
MAX_IMAGE_BYTES_SETTING = "configurator.max_image_bytes"
_DEFAULT_MAX_IMAGE_BYTES = 10 * 1024 * 1024

# Millimetres per inch — the DPI conversion, not a tunable.
_MM_PER_INCH = 25.4

# DPI report verdicts (§5.7 / phase-5 Q7).
STATUS_OK = "ok"
STATUS_WARN = "warn"
STATUS_FAIL = "fail"


# --- Errors ------------------------------------------------------------------------------------


class AssetError(Exception):
    """Base class for uploaded-asset domain errors; ``code`` is the machine error key (§13.1)."""

    code = ASSET_UNREADABLE

    def __init__(self, detail: str = "") -> None:
        super().__init__(detail or self.code)


class AssetTooLarge(AssetError):
    """The upload exceeds the ``configurator.max_image_bytes`` cap."""

    code = ASSET_TOO_LARGE


class UnsupportedAssetType(AssetError):
    """The bytes are not an image format we accept (decided by magic bytes, §13.6)."""

    code = ASSET_UNSUPPORTED_TYPE


class UnreadableAsset(AssetError):
    """The magic bytes matched but the image header could not be parsed."""

    code = ASSET_UNREADABLE


class AssetNotFound(AssetError):
    """No asset with the given id that this owner may read."""

    code = ASSET_NOT_FOUND


# --- Ownership ---------------------------------------------------------------------------------


@dataclass
class AssetOwner:
    """Who an asset belongs to: a registered user **or** a guest session (never neither).

    The same shape as ``services.design.DesignOwner``, deliberately a sibling type rather than an
    import — an asset is not a design, and the two resources scope independently.
    """

    user_id: uuid.UUID | None
    session_id: str | None


def _owns(owner: AssetOwner, asset: UploadedAsset) -> bool:
    """Whether ``owner`` may read ``asset`` (its user, or a matching guest session)."""
    if owner.user_id is not None:
        return asset.user_id == owner.user_id
    return asset.user_id is None and asset.session_id == owner.session_id


# --- Settings ----------------------------------------------------------------------------------


async def _setting_float(db: AsyncSession, key: str, default: float) -> float:
    """Read a positive float ``Setting``; ``default`` when absent, malformed or non-positive."""
    raw = await db.scalar(select(Setting.value).where(Setting.key == key))
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


async def max_image_bytes(db: AsyncSession) -> int:
    """The upload cap in bytes from its ``Setting`` row (Rule 4)."""
    return int(await _setting_float(db, MAX_IMAGE_BYTES_SETTING, _DEFAULT_MAX_IMAGE_BYTES))


@dataclass(frozen=True)
class DpiThresholds:
    """The §5.7 pair in force: below ``minimum`` is a block, below ``warn`` is a warning."""

    minimum: float
    warn: float


async def dpi_thresholds(db: AsyncSession) -> DpiThresholds:
    """Read the §5.7 floor and warn level from their ``Setting`` rows (Rule 4)."""
    return DpiThresholds(
        minimum=await _setting_float(db, MIN_IMAGE_DPI_SETTING, _DEFAULT_MIN_IMAGE_DPI),
        warn=await _setting_float(db, WARN_IMAGE_DPI_SETTING, _DEFAULT_WARN_IMAGE_DPI),
    )


# --- Measuring ---------------------------------------------------------------------------------


def intrinsic_size(data: bytes) -> tuple[str, str, tuple[int, int]]:
    """Identify ``data`` and return ``(content_type, extension, (width_px, height_px))``.

    Raises :class:`UnsupportedAssetType` when the magic bytes are not a format we accept, and
    :class:`UnreadableAsset` when they are but the header will not parse (a truncated or corrupt
    file — which the sniff alone cannot catch, since it only inspects the first few bytes).

    **Nothing is decoded.** ``Image.open`` reads the header and stops, which is all the pixel
    dimensions need, so a decompression bomb never gets to allocate: the byte cap bounds the *file*
    but not the pixel count, and a few megabytes of PNG can declare a gigapixel canvas. Pillow's own
    ``DecompressionBombError`` fires on open for the extreme case and is reported as unreadable.
    """
    sniffed = sniff_image(data)
    if sniffed is None:
        # Validated by content, never by the client-supplied extension or Content-Type (§13.6).
        raise UnsupportedAssetType("magic bytes are not a supported image")
    content_type, extension = sniffed
    try:
        with Image.open(BytesIO(data)) as image:
            width, height = image.size
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise UnreadableAsset(str(exc)) from exc
    if width <= 0 or height <= 0:
        raise UnreadableAsset(f"degenerate dimensions {width}x{height}")
    return content_type, extension, (width, height)


def _dpi(pixels: int, millimetres: float) -> float:
    """Effective dots per inch of ``pixels`` spread across ``millimetres``."""
    return pixels * _MM_PER_INCH / millimetres


def _max_mm(pixels: int, dpi: float) -> float:
    """The widest ``pixels`` can be placed while still resolving at ``dpi``."""
    return pixels * _MM_PER_INCH / dpi


@dataclass
class DpiReport:
    """The §5.7 verdict for one image at one placed size.

    ``effective_dpi`` is the **lower** of the two axes: a placement stretched more in one direction
    is only as sharp as its worst one, and that is the axis the press will show.
    """

    status: str
    effective_dpi: float
    dpi_x: float
    dpi_y: float
    placed_width_mm: float
    placed_height_mm: float
    min_dpi: float
    warn_dpi: float

    @property
    def is_blocking(self) -> bool:
        """Whether this placement must be refused (below the §5.7 floor, phase-5 Q7)."""
        return self.status == STATUS_FAIL


def dpi_report(
    width_px: int,
    height_px: int,
    placed_width_mm: float,
    placed_height_mm: float,
    *,
    thresholds: DpiThresholds,
) -> DpiReport:
    """Report the effective DPI of a ``width_px``x``height_px`` image at a placed size (§5.7).

    ``fail`` below the floor, ``warn`` below the warn level, ``ok`` above. A non-positive placed
    dimension is a degenerate placement, reported as ``fail`` rather than dividing by zero — the
    validator's job is to reject it, not to crash on it.
    """
    if placed_width_mm <= 0 or placed_height_mm <= 0:
        return DpiReport(
            status=STATUS_FAIL,
            effective_dpi=0.0,
            dpi_x=0.0,
            dpi_y=0.0,
            placed_width_mm=placed_width_mm,
            placed_height_mm=placed_height_mm,
            min_dpi=thresholds.minimum,
            warn_dpi=thresholds.warn,
        )
    dpi_x = _dpi(width_px, placed_width_mm)
    dpi_y = _dpi(height_px, placed_height_mm)
    effective = min(dpi_x, dpi_y)
    if effective < thresholds.minimum:
        status = STATUS_FAIL
    elif effective < thresholds.warn:
        status = STATUS_WARN
    else:
        status = STATUS_OK
    return DpiReport(
        status=status,
        effective_dpi=effective,
        dpi_x=dpi_x,
        dpi_y=dpi_y,
        placed_width_mm=placed_width_mm,
        placed_height_mm=placed_height_mm,
        min_dpi=thresholds.minimum,
        warn_dpi=thresholds.warn,
    )


def build_preflight(
    width_px: int,
    height_px: int,
    *,
    thresholds: DpiThresholds,
) -> dict:
    """The upload-time record stored in ``UploadedAsset.preflight_result``.

    Not a verdict — §5.7's rule is stated at *placed* size and an upload has no placement yet (see
    the module docstring). What it records is the file's own pixels, the thresholds that were in
    force when it was accepted, and the same arithmetic inverted: the **largest placement the floor
    allows** (beyond which T10 blocks) and the **largest free of the warn** (the size the editor
    should insert it at). Both are the honest, useful thing to know before the customer places it.
    """
    return {
        "kind": "image_dpi",
        "width_px": width_px,
        "height_px": height_px,
        "min_dpi": thresholds.minimum,
        "warn_dpi": thresholds.warn,
        # Beyond this the placement resolves below the §5.7 floor and is refused.
        "max_placed_width_mm": _max_mm(width_px, thresholds.minimum),
        "max_placed_height_mm": _max_mm(height_px, thresholds.minimum),
        # Up to this the placement is free of the "below 300" warning.
        "ideal_placed_width_mm": _max_mm(width_px, thresholds.warn),
        "ideal_placed_height_mm": _max_mm(height_px, thresholds.warn),
    }


def report_for(
    asset: UploadedAsset,
    placed_width_mm: float,
    placed_height_mm: float,
    *,
    thresholds: DpiThresholds,
) -> DpiReport:
    """The §5.7 report for a stored asset at a placed size, re-read against current thresholds.

    The pixel dimensions come from ``preflight_result``, which is where the header measurement was
    recorded at upload; the thresholds are read fresh, so recalibrating the ``Setting`` rows changes
    every subsequent answer without touching a stored row.
    """
    preflight = asset.preflight_result or {}
    try:
        width_px = int(preflight["width_px"])
        height_px = int(preflight["height_px"])
    except (KeyError, TypeError, ValueError) as exc:
        raise UnreadableAsset("preflight_result carries no pixel dimensions") from exc
    return dpi_report(
        width_px,
        height_px,
        placed_width_mm,
        placed_height_mm,
        thresholds=thresholds,
    )


# --- Persistence -------------------------------------------------------------------------------


async def create_asset(
    db: AsyncSession,
    owner: AssetOwner,
    *,
    filename: str,
    data: bytes,
    storage: StorageBackend,
) -> UploadedAsset:
    """Validate, store and record one customer image; raise an :class:`AssetError` on refusal.

    Order matters: the cap is checked before anything parses the bytes, the type is decided by
    magic bytes (§13.6), and only then does anything touch storage — so a refused upload never
    leaves an object behind. ``virus_scan_status`` is left ``pending``: ClamAV is Phase 7 (§9).
    """
    cap = await max_image_bytes(db)
    if len(data) > cap:
        raise AssetTooLarge(f"{len(data)} bytes exceeds {cap}")
    content_type, extension, (width_px, height_px) = intrinsic_size(data)
    thresholds = await dpi_thresholds(db)

    key = f"assets/{uuid.uuid4().hex}.{extension}"
    url = storage.save(key, data, content_type=content_type)
    asset = UploadedAsset(
        user_id=owner.user_id,
        session_id=None if owner.user_id is not None else owner.session_id,
        original_filename=filename,
        stored_url=url,
        storage_key=key,
        mime=content_type,
        size_bytes=len(data),
        preflight_result=build_preflight(width_px, height_px, thresholds=thresholds),
        virus_scan_status=VirusScanStatus.pending,
    )
    db.add(asset)
    try:
        await db.flush()
    except Exception:
        # Don't leave an orphan object behind if the row can't be written (the admin product-image
        # upload takes the same care).
        storage.delete(key)
        raise
    return asset


async def get_asset(db: AsyncSession, owner: AssetOwner, asset_id: uuid.UUID) -> UploadedAsset:
    """Load an asset this owner may read, or raise :class:`AssetNotFound`.

    An asset this owner does **not** own raises the same error as a missing one — never reveal that
    another owner's asset exists (the anti-enumeration boundary ``services/design`` already sets).
    """
    asset = await db.get(UploadedAsset, asset_id)
    if asset is None or not _owns(owner, asset):
        raise AssetNotFound(str(asset_id))
    return asset
