"""``canvas_json`` → SVG scene reconstruction (SPEC §6, §5.4, §5.5, Rules 1/3).

The shared scene every production output family consumes (T7 sublimation PDF, T8 vinyl cut files +
weeding guide, T9 proof + job sheet). §6 requires the artefact to be **reconstructed from the canvas
JSON server-side** — never a browser screenshot, never a client-generated file — with **all text
harfbuzz-shaped and converted to glyph outlines** so that no output artefact contains a live text
object (Rule 1). This module performs that reconstruction: it reads the *frozen*
``OrderItem.design_json["canvas_json"]`` and emits absolute-millimetre outline paths.

**Pure and DB-free (Rule 3).** The print-area dimensions, the verified fonts and the clip-art
geometry are *injected* by the caller (T10 passes the order item's ``StoleBase`` print area and
:func:`~app.services.render.fonts.resolve_design_font` results; Phase-5 T4 adds the ``ClipArt``
rows' normalised paths); this module never opens a session, never dereferences a live ``Design``
row, and never trusts a client-supplied width — every line's extent comes from harfbuzz (§5.8
item 5) and every mark's geometry comes from its row, never from the object's own ``path``.
Anything it cannot reconstruct faithfully — an unknown font, an unresolvable clip-art reference, an
unsupported object type, a fill it cannot resolve to a colour — raises
:class:`SceneError` rather than silently dropping or substituting content, because a quietly wrong
print file is the failure this pipeline exists to prevent (§13.1).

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

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from math import radians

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
    clip_art_id,
    curvature,
    fnum,
    is_clip_art,
    is_text,
    normalise_hex_fill,
    normalise_hex_stroke,
    object_type,
)
from app.core.panels import Box, Panel
from app.services.render.curve import Arc, arc_for
from app.services.render.fonts import ResolvedFont
from app.services.render.shaping import Direction, advance_mm, shape_clusters, shape_text
from app.services.render.stroke import stroke_outline

# --- Fabric layout constants (read from the pinned fabric@6.9.1 build, not guessed) -------------
# `_fontSizeMult` (textDefaultValues) — the multiplier between fontSize and a line's box height, and
# the distance from a line's top to its alphabetic baseline (`_renderTextCommon` +
# `getHeightOfLineImpl`). These are renderer geometry, not business rules (Rule 4 is about colours,
# methods and prices), so they belong in code beside the model they mirror.
FABRIC_FONT_SIZE_MULT = 1.13
FABRIC_DEFAULT_LINE_HEIGHT = 1.16
FABRIC_DEFAULT_FONT_SIZE = 40.0

_TEXTBOX_TYPE = "textbox"  # the only Fabric text type that wraps at its box width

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
class Scene:
    """A reconstructed design at true physical size — the shared input of every output family."""

    width_mm: float
    height_mm: float
    paths: tuple[ScenePath, ...]

    def colors(self) -> tuple[str, ...]:
        """Distinct fills in first-seen (stacking) order — the §6 vinyl separation order."""
        seen: list[str] = []
        for path in self.paths:
            if path.fill not in seen:
                seen.append(path.fill)
        return tuple(seen)

    def subset_by_color(self, fill: str) -> Scene:
        """The same scene keeping only one colour's paths — one cut file per colour (§6)."""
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
        return Scene(
            width_mm=panel.width_mm,
            height_mm=panel.height_mm,
            paths=kept,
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
        )

    def recolored(self, correct: Callable[[str], str]) -> Scene:
        """The same geometry with every fill mapped through ``correct`` (§6 colour correction)."""
        return Scene(
            width_mm=self.width_mm,
            height_mm=self.height_mm,
            paths=tuple(replace(path, fill=correct(path.fill).lower()) for path in self.paths),
        )

    def to_svg(self) -> str:
        """Serialise to an SVG at true physical size (mm) with a 1:1 user-unit viewBox."""
        return _to_svg(self.width_mm, self.height_mm, self.paths)


def build_scene(
    canvas_json: dict,
    *,
    width_mm: float,
    height_mm: float,
    fonts: Mapping[str, ResolvedFont],
    clip_art: Mapping[int, str] | None = None,
) -> Scene:
    """Reconstruct the frozen ``canvas_json`` as outline geometry at true mm (§6).

    ``width_mm``/``height_mm`` are the stole's print area (§5.4), ``fonts`` maps a design font
    family name to its **verified** server binary, and ``clip_art`` maps a ``ClipArt`` row id to
    that row's normalised path ``d`` — all injected by the caller, so this stays a pure function of
    the frozen snapshot (Rule 3).

    ``clip_art`` defaults to empty rather than being required, because most designs carry no marks.
    That is safe in the direction that matters: a design that *does* reference one with nothing
    injected raises :class:`SceneError`, which is the loud failure — never a print file quietly
    missing the mark.

    Raises :class:`SceneError` on anything that cannot be reconstructed faithfully.
    """
    by_family = {family.lower(): font for family, font in fonts.items()}
    marks = clip_art or {}
    paths: list[ScenePath] = []
    for index, obj in enumerate(_objects(canvas_json)):
        paths.extend(_object_paths(obj, index, by_family, marks))
    return Scene(width_mm=float(width_mm), height_mm=float(height_mm), paths=tuple(paths))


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


def _resolve_direction(text: str, declared: str) -> Direction:
    """The direction to shape a run in — the declared one only when it fits the script.

    The editor stamps ``direction`` on a text object, but the browser still applies bidi: Latin
    inside an RTL-declared box renders left-to-right, and Arabic inside an LTR box renders
    right-to-left. Honouring a contradictory declaration would reverse the run server-side (harfbuzz
    obeys the buffer direction literally), so a declaration that disagrees with the content's script
    falls back to harfbuzz's own script guess — which is what bidi would have produced.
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


def _letter_spacing_mm(char_spacing: float, font_size_mm: float) -> float:
    """Fabric's ``charSpacing`` (1/1000 em) as millimetres of tracking (``_getWidthOfCharSpacing``).

    Locked to 0 for any Arabic run (§5.8 item 2), so this only ever affects Latin text.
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


def _lines_of(
    obj: dict, font: ResolvedFont, *, font_size_mm: float, letter_spacing_mm: float
) -> list[str]:
    """The object's rendered lines: hard breaks, then box wrapping for a Textbox (§5.3)."""
    text = str(obj.get("text") or "")
    paragraphs = text.split("\n")
    if object_type(obj) != _TEXTBOX_TYPE:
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
                direction=_resolve_direction(paragraph, str(obj.get("direction") or "").lower()),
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
            direction=_resolve_direction(line, declared_direction),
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
        # paths, which would silently drop the object from an artefact (§13.1).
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
    letter_spacing_mm = _letter_spacing_mm(fnum(obj, "charSpacing", 0.0), font_size_mm)
    declared_direction = str(obj.get("direction") or "").lower()
    text_align = str(obj.get("textAlign") or "left").lower()
    line_height = fnum(obj, "lineHeight", FABRIC_DEFAULT_LINE_HEIGHT)

    lines = _lines_of(obj, font, font_size_mm=font_size_mm, letter_spacing_mm=letter_spacing_mm)
    shaped_lines = [
        shape_text(
            line,
            font,
            font_size_mm=font_size_mm,
            direction=_resolve_direction(line, declared_direction),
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
    rtl = _resolve_direction(str(obj.get("text") or ""), declared_direction) == "rtl"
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


# --- SVG emission -------------------------------------------------------------------------------


def _fmt(value: float) -> str:
    return f"{value:g}"


def _to_svg(width_mm: float, height_mm: float, paths: Sequence[ScenePath]) -> str:
    """One SVG at true physical size; user units are millimetres (§5.4, §6)."""
    drawing = svgwrite.Drawing(
        size=(f"{_fmt(width_mm)}mm", f"{_fmt(height_mm)}mm"),
        viewBox=f"0 0 {_fmt(width_mm)} {_fmt(height_mm)}",
    )
    for path in paths:
        drawing.add(drawing.path(d=path.path_d, fill=path.fill, fill_rule="nonzero"))
    return drawing.tostring()
