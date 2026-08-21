"""Magic-byte font type detection (SPEC §13.6).

The twin of :mod:`core/imagetype` for font-binary uploads: validated by *content*, never by the
client-supplied filename extension or ``Content-Type`` header (both are trivially forged).
:func:`sniff_font` inspects the leading bytes and returns the canonical ``(content_type,
extension)`` for the sfnt/WOFF formats a text-tool font ships in, or ``None`` for anything else
(the caller rejects it). This is the one place T4 accepts raw font bytes, so the §13.6 rule is
enforced here.
"""

from __future__ import annotations

from collections.abc import Callable

# sfnt-based formats (TrueType/OpenType) share the ``sfnt`` version tags at offset 0; the two WOFF
# wrappers carry their own four-byte signatures. Extensions match the media base the seed uses.


def _is_truetype(data: bytes) -> bool:
    # 0x00010000 (sfnt), "true" and "ttcf" (collection) are all TrueType-flavoured sfnt.
    return data.startswith((b"\x00\x01\x00\x00", b"true", b"ttcf"))


def _is_opentype(data: bytes) -> bool:
    return data.startswith(b"OTTO")


def _is_woff(data: bytes) -> bool:
    return data.startswith(b"wOFF")


def _is_woff2(data: bytes) -> bool:
    return data.startswith(b"wOF2")


# Ordered so the shipped/preferred web format (WOFF2) is checked first.
_CHECKS: tuple[tuple[str, str, Callable[[bytes], bool]], ...] = (
    ("font/woff2", "woff2", _is_woff2),
    ("font/woff", "woff", _is_woff),
    ("font/ttf", "ttf", _is_truetype),
    ("font/otf", "otf", _is_opentype),
)


def sniff_font(data: bytes) -> tuple[str, str] | None:
    """Return ``(content_type, extension)`` if ``data`` is a supported font, else ``None``."""
    for content_type, extension, predicate in _CHECKS:
        if predicate(data):
            return content_type, extension
    return None
