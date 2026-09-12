"""Harfbuzz text shaping → glyph outlines — the core render primitive (SPEC §6, §5.8-5, §5.5).

Every output artefact (T6 scene → T7-T9) turns a text run from the *frozen* ``canvas_json`` into
**glyph outline contours**: §6 mandates that all text is shaped server-side with harfbuzz and
converted to outlines, and that **no output artefact contains a live text object** (Rule 1). §5.8-5
requires the bounds be recomputed with **exact harfbuzz metrics**, never the client-supplied widths
(Fabric's bounding box is wrong for Arabic ligatures) — so this module is also the authority for a
run's true extent (feeding the later Q6 min-size validation and Q4 area-based pricing).

**Pipeline.** ``uharfbuzz`` shapes the string against the verified server font
(:meth:`app.services.render.fonts.ResolvedFont.sfnt_bytes` — WOFF2 decompressed to sfnt, since
uharfbuzz cannot decode WOFF2 glyphs). Each shaped glyph's outline is drawn through ``fontTools``'
glyph set into an :class:`~fontTools.pens.svgPathPen.SVGPathPen` (the ``d`` string), with a
``BoundsPen`` and ``AreaPen`` alongside for the exact extent — every glyph wrapped in a
``TransformPen`` that scales font units to mm, flips to a y-down space, and offsets by the harfbuzz
pen position.

**One run, however it is drawn.** :func:`shape_text` returns the run as one path;
:func:`shape_clusters` returns it split into individually placeable clusters, for the caller that
lays glyphs along the §5.7 arc. The *shaping* is identical either way — the string reaches harfbuzz
whole and the same pen walk positions the glyphs — so kerning and ligatures never depend on how the
result is consumed.
Shaping character by character instead loses both, and on a printed artefact that is millimetres.

**Bidi.** A text object is shaped as a *single* harfbuzz run in its declared direction. Full
Unicode-Bidi itemisation of a mixed Arabic/Latin line is deferred — §5.5 treats bidi as an
editor-tier concern and the proof gate surfaces any divergence; single-script lines (the common
stole case) are fully correct.

**Coordinate system (the contract T6 relies on).** Outlines are in **mm**, baseline at ``y = 0``,
run start at ``x = 0``, **y-down** (SVG/screen convention: ascenders are negative y, descenders
positive). Placement — the object's ``left``/``top``/``angle``/``scale`` and multi-line stacking —
is T6's job, not this primitive's.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import uharfbuzz as hb
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

from app.services.render import bidi
from app.services.render.fonts import ResolvedFont

Direction = Literal["rtl", "ltr", "auto"]


@dataclass(frozen=True)
class TextExtent:
    """A text run's exact metrics in mm (harfbuzz-computed, §5.8-5) — never client-trusted.

    ``advance_mm`` is the harfbuzz pen advance (the true typographic width, including any
    letter spacing between glyphs but not a trailing gap after the last one). The ink bbox is the
    tight bound of the drawn outlines relative to the baseline origin (``x = 0`` at the run start,
    ``y = 0`` on the baseline, y-down), and ``area_mm2`` is the filled outline area (contour holes
    subtracted by winding). All zero for an empty run.
    """

    advance_mm: float
    ink_min_x_mm: float
    ink_min_y_mm: float
    ink_max_x_mm: float
    ink_max_y_mm: float
    area_mm2: float

    @property
    def ink_width_mm(self) -> float:
        return self.ink_max_x_mm - self.ink_min_x_mm

    @property
    def ink_height_mm(self) -> float:
        return self.ink_max_y_mm - self.ink_min_y_mm


@dataclass(frozen=True)
class ShapedText:
    """A shaped text run as glyph outlines — never a live text object (Rule 1).

    ``path_d`` is a single SVG path ``d`` string of every glyph contour, in the module's mm /
    baseline-origin / y-down coordinate system (empty when nothing was drawn). ``ascent_mm`` /
    ``descent_mm`` are the font's vertical metrics scaled to ``font_size_mm`` so a caller (T6) can
    place the baseline within the object's box.
    """

    path_d: str
    extent: TextExtent
    ascent_mm: float
    descent_mm: float


@dataclass(frozen=True)
class ShapedCluster:
    """One grapheme cluster of a shaped run, drawn in **its own** local space (Phase-5 T8).

    The unit a caller placing glyphs individually along a path needs (:mod:`app.services.render.
    scene`'s §5.7 arc). ``path_d`` holds the cluster's outlines with the origin at the cluster's own
    pen start and the baseline at ``y = 0`` — so the path is independent of where the cluster sits
    in the run, and the caller supplies the position. ``advance_mm`` is the cluster's share of the
    run's pen advance, **kerned against its neighbours** and including the tracking inserted after
    its last glyph, so the advances sum back to the run's own (less the trailing gap).

    A cluster is harfbuzz's, not the string's: a ligature is *one* cluster covering several
    characters, and a combining mark shares its base's. That is the whole point — it is what lets a
    caller place glyph by glyph without giving up the shaping that a run gets for free.
    """

    path_d: str
    advance_mm: float
    area_mm2: float
    text: str  # the source characters this cluster covers


_EMPTY_EXTENT = TextExtent(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


@dataclass(frozen=True)
class _ShapingFont:
    """Parsed shaping context for one font binary — cached so N runs parse the sfnt once."""

    hb_font: hb.Font
    glyph_set: object  # fontTools _TTGlyphSet (draws components decomposed)
    glyph_order: list[str]
    upem: int
    ascent: int  # font units, hhea
    descent: int  # font units, hhea (negative)


# Keyed on ResolvedFont.sha256: a pure function of the font bytes, so no cache-invalidation concern.
# Render jobs shape several lines of the same family — this avoids re-parsing the ~430 KB sfnt each.
_FONT_CACHE: dict[str, _ShapingFont] = {}


def _load_shaping_font(font: ResolvedFont) -> _ShapingFont:
    cached = _FONT_CACHE.get(font.sha256)
    if cached is not None:
        return cached

    sfnt = font.sfnt_bytes()
    face = hb.Face(hb.Blob(sfnt))
    hb_font = hb.Font(face)
    tt = TTFont(io.BytesIO(sfnt))
    hhea = tt["hhea"]
    ctx = _ShapingFont(
        hb_font=hb_font,
        glyph_set=tt.getGlyphSet(),
        glyph_order=tt.getGlyphOrder(),
        upem=face.upem,
        ascent=hhea.ascent,
        descent=hhea.descent,
    )
    _FONT_CACHE[font.sha256] = ctx
    return ctx


def _shape_buffer(text: str, ctx: _ShapingFont, direction: Direction) -> hb.Buffer:
    """Shape ``text`` into a harfbuzz buffer — the one place a run is handed to harfbuzz."""
    buf = hb.Buffer()
    buf.add_str(text)
    if direction in ("rtl", "ltr"):
        buf.direction = direction
    buf.guess_segment_properties()  # fills script/language (and direction when "auto")
    hb.shape(ctx.hb_font, buf)
    return buf


def _spacing_units(letter_spacing_mm: float, upem: int, font_size_mm: float) -> float:
    """Fabric tracking in font units, so it rides the same pen as the harfbuzz advances."""
    return (letter_spacing_mm * upem / font_size_mm) if font_size_mm else 0.0


@dataclass(frozen=True)
class _PlacedGlyph:
    """One shaped glyph with the pen walked to it — font units, y-up (harfbuzz's own space)."""

    glyph: object  # fontTools _TTGlyph
    pen_x: float  # the pen *before* this glyph: the origin a cluster's outlines are drawn from
    x: float  # where the glyph is drawn: pen_x + the shaper's x_offset
    y: float
    advance: float  # x_advance plus the tracking inserted after this glyph
    cluster: int  # the first character index this glyph covers, in the **original** string
    codepoint: int  # the shaped glyph id — 0 is `.notdef` (carried so a caller needs no buffer)


def _place_glyphs(
    buf: hb.Buffer,
    ctx: _ShapingFont,
    spacing_units: float,
    *,
    pen_x: float = 0.0,
    pen_y: float = 0.0,
    cluster_offset: int = 0,
) -> list[_PlacedGlyph]:
    """Walk the pen over a shaped buffer — the one glyph-positioning loop in this module.

    Shared by :func:`shape_text` (one pen for the whole run) and :func:`shape_clusters` (a pen per
    cluster) so the two can never place the same run differently: they draw the same glyphs, in the
    same order, at the same positions, and differ only in how many pens receive them.

    ``pen_x``/``pen_y`` continue an existing pen, and ``cluster_offset`` shifts harfbuzz's
    buffer-local cluster indices back onto the original string — both are how :func:`_shape_runs`
    lays several bidi runs down as one line.
    """
    placed: list[_PlacedGlyph] = []
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions, strict=True):
        placed.append(
            _PlacedGlyph(
                glyph=ctx.glyph_set[ctx.glyph_order[info.codepoint]],
                pen_x=pen_x,
                x=pen_x + pos.x_offset,
                y=pen_y + pos.y_offset,
                advance=pos.x_advance + spacing_units,
                cluster=info.cluster + cluster_offset,
                codepoint=info.codepoint,
            )
        )
        pen_x += placed[-1].advance
        pen_y += pos.y_advance
    return placed


def _run_buffers(
    text: str, ctx: _ShapingFont, direction: Direction
) -> list[tuple[bidi.BidiRun, hb.Buffer]]:
    """Itemise ``text`` into bidi runs and shape each one in **its own** direction (UAX #9).

    The single place the pipeline turns a string into buffers. Harfbuzz does not do bidi — a mixed
    Arabic/Latin line handed to it whole in one direction comes back with the opposite-direction
    segment reversed, which is how ``خريج 2026`` printed as ``خريج 6202`` before this existed.
    Runs come back in visual order, so a caller walks one pen across the list and is laying the
    line down left to right.

    A single-direction string resolves to exactly one run, so the common case costs one extra
    character-class pass and nothing else.
    """
    return [
        (run, _shape_buffer(run.text, ctx, run.direction))
        for run in bidi.visual_runs(text, direction)
    ]


def _shape_runs(
    text: str, ctx: _ShapingFont, direction: Direction, spacing_units: float
) -> list[_PlacedGlyph]:
    """Every glyph of ``text``, placed on one pen across its bidi runs in visual order."""
    placed: list[_PlacedGlyph] = []
    pen_x = 0.0
    pen_y = 0.0
    for run, buf in _run_buffers(text, ctx, direction):
        glyphs = _place_glyphs(
            buf, ctx, spacing_units, pen_x=pen_x, pen_y=pen_y, cluster_offset=run.start
        )
        if not glyphs:
            continue
        placed.extend(glyphs)
        pen_x = glyphs[-1].pen_x + glyphs[-1].advance
        pen_y = glyphs[-1].y
    return placed


def _glyph_transform(placed: _PlacedGlyph, scale: float, origin_x: float = 0.0) -> tuple:
    """font units (y-up) → mm (y-down), offset to the glyph's pen position.

    ``origin_x`` is the font-unit x the result is expressed relative to — 0 for a whole run (the
    run starts at the origin), the cluster's own pen start when each cluster is drawn in its own
    local space.
    """
    return (scale, 0.0, 0.0, -scale, scale * (placed.x - origin_x), -scale * placed.y)


def advance_mm(
    text: str,
    font: ResolvedFont,
    *,
    font_size_mm: float,
    direction: Direction = "auto",
    letter_spacing_mm: float = 0.0,
) -> float:
    """The pen advance of a run in mm — **shaping only, no outlines** (the wrapping hot path).

    Identical to ``text_extent(...).advance_mm`` (asserted by test_shaping.py) and deliberately so:
    this exists purely because line breaking asks for the width of *every prefix of a line*, and
    :func:`shape_text` draws each glyph into three fontTools pens to answer. Measuring a 38-glyph
    line's prefixes through the outline path costs ~137 ms; through this one, well under a
    millisecond. Nothing that needs geometry should use it — it knows only how far the pen moved.
    """
    if not text:
        return 0.0
    ctx = _load_shaping_font(font)
    spacing_units = _spacing_units(letter_spacing_mm, ctx.upem, font_size_mm)
    pen_x = 0.0
    glyphs = 0
    # Accumulated glyph by glyph across every bidi run, in the same order as `shape_text`'s pen
    # loop, so the two paths agree to the last bit rather than merely to a tolerance. The pen is
    # continuous across runs: a line's width does not depend on how many directions it changed.
    for _run, buf in _run_buffers(text, ctx, direction):
        for pos in buf.glyph_positions:
            pen_x += pos.x_advance + spacing_units
            glyphs += 1
    if not glyphs:
        return 0.0
    return pen_x * (font_size_mm / ctx.upem) - letter_spacing_mm


def shape_text(
    text: str,
    font: ResolvedFont,
    *,
    font_size_mm: float,
    direction: Direction = "auto",
    letter_spacing_mm: float = 0.0,
) -> ShapedText:
    """Shape ``text`` with harfbuzz and return its glyph outlines + exact extent (§6, §5.8-5).

    ``direction`` is the text object's declared direction: ``"rtl"``/``"ltr"`` set it explicitly,
    ``"auto"`` guesses from the string. The result carries no live text — only outline paths.

    ``letter_spacing_mm`` is extra tracking inserted after each glyph, the server twin of Fabric's
    ``charSpacing`` (which is 1/1000 em, so the caller converts). It is applied *after* shaping, so
    kerning and ligatures survive — the same thing Fabric does (``kernedWidth += charSpacing``) —
    and the trailing gap after the last glyph is excluded from ``advance_mm``, matching Fabric's
    ``measureLine``. §5.8 item 2 locks it to 0 for any Arabic run, so it is a Latin-only concern.
    """
    ctx = _load_shaping_font(font)
    scale = font_size_mm / ctx.upem
    ascent_mm = ctx.ascent * scale
    descent_mm = ctx.descent * scale

    if not text:
        return ShapedText("", _EMPTY_EXTENT, ascent_mm, descent_mm)

    # Tracking is accumulated in font units alongside the harfbuzz advances (converted back to mm
    # by `scale` at the end), so it rides the same pen as the shaped positions.
    spacing_units = _spacing_units(letter_spacing_mm, ctx.upem, font_size_mm)

    svg_pen = SVGPathPen(ctx.glyph_set)
    bounds_pen = BoundsPen(ctx.glyph_set)
    area_pen = AreaPen(ctx.glyph_set)

    # Every glyph into the *same* three pens: a line is one path, and its `d` string is what the
    # straight-text branch of the scene emits verbatim — including a line that changed direction
    # partway, which is several harfbuzz runs and still exactly one path.
    placed = _shape_runs(text, ctx, direction, spacing_units)
    for glyph in placed:
        transform = _glyph_transform(glyph, scale)
        glyph.glyph.draw(TransformPen(svg_pen, transform))
        glyph.glyph.draw(TransformPen(bounds_pen, transform))
        glyph.glyph.draw(TransformPen(area_pen, transform))

    # Fabric's `measureLine` subtracts one charSpacing, so a line is not padded past its last glyph.
    pen_x = placed[-1].pen_x + placed[-1].advance if placed else 0.0
    advance_mm = pen_x * scale - letter_spacing_mm if placed else 0.0
    if bounds_pen.bounds is None:  # nothing inked (e.g. a run of spaces)
        extent = TextExtent(advance_mm, 0.0, 0.0, 0.0, 0.0, 0.0)
    else:
        min_x, min_y, max_x, max_y = bounds_pen.bounds
        extent = TextExtent(advance_mm, min_x, min_y, max_x, max_y, abs(area_pen.value))

    return ShapedText(svg_pen.getCommands(), extent, ascent_mm, descent_mm)


@dataclass(frozen=True)
class FaceMetrics:
    """A face's own vertical maxima at a size, in mm — how tall any string it can draw may be.

    **Both positive, both y-down distances from the baseline**, which is the sign convention
    :func:`~app.core.textfit.cross_axis_band` and the editor's ``measureRunMetrics`` share:
    ``ascent_mm`` is how far ink may reach above the baseline, ``descent_mm`` how far below.
    ``ShapedText.ascent_mm``/``descent_mm`` carry the *raw* hhea pair, where the descent is
    negative; the flip happens here, once, so no caller has to remember which is which.
    """

    ascent_mm: float
    descent_mm: float


def face_metrics(font: ResolvedFont, *, font_size_mm: float) -> FaceMetrics:
    """``font``'s hhea ascent/descent scaled to ``font_size_mm`` (phase-7 T1).

    The face's maxima, not any string's ink: this is what bounds the §5.4 cross-axis clamp for
    glyphs the customer has not typed yet, and it is the same pair the browser reports as
    ``fontBoundingBoxAscent``/``…Descent`` for every seeded face — which is what lets the editor and
    this tier reserve the same band.
    """
    ctx = _load_shaping_font(font)
    scale = font_size_mm / ctx.upem
    return FaceMetrics(ascent_mm=ctx.ascent * scale, descent_mm=-ctx.descent * scale)


def bounding_extent(
    text: str,
    font: ResolvedFont,
    *,
    font_size_mm: float,
    direction: Direction = "auto",
    letter_spacing_mm: float = 0.0,
) -> TextExtent:
    """A **bound** on a run's extent from harfbuzz glyph extents — no outlines drawn (phase-7 T1).

    Stands to :func:`text_extent` roughly as :func:`advance_mm` stands to :func:`shape_text` — the
    number without the geometry — with one difference that decides how it may be used.
    ``advance_mm`` is *identical*; this is only ever **equal or larger**.

    **Why it is a bound and not an equality.** A glyph's extents come from the face's own stored
    box, which the OpenType specification allows to be the *control* box: for a quadratic outline
    that box contains the off-curve points, so it can be wider than the ink. Measured on the seeded
    faces at 50 mm, Cairo, Tajawal and Roboto store tight boxes and agree with :func:`text_extent`
    to the last bit; **Amiri stores control boxes and is up to 0.25 mm wider**. That is exactly the
    face the §7 class flow is drawn in, so the difference is not theoretical, and it runs one way:
    the true ink is always inside what this returns.

    **So it is a filter, never a verdict.** ``bound is inside the panel`` proves the ink is; ``bound
    is outside`` proves nothing and must be re-asked of :func:`text_extent`. That is precisely how
    :func:`~app.services.render.scene.placed_text_bounds` uses it, and why a row is never refused on
    this number: a false refusal at a quarter of a millimetre is the same class of defect as the one
    T1 exists to fix, pointed at the customer instead of the shop.

    The reason to have it at all is cost. A class table measures one field per row, sixty times per
    read; drawing every glyph into three fontTools pens costs ~2.7 ms a run against ~0.03 ms here,
    which for a correctly placed design — where the bound always fits — is the difference between
    the §7 table staying interactive and not.

    ``area_mm2`` is **not** available this way (an area needs the outline, not its box) and is
    reported as 0.0, so this is not a drop-in replacement: a caller that prices ink (§4) must draw
    it.

    Harfbuzz reports a glyph's extents y-up with ``y_bearing`` at the top and a negative ``height``;
    the run is accumulated in font units on the same pen :func:`_place_glyphs` walks and flipped to
    the module's mm / baseline-origin / y-down space at the end, so the two paths cannot disagree
    about where a glyph sits, only about how tightly its box was drawn.
    """
    if not text:
        return _EMPTY_EXTENT
    ctx = _load_shaping_font(font)
    spacing_units = _spacing_units(letter_spacing_mm, ctx.upem, font_size_mm)
    placed = _shape_runs(text, ctx, direction, spacing_units)
    if not placed:
        return _EMPTY_EXTENT

    scale = font_size_mm / ctx.upem
    pen_x = placed[-1].pen_x + placed[-1].advance
    advance = pen_x * scale - letter_spacing_mm

    box: tuple[float, float, float, float] | None = None
    for glyph in placed:
        extents = ctx.hb_font.get_glyph_extents(glyph.codepoint)
        if extents is None or not extents.width or not extents.height:
            continue  # a space, or a glyph with no outline — it inks nothing to bound
        left = glyph.x + extents.x_bearing
        top = glyph.y + extents.y_bearing
        corner = (
            min(left, left + extents.width),
            min(top, top + extents.height),
            max(left, left + extents.width),
            max(top, top + extents.height),
        )
        box = (
            corner
            if box is None
            else (
                min(box[0], corner[0]),
                min(box[1], corner[1]),
                max(box[2], corner[2]),
                max(box[3], corner[3]),
            )
        )

    if box is None:  # nothing inked (e.g. a run of spaces)
        return TextExtent(advance, 0.0, 0.0, 0.0, 0.0, 0.0)
    # Font units are y-up; the module's space is y-down, so the box flips about the baseline.
    return TextExtent(
        advance, box[0] * scale, -box[3] * scale, box[2] * scale, -box[1] * scale, 0.0
    )


def _cluster_spans(clusters: Sequence[int], text_length: int) -> dict[int, tuple[int, int]]:
    """Each cluster value → the ``[start, end)`` character span it covers.

    Harfbuzz numbers a cluster by the *first* character it covers, so a cluster's span runs to the
    next cluster boundary — which is how a ligature reports the two or three characters it swallowed
    and how a combining mark is seen to belong to its base. Boundaries are sorted rather than read
    in buffer order because an RTL run reports them descending.
    """
    starts = sorted(set(clusters))
    ends = [*starts[1:], text_length]
    return {start: (start, end) for start, end in zip(starts, ends, strict=True)}


def shape_clusters(
    text: str,
    font: ResolvedFont,
    *,
    font_size_mm: float,
    direction: Direction = "auto",
    letter_spacing_mm: float = 0.0,
) -> list[ShapedCluster]:
    """Shape ``text`` as **one run** and return it split into placeable clusters (Phase-5 T8).

    For a caller that must position glyphs individually — text laid along the §5.7 arc — and cannot
    use :func:`shape_text`'s single path. The run is handed to harfbuzz *whole*, exactly as
    :func:`shape_text` hands it, so kerning between neighbours and every cross-glyph ligature are
    already resolved before the split; only the drawing is per cluster. Shaping the characters
    separately instead would print a visibly different line: measured on the seeded Roboto,
    ``AVATAR Wave`` runs 4.2 mm long at 20 mm and ``waffle`` loses its ``ffl`` ligature entirely.

    Returned in **visual** order (the order the pen walked), which for an RTL run is the reverse of
    the character order — so a caller can advance along a path without knowing the direction. The
    advances sum back to the run's own: ``sum(advance_mm) - letter_spacing_mm ==
    shape_text(...).extent.advance_mm``, exactly, since both walk the same pen.
    """
    if not text:
        return []
    ctx = _load_shaping_font(font)
    scale = font_size_mm / ctx.upem
    spacing_units = _spacing_units(letter_spacing_mm, ctx.upem, font_size_mm)
    placed = _shape_runs(text, ctx, direction, spacing_units)
    if not placed:
        return []

    spans = _cluster_spans([glyph.cluster for glyph in placed], len(text))
    clusters: list[ShapedCluster] = []
    for group in _group_by_cluster(placed):
        # Each cluster is drawn from its own pen start, so its path is independent of where it sits
        # in the run — the caller supplies the position when it places the cluster on the arc.
        origin_x = group[0].pen_x
        svg_pen = SVGPathPen(ctx.glyph_set)
        area_pen = AreaPen(ctx.glyph_set)
        for glyph in group:
            transform = _glyph_transform(glyph, scale, origin_x)
            glyph.glyph.draw(TransformPen(svg_pen, transform))
            glyph.glyph.draw(TransformPen(area_pen, transform))
        start, end = spans[group[0].cluster]
        clusters.append(
            ShapedCluster(
                path_d=svg_pen.getCommands(),
                advance_mm=sum(glyph.advance for glyph in group) * scale,
                area_mm2=abs(area_pen.value),
                text=text[start:end],
            )
        )
    return clusters


def _group_by_cluster(placed: Sequence[_PlacedGlyph]) -> list[list[_PlacedGlyph]]:
    """Consecutive glyphs sharing a cluster value — a ligature's glyph, or a base and its marks."""
    groups: list[list[_PlacedGlyph]] = []
    for glyph in placed:
        if groups and groups[-1][0].cluster == glyph.cluster:
            groups[-1].append(glyph)
        else:
            groups.append([glyph])
    return groups


def text_extent(
    text: str,
    font: ResolvedFont,
    *,
    font_size_mm: float,
    direction: Direction = "auto",
    letter_spacing_mm: float = 0.0,
) -> TextExtent:
    """Return only the exact extent of ``text`` — the metrics-only entry point (§5.8-5).

    The single shaping path (via :func:`shape_text`) the later Q6 min-size validation and Q4
    area-based pricing call, so the editor gate and the server never disagree on a run's metrics.
    """
    return shape_text(
        text,
        font,
        font_size_mm=font_size_mm,
        direction=direction,
        letter_spacing_mm=letter_spacing_mm,
    ).extent


def unsupported_characters(
    text: str,
    font: ResolvedFont,
    *,
    direction: Direction = "auto",
) -> tuple[str, ...]:
    """The characters ``font`` cannot draw — §7 item 3's "unsupported by the chosen font".

    Returned distinct, in **source order**, so a caller can name them back to the customer rather
    than reporting a generic failure: "ﬁ and ﬂ" is actionable where "this name cannot be printed" is
    not (Phase-6 T3).

    **The shaped run's ``.notdef`` glyphs, not a cmap lookup.** A cmap says which characters the
    font maps; it does not say what the shaper does with them. A character can map and still emerge
    as ``.notdef`` once required marks or a mandatory ligature are applied, and — the case that
    matters here — a *ligature* covers several characters at once, so only harfbuzz's clusters can
    say which of them a missing glyph swallowed. Asking the shaper asks the tier that will actually
    draw the text, which is the same principle :mod:`app.services.design_metrics` applies to extent.

    Glyph id 0 is ``.notdef`` by the OpenType specification — the one glyph index whose meaning is
    fixed across every font, which is why this needs no per-font configuration.
    """
    if not text:
        return ()
    ctx = _load_shaping_font(font)
    # Placed rather than raw buffers: a mixed line is several runs, and a glyph's cluster only
    # indexes the original string once `_shape_runs` has offset it back onto it.
    placed = _shape_runs(text, ctx, direction, 0.0)
    if not placed:
        return ()

    spans = _cluster_spans([glyph.cluster for glyph in placed], len(text))
    # Collected per *character* rather than per cluster: a two-character cluster that fails is two
    # characters the customer has to change, and reporting the joined pair would read as a single
    # exotic symbol they cannot find on a keyboard.
    missing: list[str] = []
    for glyph in placed:
        if glyph.codepoint != 0:
            continue
        start, end = spans[glyph.cluster]
        for char in text[start:end]:
            if char not in missing:
                missing.append(char)
    # Source order, not buffer order: an RTL run reports its clusters descending, and a list of
    # characters the customer must find in their own name should read the way they typed it.
    return tuple(sorted(missing, key=text.index))
