"""Server-side design-font resolver (SPEC §5.8 item 6 / §6, ADR-001).

The single place the production render pipeline turns a font family (a ``DesignFont`` row) into a
verified, shaping-ready binary. The two-tier Arabic architecture requires the *byte-identical* font
binaries on both tiers: the browser editor shapes from ``frontend/public/fonts/*.woff2`` and the
server harfbuzz pipeline (T5) must shape from the **same bytes** — a version mismatch is invisible
until the print is wrong. So every server binary is checked against its ``DesignFont.file_sha256``
and a mismatch or a missing file **raises loudly** rather than silently falling through.

The shipped binaries are WOFF2 (to preserve byte-identity with the frontend bundle), but
``uharfbuzz`` cannot decode WOFF2 glyph tables directly — it shapes every glyph as ``.notdef``. So
:meth:`ResolvedFont.sfnt_bytes` decompresses the verified WOFF2 to a plain sfnt in-memory
(``fontTools``, lossless — the same outlines), which the T5 shaper feeds to harfbuzz. The sfnt view
is a runtime detail, never persisted; the shipped/verified artefact stays WOFF2.

**Where a font actually lives (phase-7 T12, Q18): storage is the source of truth, and both local
directories are caches.** Until T12 this module read one directory and nothing else, so a family the
shop uploaded through ``POST /admin/configurator/fonts`` — which writes ``fonts/<uuid>.<ext>``
through the ``StorageBackend`` — resolved for *no* server tier and failed every quote with
``design.font_unavailable``. Resolution is now three steps, and the row's sha256 is the arbiter at
each one:

1. the **shipped bundle**, ``<render_fonts_dir>/<family>.woff2`` — the checked-in mirror of the
   frontend bundle, i.e. a cache pre-warmed at build time. The seeded four never leave it;
2. the **fetch cache**, ``<render_font_cache_dir>/<sha256>.font`` — content-addressed, so an entry
   cannot go stale or be poisoned into service: its filename *is* the hash it is checked against,
   and an entry that fails verification is discarded and refetched rather than served;
3. **storage**, read by the row's ``storage_key``, then verified and cached.

A hash mismatch is only fatal at step 3, where there is nothing further to try; at steps 1 and 2 it
means "this cache is not the font this row names" and resolution moves on. What never happens is a
*substitute face*: a font that resolves nowhere raises, because a silently different binary is
exactly the failure §5.8-6 exists to prevent (and, under Rule 1, would be baked into a print file).
"""

from __future__ import annotations

import hashlib
import io
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.fonttype import sniff_font
from app.core.storage import get_storage

if TYPE_CHECKING:
    from app.models import DesignFont


class FontResolutionError(RuntimeError):
    """A server font could not be resolved — missing, unreadable, not a font, or hash-mismatched.

    Raised loudly (never swallowed) so a tampered or absent binary halts a render rather than
    producing a silently-wrong print (§5.8 item 6).
    """


@dataclass
class ResolvedFont:
    """A verified server-side design font, ready for the render pipeline.

    ``data`` is the byte-identical WOFF2 (its sha256 has been checked against the ``DesignFont``
    row). :meth:`sfnt_bytes` lazily yields the decompressed sfnt the harfbuzz tier consumes.
    """

    family_name: str
    supports_arabic: bool
    path: Path
    sha256: str
    data: bytes
    _sfnt: bytes | None = field(default=None, init=False, repr=False, compare=False)

    def sfnt_bytes(self) -> bytes:
        """Return the font as a plain sfnt (TrueType/OpenType), decompressing WOFF/WOFF2 if needed.

        ``uharfbuzz`` cannot decode WOFF2 glyph tables; this lossless decompression (``fontTools``)
        is what makes server-side shaping (T5) produce real glyphs. Memoised per instance.
        """
        if self._sfnt is None:
            # Imported lazily so merely resolving/verifying a font (the hot path) does not pull in
            # the fontTools stack; only shaping callers pay for it.
            from fontTools.ttLib import TTFont

            tt = TTFont(io.BytesIO(self.data))
            tt.flavor = None  # emit uncompressed sfnt, whatever the input wrapper was
            out = io.BytesIO()
            tt.save(out)
            self._sfnt = out.getvalue()
        return self._sfnt


def _verify(data: bytes, family_name: str, expected_sha256: str, where: object) -> str:
    """Return the sha256 of ``data``, or raise if it is not the font ``expected_sha256`` names.

    Two checks, in this order: the bytes must be a font by **magic bytes** (:func:`sniff_font`,
    §13.6 — never by a filename or a declared content type), and their digest must equal the
    ``DesignFont`` row's. ``where`` only names the source in the message.
    """
    if sniff_font(data) is None:
        raise FontResolutionError(
            f"font binary for {family_name!r} is not a recognised font: {where}"
        )
    actual = hashlib.sha256(data).hexdigest()
    if actual.lower() != expected_sha256.lower():
        raise FontResolutionError(
            f"font binary hash mismatch for {family_name!r} ({where}): "
            f"expected {expected_sha256}, got {actual}"
        )
    return actual


def _read_verified(path: Path, family_name: str, expected_sha256: str) -> bytes:
    """Read ``path`` and return its bytes if they are the font ``expected_sha256`` names."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise FontResolutionError(f"font binary not found for {family_name!r}: {path}") from exc
    _verify(data, family_name, expected_sha256, path)
    return data


def _cache_path(expected_sha256: str, cache_dir: str | Path | None) -> Path:
    """Where a fetched binary is cached: content-addressed, so an entry can never be stale.

    The extension is a fixed ``.font`` rather than the format's own: the wrapper
    (woff2/woff/ttf/otf) is re-sniffed from the bytes on every read, so encoding it in the name
    would be a second, weaker copy of a fact the file already carries.
    """
    base = Path(cache_dir) if cache_dir is not None else Path(settings.render_font_cache_dir)
    return base / f"{expected_sha256.lower()}.font"


def _write_cache(path: Path, data: bytes) -> None:
    """Cache ``data`` at ``path`` atomically, and never fail a resolve because caching failed.

    ``os.replace`` on a sibling temp file, so a concurrent reader sees either no entry or a whole
    one — never a half-written binary that would fail its hash check and be discarded. A read-only
    or full disk costs a refetch per resolve, which is slow, not wrong.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        return


def resolve_font(
    family_name: str,
    expected_sha256: str,
    *,
    storage_key: str | None = None,
    fonts_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
) -> ResolvedFont:
    """Resolve ``family_name`` to the verified binary whose sha256 is ``expected_sha256``.

    Tries the shipped bundle (``<fonts_dir>/<family lowercased>.woff2``), then — when the row
    carries a ``storage_key`` — the fetch cache, then storage itself; see the module docstring for
    why in that order. Every candidate is verified against ``expected_sha256``, so which one
    answered changes nothing about *what* is returned.

    With no ``storage_key`` there is nowhere to fetch from, and the bundle's own failure (missing
    file, non-font content, hash mismatch) is raised unchanged — the pre-T12 behaviour, which is
    what a row predating the migration still gets.
    """
    base = Path(fonts_dir) if fonts_dir is not None else Path(settings.render_fonts_dir)
    bundled = base / f"{family_name.lower()}.woff2"

    def _resolved(path: Path, data: bytes) -> ResolvedFont:
        # supports_arabic is a DesignFont fact, not derivable from the binary here;
        # resolve_design_font carries it through. When resolving by (family, hash) alone we cannot
        # know it, so default False and let the DesignFont-aware entry point set it.
        return ResolvedFont(
            family_name=family_name,
            supports_arabic=False,
            path=path,
            sha256=expected_sha256.lower(),
            data=data,
        )

    try:
        return _resolved(bundled, _read_verified(bundled, family_name, expected_sha256))
    except FontResolutionError:
        if storage_key is None:
            raise

    cached = _cache_path(expected_sha256, cache_dir)
    try:
        return _resolved(cached, _read_verified(cached, family_name, expected_sha256))
    except FontResolutionError:
        # A missing, truncated or swapped cache entry is not an answer about the font — it is a
        # cache miss. Refetch; the entry is overwritten by whatever storage says.
        pass

    where = f"storage key {storage_key!r}"
    try:
        data = get_storage().read(storage_key)
    except (OSError, ValueError) as exc:
        raise FontResolutionError(f"font binary not found for {family_name!r}: {where}") from exc

    # Loud here, unlike the two caches above: storage is the source of truth, so bytes that are not
    # the font the row names mean the *row* is wrong, and there is nothing left to fall back to.
    _verify(data, family_name, expected_sha256, where)
    _write_cache(cached, data)
    return _resolved(cached, data)


def resolve_design_font(
    font: DesignFont,
    *,
    fonts_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
) -> ResolvedFont:
    """Resolve a ``DesignFont`` row to its verified server binary, carrying ``supports_arabic``.

    Raises :class:`FontResolutionError` if the row has no recorded hash (its two-tier identity is
    its sha256 — an unhashed font cannot be verified) or if resolution/verification fails.
    """
    if not font.file_sha256:
        raise FontResolutionError(
            f"DesignFont {font.family_name!r} has no recorded file_sha256; cannot verify the binary"
        )
    resolved = resolve_font(
        font.family_name,
        font.file_sha256,
        storage_key=font.storage_key,
        fonts_dir=fonts_dir,
        cache_dir=cache_dir,
    )
    resolved.supports_arabic = font.supports_arabic
    return resolved
