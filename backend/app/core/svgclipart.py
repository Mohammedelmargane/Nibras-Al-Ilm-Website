"""SVG clip-art sanitiser + normaliser (SPEC §13.6, §5.7, §6, Rules 1/3/4).

The single gate every clip-art mark passes through before it becomes a ``ClipArt`` row. An SVG is
an *executable document format* — it can carry script, event handlers, external references and
entity bombs — so an uploaded file is never stored, served or re-parsed as-is. This module reduces
it, **once, at admin-upload time**, to the only thing the platform can manufacture: a closed-contour
path ``d`` string in absolute millimetres.

**Why once, at upload.** The design validator and the production renderer both need clip-art
geometry, and the validator runs on **every quote** (phase-5 Q3). Resolving trusted geometry from a
row is a dictionary lookup; re-parsing customer-supplied SVG per quote would be a parser exposed to
the internet on the hot path. So the customer's canvas carries a *reference* (``clipArtId``), never
artwork, and the artwork itself is sanitised here where an admin — not an anonymous visitor — is
the one supplying bytes (Rule 3, applied at the admin boundary).

**Reject, never silently strip** (§13.1's principle). An SVG carrying live ``<text>``, a raster
``<image>``, a gradient or a ``<style>`` block is *refused with a specific code*, not quietly
reduced. An admin told "convert your text to outlines" fixes the artwork; an admin whose text was
dropped without a word ships a mark with a hole in it and finds out at the press.

**Normalisation — the contract every later tier relies on.** The emitted geometry is:

* in **millimetres**, 1 unit = 1 mm (§5.4's canvas unit system), so the browser and
  ``svgwrite``/``cairosvg`` consume the same string with no scale factor anywhere;
* uniformly scaled so its **longest side is exactly** :data:`NORMALISED_LONGEST_SIDE_MM` — aspect
  ratio preserved exactly, never squashed — so every mark inserts at a predictable size and an
  admin never has to author physical dimensions in their drawing tool;
* translated so its bounding box's top-left is exactly ``(0, 0)``, matching the top-left local
  space ``services/render/scene`` places text objects in;
* **closed** on every contour, because a cutter cuts contours and an open one is not a shape.

The declared ``view_width_mm``/``view_height_mm`` are those extents rounded **up** to whole
millimetres: integers keep the schema float-free (CONVENTIONS §2/§3), and rounding up means the
declared box can never under-report the ink — the safe direction for the bounds check that will
read it.

Deliberately dependency-free of the ORM and the render stack (like :mod:`app.core.fonttype` and
:mod:`app.core.fabric`), and it adds **no new package**: ``fontTools`` is already a dependency of
the Phase-4 render tier.
"""

from __future__ import annotations

import hashlib
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

from fontTools.misc.transform import Transform
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.svgLib.path import parse_path
from fontTools.svgLib.path.shapes import PathBuilder

# Every mark is scaled so its longest side is exactly this many millimetres. Structural
# normalisation, not a business rule (Rule 4 governs colours, methods and prices — all DB rows):
# it is the coordinate system the stored geometry is *expressed in*, so changing it later would
# not re-normalise existing rows and therefore must not be a runtime knob.
NORMALISED_LONGEST_SIDE_MM = 100.0

# A normalised mark is a few hundred to a few thousand characters. The cap is a bound on what one
# row can cost every quote that resolves it, not a judgement about artwork.
MAX_PATH_CHARS = 100_000

# Elements that carry drawable geometry — PathBuilder has a `_parse_<tag>` for each.
_DRAWABLE_TAGS = frozenset({"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"})

# Structural elements that carry no geometry of their own and are simply descended into or ignored.
_CONTAINER_TAGS = frozenset({"svg", "g", "defs", "title", "desc", "metadata"})

# Elements that can execute, load or animate. These are the reason this module exists.
#
# ACTIVE_TAGS, ENTITY_DECL, JAVASCRIPT_URI, HREF_ATTRS and `local_tag` are **public** because
# `core/artworktype` gates a §9 uploaded SVG with the same four threat predicates (phase-7 T2). The
# threat model is shared; the *manufacturing* constraints below are not — artwork keeps its text,
# gradients and embedded rasters, so `_DRAWABLE_TAGS` / `_CONTAINER_TAGS` / `_REFERENCE_TAGS` stay
# private to this module. One copy of "what can execute" is the point: a tag added here must not
# have to be remembered there.
ACTIVE_TAGS = frozenset(
    {
        "script",
        "foreignobject",
        "style",
        "handler",
        "set",
        "animate",
        "animatetransform",
        "animatemotion",
        "animatecolor",
        "iframe",
        "audio",
        "video",
        "discard",
    }
)

# Elements whose whole purpose is to pull in content from elsewhere.
_REFERENCE_TAGS = frozenset({"image", "use"})

ENTITY_DECL = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)", re.IGNORECASE)
JAVASCRIPT_URI = re.compile(r"javascript\s*:", re.IGNORECASE)
HREF_ATTRS = frozenset({"href", "{http://www.w3.org/1999/xlink}href"})

# transform="translate(1 2) scale(3)" — one function name plus its comma/space-separated operands.
_TRANSFORM_FUNC = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
_NUMBER = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")

_SVG_NS = "http://www.w3.org/2000/svg"


def _ceil_mm(value: float) -> int:
    """Whole millimetres, rounded up, with float noise from the scale multiply absorbed."""
    return max(1, math.ceil(value - 1e-9))


class ClipArtRejected(ValueError):
    """An uploaded SVG cannot become a clip-art row.

    ``code`` is the machine reason the API surfaces as ``admin.clip_art_<code>``; it is a distinct
    value per cause so the admin is told *what* to fix rather than "invalid file".
    """

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


@dataclass(frozen=True)
class NormalisedClipArt:
    """The only form of a mark that is ever persisted (see the module docstring's contract)."""

    path_d: str
    view_width_mm: int
    view_height_mm: int
    content_sha256: str


class _ClosingPen:
    """Pen wrapper that closes every contour on the way out.

    ``parse_path`` calls ``endPath()`` for a subpath the source left open (no ``Z``); ``SVGPathPen``
    then emits nothing, leaving an open contour. A cutter cuts *contours*, and a fill needs a
    boundary, so an open subpath is not a shape the pipeline can manufacture — it is closed here
    rather than rejected, because "M…L…" with an implied closing edge is exactly how most drawing
    tools export a closed shape's last segment.
    """

    def __init__(self, pen: Any) -> None:
        self._pen = pen

    def moveTo(self, pt: tuple[float, float]) -> None:  # noqa: N802 (fontTools pen protocol)
        self._pen.moveTo(pt)

    def lineTo(self, pt: tuple[float, float]) -> None:  # noqa: N802
        self._pen.lineTo(pt)

    def curveTo(self, *points: tuple[float, float]) -> None:  # noqa: N802
        self._pen.curveTo(*points)

    def qCurveTo(self, *points: tuple[float, float]) -> None:  # noqa: N802
        self._pen.qCurveTo(*points)

    def closePath(self) -> None:  # noqa: N802
        self._pen.closePath()

    def endPath(self) -> None:  # noqa: N802
        self._pen.closePath()

    def addComponent(self, glyphName: str, transformation: Any) -> None:  # noqa: N802, N803
        self._pen.addComponent(glyphName, transformation)


# --- Parsing ------------------------------------------------------------------------------------


def local_tag(tag: object) -> str:
    """An element's tag without its XML namespace, lowercased (``""`` for comments/PIs)."""
    if not isinstance(tag, str):
        return ""
    return (tag.split("}", 1)[1] if "}" in tag else tag).lower()


def _parse_document(data: bytes) -> ET.Element:
    """Parse the upload as an SVG document, or raise :class:`ClipArtRejected`.

    Content decides, never the filename or the client's ``Content-Type`` (§13.6) — the twin of
    :func:`app.core.fonttype.sniff_font` for a text format.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ClipArtRejected("not_svg", "not UTF-8 text") from exc

    # Entity declarations are refused outright rather than trusted to the parser. Verified against
    # this stdlib parser: *internal* entities are expanded (so a billion-laughs document would be
    # expanded here), while external ones raise. Neither is content a mark needs, and rejecting the
    # declaration keeps the guard explicit instead of resting on parser behaviour.
    if ENTITY_DECL.search(text):
        raise ClipArtRejected("entity", "XML entity/DOCTYPE declarations are not accepted")

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ClipArtRejected("not_svg", f"not well-formed XML: {exc}") from exc

    if local_tag(root.tag) != "svg":
        raise ClipArtRejected("not_svg", f"root element is {local_tag(root.tag)!r}, not <svg>")
    return root


def _check_element(element: ET.Element) -> str:
    """Vet one element and return its local tag, raising on anything unmanufacturable/unsafe."""
    tag = local_tag(element.tag)

    for name, value in element.attrib.items():
        lowered = name.lower()
        local = local_tag(name) if "}" in name else lowered
        if local.startswith("on"):
            raise ClipArtRejected("active_content", f"<{tag}> carries event attribute {name!r}")
        if lowered in HREF_ATTRS or local == "href":
            raise ClipArtRejected("external_reference", f"<{tag}> carries {name!r}")
        if JAVASCRIPT_URI.search(value):
            raise ClipArtRejected("active_content", f"<{tag} {name}> contains a javascript: URI")

    if tag in ACTIVE_TAGS:
        raise ClipArtRejected("active_content", f"<{tag}> can execute, load or animate")
    if tag in _REFERENCE_TAGS:
        raise ClipArtRejected("external_reference", f"<{tag}> references external content")
    if tag not in _DRAWABLE_TAGS and tag not in _CONTAINER_TAGS:
        raise ClipArtRejected(
            "unsupported_element",
            f"<{tag}> cannot be reduced to a cuttable path (text must be converted to outlines "
            "and gradients/filters flattened before upload)",
        )
    return tag


def _parse_transform(raw: str) -> Transform:
    """An SVG ``transform`` attribute as a :class:`Transform`.

    Handled here rather than by ``PathBuilder``, which understands only an element-level
    ``matrix(...)`` and does not accumulate an ancestor ``<g transform>`` — and a ``<g>`` chain is
    how every drawing tool exports a grouped mark.
    """
    result = Transform()
    for name, operands in _TRANSFORM_FUNC.findall(raw):
        try:
            values = [float(n) for n in _NUMBER.findall(operands)]
        except ValueError as exc:  # pragma: no cover - the regex only matches numbers
            raise ClipArtRejected("invalid_geometry", f"malformed transform {raw!r}") from exc
        function = name.lower()
        if function == "matrix" and len(values) == 6:
            result = result.transform(tuple(values))
        elif function == "translate" and 1 <= len(values) <= 2:
            result = result.translate(values[0], values[1] if len(values) > 1 else 0.0)
        elif function == "scale" and 1 <= len(values) <= 2:
            result = result.scale(values[0], values[1] if len(values) > 1 else values[0])
        elif function == "rotate" and len(values) == 1:
            result = result.rotate(math.radians(values[0]))
        elif function == "rotate" and len(values) == 3:
            # rotate(a cx cy) — rotation about a point, per the SVG spec.
            result = (
                result.translate(values[1], values[2])
                .rotate(math.radians(values[0]))
                .translate(-values[1], -values[2])
            )
        elif function == "skewx" and len(values) == 1:
            result = result.skew(math.radians(values[0]), 0.0)
        elif function == "skewy" and len(values) == 1:
            result = result.skew(0.0, math.radians(values[0]))
        else:
            raise ClipArtRejected("invalid_geometry", f"unsupported transform {name}({operands})")
    return result


def _element_path_d(element: ET.Element, tag: str) -> str | None:
    """One drawable element as an untransformed path ``d`` string (``None`` if it inks nothing)."""
    builder = PathBuilder()
    try:
        builder.add_path_from_element(element)
    except (TypeError, ValueError) as exc:
        # A shape missing a required attribute (`<circle>` with no `r`, `<rect>` with no width).
        raise ClipArtRejected("invalid_geometry", f"<{tag}> has malformed geometry: {exc}") from exc
    if not builder.paths:
        return None
    return builder.paths[0] or None


def _draw(element: ET.Element, ctm: Transform, pen: RecordingPen) -> None:
    """Vet, transform and record ``element`` and its descendants."""
    tag = _check_element(element)

    raw_transform = element.attrib.get("transform")
    local_ctm = ctm.transform(tuple(_parse_transform(raw_transform))) if raw_transform else ctm

    if tag in _DRAWABLE_TAGS:
        path_d = _element_path_d(element, tag)
        if path_d:
            try:
                parse_path(path_d, TransformPen(pen, tuple(local_ctm)))
            except (ValueError, IndexError, TypeError) as exc:
                raise ClipArtRejected(
                    "invalid_geometry", f"<{tag}> path data could not be parsed: {exc}"
                ) from exc

    for child in element:
        _draw(child, local_ctm, pen)


# --- The public entry point ---------------------------------------------------------------------


def sanitise_clip_art(data: bytes) -> NormalisedClipArt:
    """Vet and normalise an uploaded SVG, or raise :class:`ClipArtRejected`.

    The returned geometry satisfies the contract in the module docstring: millimetres, bounding box
    top-left at ``(0, 0)``, longest side exactly :data:`NORMALISED_LONGEST_SIDE_MM`, every contour
    closed. Nothing else about the upload survives.
    """
    root = _parse_document(data)

    recording = RecordingPen()
    _draw(root, Transform(), recording)

    bounds = BoundsPen(None)
    recording.replay(bounds)
    if bounds.bounds is None:
        raise ClipArtRejected("empty", "the SVG contains no drawable geometry")

    x_min, y_min, x_max, y_max = bounds.bounds
    width = x_max - x_min
    height = y_max - y_min
    if width <= 0 and height <= 0:
        raise ClipArtRejected("empty", "the artwork has no extent")

    # One uniform scale from the longest side: aspect ratio is preserved exactly, so a circle stays
    # a circle. The source's own width/height/viewBox only ever influenced the aspect ratio.
    scale = NORMALISED_LONGEST_SIDE_MM / max(width, height)
    normalise = Transform().scale(scale, scale).translate(-x_min, -y_min)

    svg_pen = SVGPathPen(None, ntos=lambda value: f"{value:.3f}".rstrip("0").rstrip("."))
    recording.replay(TransformPen(_ClosingPen(svg_pen), tuple(normalise)))
    path_d = svg_pen.getCommands()
    if not path_d:
        raise ClipArtRejected("empty", "the artwork produced no path data")
    if len(path_d) > MAX_PATH_CHARS:
        raise ClipArtRejected(
            "too_complex", f"normalised path is {len(path_d)} characters (max {MAX_PATH_CHARS})"
        )

    return NormalisedClipArt(
        path_d=path_d,
        # Rounded **up**: the declared box must never under-report the ink. The epsilon absorbs
        # float noise from the scale multiply, so the axis that is *exactly* the normalised
        # longest side reports that value rather than one millimetre more.
        view_width_mm=_ceil_mm(width * scale),
        view_height_mm=_ceil_mm(height * scale),
        # The artwork's identity, the role `DesignFont.file_sha256` plays for a font binary: the
        # same mark exported at any scale normalises to the same string and so the same hash.
        content_sha256=hashlib.sha256(path_d.encode("utf-8")).hexdigest(),
    )
