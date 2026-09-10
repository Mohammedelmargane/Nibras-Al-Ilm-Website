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

import enum
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from io import BytesIO

from PIL import Image, ImageChops, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.imagetype import sniff_image
from app.core.logging import get_logger
from app.core.storage import StorageBackend
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.cart import CartItem
from app.models.design import Design
from app.models.order import OrderItem
from app.models.setting import Setting
from app.services import virusscan
from app.services.render.settings import to_bool

_logger = get_logger(__name__)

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


# DPI report verdicts (§5.7 / phase-5 Q7). An enum rather than three loose strings so the wire
# contract can name the closed set: `DpiReportOut.status` is typed with it, which is what puts the
# three values into the OpenAPI schema and lets the T20 contract check hold the frontend's
# `z.enum(["ok", "warn", "fail"])` to them. The module-level aliases are kept because the verdict
# reads better as `STATUS_FAIL` at the comparison sites below.
class DpiStatus(enum.StrEnum):
    ok = "ok"
    warn = "warn"
    fail = "fail"


STATUS_OK = DpiStatus.ok
STATUS_WARN = DpiStatus.warn
STATUS_FAIL = DpiStatus.fail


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

    status: DpiStatus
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


# --- §13.5 retention: the guest-asset sweep (Phase-7 T11) --------------------------------------


# Rule 4: how long an *unreferenced* guest upload is kept. 30 days is the product owner's answer to
# phase-7 Q13 (D22) — long enough that a customer who uploads on Monday and comes back the following
# week still has their file, short enough that abandoned bytes do not accumulate for ever.
GUEST_ASSET_RETENTION_DAYS_SETTING = "assets.guest_retention_days"
_DEFAULT_GUEST_ASSET_RETENTION_DAYS = 30.0

# How many rows one canvas-scan round pulls back. A bound on a single result set, not on the whole
# scan: see :func:`referenced_asset_ids` for what this pass actually costs and when to change it.
_CANVAS_SCAN_CHUNK = 500


@dataclass(frozen=True)
class AssetSweepResult:
    """What one pass of :func:`sweep_expired_guest_assets` did.

    ``retained`` counts assets that were past the window and unreferenced but whose bytes would not
    delete — they keep their row deliberately, so the next pass tries again (see the sweep).
    """

    considered: int
    deleted: int
    retained: int
    objects_deleted: int

    @property
    def swept(self) -> bool:
        """Whether anything was actually reclaimed — the one thing a log reader scans for."""
        return self.deleted > 0


async def guest_retention_days(db: AsyncSession) -> float:
    """Days an unreferenced guest asset is kept, from its ``Setting`` row (Rule 4). ``0`` = off.

    **This reader does not share** :func:`_setting_float`, and the difference is the point. The
    §5.7 thresholds treat a non-positive value as malformed and fall back to the spec's number,
    because a disabled DPI check is a manufacturing risk. Here the operation is *deleting customer
    data*, so the safe direction is inverted: a value someone deliberately typed as ``0`` (or below)
    switches the sweep **off** rather than silently reverting to 30 days of deletions.

    A missing or unparseable row still falls back to the default, matching the rest of this module:
    "no row" means the shop has not expressed an opinion, which is not the same as "the shop said
    never".
    """
    raw = await db.scalar(
        select(Setting.value).where(Setting.key == GUEST_ASSET_RETENTION_DAYS_SETTING)
    )
    if raw is None:
        return _DEFAULT_GUEST_ASSET_RETENTION_DAYS
    try:
        return float(raw)
    except ValueError:
        return _DEFAULT_GUEST_ASSET_RETENTION_DAYS


async def referenced_asset_ids(
    db: AsyncSession, candidates: Collection[uuid.UUID]
) -> set[uuid.UUID]:
    """Which of ``candidates`` is still referenced by a design, a cart line or an order.

    **Nothing in the database protects a referenced asset, so this set is the entire guarantee.**
    ``design.canvas_json`` names an asset inside JSONB with no foreign key at all;
    ``order_item.uploaded_asset_id`` deliberately carries none, because an order outlives what it
    points at (``models/order.py``); and ``cart_item.uploaded_asset_id`` is ``ON DELETE CASCADE``,
    so deleting an in-cart asset would not raise — it would quietly take the customer's cart line
    with it. A reference this function misses is data loss, not an error.

    That is why the canvas half is walked in Python through
    :func:`~app.services.virusscan.asset_ids_in` and
    :func:`~app.services.virusscan.order_item_asset_ids` rather than by a JSONB predicate in SQL:
    those are the **same** readers the §9 virus gate and the production renderer resolve images
    with, reading ``assetId`` through :func:`~app.core.fabric.asset_id`. A second reader that
    spelled one key differently would be caught by nothing.

    **What is not scanned, and why.** ``DesignTemplate.canvas_json`` is the same canvas shape, but a
    template carrying an image cannot be created — ``services/admin_configurator`` refuses the
    source design with ``TemplateImageNotSupported`` — so scanning it could only ever return empty.
    Every other canvas in the system lives in one of the two columns below: a cart line and a §7
    personalisation entry reference a ``Design`` *row*, and a frozen unit lives inside its order
    line's ``design_json``.

    **Cost.** The two canvas passes are full table scans, and they have to be: a design saved this
    morning may place an image uploaded six weeks ago, so there is no date bound to apply. They run
    in keyset-paginated chunks, and the order-line pass looks only at lines that actually carry a
    frozen design. At shop scale, once a day, that is cheap. The trigger for revisiting it is the
    ``design`` table growing large enough for the scan to matter, and the fix is a GIN index plus a
    containment predicate — at the cost of the second reader this function exists to avoid, so it
    would want the parity test to go with it.
    """
    wanted = set(candidates)
    if not wanted:
        return set()
    found: set[uuid.UUID] = set()

    # The two direct columns: a §9 upload line in a live cart, and the same on a frozen order.
    for column in (CartItem.uploaded_asset_id, OrderItem.uploaded_asset_id):
        rows = await db.scalars(select(column).where(column.in_(wanted)))
        found |= {row for row in rows if row is not None}

    # Every saved design, including the §7 per-graduate designs derived at checkout.
    last_design: uuid.UUID | None = None
    while True:
        stmt = select(Design.id, Design.canvas_json).order_by(Design.id).limit(_CANVAS_SCAN_CHUNK)
        if last_design is not None:
            stmt = stmt.where(Design.id > last_design)
        rows = (await db.execute(stmt)).all()
        if not rows:
            break
        for _, canvas_json in rows:
            found |= virusscan.asset_ids_in(canvas_json) & wanted
        last_design = rows[-1][0]

    # Every frozen order line that carries a design — the master canvas and its §7 units.
    last_item: uuid.UUID | None = None
    while True:
        stmt = (
            select(OrderItem)
            .where(OrderItem.design_json.is_not(None))
            .order_by(OrderItem.id)
            .limit(_CANVAS_SCAN_CHUNK)
        )
        if last_item is not None:
            stmt = stmt.where(OrderItem.id > last_item)
        items = (await db.scalars(stmt)).all()
        if not items:
            break
        for item in items:
            found |= virusscan.order_item_asset_ids(item) & wanted
        last_item = items[-1].id

    return found


def _owned_storage_keys(asset: UploadedAsset) -> list[str]:
    """Every stored object that exists only because this asset does.

    Two of them at most: the file itself — read from ``storage_key``, so a quarantined asset is
    cleared from ``quarantine/`` where T4 moved it rather than from the ``assets/`` path it no
    longer occupies — and the §9 preflight preview under ``artwork/``, when one was rendered.
    """
    keys = [asset.storage_key]
    preflight = asset.preflight_result if isinstance(asset.preflight_result, dict) else {}
    thumbnail = preflight.get("thumbnail")
    if isinstance(thumbnail, dict):
        key = thumbnail.get("storage_key")
        if isinstance(key, str) and key:
            keys.append(key)
    return keys


async def sweep_expired_guest_assets(
    db: AsyncSession,
    *,
    storage: StorageBackend,
    now: datetime | None = None,
) -> AssetSweepResult:
    """Delete guest uploads past the retention window that nothing references (§13.5, D22).

    Closes the gap Phase-5 T9 opened and recorded: ``session_id`` gives a guest ownership of their
    image, and when that session lapses without producing a design, a cart line or an order, nothing
    was ever going to reclaim the row or its bytes.

    **Guest-owned rows only** (``user_id IS NULL``, D22). A registered account is a durable owner
    that can still be reached; a lapsed guest session is not, and the ownerless row is what the gap
    named. A registered customer's orphaned upload is left alone.

    **The clock is ``created_at``.** Q13 words the window as "from last reference", and for anything
    this sweep can see the two dates are the same: an asset with a live reference is never a
    candidate at all, and ``updated_at`` moves on the §9 virus-scan write seconds after upload,
    which would make it a record of the scanner rather than of the customer. The one case where they
    differ is an asset freed by a *deleted* design after the window has already passed, which then
    goes on the next pass rather than 30 days later — the right outcome, since the customer deleted
    the only thing referencing it.

    **Bytes first, then the row.** An interrupted pass therefore leaves a row pointing at bytes that
    are gone; that row is still unreferenced, so the next pass finishes the job. Row-first would
    leave an object nothing in the system can ever name again. ``StorageBackend.delete`` is a no-op
    on a key that is already gone, which is what makes re-running safe — the idempotence this task
    requires.

    Deleting an asset's bytes but **not** its row is the deliberate response to a storage failure:
    the object may still be there, so the row is kept and retried rather than turned into an orphan.

    Does not commit — the caller owns the transaction, as ``services/proof.send_due_reminders``
    does for the §8 sweep beside it (``app/assetsweep.py`` is that caller in production).
    """
    days = await guest_retention_days(db)
    if days <= 0:
        # Deliberately switched off by the shop (D22). Not an error, and not a partial pass.
        return AssetSweepResult(considered=0, deleted=0, retained=0, objects_deleted=0)

    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    candidates = list(
        await db.scalars(
            select(UploadedAsset).where(
                UploadedAsset.user_id.is_(None),
                UploadedAsset.created_at < cutoff,
            )
        )
    )
    if not candidates:
        return AssetSweepResult(considered=0, deleted=0, retained=0, objects_deleted=0)

    referenced = await referenced_asset_ids(db, {asset.id for asset in candidates})
    expired = [asset for asset in candidates if asset.id not in referenced]

    deleted = 0
    retained = 0
    objects_deleted = 0
    for asset in expired:
        try:
            for key in _owned_storage_keys(asset):
                storage.delete(key)
                objects_deleted += 1
        except Exception:  # noqa: BLE001 — one unreadable object must not end the whole pass
            _logger.warning(
                "asset_sweep.storage_delete_failed",
                asset_id=str(asset.id),
                storage_key=asset.storage_key,
                exc_info=True,
            )
            retained += 1
            continue
        await db.delete(asset)
        deleted += 1
    await db.flush()

    return AssetSweepResult(
        considered=len(candidates),
        deleted=deleted,
        retained=retained,
        objects_deleted=objects_deleted,
    )
