"""``canvas_json`` → SVG scene reconstruction (SPEC §6, §5.4, §5.5, Rules 1/3).

The shared scene every production output family consumes (T7 sublimation PDF, T8 vinyl cut files +
weeding guide, T9 proof + job sheet). §6 requires the artefact to be **reconstructed from the canvas
JSON server-side** — never a browser screenshot, never a client-generated file — with **all text
harfbuzz-shaped and converted to glyph outlines** so that no output artefact contains a live text
object (Rule 1). This module performs that reconstruction: it reads the *frozen*
``OrderItem.design_json["canvas_json"]`` and emits absolute-millimetre outline paths.

**Pure and DB-free (Rule 3).** The print-area dimensions, the verified fonts, the clip-art geometry
and the customer's uploaded rasters are *injected* by the caller (Phase-4 T10 passes the order
item's ``StoleBase`` print area and :func:`~app.services.render.fonts.resolve_design_font`
results; Phase-5 T4 adds the ``ClipArt`` rows' normalised paths and Phase-5 T10 the
``UploadedAsset`` bytes); this
module never opens a session, never dereferences a live ``Design`` row, never fetches a URL, and
never trusts a client-supplied width — every line's extent comes from harfbuzz (§5.8 item 5), every
mark's geometry comes from its row rather than the object's own ``path``, and every raster comes
from the row its ``assetId`` names rather than the object's own ``src``.
Anything it cannot reconstruct faithfully — an unknown font, an unresolvable clip-art or asset
reference, an unsupported object type, a fill it cannot resolve to a colour — raises
:class:`SceneError` rather than silently dropping or substituting content, because a quietly wrong
print file is the failure this pipeline exists to prevent (§13.1).

**A scene carries two kinds of content.** ``paths`` is outlined vector geometry every output family
understands; ``images`` is raster content only the sublimation transfer and the proof can carry
(§5.7 — vinyl cannot reproduce a photograph, and a cutter cannot cut one). Rule 1 still holds for
both: an uploaded image is a *source asset placed into* an artefact, never an artefact itself.

**What counts as a supported object is not decided here.** It comes from
:data:`~app.core.fabric.SUPPORTED_OBJECT_TYPES`, the same registry the design validator gates on, so
this renderer can never be handed an object type the validator was willing to sell (Phase-5 T1).

**Geometry — a deliberate mirror of Fabric's own layout** (verified against the pinned
``fabric@6.9.1`` the editor ships, ``frontend/node_modules/fabric/dist/index.mjs``), so the server
render matches what the customer composed. In an object's top-left local space (the origin
``StoleCanvas`` uses)::

    line advance   = harfbuzz-shaped advance (never the client `width`)
    x_left(line)   = {left: 0, center: diff/2, right: diff}   with diff = box_width - advance
    baseline(i)    = i * fontSize * 1.13 * lineHeight  +  fontSize * 1.13
    placement      = translate(left, top) · rotate(angle) · scale(scaleX, scaleY)

A **curved** text object (§5.7, Phase-5 T7) replaces the second and third lines only: the baseline
is the arc :mod:`app.services.render.curve` derives from the object's ``curvature`` scalar and box
width, and each shaped cluster is anchored at its own centre along it and rotated to the tangent —
``placement · translate(arc point) · rotate(tangent) · translate(−advance/2, 0)``, where the advance
is that cluster's share of the **whole line's** shaped run (Phase-5 T8), so kerning and ligatures
reach the artefact. Everything else (the placement transform, the alignment arithmetic, the stroke
silhouette) is shared with the straight branch, and a straight object never enters the curved one.

``1.13`` is Fabric's ``_fontSizeMult`` and the baseline is where ``fillText`` draws with
``textBaseline = 'alphabetic'``. Fabric's synthetic vertical metrics are used **in preference to the
font's real ascent** precisely because the goal is agreeing with the editor preview. Alignment is
direction-independent in this space: Fabric's RTL branch shifts the origin to the right edge and
negates the offsets, and the two cancel. ``translate(left, top) · R · S`` over top-left local
coordinates is exactly Fabric's centre-origin transform, and it is the same rotation-about-top-left
that the Phase-3 validator's bounds check assumes — one geometry model for both tiers.

Where the two tiers can still disagree — line-break points, justified stretching, full Unicode-Bidi
itemisation of mixed lines (T5's documented deferral) — the **server render is the authority**
(§5.5) and the §8 proof gate is what surfaces the divergence to the customer before material is
consumed.
"""

from __future__ import annotations

import base64
import re
import unicodedata
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from math import hypot, radians

import svgwrite
from fontTools.misc.transform import Transform
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.svgLib import parse_path

from app.core.arabic import contains_arabic
from app.core.fabric import (
    SUPPORTED_OBJECT_TYPES,
    asset_id,
    clip_art_id,
    curvature,
    fnum,
    is_clip_art,
    is_image,
    is_text,
    is_textbox,
    normalise_hex_fill,
    normalise_hex_stroke,
    object_type,
)
from app.core.panels import Box, Panel
from app.core.textfit import FABRIC_DEFAULT_LINE_HEIGHT, FABRIC_FONT_SIZE_MULT
from app.services.render.curve import Arc, arc_for
from app.services.render.fonts import ResolvedFont
from app.services.render.shaping import (
    Direction,
    advance_mm,
    bounding_extent,
    shape_clusters,
    shape_text,
)
from app.services.render.stroke import stroke_outline

# --- Fabric layout constants (read from the pinned fabric@6.9.1 build, not guessed) -------------
# `_fontSizeMult` and the default `lineHeight` moved to `app.core.textfit` at phase-7 T1, where the
# frontend twin `crossAxisBand` mirrors them; they are re-exported here so every importer that reads
# them off the renderer — where they describe its own geometry — keeps working unchanged (they are
# used below, so the import is a re-export rather than a shim).
FABRIC_DEFAULT_FONT_SIZE = 40.0

# What a coordinate may move by between this module's arithmetic and the path a consumer measures.
# `_fmt` emits with `%g` — six significant digits — so a coordinate near the far edge of a stole-
# sized canvas (a few thousand mm) lands up to ~0.001 mm off where it was computed, and
# `path_bounds` reads the emitted string. `text_ink_bound` must therefore cover the *emitted*
# geometry, not merely the ideal one, or a design sitting exactly on a panel edge could bound
# inside while its path bounds outside. Measured across 1920 placements: the largest such drift
# was 0.0008 mm.
_EMIT_ROUNDING_MM = 0.002

# Fabric splits words on these (`Textbox._wordJoiners`) and re-joins with a single space.
_WORD_JOINERS = re.compile(r"[ \t\r]")

# Zero-width joiner/non-joiner and variation selectors bind to the preceding base character; so do
# combining marks. Together they approximate grapheme clusters without a new dependency.
_CLUSTER_JOINERS = frozenset({"\u200c", "\u200d"})  # ZWNJ, ZWJ
_COMBINING_CATEGORIES = frozenset({"Mn", "Mc", "Me"})


class SceneError(RuntimeError):
    """A design could not be reconstructed faithfully — raised loudly, never worked around.

    An unknown font, an unsupported object type or a fill that is not a resolvable colour would each
    produce a print file that silently differs from the customer's design, so the render fails
    instead (§13.1 — never silently correct).
    """


@dataclass(frozen=True)
class ScenePath:
    """One laid-out line of a design, as glyph outlines — never a live text object (Rule 1).

    ``path_d`` is an SVG path ``d`` string in **absolute print-area millimetres** (origin at the
    print area's top-left, y-down), with the object's placement already baked in — so a consumer can
    filter and re-emit paths without carrying group transforms a cutter might misread.
    """

    path_d: str
    fill: str  # normalised lowercase hex, e.g. "#d4af37"
    object_index: int  # position in canvas_json["objects"] — the design's stacking order
    text: str  # the source line (proof/job-sheet metadata; never emitted as text)
    area_mm2: float  # exact filled outline area (feeds the later Q4 printed-area pricing)


@dataclass(frozen=True)
class ImageSource:
    """A raster a design references: what it is, and — when the caller needs pixels — its bytes.

    ``data`` is ``None`` when the caller only needs **geometry**. The design validator measures a
    design on every quote (:mod:`app.services.design_metrics`) and has no reason to pull megabytes
    out of storage to learn where a rectangle sits; the production renderer, which emits the
    transfer, injects the bytes. :func:`Scene.to_svg` refuses a data-less image rather than emitting
    an artefact with a hole in it, so the two uses cannot be quietly confused (Phase-5 T10).

    The bytes are read back through the ``UploadedAsset``'s ``storage_key`` by the caller, never
    fetched from the canvas object's ``src`` — see :func:`~app.core.fabric.asset_id`.
    """

    mime: str
    data: bytes | None = None


@dataclass(frozen=True)
class SceneImage:
    """One placed customer image at true physical size (§5.7, §6, Phase-5 T10).

    Rule 1 in its sharpest form: this is a **source asset placed into an artefact**, never an
    artefact itself. Nothing here came from the client except the placement — the pixels come from
    the row the ``assetId`` names, resolved by the caller.

    ``width_mm``/``height_mm`` are the object's *local* box before scaling (Fabric holds a raster's
    intrinsic pixel count in ``width``/``height`` and scales it with ``scaleX``/``scaleY``; in this
    canvas one unit is one millimetre — §5.4). ``transform`` maps that local box to absolute
    print-area millimetres and is the **same** ``translate·rotate·scale`` a text object or a
    clip-art mark gets (:func:`_placement`), so one geometry model covers every object kind.

    The *placed* size is therefore derived, not declared — the length of each transformed basis
    vector. That is what §5.7's DPI rule is stated against, and it is rotation-invariant, which the
    bounding box is not: a 100 × 50 mm image turned 45° has a 106 mm-wide box and is still 100 mm of
    printed width.
    """

    source: ImageSource
    # The `UploadedAsset` this placement draws. Carried so a consumer can name the row without
    # re-reading the canvas — the validator's DPI check divides that asset's pixel count by the
    # placed size below, and the two must be talking about the same file.
    asset_id: uuid.UUID
    width_mm: float
    height_mm: float
    transform: Transform
    object_index: int

    @property
    def placed_width_mm(self) -> float:
        """The printed width in mm — the local width through the transform's x basis vector."""
        a, b = tuple(self.transform)[0], tuple(self.transform)[1]
        return hypot(a, b) * self.width_mm

    @property
    def placed_height_mm(self) -> float:
        """The printed height in mm — the local height through the transform's y basis vector."""
        c, d = tuple(self.transform)[2], tuple(self.transform)[3]
        return hypot(c, d) * self.height_mm

    @property
    def area_mm2(self) -> float:
        """Inked area — a raster covers its whole placement, so the parallelogram's area.

        The §4 ``printed_area_cost`` input, on the same footing as a glyph's outline area. A
        photograph is the object that makes coverage pricing matter: it inks its entire box where a
        line of text inks a few percent of one (phase-5 §1 finding 3).
        """
        a, b, c, d = tuple(self.transform)[:4]
        return abs(a * d - b * c) * self.width_mm * self.height_mm

    def corners(self) -> tuple[tuple[float, float], ...]:
        """The placement's four corners in absolute mm, in local order (TL, TR, BR, BL)."""
        return tuple(
            self.transform.transformPoint(point)
            for point in (
                (0.0, 0.0),
                (self.width_mm, 0.0),
                (self.width_mm, self.height_mm),
                (0.0, self.height_mm),
            )
        )

    def bounds(self) -> tuple[float, float, float, float]:
        """``(min_x, min_y, max_x, max_y)`` in absolute mm — the twin of :func:`path_bounds`."""
        xs = [x for x, _ in self.corners()]
        ys = [y for _, y in self.corners()]
        return (min(xs), min(ys), max(xs), max(ys))


@dataclass(frozen=True)
class Scene:
    """A reconstructed design at true physical size — the shared input of every output family.

    Two parallel collections rather than one mixed list: ``paths`` is vector geometry every output
    family understands, ``images`` is raster content only the sublimation transfer and the proof can
    carry (§5.7 — vinyl cannot reproduce a photograph, and a cutter cannot cut one). Keeping them
    apart is what lets :meth:`subset_by_color` produce a cut file structurally incapable of
    containing a bitmap. Their relative stacking is preserved by ``object_index`` at emission
    (:func:`_ordered_elements`).
    """

    width_mm: float
    height_mm: float
    paths: tuple[ScenePath, ...]
    # Defaulted, so every document/cut-file scene built before Phase-5 T10 constructs unchanged.
    images: tuple[SceneImage, ...] = ()

    @property
    def is_empty(self) -> bool:
        """Whether this scene would draw nothing at all.

        Not ``not scene.paths``: a panel carrying only a customer photograph inks a great deal while
        emitting no path, and treating it as empty would send the press operator a stole with no
        artefact for it (``services/production``).
        """
        return not self.paths and not self.images

    def colors(self) -> tuple[str, ...]:
        """Distinct fills in first-seen (stacking) order — the §6 vinyl separation order."""
        seen: list[str] = []
        for path in self.paths:
            if path.fill not in seen:
                seen.append(path.fill)
        return tuple(seen)

    def subset_by_color(self, fill: str) -> Scene:
        """The same scene keeping only one colour's paths — one cut file per colour (§6).

        **Images are dropped, structurally.** A cut file is a set of closed contours a blade
        follows; a raster has no colour to separate on and nothing a cutter could do with it. The
        validator already refuses an image on a vinyl design (§5.7), so this is unreachable in the
        ordinary flow — but a colour subset that *could* carry a bitmap is a cut file that could
        silently contain one, and this is the cheapest place to make that impossible.
        """
        wanted = fill.lower()
        return Scene(
            width_mm=self.width_mm,
            height_mm=self.height_mm,
            paths=tuple(path for path in self.paths if path.fill == wanted),
        )

    def subset_by_panel(self, panel: Panel) -> Scene:
        """One panel's paths, re-origined to that panel's own top-left — one pressing (§6, §5.4).

        A stole hangs as several panels and each is pressed as its own job, so every production
        artefact is per panel: a cut file the operator loads is a *panel's* worth of vinyl at true
        size, not a wide sheet spanning the garment (which may not even fit the roll). This is the
        split, and it is the same shape as :meth:`subset_by_color` — filter, then re-emit — so the
        two compose in either order.

        The page shrinks to the panel and the geometry is translated so the panel's top-left
        becomes the origin. That is what makes the result indistinguishable from a single-panel
        design's scene, which is why every downstream renderer (sublimation, vinyl, proof, job
        sheet) needed no panel concept of its own.

        A path is kept when its bounds lie inside the panel — the same containment the validator
        gates on (``core/panels``), so a design that was sold cannot lose geometry here. A path
        that inks nothing has no bounds and belongs to no panel; it draws nothing on any artefact,
        so dropping it changes no output.
        """
        kept = tuple(path for path in self.paths if _panel_contains(panel, path.path_d))
        kept_images = tuple(image for image in self.images if panel.contains(Box(*image.bounds())))
        return Scene(
            width_mm=panel.width_mm,
            height_mm=panel.height_mm,
            paths=kept,
            images=kept_images,
        ).transformed(Transform().translate(-panel.left_mm, -panel.top_mm))

    def transformed(
        self,
        transform: Transform,
        *,
        width_mm: float | None = None,
        height_mm: float | None = None,
    ) -> Scene:
        """The same design re-emitted through ``transform``, optionally on a new page size.

        The transform is baked into each path's coordinates, exactly as ``build_scene`` bakes an
        object's placement, so the result carries no group transform for a downstream consumer (a
        cutter, a PDF converter) to misinterpret. Used by the sublimation output to mirror the scene
        on X and inset it by the bleed (§6).
        """
        return Scene(
            width_mm=self.width_mm if width_mm is None else float(width_mm),
            height_mm=self.height_mm if height_mm is None else float(height_mm),
            paths=tuple(
                replace(path, path_d=_transform_path(path.path_d, transform)) for path in self.paths
            ),
            # A raster cannot have coordinates rewritten the way a path can, so the transform is
            # composed onto its placement instead — `transform.transform(existing)` applies the
            # image's own placement first, then this one, which is the same order the baked path
            # coordinates end up in. That is what carries the §6 mirror and the proof's reduction
            # onto an image with no special case at either call site.
            images=tuple(
                replace(image, transform=transform.transform(image.transform))
                for image in self.images
            ),
        )

    def recolored(self, correct: Callable[[str], str]) -> Scene:
        """The same geometry with every fill mapped through ``correct`` (§6 colour correction).

        Paths only — a raster has no fill to map; see :meth:`map_images`, which the sublimation
        output pairs with this call so a calibrated shop does not press corrected text beside an
        uncorrected photograph.
        """
        return Scene(
            width_mm=self.width_mm,
            height_mm=self.height_mm,
            paths=tuple(replace(path, fill=correct(path.fill).lower()) for path in self.paths),
            images=self.images,
        )

    def map_images(self, convert: Callable[[ImageSource], ImageSource]) -> Scene:
        """The same scene with every raster's **source** mapped through ``convert``.

        The raster twin of :meth:`recolored`: geometry is untouched and only the pixels change. The
        §6 sublimation correction is the caller (``render/sublimation``); keeping the mapping here
        rather than reaching into ``images`` at the call site is what keeps ``Scene`` the only thing
        that knows how a scene is put back together.
        """
        return Scene(
            width_mm=self.width_mm,
            height_mm=self.height_mm,
            paths=self.paths,
            images=tuple(replace(image, source=convert(image.source)) for image in self.images),
        )

    def to_svg(self) -> str:
        """Serialise to an SVG at true physical size (mm) with a 1:1 user-unit viewBox."""
        return _to_svg(self.width_mm, self.height_mm, self.paths, self.images)


def build_scene(
    canvas_json: dict,
    *,
    width_mm: float,
    height_mm: float,
    fonts: Mapping[str, ResolvedFont],
    clip_art: Mapping[int, str] | None = None,
    images: Mapping[uuid.UUID, ImageSource] | None = None,
) -> Scene:
    """Reconstruct the frozen ``canvas_json`` as outline geometry at true mm (§6).

    ``width_mm``/``height_mm`` are the stole's print area (§5.4), ``fonts`` maps a design font
    family name to its **verified** server binary, and ``clip_art`` maps a ``ClipArt`` row id to
    that row's normalised path ``d`` — all injected by the caller, so this stays a pure function of
    the frozen snapshot (Rule 3).

    ``images`` maps an ``UploadedAsset`` id to the resolved raster it stands for (Phase-5 T10),
    resolved by the caller from the row — never fetched from the object's ``src``, which both tiers
    ignore (:func:`~app.core.fabric.asset_id`).

    ``clip_art`` and ``images`` default to empty rather than being required, because most designs
    carry neither. That is safe in the direction that matters: a design that *does* reference one
    with nothing injected raises :class:`SceneError`, which is the loud failure — never a print file
    quietly missing the mark or the photograph.

    Raises :class:`SceneError` on anything that cannot be reconstructed faithfully.
    """
    by_family = {family.lower(): font for family, font in fonts.items()}
    marks = clip_art or {}
    rasters = images or {}
    paths: list[ScenePath] = []
    scene_images: list[SceneImage] = []
    for index, obj in enumerate(_objects(canvas_json)):
        if is_image(obj):
            # Dispatched here rather than in `_object_paths`, which can only return paths. The
            # guards a raster shares with every other object kind (hidden, flipped) live in the
            # builder, so the two branches refuse the same things.
            placed = _scene_image(obj, index, rasters)
            if placed is not None:
                scene_images.append(placed)
            continue
        paths.extend(_object_paths(obj, index, by_family, marks))
    return Scene(
        width_mm=float(width_mm),
        height_mm=float(height_mm),
        paths=tuple(paths),
        images=tuple(scene_images),
    )


# --- Reading the canvas -------------------------------------------------------------------------


def _objects(canvas_json: dict) -> list[dict]:
    raw = canvas_json.get("objects") if isinstance(canvas_json, dict) else None
    if not isinstance(raw, list):
        return []
    return [obj for obj in raw if isinstance(obj, dict)]


def _normalise_fill(obj: dict, index: int) -> str:
    """Normalise an object's fill to a lowercase hex string, or raise.

    A print file has to name a colour: vinyl separates by it (§6) and the sublimation correction
    table is keyed on it. A gradient, a pattern, a named colour or a missing fill cannot be
    separated, so the render fails rather than guessing black. The judgement itself is shared with
    the validator (:func:`app.core.fabric.normalise_hex_fill`) so the two tiers cannot disagree
    about which fills are printable.
    """
    value = normalise_hex_fill(obj)
    if value is None:
        raise SceneError(
            f"object {index}: fill {obj.get('fill')!r} is not a hex colour; cannot separate it"
        )
    return value


def _font_for(obj: dict, index: int, by_family: Mapping[str, ResolvedFont]) -> ResolvedFont:
    family = str(obj.get("fontFamily") or "").strip()
    if not family:
        raise SceneError(f"object {index}: text object has no fontFamily")
    font = by_family.get(family.lower())
    if font is None:
        raise SceneError(f"object {index}: no verified server font for family {family!r}")
    return font


def resolve_direction(text: str, declared: str) -> Direction:
    """The direction to shape a run in — the declared one only when it fits the script.

    The editor stamps ``direction`` on a text object, but the browser still applies bidi: Latin
    inside an RTL-declared box renders left-to-right, and Arabic inside an LTR box renders
    right-to-left. Honouring a contradictory declaration would reverse the run server-side (harfbuzz
    obeys the buffer direction literally), so a declaration that disagrees with the content's script
    falls back to harfbuzz's own script guess — which is what bidi would have produced.

    **Public because a run has exactly one direction** (Phase-6 T3): the row verdict shapes a
    graduate's name to decide whether it fits the field, and it must resolve the direction the way
    the renderer that will print it does. A second copy of this rule is a name measured in one
    direction and pressed in the other.
    """
    if declared in ("rtl", "ltr") and (declared == "rtl") == contains_arabic(text):
        return declared  # type: ignore[return-value]
    return "auto"


# --- Text layout --------------------------------------------------------------------------------


def _grapheme_clusters(text: str) -> list[str]:
    """Split into approximate grapheme clusters (combining marks/joiners bind to their base)."""
    clusters: list[str] = []
    for char in text:
        binds = (
            unicodedata.category(char) in _COMBINING_CATEGORIES
            or char in _CLUSTER_JOINERS
            or 0xFE00 <= ord(char) <= 0xFE0F
        )
        if binds and clusters:
            clusters[-1] += char
        else:
            clusters.append(char)
    return clusters


def tracking_mm(char_spacing: float, font_size_mm: float) -> float:
    """Fabric's ``charSpacing`` (1/1000 em) as millimetres of tracking (``_getWidthOfCharSpacing``).

    Locked to 0 for any Arabic run (§5.8 item 2), so this only ever affects Latin text.

    **Public for the same reason as :func:`resolve_direction`** (Phase-6 T3): a name is measured
    with the tracking it will be pressed with, and the conversion lives in one place. Named for the
    typographic quantity rather than for the keyword it is passed as, so a caller can write
    ``letter_spacing_mm=tracking_mm(...)`` without shadowing anything.
    """
    return font_size_mm * char_spacing / 1000.0


def _wrap(
    paragraph: str,
    font: ResolvedFont,
    *,
    font_size_mm: float,
    direction: Direction,
    letter_spacing_mm: float,
    box_width_mm: float,
    split_by_grapheme: bool,
) -> list[str]:
    """Wrap one hard-break-delimited paragraph the way the editor's ``ShapedTextbox`` does.

    Greedy accumulation of tokens (graphemes when ``splitByGrapheme``, otherwise words joined by a
    space), breaking when the **candidate line, measured as one shaped run**, exceeds
    ``max(box width, widest token)`` — the widest-token floor is what stops an unbreakable token
    from wrapping forever.

    **Measuring the candidate rather than summing the tokens is the whole point** (2026-08-28; the
    §5.8-5 / ADR-001 bug, one tier late). Arabic tokens are measured in their *isolated* forms, and
    a joined run is far narrower than their sum — for the seeded faces, 15–40 % narrower. Summing
    them here meant the server broke a line the editor holds on one: a four-letter name in a box
    hugging its own shaped width wrapped onto a second line, mid-word. That is two failures at
    once — a print file that reads differently from the proof the customer approved, and a phantom
    line whose ink lands off the platen, which is why every Arabic design was being refused with
    ``design.object_out_of_bounds`` while sitting visibly inside the print area. The editor fixed
    its half of this in ``lib/canvas/shaped-textbox.ts``; this is the same fix, on the tier that
    decides.

    Both tiers now break on the width of the same joined run, so line breaks agree wherever
    harfbuzz and the browser agree on that run's advance. Where they differ by a hair, a boundary
    token can still fall the other way — the §5.5 divergence the proof gate exists to surface.
    """
    tokens = _grapheme_clusters(paragraph) if split_by_grapheme else _WORD_JOINERS.split(paragraph)
    if not tokens:
        return [paragraph]

    def measure(value: str) -> float:
        # Advance only: wrapping measures every prefix of every line, and shaping the outlines to
        # answer that costs ~100x what the advance alone does.
        return advance_mm(
            value,
            font,
            font_size_mm=font_size_mm,
            direction=direction,
            letter_spacing_mm=letter_spacing_mm,
        )

    infix = "" if split_by_grapheme else " "
    max_width = max(box_width_mm, max((measure(token) for token in tokens), default=0.0))

    lines: list[str] = []
    current: list[str] = []
    for token in tokens:
        candidate = infix.join([*current, token])
        # `current` guards the first token: a token wider than the box has nowhere to go and must
        # stay on its own line rather than opening an empty one.
        if current and measure(candidate) > max_width:
            lines.append(infix.join(current))
            current = [token]
        else:
            current.append(token)
    lines.append(infix.join(current))
    return lines


def single_line_width_mm(
    text: str,
    font: ResolvedFont,
    *,
    font_size_mm: float,
    direction: Direction,
    letter_spacing_mm: float,
    split_by_grapheme: bool,
) -> float:
    """The narrowest box width at which :func:`_wrap` keeps ``text`` on one line.

    **Not the same number as the run's advance, and the difference is a shaping fact.**
    :func:`_wrap` is greedy: it measures each *candidate prefix* as a joined run and breaks when one
    exceeds the box. A shaped Arabic advance is not monotonic in prefix length — adding a letter
    changes the preceding letter's joining form, and a ligature the full word forms can be narrower
    than the prefix that precedes it. Measured on the seeded Amiri at 50 mm: «فاطمة القذافي» shapes
    to 219.8 mm as a whole, while its widest prefix reaches past 221.8 mm — so a box hugged to the
    whole run wraps it anyway, mid-word, one letter from the end.

    So "how wide must the box be" is a question about the widest prefix, and it belongs here, beside
    the loop that asks it. Exported because :mod:`app.services.personalization_rows` sizes a
    graduate's derived box with it (§7, T16) and must not re-derive the wrap's own rule.

    Costs one shaping advance per token, the same order :func:`_wrap` itself costs; the advance is
    measured without building outlines.
    """
    tokens = _grapheme_clusters(text) if split_by_grapheme else _WORD_JOINERS.split(text)
    if not tokens:
        return 0.0
    infix = "" if split_by_grapheme else " "
    return max(
        advance_mm(
            infix.join(tokens[:count]),
            font,
            font_size_mm=font_size_mm,
            direction=direction,
            letter_spacing_mm=letter_spacing_mm,
        )
        for count in range(1, len(tokens) + 1)
    )


def _lines_of(
    obj: dict, font: ResolvedFont, *, font_size_mm: float, letter_spacing_mm: float
) -> list[str]:
    """The object's rendered lines: hard breaks, then box wrapping for a Textbox (§5.3)."""
    text = str(obj.get("text") or "")
    paragraphs = text.split("\n")
    if not is_textbox(obj):
        return paragraphs  # Text/IText never wrap

    box_width_mm = fnum(obj, "width", 0.0)
    if box_width_mm <= 0:
        return paragraphs
    split_by_grapheme = bool(obj.get("splitByGrapheme"))

    lines: list[str] = []
    for paragraph in paragraphs:
        lines.extend(
            _wrap(
                paragraph,
                font,
                font_size_mm=font_size_mm,
                direction=resolve_direction(paragraph, str(obj.get("direction") or "").lower()),
                letter_spacing_mm=letter_spacing_mm,
                box_width_mm=box_width_mm,
                split_by_grapheme=split_by_grapheme,
            )
        )
    return lines


def _align_offset(box_width_mm: float, advance_mm: float, text_align: str, *, rtl: bool) -> float:
    """The line's left edge inside the object's box, mirroring Fabric's alignment.

    Fabric's RTL branch moves the drawing origin to the box's right edge and negates the offsets, so
    in this top-left local space alignment is direction-independent — ``left`` is visually left in
    both directions. Justified *stretching* is not reproduced (Arabic justify is rejected outright
    by the validator, §5.8 item 3); a justified line is laid out at its natural width.
    """
    diff = box_width_mm - advance_mm
    if text_align in ("center", "justify-center"):
        return diff / 2
    if text_align in ("right", "justify-right"):
        return diff
    if text_align == "justify":
        return diff if rtl else 0.0
    return 0.0  # "left", "justify-left", and Fabric's default


# --- Object → paths -----------------------------------------------------------------------------


def _transform_path(path_d: str, transform: Transform) -> str:
    """Re-emit an SVG path with ``transform`` baked into its coordinates."""
    pen = SVGPathPen(None)
    parse_path(path_d, TransformPen(pen, tuple(transform)))
    return pen.getCommands()


def _placement(obj: dict) -> Transform:
    """``translate(left, top) · rotate(angle) · scale(scaleX, scaleY)`` over top-left local space.

    Identical to Fabric's centre-origin transform, and the same rotation-about-top-left the
    validator's bounds check assumes — one geometry model for both tiers, and for both object kinds.
    """
    return (
        Transform()
        .translate(fnum(obj, "left", 0.0), fnum(obj, "top", 0.0))
        .rotate(radians(fnum(obj, "angle", 0.0)))
        .scale(fnum(obj, "scaleX", 1.0), fnum(obj, "scaleY", 1.0))
    )


def _stroke_path(
    obj: dict,
    index: int,
    local_outline_d: str,
    transform: Transform,
    scale_factor: float,
) -> ScenePath | None:
    """A text/clip-art object's decorative stroke as a closed silhouette (§5.7, §6, Rule 1).

    Returns ``None`` when the object carries no stroke. Otherwise the object's outline in its own
    local space (a shaped line, or a mark's row geometry) is *dilated* outward by the stroke's
    half-width and placed with the **same** transform as the fill it borders — so the stroke tracks
    any rotation and (non-uniform) scale exactly as the editor drew it. The result is an ordinary
    ``ScenePath`` in the stroke colour, so vinyl separation, the sublimation mirror, pricing and
    the bounds check all treat it like any other filled path (Phase-5 T6). A cutter never sees a
    ``stroke`` attribute — only geometry (§6). The area is the stroke *band*
    (``perimeter × stroke_width``), which the fill layer does not already cover.
    """
    stroke_hex = normalise_hex_stroke(obj)
    width_mm = fnum(obj, "strokeWidth", 0.0)
    if stroke_hex is None or width_mm <= 0 or not local_outline_d:
        return None
    geometry = stroke_outline(local_outline_d, width_mm / 2.0)
    placed = _transform_path(geometry.path_d, transform)
    if not placed:
        return None
    return ScenePath(
        path_d=placed,
        fill=stroke_hex,
        object_index=index,
        text="",
        area_mm2=geometry.source_perimeter_mm * width_mm * scale_factor,
    )


def _merge_line(parts: Sequence[ScenePath], *, text: str) -> ScenePath | None:
    """Collapse a curved line's per-cluster paths into the **one** ``ScenePath`` a line emits.

    Curved text is placed cluster by cluster (each one rotated to its own tangent), but a
    ``ScenePath`` is *"one laid-out line of a design"* and consumers depend on that granularity:
    :func:`~app.services.render.document.design_text_lines` reads ``text`` to build §6's per-unit
    personalisation list, and emitting a path per character would turn one name into forty entries.
    The ``d`` strings concatenate cleanly because every glyph outline starts with its own ``M``, and
    the areas sum, so the merged path measures and separates exactly like a straight line's.
    """
    drawn = [part for part in parts if part.path_d]
    if not drawn:
        return None
    return ScenePath(
        path_d=" ".join(part.path_d for part in drawn),
        fill=drawn[0].fill,
        object_index=drawn[0].object_index,
        text=text,
        area_mm2=sum(part.area_mm2 for part in drawn),
    )


def _curved_paths(
    obj: dict,
    index: int,
    lines: Sequence[str],
    *,
    font: ResolvedFont,
    font_size_mm: float,
    letter_spacing_mm: float,
    declared_direction: str,
    fill: str,
    arc: Arc,
    box_height_mm: float,
    text_align: str,
    placement: Transform,
    scale_factor: float,
) -> list[ScenePath]:
    """A curved text object's lines, laid along the arc the ``curvature`` scalar describes (§5.7).

    **Every line rides the same arc.** Fabric restarts ``positionInPath`` at each line
    (``_measureLine``) and takes the cluster's y straight off the path, so a wrapped curved box
    draws its lines on top of one another — this reproduces that rather than inventing a stacking
    the editor does not show. A curved box is a single-line gesture in practice, and the editor's
    auto-fit keeps it one.

    Strokes come back before fills for the same reason as the straight branch: the fill glyphs must
    render over the silhouettes so only the border shows (Phase-5 T6).
    """
    if contains_arabic(str(obj.get("text") or "")):
        # Unreachable through the ordinary flow — `design_validation` rejects this as
        # `design.arabic_curved` at quote, save, cart-add and checkout (§5.8 item 4), and the editor
        # straightens a box the moment Arabic is typed into it. Loud rather than best-effort,
        # because placing a shaped run cluster by cluster along an arc rotates each cluster
        # independently: the joins Arabic depends on cannot survive that, and the artefact would be
        # broken, misaligned letterforms — the exact failure ADR-001 exists to prevent.
        raise SceneError(
            f"object {index}: curved Arabic text is not reconstructible (SPEC §5.8 item 4, ADR-001)"
        )

    # The arc's length *is* the box width (`arc_for`), and its box is centred on the object's.
    apex = arc.apex_in(arc.length_mm, box_height_mm)
    strokes: list[ScenePath] = []
    fills: list[ScenePath] = []
    for line in lines:
        stroke, filled = _curved_line_paths(
            obj,
            index,
            line,
            font=font,
            font_size_mm=font_size_mm,
            letter_spacing_mm=letter_spacing_mm,
            direction=resolve_direction(line, declared_direction),
            fill=fill,
            arc=arc,
            apex=apex,
            text_align=text_align,
            placement=placement,
            scale_factor=scale_factor,
        )
        if stroke is not None:
            strokes.append(stroke)
        if filled is not None:
            fills.append(filled)
    return strokes + fills


def _curved_line_paths(
    obj: dict,
    index: int,
    line: str,
    *,
    font: ResolvedFont,
    font_size_mm: float,
    letter_spacing_mm: float,
    direction: Direction,
    fill: str,
    arc: Arc,
    apex: tuple[float, float],
    text_align: str,
    placement: Transform,
    scale_factor: float,
) -> tuple[ScenePath | None, ScenePath | None]:
    """One line laid along the arc, as ``(stroke, fill)`` — the §5.7 curve, outlined (§6, Rule 1).

    A mirror of Fabric's ``_measureLine``/``_setGraphemeOnPath``: the line starts at the arc
    distance its ``textAlign`` puts it at, each cluster is anchored at **its own centre** on the arc
    and rotated to the tangent there, and a distance past the end wraps around exactly as it does on
    screen. The result is glyph outlines on the arc — never a ``textPath``, which no cutter could
    follow (§6).

    **The line is shaped once and then split, not shaped character by character** (Phase-5 T8). The
    parameterisation is the same one T7 wrote — anchors a step apart, each turned to its tangent —
    but the steps are now harfbuzz's own per-cluster advances, so the kerning between neighbours and
    every cross-character ligature survive onto the arc. Shaping each character in isolation, as
    Fabric's ``_measureChar`` does, runs ``AVATAR Wave`` 4.2 mm long at 20 mm and drops the ``ffl``
    of ``waffle`` altogether — and §6 makes this render, not the preview, what gets cut and pressed.
    The residual divergence from the editor (Fabric still steps per character) is the ordinary §5.5
    kind the proof gate surfaces before material is consumed, and here the server is right.
    """
    clusters = shape_clusters(
        line,
        font,
        font_size_mm=font_size_mm,
        direction=direction,
        letter_spacing_mm=letter_spacing_mm,
    )
    # Each cluster's share of the run's pen advance, tracking included — Fabric's `kernedWidth`
    # carries the tracking too. The run's own width excludes the trailing gap, the same convention
    # `shape_text` uses for `advance_mm`, so a curved line measures like a straight one.
    steps = [cluster.advance_mm for cluster in clusters]
    if not steps:
        return (None, None)
    run_mm = sum(steps) - letter_spacing_mm

    # `_align_offset` is Fabric's `positionInPath` for left/centre/right alike — the same
    # `box_width − advance` arithmetic, so a curved line aligns exactly as a straight one does.
    # Curved text is Latin-only (§5.8-4), so the rtl branch cannot be reached from here.
    position = _align_offset(arc.length_mm, run_mm, text_align, rtl=False)

    apex_x, apex_y = apex
    strokes: list[ScenePath] = []
    fills: list[ScenePath] = []
    for cluster, step in zip(clusters, steps, strict=True):
        centre = position + step / 2
        position += step
        if not cluster.path_d:  # a space or a mark that inks nothing still advances the pen
            continue
        # Fabric wraps a position that runs off either end of the path rather than clamping it.
        wrapped = centre % arc.length_mm if arc.length_mm else 0.0
        point_x, point_y, angle = arc.point_at(wrapped)
        local = (
            placement.translate(apex_x + point_x, apex_y + point_y)
            .rotate(angle)
            # Fabric draws the cluster with its left edge at −width/2 and its baseline on the path,
            # which is what makes the *centre* of each cluster the thing that follows it.
            .translate(-step / 2, 0.0)
        )
        stroke = _stroke_path(obj, index, cluster.path_d, local, scale_factor)
        if stroke is not None:
            strokes.append(stroke)
        fills.append(
            ScenePath(
                path_d=_transform_path(cluster.path_d, local),
                fill=fill,
                object_index=index,
                text="",  # the merged line carries the text; a cluster is not a line
                area_mm2=cluster.area_mm2 * scale_factor,
            )
        )

    return (_merge_line(strokes, text=""), _merge_line(fills, text=line))


def _scene_image(
    obj: dict, index: int, images: Mapping[uuid.UUID, ImageSource]
) -> SceneImage | None:
    """One placed customer image at true mm (§5.7, §6, Rules 1/3, Phase-5 T10).

    **The pixels come from the injected asset, never from the object.** A Fabric image serializes
    the ``src`` its browser fetched, and this builder ignores it completely, resolving ``assetId``
    against the ``images`` mapping the caller built from ``UploadedAsset`` rows. That is the Rule-3
    guarantee in the same form clip art already has (phase-5 Q3): nothing in the render path ever
    dereferences a client-supplied address, so an ``src`` naming ``http://169.254.169.254/…`` is not
    blocked — it is simply never read.

    The local box is the object's own ``width``/``height``, which for a raster is its intrinsic
    pixel count, placed through the **same** ``translate·rotate·scale`` a text object gets. Returns
    ``None`` for anything that inks nothing (hidden, or collapsed to zero by a scale), which is the
    same treatment an empty text run gets.
    """
    if obj.get("visible") is False:
        return None
    if obj.get("flipX") or obj.get("flipY"):
        # Refused for the same reason as on a path: the editor cannot produce it, so reconstructing
        # it has never been verified against Fabric, and a guessed mirror on a print file is worse
        # than a refusal (`_object_paths` refuses the path case identically).
        raise SceneError(f"object {index}: flipX/flipY is not reconstructed")

    reference = asset_id(obj)
    if reference is None:
        # Unreachable through the ordinary flow — `design_validation` rejects an image object with
        # no usable reference at quote, save, cart-add and checkout — and loud rather than skipped,
        # because the alternative is a transfer quietly missing the photograph the customer bought.
        raise SceneError(f"object {index}: image object carries no usable assetId")
    source = images.get(reference)
    if source is None:
        raise SceneError(f"object {index}: no image source injected for asset {reference}")

    width_mm = fnum(obj, "width", 0.0)
    height_mm = fnum(obj, "height", 0.0)
    if width_mm <= 0 or height_mm <= 0:
        return None
    if fnum(obj, "scaleX", 1.0) == 0 or fnum(obj, "scaleY", 1.0) == 0:
        return None  # collapsed to nothing — inks nothing, like empty text

    return SceneImage(
        source=source,
        asset_id=reference,
        width_mm=width_mm,
        height_mm=height_mm,
        transform=_placement(obj),
        object_index=index,
    )


def _clip_art_paths(obj: dict, index: int, clip_art: Mapping[int, str]) -> list[ScenePath]:
    """One placed clip-art mark as a single path at true mm (§5.7, §6, Rules 1/3).

    **The geometry comes from the row, never from the object.** A Fabric ``Path`` serializes its own
    ``path`` array and this builder ignores it completely, resolving ``clipArtId`` against the
    ``clip_art`` mapping the caller injected. That is the Rule-3 guarantee in its strongest form: a
    customer cannot put arbitrary geometry into a print file, and a placed mark cannot drift from
    the library it was chosen from (phase-5 Q3).

    The row's path is already in millimetres with its bounding box's top-left at ``(0, 0)`` (the
    T3 normalisation contract), which is exactly the local space text is laid out in — so placement
    is the *same* transform as a text object's, with no baseline offset to apply.
    """
    mark_id = clip_art_id(obj)
    if mark_id is None:
        # Unreachable through the ordinary flow — `design_validation` rejects a clip-art object with
        # no usable reference at quote, save, cart-add and checkout — and loud rather than skipped,
        # because the alternative is an artefact quietly missing the mark the customer paid for.
        raise SceneError(f"object {index}: clip-art object carries no usable clipArtId")
    path_d = clip_art.get(mark_id)
    if path_d is None:
        raise SceneError(f"object {index}: no clip-art geometry injected for id {mark_id}")

    scale_x = fnum(obj, "scaleX", 1.0)
    scale_y = fnum(obj, "scaleY", 1.0)
    if scale_x == 0 or scale_y == 0:  # collapsed to nothing — inks nothing, like empty text
        return []

    fill = _normalise_fill(obj, index)
    placement = _placement(obj)
    placed = _transform_path(path_d, placement)
    if not placed:
        return []

    paths: list[ScenePath] = []
    # The stroke silhouette is emitted first so the fill mark renders on top and only the border
    # shows — the same layering the vinyl operator presses (Phase-5 T6).
    stroke = _stroke_path(obj, index, path_d, placement, abs(scale_x * scale_y))
    if stroke is not None:
        paths.append(stroke)
    paths.append(
        ScenePath(
            path_d=placed,
            fill=fill,
            object_index=index,
            # A mark has no text. `document.design_text_lines` filters on this, so it stays out of
            # the job sheet's per-unit personalisation list rather than appearing as a blank line.
            text="",
            area_mm2=_path_area_mm2(path_d) * abs(scale_x * scale_y),
        )
    )
    return paths


class _ContourAreaPen(AreaPen):
    """``AreaPen`` that sums each contour's area as a **magnitude**, not as a signed value.

    ``shaping`` measures glyphs with a plain ``AreaPen``, where the signed sum *is* the inked area:
    a font winds its outer contour one way and its counters the other, so the hole in an "o"
    correctly subtracts. Clip art cannot borrow that assumption — its contour directions come from
    whatever drawing tool the shop exported from, and they are routinely arbitrary. Measured on the
    seeded marks, the plain signed sum reports the laurel sprig — two mirrored leaves wound in
    opposite directions — as **zero ink**, which would price a whole mark as free coverage (§4),
    and reports the mortarboard at 907 mm² of a real ~2 200 mm².

    Summing magnitudes is exact for the ordinary case (separate shapes) and over-reports only a mark
    with a genuine enclosed hole, by the area of that hole. That error is bounded, small, and in the
    safe direction: the alternative silently gives ink away.
    """

    def __init__(self) -> None:
        super().__init__(None)
        self.total = 0.0

    def closePath(self) -> None:  # noqa: N802 (fontTools pen protocol)
        super().closePath()
        self._bank()

    def endPath(self) -> None:  # noqa: N802
        super().endPath()
        self._bank()

    def _bank(self) -> None:
        self.total += abs(self.value)
        self.value = 0


def path_bounds(path_d: str) -> tuple[float, float, float, float] | None:
    """The tight bounds of an emitted path in mm, via a real SVG path parser; ``None`` if it inks
    nothing.

    CONVENTIONS §7: glyph outlines contain ``V``/``H`` commands with a single operand, so scraping
    numbers out of the ``d`` string and assuming they alternate x, y silently mis-measures them.
    Shared with :mod:`app.services.design_metrics`, so the extent the validator gates on and the
    extent the panel split reads are the same number.
    """
    pen = BoundsPen(glyphSet=None)
    parse_path(path_d, pen)
    return pen.bounds


def _panel_contains(panel: Panel, path_d: str) -> bool:
    """Whether an emitted path's ink lies wholly inside ``panel`` (``core/panels``)."""
    bounds = path_bounds(path_d)
    if bounds is None:
        return False
    return panel.contains(Box(*bounds))


def _path_area_mm2(path_d: str) -> float:
    """The inked area of a path — the §4 ``printed_area_cost`` input.

    Contour magnitudes, summed; see :class:`_ContourAreaPen` for why clip art is measured
    differently from a glyph.
    """
    pen = _ContourAreaPen()
    parse_path(path_d, pen)
    return pen.total


def _object_paths(
    obj: dict,
    index: int,
    by_family: Mapping[str, ResolvedFont],
    clip_art: Mapping[int, str],
) -> list[ScenePath]:
    # A hidden object inks nothing, so it is skipped before the type gate below. The two tiers are
    # deliberately asymmetric here: the validator rejects an unsupported type regardless of
    # `visible`, so a hidden unsupported object never reaches this renderer at all. The safety
    # property runs one way — everything the validator accepts must be buildable — and being more
    # permissive about invisible content does not weaken it.
    if obj.get("visible") is False:
        return []
    kind = object_type(obj)
    if kind not in SUPPORTED_OBJECT_TYPES:
        # Unreachable through the ordinary flow: `design_validation` rejects this at quote, save,
        # cart-add and checkout, so a frozen snapshot cannot contain one. Kept as the last line of
        # defence, because the alternative to raising is a print file quietly missing content.
        raise SceneError(
            f"object {index}: unsupported type {kind!r}; not in the platform's capability "
            "registry (app.core.fabric.SUPPORTED_OBJECT_TYPES)"
        )
    if not is_text(obj) and not is_clip_art(obj):
        # A type was added to the registry without a builder here. Also unreachable — and asserted
        # so by tests/test_capability_parity.py — but it must fail loudly rather than return no
        # paths, which would silently drop the object from an artefact (§13.1). Images are the one
        # supported kind that never arrives here: `build_scene` dispatches them to `_scene_image`,
        # because a raster is not a path.
        raise SceneError(
            f"object {index}: type {kind!r} is in SUPPORTED_OBJECT_TYPES but this renderer has "
            "no builder for it"
        )
    if obj.get("flipX") or obj.get("flipY"):
        raise SceneError(f"object {index}: flipX/flipY is not reconstructed")
    # A decorative stroke (§5.7) is no longer refused: `_stroke_path` reconstructs it as a closed
    # silhouette in the stroke colour (Phase-5 T6). §6 glyph outlining of the *text* is separate and
    # always applied below.

    if is_clip_art(obj):
        return _clip_art_paths(obj, index, clip_art)

    font_size_mm = fnum(obj, "fontSize", FABRIC_DEFAULT_FONT_SIZE)
    if font_size_mm <= 0:
        return []
    fill = _normalise_fill(obj, index)
    font = _font_for(obj, index, by_family)
    letter_spacing_mm = tracking_mm(fnum(obj, "charSpacing", 0.0), font_size_mm)
    declared_direction = str(obj.get("direction") or "").lower()
    text_align = str(obj.get("textAlign") or "left").lower()
    line_height = fnum(obj, "lineHeight", FABRIC_DEFAULT_LINE_HEIGHT)

    lines = _lines_of(obj, font, font_size_mm=font_size_mm, letter_spacing_mm=letter_spacing_mm)
    shaped_lines = [
        shape_text(
            line,
            font,
            font_size_mm=font_size_mm,
            direction=resolve_direction(line, declared_direction),
            letter_spacing_mm=letter_spacing_mm,
        )
        for line in lines
    ]

    box_width_mm = fnum(obj, "width", 0.0)
    if box_width_mm <= 0:
        box_width_mm = max((shaped.extent.advance_mm for shaped in shaped_lines), default=0.0)

    placement = _placement(obj)
    line_advance = font_size_mm * FABRIC_FONT_SIZE_MULT * line_height
    first_baseline = font_size_mm * FABRIC_FONT_SIZE_MULT
    rtl = resolve_direction(str(obj.get("text") or ""), declared_direction) == "rtl"
    scale_factor = abs(fnum(obj, "scaleX", 1.0) * fnum(obj, "scaleY", 1.0))

    arc = arc_for(box_width_mm, curvature(obj))
    if arc is not None:
        return _curved_paths(
            obj,
            index,
            lines,
            font=font,
            font_size_mm=font_size_mm,
            letter_spacing_mm=letter_spacing_mm,
            declared_direction=declared_direction,
            fill=fill,
            arc=arc,
            # Fabric's `calcTextHeight`: every line contributes its full height except the last,
            # which contributes one em box. Derived rather than read from the payload so the arc's
            # vertical centring cannot be shifted by a client-supplied `height` (Rule 3).
            box_height_mm=max(0, len(lines) - 1) * line_advance + first_baseline,
            text_align=text_align,
            placement=placement,
            scale_factor=scale_factor,
        )

    # Strokes are collected apart from fills and returned first, so every fill glyph renders over
    # every stroke silhouette and only the border shows — the layering a vinyl operator presses, and
    # for an unstroked object an empty stroke list leaves the fill order identical (Phase-5 T6).
    strokes: list[ScenePath] = []
    fills: list[ScenePath] = []
    for line_index, (line, shaped) in enumerate(zip(lines, shaped_lines, strict=True)):
        if not shaped.path_d:  # empty or whitespace-only line — nothing is inked
            continue
        local = placement.translate(
            _align_offset(box_width_mm, shaped.extent.advance_mm, text_align, rtl=rtl),
            line_index * line_advance + first_baseline,
        )
        stroke = _stroke_path(obj, index, shaped.path_d, local, scale_factor)
        if stroke is not None:
            strokes.append(stroke)
        fills.append(
            ScenePath(
                path_d=_transform_path(shaped.path_d, local),
                fill=fill,
                object_index=index,
                text=line,
                area_mm2=shaped.extent.area_mm2 * scale_factor,
            )
        )
    return strokes + fills


def text_ink_bound(obj: dict, font: ResolvedFont) -> Box | None:
    """An **upper bound** on where a text object inks, in canvas mm — cheap (phase-7 T1).

    ``None`` means *"do not guess"*: the object is not straight text this can model exactly enough
    to bound (curved, hidden, flipped, zero-sized, not text at all). The caller then asks
    :func:`~app.services.design_metrics.measure_design`, which is the renderer itself.

    **Sound in one direction, deliberately.** Three steps here each over-estimate, and never the
    other way:

    * :func:`~app.services.render.shaping.bounding_extent` returns a box containing the ink (equal
      for a face storing tight glyph boxes, wider for one storing control boxes — see there);
    * the §5.7 stroke is added as the line's box inflated by its half-width, which is exactly the
      dilation's bounding box and generous about its rounded corners;
    * the placement is applied to the *box's* corners, and the box of a rotated box contains the box
      of the rotated shape — equal at the axis-aligned angles a stole print actually uses;
    * and the whole thing is outset by :data:`_EMIT_ROUNDING_MM`, because the geometry a caller
      compares against is the **emitted** path, whose coordinates ``_fmt`` rounds.

    So **"the bound is inside a panel" proves the ink is, and nothing else is proved.** That is the
    only way it is used: :mod:`app.services.personalization_rows` takes the fast answer when a row
    clears the panel and re-measures exactly when it does not, so no graduate is ever refused on an
    over-estimate. A class table of sixty correctly placed rows costs ~3 ms here against ~350 ms of
    scene builds; a table about to be refused pays the full price, which is the right way round.

    **The layout is not re-derived.** ``_lines_of``, ``_align_offset``, ``_placement`` and the
    baseline arithmetic below are the same calls, in the same order, that ``_text_paths`` makes —
    the module docstring's geometry, read once. Only the glyph geometry is replaced by an extent,
    which is the same relationship ``advance_mm`` has to ``shape_text``.
    """
    if obj.get("visible") is False or not is_text(obj) or obj.get("flipX") or obj.get("flipY"):
        return None

    font_size_mm = fnum(obj, "fontSize", FABRIC_DEFAULT_FONT_SIZE)
    if font_size_mm <= 0:
        return None
    letter_spacing_mm = tracking_mm(fnum(obj, "charSpacing", 0.0), font_size_mm)
    declared_direction = str(obj.get("direction") or "").lower()
    line_height = fnum(obj, "lineHeight", FABRIC_DEFAULT_LINE_HEIGHT)

    lines = _lines_of(obj, font, font_size_mm=font_size_mm, letter_spacing_mm=letter_spacing_mm)
    extents = [
        bounding_extent(
            line,
            font,
            font_size_mm=font_size_mm,
            direction=resolve_direction(line, declared_direction),
            letter_spacing_mm=letter_spacing_mm,
        )
        for line in lines
    ]

    box_width_mm = fnum(obj, "width", 0.0)
    if box_width_mm <= 0:
        box_width_mm = max((extent.advance_mm for extent in extents), default=0.0)
    if arc_for(box_width_mm, curvature(obj)) is not None:
        return None  # curved: the baseline is an arc, which this straight model does not describe

    placement = _placement(obj)
    line_advance = font_size_mm * FABRIC_FONT_SIZE_MULT * line_height
    first_baseline = font_size_mm * FABRIC_FONT_SIZE_MULT
    text_align = str(obj.get("textAlign") or "left").lower()
    rtl = resolve_direction(str(obj.get("text") or ""), declared_direction) == "rtl"
    # The §5.7 stroke is dilated outward by half its width in the object's own local space
    # (`_stroke_path`), so it moves every edge of the line's box out by exactly that much.
    outset = max(0.0, fnum(obj, "strokeWidth", 0.0) / 2.0) if normalise_hex_stroke(obj) else 0.0

    corners: list[tuple[float, float]] = []
    for line_index, extent in enumerate(extents):
        if extent.ink_max_x_mm <= extent.ink_min_x_mm:
            continue  # an empty or whitespace-only line inks nothing, so it bounds nothing
        offset_x = _align_offset(box_width_mm, extent.advance_mm, text_align, rtl=rtl)
        baseline = line_index * line_advance + first_baseline
        left = offset_x + extent.ink_min_x_mm - outset
        top = baseline + extent.ink_min_y_mm - outset
        right = offset_x + extent.ink_max_x_mm + outset
        bottom = baseline + extent.ink_max_y_mm + outset
        corners.extend(
            placement.transformPoint(point)
            for point in ((left, top), (right, top), (right, bottom), (left, bottom))
        )

    if not corners:
        return None
    xs = [x for x, _ in corners]
    ys = [y for _, y in corners]
    slack = _EMIT_ROUNDING_MM
    return Box(min(xs) - slack, min(ys) - slack, max(xs) + slack, max(ys) + slack)


# --- SVG emission -------------------------------------------------------------------------------


def _fmt(value: float) -> str:
    return f"{value:g}"


def _ordered_elements(
    paths: Sequence[ScenePath], images: Sequence[SceneImage]
) -> list[ScenePath | SceneImage]:
    """Interleave rasters into the path sequence at their canvas stacking position.

    SVG paints in document order, so an image emitted last would cover the text a customer put on
    top of it. Both kinds carry ``object_index`` — their position in ``canvas_json["objects"]`` — so
    the design's own z-order is the answer.

    **Deliberately an insertion, not a sort.** ``paths`` also carries production chrome
    (``document.PRODUCTION_CHROME``, index ``-1``: page rules, labels, registration marks) whose
    order relative to the design is decided by the document that assembled it, not by an index.
    Sorting the merged sequence would re-order every existing artefact; walking the paths in place
    and flushing pending images before the first design path they belong under leaves an
    image-free scene emitting byte-identically to before Phase-5 T10.
    """
    pending = sorted(images, key=lambda image: image.object_index)
    ordered: list[ScenePath | SceneImage] = []
    for path in paths:
        if path.object_index >= 0:
            while pending and pending[0].object_index <= path.object_index:
                ordered.append(pending.pop(0))
        ordered.append(path)
    ordered.extend(pending)
    return ordered


def _image_href(image: SceneImage, index: int) -> str:
    """The ``data:`` URI for one raster, or raise if the caller injected no bytes.

    §13.3 forbids base64 in the database and in API responses; this is neither — it is a print file
    being assembled in memory, and an SVG has no other way to carry pixels. The refusal is the point
    of :class:`ImageSource`'s optional ``data``: a scene built for **measurement** carries no bytes,
    and turning one into an artefact would produce a transfer with a hole where the customer's image
    should be.
    """
    if image.source.data is None:
        raise SceneError(
            f"object {index}: image source carries no bytes; this scene was built for measurement, "
            "not for output (ImageSource.data is None)"
        )
    encoded = base64.b64encode(image.source.data).decode("ascii")
    return f"data:{image.source.mime};base64,{encoded}"


def _to_svg(
    width_mm: float,
    height_mm: float,
    paths: Sequence[ScenePath],
    images: Sequence[SceneImage] = (),
) -> str:
    """One SVG at true physical size; user units are millimetres (§5.4, §6)."""
    drawing = svgwrite.Drawing(
        size=(f"{_fmt(width_mm)}mm", f"{_fmt(height_mm)}mm"),
        viewBox=f"0 0 {_fmt(width_mm)} {_fmt(height_mm)}",
    )
    for element in _ordered_elements(paths, images):
        if isinstance(element, ScenePath):
            drawing.add(drawing.path(d=element.path_d, fill=element.fill, fill_rule="nonzero"))
            continue
        # The raster is emitted in its own local box with the placement as a matrix, because pixels
        # cannot be baked into coordinates the way a path's can. `preserveAspectRatio="none"` makes
        # the box authoritative: the placement is what the customer set and what the §5.7 DPI rule
        # was checked against, so the renderer must not quietly letterbox it to a different size.
        node = drawing.image(
            href=_image_href(element, element.object_index),
            insert=(0, 0),
            size=(_fmt(element.width_mm), _fmt(element.height_mm)),
        )
        node["preserveAspectRatio"] = "none"
        node["transform"] = "matrix({})".format(
            ",".join(_fmt(value) for value in tuple(element.transform))
        )
        drawing.add(node)
    return drawing.tostring()
