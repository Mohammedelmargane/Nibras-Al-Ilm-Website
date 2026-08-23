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
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from app.core.config import settings
from app.core.fonttype import sniff_font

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


def resolve_font(
    family_name: str,
    expected_sha256: str,
    *,
    fonts_dir: str | Path | None = None,
) -> ResolvedFont:
    """Resolve ``family_name`` to its verified server binary under ``fonts_dir``.

    Looks up ``<family_name lowercased>.woff2`` (the shipped naming, matching the seed + frontend
    bundle), confirms the file is genuinely a font by magic bytes (:func:`sniff_font`, §13.6), and
    requires its sha256 to equal ``expected_sha256`` (the ``DesignFont`` row hash). Any failure —
    missing file, non-font content, hash mismatch — raises :class:`FontResolutionError`.
    """
    base = Path(fonts_dir) if fonts_dir is not None else Path(settings.render_fonts_dir)
    path = base / f"{family_name.lower()}.woff2"

    try:
        data = path.read_bytes()
    except OSError as exc:
        raise FontResolutionError(f"font binary not found for {family_name!r}: {path}") from exc

    if sniff_font(data) is None:
        raise FontResolutionError(
            f"font binary for {family_name!r} is not a recognised font: {path}"
        )

    actual = hashlib.sha256(data).hexdigest()
    if actual.lower() != expected_sha256.lower():
        raise FontResolutionError(
            f"font binary hash mismatch for {family_name!r} ({path}): "
            f"expected {expected_sha256}, got {actual}"
        )

    # supports_arabic is a DesignFont fact, not derivable from the binary here; resolve_design_font
    # carries it through. When resolving by (family, hash) alone we cannot know it, so default False
    # and let the DesignFont-aware entry point set it.
    return ResolvedFont(
        family_name=family_name,
        supports_arabic=False,
        path=path,
        sha256=actual,
        data=data,
    )


def resolve_design_font(
    font: DesignFont,
    *,
    fonts_dir: str | Path | None = None,
) -> ResolvedFont:
    """Resolve a ``DesignFont`` row to its verified server binary, carrying ``supports_arabic``.

    Raises :class:`FontResolutionError` if the row has no recorded hash (its two-tier identity is
    its sha256 — an unhashed font cannot be verified) or if resolution/verification fails.
    """
    if not font.file_sha256:
        raise FontResolutionError(
            f"DesignFont {font.family_name!r} has no recorded file_sha256; cannot verify the binary"
        )
    resolved = resolve_font(font.family_name, font.file_sha256, fonts_dir=fonts_dir)
    resolved.supports_arabic = font.supports_arabic
    return resolved
