"""Uploaded-artwork acceptance — the §9 accepted-type list and size cap (SPEC §9, §13.6, Rule 4).

:mod:`app.core.artworktype` knows what a byte string *is*. This module knows what **this shop**
accepts, which is a different question and a database one: §9 names seven formats, and phase-7's
plan calls hardcoding them "the trap" — a Python tuple beside a TypeScript array is exactly the
drift Rule 4 exists to prevent. So the list is a ``Setting`` row, the cap is a ``Setting`` row, and
:func:`upload_meta` hands both to the endpoint the storefront widget reads. There is no `if ext ==
"pdf"` on either tier.

**One decision point.** :func:`accept_artwork` is the only function that answers "may these bytes
be uploaded" — sniff, then check the sniffed format against the row. :func:`create_artwork_asset`
is its only caller and nothing else re-derives the answer; a list that were merely *displayed* and
separately enforced somewhere else would be the same drift wearing a database row.

**Where the row is made.** :func:`create_artwork_asset` (Phase-7 T5) is the whole upload: accept the
bytes, run §9's preflight over them (``services/preflight``), store them, write the
``UploadedAsset``. It lives here rather than in ``services/assets`` because that module is the §5.7
*configurator image* path — a different sniffer, a different preflight record and a different
destination — and the two share only the table. The object lands under the **non-public**
``artwork/`` prefix (§13.5): a customer's finished print file is not something a browser fetches by
URL, unlike the ``assets/`` bitmaps Fabric draws.

**A missing or unparseable row falls back to all six formats and to §9's 50 MB**, the way
``configurator.max_vinyl_colors`` falls back to its seed default rather than to zero — §9 states
both, so the absence of a row means "nobody has narrowed this", not "accept nothing" (which would
take the upload product offline) and not "accept anything" (which would be worse).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.artworktype import (
    ALL_FORMATS,
    FORMAT_CONTENT_TYPES,
    FORMAT_EXTENSIONS,
    SniffedArtwork,
    sniff_artwork,
)
from app.core.config import settings
from app.core.storage import StorageBackend
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.setting import Setting
from app.services import preflight
from app.services.assets import AssetOwner

# --- Error codes (machine keys the client localizes; no user-facing literals, §13.1) ----------

ARTWORK_UNSUPPORTED_TYPE = "artwork.unsupported_type"
ARTWORK_TOO_LARGE = "artwork.too_large"
# Raised by the router rather than this module (§13.4 is a transport concern), but named here so
# every code a customer can see about their artwork is declared in one place.
ARTWORK_RATE_LIMITED = "artwork.rate_limited"

# --- Rule-4 Setting keys ----------------------------------------------------------------------

# Which of §9's formats this shop takes, as a JSON array of format codes — the same way
# `production.sublimation.correction.swatches` stores JSON in a Setting. A shop that cannot process
# EPS drops it here and both tiers stop offering it, with no deploy.
ACCEPTED_TYPES_SETTING = "upload.accepted_types"
# §9's "max size configurable (default 50 MB)". The authoritative copy; `settings.upload_max_bytes`
# is the fallback, the same Setting-first/core.config-fallback shape `resolve_currency` uses.
MAX_UPLOAD_BYTES_SETTING = "upload.max_bytes"


class ArtworkError(Exception):
    """Base class for artwork-acceptance errors; ``code`` is the machine error key (§13.1)."""

    code = ARTWORK_UNSUPPORTED_TYPE

    def __init__(self, detail: str = "") -> None:
        super().__init__(detail or self.code)


class UnsupportedArtworkType(ArtworkError):
    """The bytes are not a format this shop accepts (decided by magic bytes, §13.6)."""

    code = ARTWORK_UNSUPPORTED_TYPE


class ArtworkTooLarge(ArtworkError):
    """The upload exceeds the ``upload.max_bytes`` cap (§9 "max size configurable")."""

    code = ARTWORK_TOO_LARGE


@dataclass(frozen=True)
class AcceptedType:
    """One accepted format as the storefront widget consumes it (its ``accept`` list)."""

    format: str
    content_type: str
    extensions: tuple[str, ...]


@dataclass(frozen=True)
class UploadMeta:
    """The §9 upload configuration a client needs before it can offer a file picker."""

    accepted_types: tuple[AcceptedType, ...]
    max_bytes: int


async def _setting(db: AsyncSession, key: str) -> str | None:
    row = await db.scalar(select(Setting).where(Setting.key == key))
    return row.value if row is not None else None


async def accepted_formats(db: AsyncSession) -> tuple[str, ...]:
    """The §9 format codes this shop accepts, in ``ALL_FORMATS`` order (Rule 4).

    Unknown names in the row are ignored rather than raising: the row is shop-editable, and a typo
    should narrow the list, never take the upload product down. An empty or unparseable value falls
    back to every format (see the module docstring).
    """
    raw = await _setting(db, ACCEPTED_TYPES_SETTING)
    if raw is None:
        return ALL_FORMATS
    try:
        parsed = json.loads(raw)
    except ValueError:
        return ALL_FORMATS
    if not isinstance(parsed, list):
        return ALL_FORMATS
    names = {str(item).strip().lower() for item in parsed}
    chosen = tuple(fmt for fmt in ALL_FORMATS if fmt in names)
    return chosen or ALL_FORMATS


async def max_upload_bytes(db: AsyncSession) -> int:
    """The §9 upload size cap in bytes: the ``Setting`` row, else the ``core.config`` default."""
    raw = await _setting(db, MAX_UPLOAD_BYTES_SETTING)
    if raw is None:
        return settings.upload_max_bytes
    try:
        value = int(raw)
    except ValueError:
        return settings.upload_max_bytes
    return value if value > 0 else settings.upload_max_bytes


async def upload_meta(db: AsyncSession) -> UploadMeta:
    """The accepted-type list and the size cap, for the public ``GET /meta`` block."""
    formats = await accepted_formats(db)
    return UploadMeta(
        accepted_types=tuple(
            AcceptedType(
                format=fmt,
                content_type=FORMAT_CONTENT_TYPES[fmt],
                extensions=FORMAT_EXTENSIONS[fmt],
            )
            for fmt in formats
        ),
        max_bytes=await max_upload_bytes(db),
    )


async def accept_artwork(
    db: AsyncSession, data: bytes, *, filename: str | None = None
) -> SniffedArtwork:
    """Identify ``data`` and check the result against the accepted-type row (§9, §13.6, Rule 4).

    The single point at which uploaded artwork is accepted. Raises
    :class:`UnsupportedArtworkType` for bytes that are not an accepted format, and propagates
    :class:`app.core.artworktype.UnsafeArtwork` for an SVG carrying active content — two different
    refusals with two different codes, because they need two different things said to the customer.

    The size cap is **not** checked here: the caller bounds the read before it ever has the bytes
    (:func:`max_upload_bytes`), the way ``api/assets.upload_asset`` already does.
    """
    sniffed = sniff_artwork(data, filename=filename)
    if sniffed is None:
        raise UnsupportedArtworkType("not one of the accepted formats")
    if sniffed.format not in await accepted_formats(db):
        raise UnsupportedArtworkType(f"{sniffed.format} is not accepted by this shop")
    return sniffed


# --- Making the row ----------------------------------------------------------------------------

# Where an §9 artwork object lives. Deliberately **not** `assets/`, which `core.storage` serves
# publicly for the configurator's bitmaps: a finished print file is nobody's to fetch by URL, and
# it has not been scanned yet when it lands (§13.5). `services/preflight` already writes its
# previews here for the same reason.
ARTWORK_PREFIX = "artwork"


async def create_artwork_asset(
    db: AsyncSession,
    owner: AssetOwner,
    *,
    filename: str,
    data: bytes,
    storage: StorageBackend,
    ordered: tuple[float, float] | None = None,
) -> UploadedAsset:
    """Accept, preflight, store and record one §9 artwork file (§9, §13.3, §13.6).

    Order matters and mirrors ``assets.create_asset``: the cap is checked before anything parses
    the bytes, the type is decided by **magic bytes** (§13.6), the file is preflighted, and only
    then does anything touch storage — so a refused upload never leaves an object behind, and a row
    that will not write takes its object with it.

    Raises :class:`ArtworkTooLarge` / :class:`UnsupportedArtworkType` /
    :class:`~app.core.artworktype.UnsafeArtwork` / :class:`~app.services.preflight.CorruptArtwork`.
    That last one is §9's **only** hard block: every other finding is a warning the customer may
    accept, because print customers know their files are unconventional and want them printed
    anyway.

    ``ordered`` is the size the customer has chosen, if they have chosen one yet (D12). It may be
    ``None`` — the DPI finding then says ``not_checked`` with ``no_ordered_size``, and the cart
    recomputes every finding against the variant actually ordered.

    ``virus_scan_status`` is recorded ``pending``; the **route** enqueues the scan after its commit
    (``api/uploads``), because the job opens its own session and would not see an uncommitted row.
    """
    cap = await max_upload_bytes(db)
    if len(data) > cap:
        raise ArtworkTooLarge(f"{len(data)} bytes exceeds {cap}")
    sniffed = await accept_artwork(db, data, filename=filename)
    record = await preflight.preflight_artwork(db, data, sniffed, storage=storage, ordered=ordered)

    key = f"{ARTWORK_PREFIX}/{uuid.uuid4().hex}.{sniffed.extension}"
    url = storage.save(key, data, content_type=sniffed.content_type)
    asset = UploadedAsset(
        user_id=owner.user_id,
        session_id=None if owner.user_id is not None else owner.session_id,
        original_filename=filename,
        stored_url=url,
        storage_key=key,
        mime=sniffed.content_type,
        size_bytes=len(data),
        preflight_result=record,
        virus_scan_status=VirusScanStatus.pending,
    )
    db.add(asset)
    try:
        await db.flush()
    except Exception:
        storage.delete(key)
        raise
    return asset
