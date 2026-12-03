"""Magic-byte image type detection (SPEC §13.6).

Uploads are validated by their *content*, never by the client-supplied filename extension or
``Content-Type`` header — both are trivially forged. :func:`sniff_image` inspects the leading
bytes and returns the canonical ``(content_type, extension)`` for the formats we accept, or
``None`` for anything else (the caller rejects it). This is the one place T6 accepts raw bytes,
so the §13.6 rule is enforced here.
"""

from __future__ import annotations

from collections.abc import Callable

# Signatures are expressed as predicate functions because some formats need more than a
# leading-bytes match — WebP is a RIFF container whose "WEBP" fourcc sits at offset 8.


def _is_png(data: bytes) -> bool:
    return data.startswith(b"\x89PNG\r\n\x1a\n")


def _is_jpeg(data: bytes) -> bool:
    return data.startswith(b"\xff\xd8\xff")


def _is_gif(data: bytes) -> bool:
    return data.startswith((b"GIF87a", b"GIF89a"))


def _is_webp(data: bytes) -> bool:
    return len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"


# Ordered so the most common formats are checked first.
_CHECKS: tuple[tuple[str, str, Callable[[bytes], bool]], ...] = (
    ("image/jpeg", "jpg", _is_jpeg),
    ("image/png", "png", _is_png),
    ("image/webp", "webp", _is_webp),
    ("image/gif", "gif", _is_gif),
)


def sniff_image(data: bytes) -> tuple[str, str] | None:
    """Return ``(content_type, extension)`` if ``data`` is a supported image, else ``None``."""
    for content_type, extension, predicate in _CHECKS:
        if predicate(data):
            return content_type, extension
    return None
