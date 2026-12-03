"""§9 artwork preflight — the six checks and the admin preview (SPEC §9, §13.3, §13.5).

The first code in the platform that reads *inside* a customer's print file.
:mod:`app.core.artworktype` decided what the bytes are and :mod:`app.services.artwork` decided
whether this shop takes them; neither opened the document. This module opens it, and answers the
six questions §9 names: effective DPI at the ordered size, colour mode, bleed, embedded vs missing
fonts, transparency, and page count versus expected.

**§9's posture is the module's shape.** *"Results are warnings, not hard blocks, except for corrupt
or unreadable files — print customers frequently know their files are unconventional and want them
printed anyway."* So :func:`run_checks` can emit ``ok``, ``warn`` or ``not_checked`` and has no way
to express a block at all; the single refusal in the module is :class:`CorruptArtwork`, raised by
the readers when a file will not parse. That is the spec's exception expressed as a type rather
than as a comment somebody has to remember.

**Three layers, deliberately separable.**

1. *Facts.* :func:`read_profile` turns bytes into an :class:`ArtworkProfile` — what the file **is**,
   with no thresholds and no verdicts anywhere in it.
2. *Verdicts.* :func:`run_checks` turns a profile plus an ordered size plus the ``Setting``
   thresholds into :class:`PreflightFinding` records. Pure and synchronous, so every §9 rule is
   testable without a PDF and every reader is testable without a threshold.
3. *Persistence.* :func:`preflight_artwork` stores the preview and returns the JSONB.

**The verdict cannot be settled at upload, so it is not.** "Effective DPI **at the ordered size**"
is a function of the size the customer ordered, exactly as §5.7's rule is a function of the size an
image is *placed* at — and ``services/assets`` already reasons this way, recording the file's own
pixels at upload (``build_preflight``) and answering for a given placement on demand
(``report_for``). This module follows that precedent one for one: the profile is stored, and
:func:`findings_for` recomputes the findings against whatever variant the customer actually chose,
at cart-add and again at checkout. A customer who uploads for A4 and then switches to A2 gets the
A2 answer, because the answer was never frozen to the upload.

**Silence is not a clean bill of health** (phase-7 Q5). A result always carries **exactly one
finding per code in** :data:`ALL_CHECKS` — six, always, for every format. A check a format cannot
answer emits an explicit ``not_checked`` with a reason, because a warning list that quietly omits
what it could not inspect reads as "we looked and it was fine", and §9's whole posture is that the
customer is told what is known.

**No new dependency** (phase-7 Q5, D11). Everything here runs on what the render pipeline already
carries: ``pypdf`` for PDF structure and content streams, ``Pillow`` for raster headers,
``cairosvg`` for the SVG preview, the stdlib XML parser for SVG structure, and plain DSC-comment
reading for EPS. The one visible cost is the **preview**: rasterising a PDF or an EPS page needs
Ghostscript, poppler or pdfium, none of which is installed and none of which the product owner
accepted as an install-and-maintain obligation on a no-container VPS. So PDF and EPS record
``{"status": "unavailable", "reason": "no_rasterizer_for_format"}`` and T7's admin view shows the
format, page count, page size and colour mode instead of a picture. The gap is recorded rather than
hidden, and its trigger is in BUILD_STATE.

Rule 1's principle holds throughout: the preview is a **screen affordance**. Nothing here produces
a print artefact — the customer's own file is the artefact, and it reaches the press untouched.
"""

from __future__ import annotations

import math
import re
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from io import BytesIO

import cairosvg
from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from pypdf.generic import ContentStream
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.artworktype import (
    FORMAT_EPS,
    FORMAT_JPG,
    FORMAT_PDF,
    FORMAT_PNG,
    FORMAT_SVG,
    FORMAT_TIFF,
    SniffedArtwork,
)
from app.core.storage import StorageBackend
from app.core.svgclipart import ENTITY_DECL, local_tag
from app.models.asset import UploadedAsset
from app.models.setting import Setting

# --- Error codes (machine keys the client localizes; no user-facing literals, §13.1) ----------

# The ONE hard block §9 permits. Everything else this module can say is a warning.
PREFLIGHT_CORRUPT = "preflight.corrupt"

# --- The six §9 checks, as message keys --------------------------------------------------------
#
# Each is a key in the frontend `Preflight` bag, resolved per severity, and each appears in every
# result exactly once (see the module docstring on why `not_checked` is emitted rather than
# nothing). `tests/test_message_parity.py` fails until both locales can say what a new one means.

CHECK_DPI = "preflight.dpi"
CHECK_COLOUR_MODE = "preflight.colour_mode"
CHECK_BLEED = "preflight.bleed"
CHECK_FONTS = "preflight.fonts"
CHECK_TRANSPARENCY = "preflight.transparency"
CHECK_PAGE_COUNT = "preflight.page_count"

ALL_CHECKS: tuple[str, ...] = (
    CHECK_DPI,
    CHECK_COLOUR_MODE,
    CHECK_BLEED,
    CHECK_FONTS,
    CHECK_TRANSPARENCY,
    CHECK_PAGE_COUNT,
)

# --- Severities --------------------------------------------------------------------------------
#
# There is deliberately no `block` member. §9 makes every preflight result advisory, and the only
# unprintable file is one that will not parse — which raises `CorruptArtwork` from the reader and
# never reaches a finding at all. A future check that wants to block is a spec change, not a
# constant.

SEVERITY_OK = "ok"
SEVERITY_WARN = "warn"
SEVERITY_NOT_CHECKED = "not_checked"

# --- Colour modes ------------------------------------------------------------------------------

COLOUR_CMYK = "cmyk"
COLOUR_RGB = "rgb"
COLOUR_GRAY = "gray"
COLOUR_MIXED = "mixed"

# --- Rule-4 Setting keys -----------------------------------------------------------------------

# §9 names the DPI check but no number, so this is the shop's, not the spec's. 300 is the print
# trade's standard and matches §5.7's own warn level, which keeps the two DPI conversations in the
# product using the same word for the same thing.
WARN_DPI_SETTING = "upload.warn_dpi"
_DEFAULT_WARN_DPI = 300.0

# §9's "page count versus expected". A print order is one artwork on one sheet unless the shop says
# otherwise, so the expectation is a row rather than a constant — a shop that sells a folded
# programme sets it to 4 and the warning follows.
EXPECTED_PAGES_SETTING = "upload.expected_pages"
_DEFAULT_EXPECTED_PAGES = 1

# The longest edge of the admin preview. A screen affordance, so the number is a resource choice,
# not a manufacturing one — but it is still a row, because what an operator needs to see on a
# press-floor monitor is not a thing to redeploy for.
THUMBNAIL_MAX_PX_SETTING = "upload.thumbnail_max_px"
_DEFAULT_THUMBNAIL_MAX_PX = 1024

# --- Storage -----------------------------------------------------------------------------------

# Previews live under `artwork/`, which is **deliberately absent** from
# `core.storage.PUBLIC_STORAGE_PREFIXES` (§13.5). A preview of a customer's print file is the
# customer's artwork at lower resolution; it reaches a browser through T7's admin route, never as a
# public object. Same reasoning that keeps `production/` off that list.
THUMBNAIL_PREFIX = "artwork"

# Points per inch, and millimetres per inch — unit conversions, not tunables.
_PT_PER_INCH = 72.0
_MM_PER_INCH = 25.4


class CorruptArtwork(Exception):
    """The file will not parse — §9's one hard block.

    ``code`` is the machine error key (§13.1); ``detail`` is for the log, never for the customer.
    Deliberately *not* an ``ArtworkError``: :mod:`app.services.artwork` refuses a file for what it
    **is**, and this refuses one for being broken. Two different things to say.
    """

    code = PREFLIGHT_CORRUPT

    def __init__(self, detail: str = "") -> None:
        super().__init__(detail or self.code)
        self.detail = detail


# --- The facts ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class FontRef:
    """One font the document names, and whether its glyph program travels with the file."""

    name: str
    embedded: bool


@dataclass(frozen=True)
class RasterPlacement:
    """An image inside a vector document: its pixels, and the size it is actually drawn at.

    The pair is the whole point — a 300 px logo is sharp at 20 mm and unprintable at 200 mm, and
    only the drawn size distinguishes them. For PDF the drawn size comes from the content stream's
    transformation matrix (:func:`_pdf_rasters`), which is the only place it is recorded.
    """

    width_px: int
    height_px: int
    drawn_width_mm: float
    drawn_height_mm: float


@dataclass(frozen=True)
class ArtworkProfile:
    """What a file **is**: no thresholds, no verdicts, no ordered size — those are the checks'.

    ``checkable`` names which of :data:`ALL_CHECKS` this format can answer at all, and it is what
    lets an empty ``fonts`` tuple mean two different things honestly: for a PDF it means *"we read
    the font resources and there are none"* (``ok`` — nothing can go missing), and for an EPS whose
    DSC header declares nothing it would mean *"we cannot tell"* (``not_checked``). Without it, a
    format that simply cannot be inspected would report a clean bill of health.
    """

    format: str
    page_count: int | None
    page_width_mm: float | None
    page_height_mm: float | None
    colour_mode: str | None
    has_transparency: bool | None
    has_bleed: bool | None
    bleed_mm: float | None
    fonts: tuple[FontRef, ...]
    rasters: tuple[RasterPlacement, ...]
    intrinsic_px: tuple[int, int] | None
    checkable: frozenset[str]

    def as_dict(self) -> dict:
        """The JSONB form stored on ``UploadedAsset.preflight_result``."""
        return {
            "format": self.format,
            "page_count": self.page_count,
            "page_width_mm": self.page_width_mm,
            "page_height_mm": self.page_height_mm,
            "colour_mode": self.colour_mode,
            "has_transparency": self.has_transparency,
            "has_bleed": self.has_bleed,
            "bleed_mm": self.bleed_mm,
            "fonts": [{"name": font.name, "embedded": font.embedded} for font in self.fonts],
            "rasters": [
                {
                    "width_px": raster.width_px,
                    "height_px": raster.height_px,
                    "drawn_width_mm": raster.drawn_width_mm,
                    "drawn_height_mm": raster.drawn_height_mm,
                }
                for raster in self.rasters
            ],
            "intrinsic_px": list(self.intrinsic_px) if self.intrinsic_px else None,
            "checkable": sorted(self.checkable),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> ArtworkProfile:
        """Rebuild a profile from a stored record, for :func:`findings_for`.

        Tolerant by construction: a record written by an earlier version of this module must still
        yield findings rather than raise inside a checkout. A field it does not carry reads as
        ``None``/absent, which is exactly the ``not_checked`` path.
        """
        intrinsic = raw.get("intrinsic_px")
        return cls(
            format=str(raw.get("format", "")),
            page_count=raw.get("page_count"),
            page_width_mm=raw.get("page_width_mm"),
            page_height_mm=raw.get("page_height_mm"),
            colour_mode=raw.get("colour_mode"),
            has_transparency=raw.get("has_transparency"),
            has_bleed=raw.get("has_bleed"),
            bleed_mm=raw.get("bleed_mm"),
            fonts=tuple(
                FontRef(name=str(f.get("name", "")), embedded=bool(f.get("embedded")))
                for f in raw.get("fonts") or []
            ),
            rasters=tuple(
                RasterPlacement(
                    width_px=int(r["width_px"]),
                    height_px=int(r["height_px"]),
                    drawn_width_mm=float(r["drawn_width_mm"]),
                    drawn_height_mm=float(r["drawn_height_mm"]),
                )
                for r in raw.get("rasters") or []
            ),
            intrinsic_px=(int(intrinsic[0]), int(intrinsic[1])) if intrinsic else None,
            checkable=frozenset(raw.get("checkable") or ()),
        )


@dataclass(frozen=True)
class PreflightFinding:
    """One §9 check's answer. ``code`` is the message key; ``detail`` carries its interpolations."""

    code: str
    severity: str
    detail: dict

    def as_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity, "detail": self.detail}


# --- PDF ---------------------------------------------------------------------------------------


def _pt_to_mm(value: float) -> float:
    return value * _MM_PER_INCH / _PT_PER_INCH


def _inherited(page: object, key: str) -> object | None:
    """Look ``key`` up on a page, then up the ``/Pages`` tree — PDF box inheritance.

    ``page.trimbox`` cannot answer this: pypdf falls back to the MediaBox when the key is absent,
    which is right for *rendering* and wrong for *bleed detection*, where the whole question is
    whether the key was written at all.
    """
    node: object | None = page
    seen = 0
    while node is not None and seen < 32:  # a malformed cyclic /Parent chain must not hang
        try:
            if key in node:  # type: ignore[operator]
                return node[key].get_object()  # type: ignore[index]
            node = node.get("/Parent")  # type: ignore[union-attr]
            node = node.get_object() if node is not None else None
        except (AttributeError, TypeError, KeyError):
            return None
        seen += 1
    return None


def _rect(box: object) -> tuple[float, float, float, float] | None:
    try:
        llx, lly, urx, ury = (float(v) for v in box)  # type: ignore[misc]
    except (TypeError, ValueError):
        return None
    return (min(llx, urx), min(lly, ury), max(llx, urx), max(lly, ury))


def _colour_from_space(space: object, depth: int = 0) -> str | None:
    """Resolve a PDF colour space object to one of :data:`COLOUR_CMYK`/``RGB``/``GRAY``.

    Handles the four shapes customer artwork actually carries: a device name, an ICCBased stream
    (whose ``/N`` component count is the answer), an ``/Indexed`` palette (which defers to its base)
    and a ``/Separation``/``/DeviceN`` spot colour (which defers to its alternate — a spot ink is
    proofed through its alternate, so that is the honest report).
    """
    if depth > 4 or space is None:
        return None
    try:
        space = space.get_object()  # type: ignore[union-attr]
    except AttributeError:
        pass
    name = str(space)
    if isinstance(space, list) or (hasattr(space, "__getitem__") and not isinstance(space, str)):
        try:
            family = str(space[0])  # type: ignore[index]
        except (IndexError, TypeError, KeyError):
            family = name
        if family == "/ICCBased":
            try:
                components = int(space[1].get_object().get("/N", 0))  # type: ignore[index]
            except (IndexError, TypeError, ValueError, AttributeError, KeyError):
                return None
            return {1: COLOUR_GRAY, 3: COLOUR_RGB, 4: COLOUR_CMYK}.get(components)
        if family == "/Indexed":
            try:
                return _colour_from_space(space[1], depth + 1)  # type: ignore[index]
            except (IndexError, TypeError, KeyError):
                return None
        if family in ("/Separation", "/DeviceN"):
            try:
                return _colour_from_space(space[2], depth + 1)  # type: ignore[index]
            except (IndexError, TypeError, KeyError):
                return None
        name = family
    if name == "/DeviceCMYK":
        return COLOUR_CMYK
    if name == "/DeviceRGB":
        return COLOUR_RGB
    if name == "/DeviceGray":
        return COLOUR_GRAY
    return None


def _merge_colour(seen: set[str]) -> str | None:
    """Collapse the colour spaces a document touches into one reportable mode."""
    if not seen:
        return None
    if len(seen) == 1:
        return next(iter(seen))
    # Gray is a subset of every process: a black rule on a CMYK page is not "mixed", it is CMYK.
    inks = seen - {COLOUR_GRAY}
    if len(inks) == 1:
        return next(iter(inks))
    return COLOUR_MIXED


# A subset-embedded font is named `ABCDEF+Cairo-Bold` — six uppercase letters and a plus, added by
# the producing application. Meaningless to the customer whose warning names it.
_SUBSET_PREFIX = re.compile(r"^[A-Z]{6}\+")


def _font_name(raw: object) -> str:
    """A PDF ``/BaseFont`` as a person would write it: no name-object slash, no subset prefix.

    This string reaches the customer inside a warning ("these fonts are not embedded: …"), so it is
    cleaned here rather than in the frontend — the alternative is every surface that renders a
    finding re-deriving the same tidy-up, and one of them getting it wrong.
    """
    return _SUBSET_PREFIX.sub("", str(raw).lstrip("/")) or str(raw)


def _pdf_fonts(resources: object, fonts: dict[str, bool]) -> None:
    """Collect ``/BaseFont`` names and whether each carries an embedded glyph program.

    A ``/FontDescriptor`` with ``/FontFile``, ``/FontFile2`` or ``/FontFile3`` means the outlines
    travel with the file. The standard-14 fonts (Helvetica, Times, …) carry no descriptor at all and
    are therefore reported as **not embedded**, which is correct for print: the press RIP will
    substitute whatever it happens to have, and the customer's line breaks move.
    """
    try:
        table = resources.get("/Font")  # type: ignore[union-attr]
        table = table.get_object() if table is not None else None
    except (AttributeError, TypeError, KeyError):
        return
    if table is None:
        return
    for key in list(table):  # type: ignore[call-overload]
        try:
            font = table[key].get_object()  # type: ignore[index]
        except (AttributeError, TypeError, KeyError):
            continue
        name = _font_name(font.get("/BaseFont", key))
        descriptor = font.get("/FontDescriptor")
        if descriptor is None and str(font.get("/Subtype")) == "/Type0":
            # A composite font hides its descriptor one level down, on the descendant.
            try:
                descendants = font["/DescendantFonts"].get_object()
                descriptor = descendants[0].get_object().get("/FontDescriptor")
            except (AttributeError, TypeError, KeyError, IndexError):
                descriptor = None
        embedded = False
        if descriptor is not None:
            try:
                descriptor = descriptor.get_object()
                embedded = any(k in descriptor for k in ("/FontFile", "/FontFile2", "/FontFile3"))
            except (AttributeError, TypeError, KeyError):
                embedded = False
        # A name seen twice is embedded if it is embedded anywhere — the pessimistic direction
        # would warn about a font the file actually carries.
        fonts[name] = fonts.get(name, False) or embedded


def _pdf_transparency(page: object, resources: object) -> bool:
    """Live (unflattened) transparency anywhere on the page.

    Three places it hides, all of which a press RIP must flatten: the page's own transparency
    group, a graphics state carrying constant alpha or a soft mask, and an image with an ``/SMask``
    alpha channel.
    """
    try:
        group = page.get("/Group")  # type: ignore[union-attr]
        if group is not None and str(group.get_object().get("/S")) == "/Transparency":
            return True
    except (AttributeError, TypeError, KeyError):
        pass

    try:
        states = resources.get("/ExtGState")  # type: ignore[union-attr]
        states = states.get_object() if states is not None else None
    except (AttributeError, TypeError, KeyError):
        states = None
    for key in list(states or []):  # type: ignore[call-overload]
        try:
            state = states[key].get_object()  # type: ignore[index]
        except (AttributeError, TypeError, KeyError):
            continue
        for alpha_key in ("/CA", "/ca"):
            try:
                if float(state.get(alpha_key, 1)) < 1:
                    return True
            except (TypeError, ValueError):
                continue
        mask = state.get("/SMask")
        if mask is not None and str(mask.get_object()) != "/None":
            return True
    return False


def _pdf_xobjects(resources: object) -> dict[str, object]:
    try:
        table = resources.get("/XObject")  # type: ignore[union-attr]
        table = table.get_object() if table is not None else None
    except (AttributeError, TypeError, KeyError):
        return {}
    if table is None:
        return {}
    out: dict[str, object] = {}
    for key in list(table):  # type: ignore[call-overload]
        try:
            out[str(key)] = table[key].get_object()  # type: ignore[index]
        except (AttributeError, TypeError, KeyError):
            continue
    return out


def _multiply(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
    """``a × b`` for the 2-D affine matrices PDF writes as six numbers."""
    return (
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    )


_IDENTITY: tuple[float, ...] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _pdf_walk_content(
    page: object,
    reader: PdfReader,
    xobjects: dict[str, object],
) -> tuple[list[RasterPlacement], set[str]]:
    """Walk the content stream for image placements and for the colour operators.

    **Why the content stream at all.** An image XObject records its pixel count but not the size it
    is drawn at — that lives only in the transformation matrix in force when ``Do`` executes. A PDF
    draws an image by scaling the unit square, so the current matrix's column magnitudes *are* the
    drawn width and height in points. Tracking ``q``/``Q``/``cm`` and reading it at each ``Do`` is
    therefore the only way to answer "effective DPI", and it is exact rather than an estimate.

    The same walk collects the colour operators (``rg``/``k``/``g`` and their stroking capitals),
    which is what makes the colour check work on a **vector** PDF: a file with no images has no
    ``/ColorSpace`` resources to inspect, and its inks are declared nowhere else.

    **Known limit:** content nested inside a form XObject is not descended into, so an image placed
    inside a form contributes no placement and its DPI goes unreported. Customer artwork exported
    from Illustrator, InDesign or Word places images at the page level, so this is rare — but it is
    a real gap and it is recorded here rather than papered over. When it happens the DPI check
    reports on what it did see, never a clean bill of health for what it did not.
    """
    placements: list[RasterPlacement] = []
    colours: set[str] = set()
    try:
        contents = page.get_contents()  # type: ignore[union-attr]
        if contents is None:
            return placements, colours
        stream = ContentStream(contents, reader)
    except (PdfReadError, AttributeError, TypeError, KeyError, ValueError):
        # An unreadable content stream is not a corrupt document — the page structure parsed. The
        # checks that depend on this walk degrade to `not_checked`; the rest still answer.
        return placements, colours

    ctm: tuple[float, ...] = _IDENTITY
    stack: list[tuple[float, ...]] = []
    for operands, operator in stream.operations:
        if operator == b"q":
            stack.append(ctm)
        elif operator == b"Q":
            ctm = stack.pop() if stack else _IDENTITY
        elif operator == b"cm":
            try:
                ctm = _multiply(tuple(float(v) for v in operands), ctm)
            except (TypeError, ValueError):
                continue
        elif operator in (b"rg", b"RG"):
            colours.add(COLOUR_RGB)
        elif operator in (b"k", b"K"):
            colours.add(COLOUR_CMYK)
        elif operator in (b"g", b"G"):
            colours.add(COLOUR_GRAY)
        elif operator in (b"cs", b"CS"):
            resolved = _colour_from_space(operands[0] if operands else None)
            if resolved is not None:
                colours.add(resolved)
        elif operator == b"Do":
            name = str(operands[0]) if operands else ""
            xobject = xobjects.get(name)
            if xobject is None or str(xobject.get("/Subtype")) != "/Image":  # type: ignore[union-attr]
                continue
            try:
                width_px = int(xobject["/Width"])  # type: ignore[index]
                height_px = int(xobject["/Height"])  # type: ignore[index]
            except (TypeError, ValueError, KeyError):
                continue
            # The drawn extents are the column magnitudes of the matrix, which is rotation-proof:
            # a 90°-rotated placement still reports the size the ink actually covers.
            drawn_w_pt = math.hypot(ctm[0], ctm[1])
            drawn_h_pt = math.hypot(ctm[2], ctm[3])
            if drawn_w_pt <= 0 or drawn_h_pt <= 0 or width_px <= 0 or height_px <= 0:
                continue
            placements.append(
                RasterPlacement(
                    width_px=width_px,
                    height_px=height_px,
                    drawn_width_mm=_pt_to_mm(drawn_w_pt),
                    drawn_height_mm=_pt_to_mm(drawn_h_pt),
                )
            )
    return placements, colours


def _profile_pdf(data: bytes) -> ArtworkProfile:
    """Read a PDF — and therefore every modern ``.ai``, which is one (phase-7 D8)."""
    try:
        reader = PdfReader(BytesIO(data))
        pages = reader.pages
        page_count = len(pages)
    except (PdfReadError, OSError, ValueError, KeyError, IndexError) as exc:
        raise CorruptArtwork(f"pdf will not parse: {exc}") from exc
    if page_count == 0:
        raise CorruptArtwork("pdf carries no pages")

    try:
        page = pages[0]
        resources = page.get("/Resources")
        resources = resources.get_object() if resources is not None else {}
    except (PdfReadError, OSError, ValueError, KeyError, IndexError) as exc:
        raise CorruptArtwork(f"pdf first page will not parse: {exc}") from exc

    media = _rect(_inherited(page, "/MediaBox"))
    page_width_mm = page_height_mm = None
    if media is not None:
        width_pt, height_pt = media[2] - media[0], media[3] - media[1]
        # /Rotate is applied by every viewer and every RIP, so the ordered size must be compared
        # against the page as it prints, not as it is stored.
        try:
            rotation = int(page.get("/Rotate", 0) or 0) % 360
        except (TypeError, ValueError):
            rotation = 0
        if rotation in (90, 270):
            width_pt, height_pt = height_pt, width_pt
        page_width_mm, page_height_mm = _pt_to_mm(width_pt), _pt_to_mm(height_pt)

    # Bleed: the trim is what the customer wants kept, the media/bleed is what carries ink past it.
    trim = _rect(_inherited(page, "/TrimBox"))
    bleed = _rect(_inherited(page, "/BleedBox"))
    has_bleed: bool | None = False
    bleed_mm: float | None = None
    outer = bleed or media
    if trim is not None and outer is not None:
        margins = (
            trim[0] - outer[0],
            trim[1] - outer[1],
            outer[2] - trim[2],
            outer[3] - trim[3],
        )
        smallest = min(margins)
        if smallest > 0:
            has_bleed = True
            bleed_mm = _pt_to_mm(smallest)

    xobjects = _pdf_xobjects(resources)
    rasters, stream_colours = _pdf_walk_content(page, reader, xobjects)

    colours: set[str] = set(stream_colours)
    for xobject in xobjects.values():
        try:
            if str(xobject.get("/Subtype")) != "/Image":  # type: ignore[union-attr]
                continue
            resolved = _colour_from_space(xobject.get("/ColorSpace"))  # type: ignore[union-attr]
        except (AttributeError, TypeError, KeyError):
            continue
        if resolved is not None:
            colours.add(resolved)

    fonts: dict[str, bool] = {}
    _pdf_fonts(resources, fonts)

    transparency = _pdf_transparency(page, resources)
    if not transparency:
        transparency = any(
            xobject.get("/SMask") is not None  # type: ignore[union-attr]
            for xobject in xobjects.values()
            if str(getattr(xobject, "get", lambda _k: None)("/Subtype")) == "/Image"
        )

    return ArtworkProfile(
        format=FORMAT_PDF,
        page_count=page_count,
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        colour_mode=_merge_colour(colours),
        has_transparency=transparency,
        has_bleed=has_bleed,
        bleed_mm=bleed_mm,
        fonts=tuple(FontRef(name=n, embedded=e) for n, e in sorted(fonts.items())),
        rasters=tuple(rasters),
        intrinsic_px=None,
        # Colour is only reportable when something declared one; an empty page declares nothing.
        checkable=frozenset(ALL_CHECKS) - (frozenset() if colours else {CHECK_COLOUR_MODE}),
    )


# --- Raster (PNG / JPG / TIFF) -----------------------------------------------------------------

# Pillow's mode letters, mapped to what a press cares about. `P` (palette) and `RGBA` are RGB for
# this purpose: they carry no process separation and will be converted on the way to plate.
_PILLOW_COLOUR: dict[str, str] = {
    "CMYK": COLOUR_CMYK,
    "YCbCr": COLOUR_RGB,
    "RGB": COLOUR_RGB,
    "RGBA": COLOUR_RGB,
    "RGBX": COLOUR_RGB,
    "P": COLOUR_RGB,
    "PA": COLOUR_RGB,
    "L": COLOUR_GRAY,
    "LA": COLOUR_GRAY,
    "1": COLOUR_GRAY,
    "I": COLOUR_GRAY,
    "I;16": COLOUR_GRAY,
    "F": COLOUR_GRAY,
}

_ALPHA_MODES = frozenset({"RGBA", "LA", "PA", "RGBa", "La"})

# The bytes a complete file ends with. Checked because the header alone cannot answer "is this
# file finished": Pillow reads a PNG's IHDR and stops, so an upload cut off mid-transfer reports
# its declared dimensions perfectly and looks healthy. Decoding it instead would be the honest
# test and is exactly what `assets.intrinsic_size` refuses to do — a few megabytes of PNG can
# declare a gigapixel canvas, and §9 accepts files up to 50 MB. This is the O(1) version: an
# interrupted transfer is the realistic corrupt case and it always loses its terminator.
#
# **TIFF has none** — its IFD chain can legally end anywhere — so a truncated TIFF is not caught
# here. It surfaces at the preview instead, which returns no picture, and that is the honest
# limit rather than a guarantee this module does not have.
_TERMINATORS: dict[str, bytes] = {
    FORMAT_PNG: b"IEND\xaeB`\x82",
    FORMAT_JPG: b"\xff\xd9",
}


def _profile_raster(data: bytes, fmt: str) -> ArtworkProfile:
    """Read a PNG/JPG/TIFF **header**. Nothing is decoded — see ``assets.intrinsic_size``."""
    terminator = _TERMINATORS.get(fmt)
    if terminator is not None and not data.rstrip(b"\r\n").endswith(terminator):
        raise CorruptArtwork(f"{fmt} is truncated — the file does not end")
    try:
        with Image.open(BytesIO(data)) as image:
            width, height = image.size
            mode = image.mode
            frames = int(getattr(image, "n_frames", 1))
            declared_transparency = "transparency" in image.info
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise CorruptArtwork(f"{fmt} will not parse: {exc}") from exc
    if width <= 0 or height <= 0:
        raise CorruptArtwork(f"degenerate dimensions {width}x{height}")

    return ArtworkProfile(
        format=fmt,
        page_count=frames,
        page_width_mm=None,
        page_height_mm=None,
        colour_mode=_PILLOW_COLOUR.get(mode),
        has_transparency=mode in _ALPHA_MODES or declared_transparency,
        has_bleed=None,
        bleed_mm=None,
        # A raster has no fonts, and that is an `ok` rather than an unknown: its text is already
        # pixels, which is precisely the state the font check exists to ask for.
        fonts=(),
        rasters=(),
        intrinsic_px=(width, height),
        # Bleed is the one thing a bare raster cannot say: there is no trim box in a PNG, so
        # whether the customer left 3 mm past the cut is unknowable from the file.
        checkable=frozenset(ALL_CHECKS)
        - {CHECK_BLEED}
        - (frozenset() if mode in _PILLOW_COLOUR else {CHECK_COLOUR_MODE}),
    )


# --- SVG ---------------------------------------------------------------------------------------

# The length units SVG permits on `width`/`height`, in millimetres each. `px` is a CSS pixel at the
# SVG 1.1 default of 96 per inch, which is also what cairosvg assumes — so the two agree.
_SVG_UNITS_MM: dict[str, float] = {
    "": _MM_PER_INCH / 96.0,
    "px": _MM_PER_INCH / 96.0,
    "pt": _MM_PER_INCH / 72.0,
    "pc": _MM_PER_INCH / 6.0,
    "mm": 1.0,
    "cm": 10.0,
    "in": _MM_PER_INCH,
}

_SVG_LENGTH = re.compile(r"^\s*([+-]?[\d.]+(?:[eE][+-]?\d+)?)\s*([a-z%]*)\s*$")

_SVG_TEXT_TAGS = frozenset({"text", "tspan", "textpath", "tref"})
_SVG_OPACITY_ATTRS = ("opacity", "fill-opacity", "stroke-opacity", "stop-opacity")


def _svg_length_mm(value: str | None) -> float | None:
    if not value:
        return None
    match = _SVG_LENGTH.match(value)
    if match is None:
        return None
    number, unit = match.groups()
    factor = _SVG_UNITS_MM.get(unit)
    if factor is None:  # a percentage is relative to a viewport we do not have
        return None
    try:
        return float(number) * factor
    except ValueError:
        return None


def _profile_svg(data: bytes) -> ArtworkProfile:
    """Read an SVG's structure. Already gated for active content by ``core.artworktype``."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CorruptArtwork("svg is not utf-8") from exc
    # Belt and braces: `sniff_artwork` refuses entity declarations before the parser expands them,
    # and this module must not be the path that reintroduces the billion-laughs case if it is ever
    # called on bytes that did not come through `accept_artwork`.
    if ENTITY_DECL.search(text):
        raise CorruptArtwork("svg carries entity/DOCTYPE declarations")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise CorruptArtwork(f"svg will not parse: {exc}") from exc
    if local_tag(root.tag) != "svg":
        raise CorruptArtwork("svg root element is not <svg>")

    width_mm = _svg_length_mm(root.get("width"))
    height_mm = _svg_length_mm(root.get("height"))
    if width_mm is None or height_mm is None:
        # No usable width/height: fall back to the viewBox, whose units are user units = px.
        parts = (root.get("viewBox") or "").replace(",", " ").split()
        if len(parts) == 4:
            try:
                width_mm = float(parts[2]) * _SVG_UNITS_MM["px"]
                height_mm = float(parts[3]) * _SVG_UNITS_MM["px"]
            except ValueError:
                width_mm = height_mm = None

    has_text = False
    has_raster = False
    transparency = False
    for element in root.iter():
        tag = local_tag(element.tag)
        if tag in _SVG_TEXT_TAGS:
            has_text = True
        elif tag == "image":
            has_raster = True
        for attr in _SVG_OPACITY_ATTRS:
            raw = element.get(attr)
            if raw is None:
                continue
            try:
                if float(raw) < 1:
                    transparency = True
            except ValueError:
                continue
        for attr in ("fill", "stroke", "style"):
            if "rgba(" in (element.get(attr) or "").lower():
                transparency = True

    checkable = set(ALL_CHECKS)
    if has_raster:
        # An SVG that embeds a bitmap is not resolution-independent, and this module does not
        # measure the placement of an `<image>`. Saying "vector, therefore fine" here would be the
        # exact false clean bill of health Q5 forbids.
        checkable.discard(CHECK_DPI)
    # An SVG has no trim box, and it is always RGB — SVG has no CMYK colour syntax at all, which is
    # itself the finding a print shop wants: this file will be converted on the way to plate.
    checkable.discard(CHECK_BLEED)

    return ArtworkProfile(
        format=FORMAT_SVG,
        page_count=1,
        page_width_mm=width_mm,
        page_height_mm=height_mm,
        colour_mode=COLOUR_RGB,
        has_transparency=transparency,
        has_bleed=None,
        bleed_mm=None,
        # Live text in an SVG is **always** a missing font here, and that is not a simplification.
        # The only way an SVG can carry its own face is `@font-face` inside a `<style>` element,
        # and `core.artworktype` refuses `<style>` outright as active content (phase-7 D9 shares
        # `svgclipart.ACTIVE_TAGS`, which lists it because CSS can fetch and animate). So an SVG
        # that reaches preflight cannot embed a font, and text in it will be set in whatever face
        # the renderer happens to have — which is exactly what the customer needs telling.
        fonts=(FontRef(name="<text>", embedded=False),) if has_text else (),
        rasters=(),
        intrinsic_px=None,
        checkable=frozenset(checkable),
    )


# --- EPS ---------------------------------------------------------------------------------------
#
# EPS is read through its DSC header comments and nothing else. Interpreting the PostScript would
# need Ghostscript, which is exactly the dependency phase-7 Q5 rules out — so what this reports is
# what the *producing application declared*, not what the page contains. That is a real difference
# and the checks below never claim more than it supports: DPI, bleed and transparency are
# `not_checked` for EPS, and only the page size, page count, colour and font declarations are read.

_DSC_BBOX = re.compile(rb"^%%(?:HiRes)?BoundingBox:\s*(.+)$", re.MULTILINE)
_DSC_HIRES_BBOX = re.compile(rb"^%%HiResBoundingBox:\s*(.+)$", re.MULTILINE)
_DSC_PAGES = re.compile(rb"^%%Pages:\s*(\d+)", re.MULTILINE)
_DSC_NEEDED_FONTS = re.compile(rb"^%%Document(?:Needed)?Fonts:\s*(.+)$", re.MULTILINE)
_DSC_SUPPLIED_FONTS = re.compile(rb"^%%DocumentSuppliedFonts:\s*(.+)$", re.MULTILINE)
_DSC_PROCESS_COLORS = re.compile(rb"^%%DocumentProcessColors:\s*(.+)$", re.MULTILINE)
_DSC_CMYK_CUSTOM = re.compile(rb"^%%CMYKCustomColor:", re.MULTILINE)
_DSC_RGB_CUSTOM = re.compile(rb"^%%RGBCustomColor:", re.MULTILINE)


def _eps_postscript(data: bytes) -> bytes:
    """Unwrap the DOS/EPSF binary container, if there is one, and return the PostScript section."""
    if not data.startswith(b"\xc5\xd0\xd3\xc6"):
        return data
    if len(data) < 12:
        raise CorruptArtwork("eps dos header is truncated")
    offset = int.from_bytes(data[4:8], "little")
    length = int.from_bytes(data[8:12], "little")
    section = data[offset : offset + length] if length else data[offset:]
    if not section.startswith(b"%!PS"):
        raise CorruptArtwork("eps dos wrapper does not point at a postscript section")
    return section


def _profile_eps(data: bytes) -> ArtworkProfile:
    postscript = _eps_postscript(data)
    if not postscript.startswith(b"%!PS"):
        raise CorruptArtwork("eps carries no postscript header")
    # Only the header is read: DSC requires the comments before %%EndComments, and scanning a 40 MB
    # PostScript body for regexes would be pure cost.
    end = postscript.find(b"%%EndComments")
    header = postscript[: end if end != -1 else min(len(postscript), 64 * 1024)]

    width_mm = height_mm = None
    match = _DSC_HIRES_BBOX.search(header) or _DSC_BBOX.search(header)
    if match is not None:
        parts = match.group(1).split()
        if len(parts) >= 4:
            try:
                llx, lly, urx, ury = (float(p) for p in parts[:4])
                width_mm = _pt_to_mm(abs(urx - llx))
                height_mm = _pt_to_mm(abs(ury - lly))
            except ValueError:
                width_mm = height_mm = None

    page_count = None
    pages_match = _DSC_PAGES.search(header)
    if pages_match is not None:
        try:
            page_count = int(pages_match.group(1))
        except ValueError:
            page_count = None

    colours: set[str] = set()
    process = _DSC_PROCESS_COLORS.search(header)
    if process is not None:
        declared = process.group(1).decode("latin-1").lower()
        if any(ink in declared for ink in ("cyan", "magenta", "yellow")):
            colours.add(COLOUR_CMYK)
        elif "black" in declared:
            colours.add(COLOUR_GRAY)
    if _DSC_CMYK_CUSTOM.search(header):
        colours.add(COLOUR_CMYK)
    if _DSC_RGB_CUSTOM.search(header):
        colours.add(COLOUR_RGB)

    supplied = {
        name
        for match_ in _DSC_SUPPLIED_FONTS.finditer(header)
        for name in match_.group(1).decode("latin-1").split()
        if name not in ("(atend)",)
    }
    needed = {
        name
        for match_ in _DSC_NEEDED_FONTS.finditer(header)
        for name in match_.group(1).decode("latin-1").split()
        if name not in ("(atend)",)
    }
    fonts = tuple(
        FontRef(name=name, embedded=name in supplied) for name in sorted(supplied | needed)
    )

    checkable = set(ALL_CHECKS)
    # The three the DSC header simply does not describe. Interpreting the PostScript would answer
    # them; that is the Ghostscript dependency D11 declined.
    checkable -= {CHECK_DPI, CHECK_BLEED, CHECK_TRANSPARENCY}
    if not colours:
        checkable.discard(CHECK_COLOUR_MODE)
    if not fonts:
        checkable.discard(CHECK_FONTS)
    if page_count is None:
        checkable.discard(CHECK_PAGE_COUNT)

    return ArtworkProfile(
        format=FORMAT_EPS,
        page_count=page_count,
        page_width_mm=width_mm,
        page_height_mm=height_mm,
        colour_mode=_merge_colour(colours),
        has_transparency=None,
        has_bleed=None,
        bleed_mm=None,
        fonts=fonts,
        rasters=(),
        intrinsic_px=None,
        checkable=frozenset(checkable),
    )


# --- The reader seam ---------------------------------------------------------------------------

_READERS = {
    FORMAT_PDF: lambda data: _profile_pdf(data),
    FORMAT_EPS: lambda data: _profile_eps(data),
    FORMAT_SVG: lambda data: _profile_svg(data),
    FORMAT_PNG: lambda data: _profile_raster(data, FORMAT_PNG),
    FORMAT_JPG: lambda data: _profile_raster(data, FORMAT_JPG),
    FORMAT_TIFF: lambda data: _profile_raster(data, FORMAT_TIFF),
}


def read_profile(data: bytes, sniffed: SniffedArtwork) -> ArtworkProfile:
    """Read ``data`` into an :class:`ArtworkProfile`, dispatching on the **sniffed** format.

    The format comes from :func:`app.core.artworktype.sniff_artwork`, never from the filename
    (§13.6), so this cannot be steered into the wrong reader by renaming a file.

    Raises :class:`CorruptArtwork` — §9's only hard block — when the file will not parse.
    """
    reader = _READERS.get(sniffed.format)
    if reader is None:
        # Unreachable through `accept_artwork`, which refuses anything without a predicate. Loud
        # rather than silent: a seventh format added to `artworktype` without a reader here would
        # otherwise accept files nobody can preflight.
        raise CorruptArtwork(f"no preflight reader for format {sniffed.format!r}")
    return reader(data)


# --- The checks --------------------------------------------------------------------------------


def _finding(code: str, severity: str, **detail: object) -> PreflightFinding:
    return PreflightFinding(code=code, severity=severity, detail=dict(detail))


def _not_checked(code: str, reason: str) -> PreflightFinding:
    return _finding(code, SEVERITY_NOT_CHECKED, reason=reason)


def _round(value: float) -> float:
    """One decimal place — these are report numbers a human reads, not manufacturing geometry."""
    return round(value, 1)


def _check_dpi(
    profile: ArtworkProfile,
    ordered: tuple[float, float] | None,
    warn_dpi: float,
) -> PreflightFinding:
    """§9's "effective DPI at the ordered size" — the check the whole task is named for.

    Two shapes, because two kinds of file:

    * a **raster** fills the ordered size, so its DPI is its pixels over that size;
    * a **vector page** is scaled to fit the ordered size, and every bitmap inside it loses exactly
      that scale factor. A file with no bitmaps at all is resolution-independent and passes.

    Either way the reported figure is the **worse of the two axes and the worst placement in the
    file**, the same discipline ``assets.dpi_report`` applies to a placed image: a page is only as
    sharp as the softest thing on it, and that is what the press will show.
    """
    if CHECK_DPI not in profile.checkable:
        return _not_checked(CHECK_DPI, "format_not_supported")
    if ordered is None:
        return _not_checked(CHECK_DPI, "no_ordered_size")
    ordered_w, ordered_h = ordered
    if ordered_w <= 0 or ordered_h <= 0:
        return _not_checked(CHECK_DPI, "no_ordered_size")

    detail: dict[str, object] = {
        "ordered_width_mm": _round(ordered_w),
        "ordered_height_mm": _round(ordered_h),
        "required": _round(warn_dpi),
    }

    if profile.intrinsic_px is not None:
        width_px, height_px = profile.intrinsic_px
        effective = min(
            width_px * _MM_PER_INCH / ordered_w,
            height_px * _MM_PER_INCH / ordered_h,
        )
        detail["dpi"] = _round(effective)
    elif profile.rasters:
        # The page is scaled to fit the ordered sheet without cropping the customer's artwork, so
        # the uniform factor is the smaller of the two axis ratios. Recorded in the detail, because
        # "your file is fine but you ordered it twice the size" is the operator's real diagnosis.
        scale = 1.0
        if profile.page_width_mm and profile.page_height_mm:
            scale = min(ordered_w / profile.page_width_mm, ordered_h / profile.page_height_mm)
        if scale <= 0:
            return _not_checked(CHECK_DPI, "no_ordered_size")
        detail["page_scale"] = _round(scale)
        effective = min(
            min(
                raster.width_px * _MM_PER_INCH / (raster.drawn_width_mm * scale),
                raster.height_px * _MM_PER_INCH / (raster.drawn_height_mm * scale),
            )
            for raster in profile.rasters
            if raster.drawn_width_mm > 0 and raster.drawn_height_mm > 0
        )
        detail["dpi"] = _round(effective)
    else:
        # Pure vector: no bitmap to run out of pixels, at any size.
        return _finding(CHECK_DPI, SEVERITY_OK, vector=True, **detail)

    severity = SEVERITY_WARN if detail["dpi"] < warn_dpi else SEVERITY_OK  # type: ignore[operator]
    return PreflightFinding(code=CHECK_DPI, severity=severity, detail=detail)


def _check_colour_mode(profile: ArtworkProfile) -> PreflightFinding:
    """§9's "colour mode (warn on RGB for print)"."""
    if CHECK_COLOUR_MODE not in profile.checkable or profile.colour_mode is None:
        return _not_checked(CHECK_COLOUR_MODE, "not_declared")
    severity = SEVERITY_WARN if profile.colour_mode in (COLOUR_RGB, COLOUR_MIXED) else SEVERITY_OK
    return _finding(CHECK_COLOUR_MODE, severity, mode=profile.colour_mode)


def _check_bleed(profile: ArtworkProfile) -> PreflightFinding:
    """§9's "presence of bleed"."""
    if CHECK_BLEED not in profile.checkable or profile.has_bleed is None:
        return _not_checked(CHECK_BLEED, "format_not_supported")
    if profile.has_bleed:
        return _finding(CHECK_BLEED, SEVERITY_OK, bleed_mm=_round(profile.bleed_mm or 0.0))
    return _finding(CHECK_BLEED, SEVERITY_WARN, bleed_mm=0.0)


def _check_fonts(profile: ArtworkProfile) -> PreflightFinding:
    """§9's "embedded vs missing fonts"."""
    if CHECK_FONTS not in profile.checkable:
        return _not_checked(CHECK_FONTS, "format_not_supported")
    missing = [font.name for font in profile.fonts if not font.embedded]
    if missing:
        return _finding(
            CHECK_FONTS,
            SEVERITY_WARN,
            missing=missing,
            missing_count=len(missing),
            total=len(profile.fonts),
        )
    return _finding(CHECK_FONTS, SEVERITY_OK, total=len(profile.fonts))


def _check_transparency(profile: ArtworkProfile) -> PreflightFinding:
    """§9's "transparency flattening"."""
    if CHECK_TRANSPARENCY not in profile.checkable or profile.has_transparency is None:
        return _not_checked(CHECK_TRANSPARENCY, "format_not_supported")
    if profile.has_transparency:
        return _finding(CHECK_TRANSPARENCY, SEVERITY_WARN, present=True)
    return _finding(CHECK_TRANSPARENCY, SEVERITY_OK, present=False)


def _check_page_count(profile: ArtworkProfile, expected: int) -> PreflightFinding:
    """§9's "page count versus expected"."""
    if CHECK_PAGE_COUNT not in profile.checkable or profile.page_count is None:
        return _not_checked(CHECK_PAGE_COUNT, "not_declared")
    severity = SEVERITY_OK if profile.page_count == expected else SEVERITY_WARN
    return _finding(CHECK_PAGE_COUNT, severity, pages=profile.page_count, expected=expected)


def run_checks(
    profile: ArtworkProfile,
    *,
    ordered_size: tuple[float, float] | None,
    warn_dpi: float,
    expected_pages: int,
) -> tuple[PreflightFinding, ...]:
    """The six §9 checks, in :data:`ALL_CHECKS` order — **always all six** (phase-7 Q5).

    Pure and synchronous: no database, no bytes, no storage. Every §9 rule is therefore testable
    against a hand-built :class:`ArtworkProfile`, and every reader is testable without a threshold.

    Nothing here can return a blocking severity. §9 permits exactly one hard block and it is raised
    by the readers, not decided here.
    """
    findings = (
        _check_dpi(profile, ordered_size, warn_dpi),
        _check_colour_mode(profile),
        _check_bleed(profile),
        _check_fonts(profile),
        _check_transparency(profile),
        _check_page_count(profile, expected_pages),
    )
    # A programming error here would ship a result that silently omits a check — the exact failure
    # Q5 names — so it is asserted rather than trusted.
    assert tuple(f.code for f in findings) == ALL_CHECKS  # noqa: S101
    return findings


# --- The preview -------------------------------------------------------------------------------

# Why a PDF or an EPS gets no preview (phase-7 D11). Rasterising either needs Ghostscript, poppler
# or pdfium; none is installed, and the product owner declined to take on an install-and-maintain
# obligation on a no-container VPS for it. T7's admin view shows format · pages · page size ·
# colour mode instead. Reopening this is a dependency decision, not a code change here.
THUMBNAIL_STORED = "stored"
THUMBNAIL_UNAVAILABLE = "unavailable"
THUMBNAIL_NO_RASTERIZER = "no_rasterizer_for_format"


def render_thumbnail(data: bytes, profile: ArtworkProfile, *, max_px: int) -> bytes | None:
    """A PNG preview no larger than ``max_px`` on its longest edge, or ``None``.

    ``None`` is the honest answer for PDF and EPS, not a failure — see above. It is also what a
    raster or SVG that will not rasterise returns: a preview is a convenience for the admin screen
    and must never cost the customer their upload, so a failure here degrades to "no picture"
    rather than refusing a file that :func:`read_profile` already accepted.

    Rule 1's principle: this is a screen affordance. It is never an input to anything printed.
    """
    if profile.format == FORMAT_SVG:
        # Bound the LONGEST edge: `output_width` alone would make a 210×297 page 256×362, which
        # overruns the budget on the axis nobody constrained. A portrait page is bounded by its
        # height, a landscape one by its width.
        portrait = bool(
            profile.page_width_mm
            and profile.page_height_mm
            and profile.page_height_mm > profile.page_width_mm
        )
        try:
            if portrait:
                return cairosvg.svg2png(bytestring=data, output_height=max_px)
            return cairosvg.svg2png(bytestring=data, output_width=max_px)
        except Exception:  # noqa: BLE001 — any cairo failure is "no preview", never a refusal
            return None
    if profile.intrinsic_px is None:
        return None
    try:
        with Image.open(BytesIO(data)) as image:
            image.thumbnail((max_px, max_px))
            # CMYK and palette images cannot be written as a browser-displayable PNG as they are.
            flattened = image.convert("RGBA" if image.mode in _ALPHA_MODES else "RGB")
            out = BytesIO()
            flattened.save(out, format="PNG")
            return out.getvalue()
    except Exception:  # noqa: BLE001 — as above
        return None


# --- Settings (Rule 4) --------------------------------------------------------------------------


async def _setting(db: AsyncSession, key: str) -> str | None:
    return await db.scalar(select(Setting.value).where(Setting.key == key))


async def warn_dpi(db: AsyncSession) -> float:
    """The DPI below which §9 warns, from its ``Setting`` row (Rule 4)."""
    raw = await _setting(db, WARN_DPI_SETTING)
    if raw is None:
        return _DEFAULT_WARN_DPI
    try:
        value = float(raw)
    except ValueError:
        return _DEFAULT_WARN_DPI
    return value if value > 0 else _DEFAULT_WARN_DPI


async def expected_pages(db: AsyncSession) -> int:
    """How many pages an upload order expects, from its ``Setting`` row (Rule 4)."""
    raw = await _setting(db, EXPECTED_PAGES_SETTING)
    if raw is None:
        return _DEFAULT_EXPECTED_PAGES
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_EXPECTED_PAGES
    return value if value > 0 else _DEFAULT_EXPECTED_PAGES


async def thumbnail_max_px(db: AsyncSession) -> int:
    """The longest edge of the admin preview, from its ``Setting`` row (Rule 4)."""
    raw = await _setting(db, THUMBNAIL_MAX_PX_SETTING)
    if raw is None:
        return _DEFAULT_THUMBNAIL_MAX_PX
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_THUMBNAIL_MAX_PX
    return value if value > 0 else _DEFAULT_THUMBNAIL_MAX_PX


def ordered_size(variant: object | None) -> tuple[float, float] | None:
    """The printed size of one upload variant, in millimetres, from its ``attributes`` (Rule 4).

    §9's DPI check is stated *"at the ordered size"*, and the ordered size is a property of the
    variant the customer chose — so it lives on that row (phase-7 D12), never in a
    ``if sku == "PRINT-UPLOAD-A4"`` that Rule 4 exists to prevent. ``attributes`` is already a
    free-form JSONB dict serialised straight to the storefront, so the widget gets the same numbers
    the check uses, with no second source to drift.

    ``None`` when the variant carries no dimensions, which is every non-upload variant in the
    catalogue and is not an error: the DPI check reports ``not_checked`` and says why.
    """
    attributes = getattr(variant, "attributes", None)
    if not isinstance(attributes, dict):
        return None
    try:
        width = float(attributes["width_mm"])
        height = float(attributes["height_mm"])
    except (KeyError, TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return (width, height)


# --- The service entry points -------------------------------------------------------------------

PREFLIGHT_KIND = "artwork"


async def preflight_artwork(
    db: AsyncSession,
    data: bytes,
    sniffed: SniffedArtwork,
    *,
    storage: StorageBackend,
    ordered: tuple[float, float] | None = None,
) -> dict:
    """Run §9's preflight over accepted artwork and return the ``preflight_result`` record.

    The caller has already run :func:`app.services.artwork.accept_artwork`, so the bytes are a
    format this shop takes and ``sniffed`` says which. Raises :class:`CorruptArtwork` — and only
    that — for a file that will not parse.

    The preview is stored through the ``StorageBackend`` and **only its URL and key are recorded**
    (§13.3): no base64 in the database and none in an API response. It lands under ``artwork/``,
    which is not a public prefix (§13.5).

    ``ordered`` may be ``None``: a customer can upload before choosing a size, and the DPI finding
    then says ``not_checked`` with ``no_ordered_size`` rather than inventing a sheet. It is
    recomputed by :func:`findings_for` once the size is known, at cart-add and again at checkout.
    """
    profile = read_profile(data, sniffed)

    thumbnail: dict[str, object] = {
        "status": THUMBNAIL_UNAVAILABLE,
        "reason": THUMBNAIL_NO_RASTERIZER,
    }
    rendered = render_thumbnail(data, profile, max_px=await thumbnail_max_px(db))
    if rendered is not None:
        key = f"{THUMBNAIL_PREFIX}/{uuid.uuid4().hex}.png"
        thumbnail = {
            "status": THUMBNAIL_STORED,
            "url": storage.save(key, rendered, content_type="image/png"),
            "storage_key": key,
        }

    findings = run_checks(
        profile,
        ordered_size=ordered,
        warn_dpi=await warn_dpi(db),
        expected_pages=await expected_pages(db),
    )
    return {
        "kind": PREFLIGHT_KIND,
        "format": sniffed.format,
        "label": sniffed.label,
        "profile": profile.as_dict(),
        "thumbnail": thumbnail,
        "checked_at_size": (
            {"width_mm": _round(ordered[0]), "height_mm": _round(ordered[1])} if ordered else None
        ),
        "findings": [finding.as_dict() for finding in findings],
    }


async def findings_for(
    db: AsyncSession,
    asset: UploadedAsset,
    *,
    ordered: tuple[float, float] | None,
) -> tuple[PreflightFinding, ...]:
    """Recompute the §9 findings for a stored asset at a (possibly new) ordered size.

    The profile comes from the record written at upload; the thresholds are read **fresh**, so a
    shop that recalibrates ``upload.warn_dpi`` changes every subsequent answer without touching a
    stored row. Exactly the ``assets.report_for`` precedent, and for the same reason: the verdict
    was never the file's property, it was always the pairing of the file with a size.

    Raises :class:`CorruptArtwork` when the asset carries no artwork record — an asset whose
    preflight cannot be read must not be quietly reported as clean.
    """
    raw = asset.preflight_result or {}
    if raw.get("kind") != PREFLIGHT_KIND:
        raise CorruptArtwork("asset carries no §9 artwork preflight record")
    profile = ArtworkProfile.from_dict(raw.get("profile") or {})
    return run_checks(
        profile,
        ordered_size=ordered,
        warn_dpi=await warn_dpi(db),
        expected_pages=await expected_pages(db),
    )
