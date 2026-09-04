"""Magic-byte artwork type detection for §9 upload orders (SPEC §9, §13.6).

The third member of the sniffer family — :mod:`app.core.imagetype` (configurator photos) and
:mod:`app.core.fonttype` (admin font binaries) are the other two — and the first whose input is a
customer-supplied **print file** rather than something the platform will re-draw. §9 names seven
formats: PDF, AI, EPS, PNG, JPG, SVG, TIFF. :func:`sniff_artwork` decides which one a byte string
is *from its content*; the filename and the declared ``Content-Type`` are never consulted for that
decision (§13.6 — both are trivially forged, and this is the boundary the rule exists for).

``None`` means "not one of the seven", and the caller refuses. It does **not** mean "unsafe": the
one refusal this module raises rather than returns is :class:`UnsafeArtwork`, for an SVG carrying
active content, because §13.1 requires a specific error rather than a silent lumping-together of
"we don't take PSDs" with "this file tried to run script in your admin panel".

**AI is PDF** (phase-7 D8). A modern ``.ai`` file *is* a PDF with a private Illustrator data block,
so the PDF predicate matches it and every later preflight check works on it unchanged. The
customer's ``.ai`` extension is carried as a **display label** so the operator knows what they are
opening — the single place a filename is read, and it can only relabel bytes that already sniffed
as PDF. It can never make an unacceptable file acceptable, never changes the content type and never
changes the stored extension: a PNG renamed ``artwork.ai`` sniffs as PNG, labelled ``png``.

**The SVG gate is deliberately narrower than clip art's** (phase-7 D9). :mod:`app.core.svgclipart`
reduces an admin's mark to a closed-contour path and rejects live ``<text>``, gradients and
``<image>`` — correct for something a cutter must cut, and wrong for §9, where the customer's
poster legitimately contains all three and §9's whole posture is that unconventional files still
print. So this module refuses only what can **execute, animate or fetch**, and shares the threat
predicates themselves with ``svgclipart`` rather than keeping a second copy of them.

Dependency-free of the ORM (like both sibling sniffers): which of the seven a *shop* accepts is a
``Setting`` row read in :mod:`app.services.artwork` (Rule 4), not a judgement made here.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass

from app.core.imagetype import sniff_image
from app.core.svgclipart import (
    ACTIVE_TAGS,
    ENTITY_DECL,
    HREF_ATTRS,
    JAVASCRIPT_URI,
    local_tag,
)

# --- Error codes (machine keys the client localizes; no user-facing literals, §13.1) ----------

ARTWORK_UNSAFE_SVG = "artwork.unsafe_svg"

# --- The §9 format codes ----------------------------------------------------------------------
#
# The stable identifiers a `Setting` row, an API response and a stored asset all name a format by.
# Seven §9 names, six codes: AI is not one of them because AI is PDF (D8).

FORMAT_PDF = "pdf"
FORMAT_EPS = "eps"
FORMAT_PNG = "png"
FORMAT_JPG = "jpg"
FORMAT_SVG = "svg"
FORMAT_TIFF = "tiff"

# The extension a customer may bring for each format, for the storefront widget's `accept` list.
# `pdf` carries `ai` for the reason above; nothing here decides acceptance.
FORMAT_EXTENSIONS: dict[str, tuple[str, ...]] = {
    FORMAT_PDF: ("pdf", "ai"),
    FORMAT_EPS: ("eps",),
    FORMAT_PNG: ("png",),
    FORMAT_JPG: ("jpg", "jpeg"),
    FORMAT_SVG: ("svg",),
    FORMAT_TIFF: ("tiff", "tif"),
}

FORMAT_CONTENT_TYPES: dict[str, str] = {
    FORMAT_PDF: "application/pdf",
    FORMAT_EPS: "application/postscript",
    FORMAT_PNG: "image/png",
    FORMAT_JPG: "image/jpeg",
    FORMAT_SVG: "image/svg+xml",
    FORMAT_TIFF: "image/tiff",
}

# Every format §9 names, in the order they are declared above. The shop narrows this list through a
# `Setting`; it can never widen it, because a format absent here has no predicate to be sniffed by.
ALL_FORMATS: tuple[str, ...] = tuple(FORMAT_EXTENSIONS)


@dataclass(frozen=True)
class SniffedArtwork:
    """What a byte string turned out to be.

    ``format``/``content_type``/``extension`` come from the **bytes** and are what the platform
    acts on: the acceptance check, the storage key and the preflight dispatch all read them.
    ``label`` is for a human reading a screen — it equals ``extension`` except for the AI case.
    """

    format: str
    content_type: str
    extension: str
    label: str


class UnsafeArtwork(ValueError):
    """An SVG that can execute, animate or fetch. Carries a machine ``code`` and a ``reason``.

    The same shape as :class:`app.core.svgclipart.ClipArtRejected` — a specific, catchable refusal
    rather than a ``None`` the caller would report as "unsupported format" (§13.1).
    """

    code = ARTWORK_UNSAFE_SVG

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


# --- Binary predicates -------------------------------------------------------------------------


def _is_pdf(data: bytes) -> bool:
    # Also every modern .ai (D8). The header may sit after a UTF-8 BOM in files written by some
    # exporters; nothing else in the accepted set starts with "%PDF-", so the check stays exact.
    return data.startswith(b"%PDF-") or data.startswith(b"\xef\xbb\xbf%PDF-")


def _is_eps(data: bytes) -> bool:
    # Two shapes of the same thing. The plain form is a PostScript text header; the DOS form wraps
    # it in a binary container whose first four bytes are the sentinel below and whose PostScript
    # section starts at the offset in bytes 4-7 — which the preflight reader will need, but the
    # identification does not.
    return data.startswith(b"%!PS") or data.startswith(b"\xc5\xd0\xd3\xc6")


def _is_tiff(data: bytes) -> bool:
    # Classic TIFF, both byte orders: "II" little-endian / "MM" big-endian, then version 42.
    # BigTIFF (version 43, "II+\0" / "MM\0+") is deliberately NOT accepted — Pillow cannot read it,
    # so T3 could not preflight it and the customer would get an accepted file nobody can check.
    return data.startswith((b"II\x2a\x00", b"MM\x00\x2a"))


def _sniff_raster(data: bytes) -> str | None:
    """PNG/JPEG through the existing image sniffer — one source of raster magic bytes.

    :func:`app.core.imagetype.sniff_image` also accepts WebP and GIF, which §9 does not name; those
    fall through to ``None`` here rather than being quietly printed.
    """
    sniffed = sniff_image(data)
    if sniffed is None:
        return None
    content_type, _extension = sniffed
    if content_type == "image/png":
        return FORMAT_PNG
    if content_type == "image/jpeg":
        return FORMAT_JPG
    return None


# --- The SVG gate ------------------------------------------------------------------------------


def _is_local_reference(value: str) -> bool:
    """True for a reference that cannot leave the document: ``#id`` or an inline ``data:`` URI."""
    stripped = value.strip()
    return stripped.startswith("#") or stripped.lower().startswith("data:")


def _check_svg_element(element: ET.Element) -> None:
    """Refuse one element if it can execute, animate or fetch. Everything else is artwork."""
    tag = local_tag(element.tag)

    for name, value in element.attrib.items():
        lowered = name.lower()
        local = local_tag(name) if "}" in name else lowered
        if local.startswith("on"):
            raise UnsafeArtwork("active_content", f"<{tag}> carries event attribute {name!r}")
        if JAVASCRIPT_URI.search(value):
            raise UnsafeArtwork("active_content", f"<{tag} {name}> contains a javascript: URI")
        # An external reference makes whatever renders this file fetch an address the customer
        # chose. A `data:` URI or a `#fragment` cannot, which is why an embedded raster — ordinary
        # in print artwork, and refused outright for clip art — is allowed through here.
        if (lowered in HREF_ATTRS or local == "href") and not _is_local_reference(value):
            raise UnsafeArtwork("external_reference", f"<{tag}> references {name!r} off-document")

    if tag in ACTIVE_TAGS:
        raise UnsafeArtwork("active_content", f"<{tag}> can execute, load or animate")


# The first element start-tag in a raw document: `<` followed immediately by a name, which
# excludes `<?xml ?>`, `<!DOCTYPE>`, `<!ENTITY>`, `<!--` and `</close>`. Used on the one path where
# the document must NOT be handed to the parser (see `_sniff_svg`).
_FIRST_ELEMENT = re.compile(r"<([A-Za-z_][\w.\-]*)(?::([A-Za-z_][\w.\-]*))?")


def _first_element_name(text: str) -> str | None:
    """The local name of the first element start-tag, lowercased, without parsing."""
    match = _FIRST_ELEMENT.search(text)
    if match is None:
        return None
    prefixed, local = match.groups()
    return (local or prefixed).lower()


def _sniff_svg(data: bytes) -> bool:
    """Is this an SVG document? Raises :class:`UnsafeArtwork` if it is one that can execute.

    Identity first, safety second, so a JPEG is never reported as "unsafe SVG" — the two answers
    mean different things to the customer.

    UTF-8 only (with or without a BOM), which is what every drawing tool emits; a UTF-16 SVG reads
    as an unknown format rather than as a refusal.
    """
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False

    # Entity declarations are refused before the parser sees them, exactly as `svgclipart` does:
    # the stdlib parser *expands* internal entities, so handing it a billion-laughs document is
    # the attack rather than the detection. Identity therefore has to be settled without parsing —
    # hence `_first_element_name`, which is used only on this already-doomed path.
    if ENTITY_DECL.search(text):
        if _first_element_name(text) != "svg":
            return False
        raise UnsafeArtwork("entity", "XML entity/DOCTYPE declarations are not accepted")

    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return False

    if local_tag(root.tag) != "svg":
        return False

    # From here it IS an SVG, so every further problem is a refusal, not a "not this format".
    for element in root.iter():
        _check_svg_element(element)
    return True


# --- The sniffer -------------------------------------------------------------------------------

# Ordered binary-first: each predicate below reads a handful of leading bytes, while the SVG check
# parses the whole document, so it is asked last and only about bytes nothing else claimed.
_CHECKS: tuple[tuple[str, Callable[[bytes], bool]], ...] = (
    (FORMAT_PDF, _is_pdf),
    (FORMAT_EPS, _is_eps),
    (FORMAT_TIFF, _is_tiff),
)


def sniff_artwork(data: bytes, *, filename: str | None = None) -> SniffedArtwork | None:
    """Identify ``data`` as one of §9's formats, or ``None``.

    ``filename`` is **display only** and is consulted for exactly one thing: labelling PDF bytes
    that arrived under a ``.ai`` name (D8). It never decides the format (§13.6).

    Raises :class:`UnsafeArtwork` when the bytes are an SVG document carrying active content.

    The caller passes the leading bytes it read for the binary formats; an SVG needs the **whole**
    document, so in practice the caller passes the full size-capped buffer.
    """
    fmt: str | None = None
    for candidate, predicate in _CHECKS:
        if predicate(data):
            fmt = candidate
            break
    if fmt is None:
        fmt = _sniff_raster(data)
    if fmt is None and _sniff_svg(data):
        fmt = FORMAT_SVG
    if fmt is None:
        return None

    extension = FORMAT_EXTENSIONS[fmt][0]
    label = extension
    if fmt == FORMAT_PDF and filename and filename.lower().endswith(".ai"):
        label = "ai"
    return SniffedArtwork(
        format=fmt,
        content_type=FORMAT_CONTENT_TYPES[fmt],
        extension=extension,
        label=label,
    )
