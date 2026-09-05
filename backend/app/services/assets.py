"""Uploaded-asset service — customer image upload and the §5.7 DPI report (SPEC §5.7, §13).

Four jobs, all web-agnostic (the router does HTTP; this does the work):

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
4. **Offer background removal** (§5.7, phase-5 Q8): a plain white-background threshold to alpha,
   behind a ``Setting`` flag, producing a **new** asset while the original is retained. Model-based
   removal is **closed, not pending** (phase-7 D5, 2026-09-04 — deferred three times, closed rather
   than carried); :func:`remove_white_background` is the whole algorithm and records where its
   honest limits are.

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

from PIL import Image, ImageChops, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.imagetype import sniff_image
from app.core.storage import StorageBackend
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.setting import Setting
from app.services.render.settings import to_bool

# --- Error codes (machine keys the client localizes; no user-facing literals) ------------------

ASSET_TOO_LARGE = "asset.too_large"
ASSET_UNSUPPORTED_TYPE = "asset.unsupported_type"
ASSET_UNREADABLE = "asset.unreadable"
ASSET_NOT_FOUND = "asset.not_found"
ASSET_RATE_LIMITED = "asset.rate_limited"
ASSET_BACKGROUND_REMOVAL_DISABLED = "asset.background_removal_disabled"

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

# §5.7 "offer background removal", as phase-5 Q8 resolved it: a plain white-background threshold,
# **off by default** because whether it helps depends on what a shop's customers actually upload,
# and a destructive-looking transform should be something the shop turns on deliberately. The
# threshold is the channel level at or above which a pixel counts as background; 240 leaves room
# for JPEG ringing and scanner haze around a logo without eating light grey artwork.
BACKGROUND_REMOVAL_SETTING = "configurator.background_removal"
BACKGROUND_REMOVAL_THRESHOLD_SETTING = "configurator.background_removal_threshold"
_DEFAULT_BACKGROUND_REMOVAL_THRESHOLD = 240.0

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


class BackgroundRemovalDisabled(AssetError):
    """The shop has not switched on ``configurator.background_removal`` (Rule 4)."""

    code = ASSET_BACKGROUND_REMOVAL_DISABLED


# --- Ownership ---------------------------------------------------------------------------------


@dataclass
class AssetOwner:
    """Who an asset belongs to: a registered user **or** a guest session (never neither).

    The same shape as ``services.design.DesignOwner``, deliberately a sibling type rather than an
    import — an asset is not a design, and the two resources scope independently.
    """

    user_id: uuid.UUID | None
    session_id: str | None


def owner_from_session(
    *, user_id: str | None, is_guest: bool, session_cookie: str | None
) -> AssetOwner:
    """Resolve the asset owner from a session: a registered ``user_id``, else the guest cookie.

    The one place this mapping lives, because three routers now need it: ``/assets`` (upload and
    read), ``/pricing/quote`` and, through the cart, checkout. A copy per router is how the guest
    branch would come to mean something slightly different in one of them, and an asset that
    validates on the quote but not at checkout is the worst possible time to find that out.
    """
    if user_id is not None and not is_guest:
        return AssetOwner(user_id=uuid.UUID(user_id), session_id=None)
    return AssetOwner(user_id=None, session_id=session_cookie)


def owns(owner: AssetOwner, asset: UploadedAsset) -> bool:
    """Whether ``owner`` may use ``asset`` (its user, or a matching guest session).

    Public because the **design validator** asks the same question on every quote (Phase-5 T10): an
    image object may only reference an asset this session owns, or one customer could print
    another's photograph. One predicate, so "may read it" and "may print it" cannot drift apart.
    """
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


async def background_removal_enabled(db: AsyncSession) -> bool:
    """Whether the shop offers §5.7 background removal (Rule 4). Off unless a row says otherwise."""
    raw = await db.scalar(select(Setting.value).where(Setting.key == BACKGROUND_REMOVAL_SETTING))
    return to_bool(raw, False)


async def background_removal_threshold(db: AsyncSession) -> int:
    """The channel level at/above which a pixel counts as background, clamped to 0–255 (Rule 4)."""
    value = await _setting_float(
        db, BACKGROUND_REMOVAL_THRESHOLD_SETTING, _DEFAULT_BACKGROUND_REMOVAL_THRESHOLD
    )
    return int(max(0.0, min(255.0, value)))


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


# --- §5.7 background removal (phase-5 Q8) ------------------------------------------------------


def remove_white_background(data: bytes, *, threshold: int) -> bytes:
    """Knock a white background out to alpha and return PNG bytes (§5.7, phase-5 Q8).

    A pixel becomes transparent when **every** RGB channel is at or above ``threshold`` — a plain
    per-pixel test, no segmentation, no model. That is deliberately the whole algorithm: the product
    owner deferred model-based removal (2026-08-24) on the grounds that photo uploads are the least
    certain assumption in the product, and this covers what customers actually put on a stole —
    logos and clip-art-like marks on a white field. **The deferral is now a closure** (phase-7 D5,
    2026-09-04): the condition it was waiting on — evidence that photo uploads are real demand —
    cannot be met before launch, because there is no production traffic to produce it.

    **Its limits are the feature, not a defect to paper over.** A photograph with a busy background
    comes back visibly unimproved, and a mark with white *inside* it (the middle of an O, a white
    highlight) goes transparent along with the background, because nothing here knows the difference
    between "outside the artwork" and "white". If customers start bringing images the threshold
    cannot handle, that is the evidence that justifies the model — and it is the one trigger that
    reopens the closed decision. Until then this function is the feature, not a placeholder for it.

    Unlike everything else in this module, this **decodes** the image. Pillow's own
    ``MAX_IMAGE_PIXELS`` guard bounds that, and the caller maps a refusal to ``asset.unreadable``.
    """
    try:
        with Image.open(BytesIO(data)) as opened:
            image = opened.convert("RGBA")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise UnreadableAsset(str(exc)) from exc

    # Split/merge rather than a per-pixel Python loop: a 12-megapixel upload would otherwise be tens
    # of millions of interpreter round-trips inside a request.
    red, green, blue, alpha = image.split()
    level = max(0, min(255, threshold))
    # 255 where the channel is *below* the threshold (i.e. this pixel is content, keep it opaque).
    masks = [band.point(lambda value: 255 if value < level else 0) for band in (red, green, blue)]
    # A pixel is background only when all three channels are pale, so keep it if ANY channel is not.
    keep = ImageChops.lighter(ImageChops.lighter(masks[0], masks[1]), masks[2])
    # Multiplying preserves an alpha the source already had: a transparent pixel stays transparent.
    image.putalpha(ImageChops.multiply(alpha, keep))

    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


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
    leaves an object behind. ``virus_scan_status`` is recorded ``pending`` and advanced by the §9
    scan job, which the **route** enqueues after its commit (``api/assets``): this function may be
    called inside a transaction that has not committed, and the job opens its own session.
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


async def create_background_removed_asset(
    db: AsyncSession,
    owner: AssetOwner,
    asset: UploadedAsset,
    *,
    storage: StorageBackend,
) -> UploadedAsset:
    """Store a background-removed copy of ``asset`` as a **new** row (§5.7, phase-5 Q8).

    The original is retained, always. Removal is lossy and its limits are real (see
    :func:`remove_white_background`), so a customer who does not like the result needs the file they
    uploaded still to be there — and a design already referencing the original must keep rendering.
    The copy is an ordinary ``UploadedAsset`` owned by the same owner, so every rule that governs an
    upload governs it too: the DPI report, the ownership check, the §5.7 validator rules.

    Its ``preflight_result`` is rebuilt from the *result's* pixels against the *current* thresholds,
    rather than copied: knocking out a background changes nothing about resolution, but reading it
    back is what keeps the record a statement about this file rather than about its ancestor.

    Raises :class:`BackgroundRemovalDisabled` when the shop has not switched the feature on.
    """
    if not await background_removal_enabled(db):
        raise BackgroundRemovalDisabled(BACKGROUND_REMOVAL_SETTING)

    source = storage.read(asset.storage_key)
    data = remove_white_background(source, threshold=await background_removal_threshold(db))
    # Re-measured from the produced bytes rather than trusting the input's record — the same
    # "identify what you actually hold" discipline the upload path follows (§13.6).
    content_type, extension, (width_px, height_px) = intrinsic_size(data)
    thresholds = await dpi_thresholds(db)

    key = f"assets/{uuid.uuid4().hex}.{extension}"
    url = storage.save(key, data, content_type=content_type)
    derived = UploadedAsset(
        user_id=asset.user_id,
        session_id=asset.session_id,
        original_filename=asset.original_filename,
        stored_url=url,
        storage_key=key,
        mime=content_type,
        size_bytes=len(data),
        preflight_result=build_preflight(width_px, height_px, thresholds=thresholds),
        virus_scan_status=VirusScanStatus.pending,
    )
    db.add(derived)
    try:
        await db.flush()
    except Exception:
        storage.delete(key)
        raise
    return derived


async def get_asset(db: AsyncSession, owner: AssetOwner, asset_id: uuid.UUID) -> UploadedAsset:
    """Load an asset this owner may read, or raise :class:`AssetNotFound`.

    An asset this owner does **not** own raises the same error as a missing one — never reveal that
    another owner's asset exists (the anti-enumeration boundary ``services/design`` already sets).
    """
    asset = await db.get(UploadedAsset, asset_id)
    if asset is None or not owns(owner, asset):
        raise AssetNotFound(str(asset_id))
    return asset
