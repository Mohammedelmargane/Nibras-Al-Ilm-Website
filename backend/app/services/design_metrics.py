"""Exact design measurement — the validator's metrics seam (SPEC §13.1, §5.8-5, §5.4, §4).

One module owns *"how big is this object, exactly, and how much ink does it lay down"*, and both
the Rule-3 validator and the §4 pricing engine ask it. §13.1 is explicit that the print-area check
must **re-measure the shaped text with harfbuzz metrics** rather than trust a client-supplied width
— Fabric's own bounding box is wrong for Arabic ligatures (§5.8 item 5), so an honest client can
report a box that does not match what prints.

**It measures by building the scene, not by re-deriving one.** :func:`measure_design` runs the
production renderer's :func:`~app.services.render.scene.build_scene` and reads the result. The
alternative — computing per-object extents on top of
:func:`~app.services.render.shaping.text_extent` — would mean a *second* layout implementation
(wrapping, alignment, multi-line stacking) living beside the renderer's and free to drift from it.
Measuring through the renderer means the validator
checks **the geometry that will actually be printed**, which is the strongest reading of §13.1, and
it makes validator/renderer agreement structural rather than a list somebody has to maintain.

This module is the seam that keeps that dependency one-directional: the validator imports *this*,
never the render stack, so "what is allowed" and "how it is drawn" stay separable.

**Cost** (measured, Cairo, a two-line Arabic + Latin design, warm process): ~17 ms per call, against
~5 ms for a metrics-only path — the difference buys exact wrapping, alignment and placement. The
first call for a font costs ~240 ms while its sfnt is parsed, then
:data:`~app.services.render.shaping._FONT_CACHE` holds it for the process. Quote requests are
debounced client-side and rate-limited, so this is an acceptable price for measuring rather than
estimating; the numbers are recorded here so a future profiling decision starts from evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path

from app.models.configurator import DesignFont
from app.services.render.fonts import FontResolutionError, ResolvedFont, resolve_design_font
from app.services.render.scene import Scene, SceneError, build_scene


class DesignMeasurementError(Exception):
    """A design could not be measured, so it must not be accepted (§13.1)."""


class FontUnavailable(DesignMeasurementError):
    """A ``DesignFont`` row exists but its verified server binary could not be resolved.

    Distinct from "no such font": the family is in the catalogue, but this server cannot shape it,
    which means it cannot be manufactured here either. Refusing at validation surfaces that before
    the customer pays rather than when the shop tries to render the production files.
    """


class DesignUnmeasurable(DesignMeasurementError):
    """The renderer refused the design, so its true extent is unknown.

    Carries the underlying :class:`~app.services.render.scene.SceneError` message for the log; the
    caller maps it to a machine code. Reaching this means the validator's explicit rules missed
    something the renderer rejects — which is exactly the accept-but-unbuildable gap this seam
    exists to make impossible.
    """


@dataclass(frozen=True)
class ObjectBounds:
    """One design object's inked extent in absolute print-area millimetres (y-down)."""

    object_index: int
    min_x_mm: float
    min_y_mm: float
    max_x_mm: float
    max_y_mm: float


@dataclass(frozen=True)
class DesignMetrics:
    """What the validator and the pricing engine need from a measured design.

    ``bounds`` holds one entry per **inked** object — an object that draws nothing (an empty or
    whitespace-only text run) contributes no geometry and so cannot be out of bounds.
    ``inked_area_mm2`` is the §4 ``printed_area_cost`` input: the filled outline area, with glyph
    counters and path holes subtracted by winding, not the area of the bounding boxes.
    """

    bounds: tuple[ObjectBounds, ...]
    inked_area_mm2: float


def resolve_fonts(
    rows: list[DesignFont],
    *,
    fonts_dir: str | Path | None = None,
) -> dict[str, ResolvedFont]:
    """Resolve ``DesignFont`` rows to their verified server binaries (§5.8-6).

    Raises :class:`FontUnavailable` if any row has no recorded hash or its binary is missing or
    does not match — the same verification the production renderer performs, applied a step
    earlier so the two tiers cannot disagree about which fonts are usable.
    """
    resolved: dict[str, ResolvedFont] = {}
    for row in rows:
        try:
            resolved[row.family_name] = resolve_design_font(row, fonts_dir=fonts_dir)
        except FontResolutionError as exc:
            raise FontUnavailable(str(exc)) from exc
    return resolved


def measure_design(
    canvas_json: dict,
    *,
    width_mm: float,
    height_mm: float,
    fonts: dict[str, ResolvedFont],
    clip_art: dict[int, str] | None = None,
) -> DesignMetrics:
    """Measure a design exactly, by reconstructing the geometry that would be printed.

    ``clip_art`` maps a ``ClipArt`` row id to its normalised path ``d`` (Phase-5 T4) — resolved by
    the caller and passed straight through, so a mark is measured from *the library's* geometry
    rather than from whatever the client's object claimed (Rule 3).

    Raises :class:`DesignUnmeasurable` if the renderer cannot build the design.
    """
    try:
        scene = build_scene(
            canvas_json,
            width_mm=width_mm,
            height_mm=height_mm,
            fonts=fonts,
            clip_art=clip_art,
        )
    except SceneError as exc:
        raise DesignUnmeasurable(str(exc)) from exc
    return _metrics_of(scene)


def _metrics_of(scene: Scene) -> DesignMetrics:
    """Reduce a built scene to per-object bounds + total inked area.

    Paths are grouped by ``object_index`` because a multi-line text object emits one path per line;
    the validator cares whether the *object* fits the platen, not each line separately.
    """
    boxes: dict[int, tuple[float, float, float, float]] = {}
    area = 0.0
    for path in scene.paths:
        area += abs(path.area_mm2)
        box = _path_bounds(path.path_d)
        if box is None:  # a path that draws nothing has no extent to check
            continue
        current = boxes.get(path.object_index)
        boxes[path.object_index] = box if current is None else _union(current, box)

    return DesignMetrics(
        bounds=tuple(
            ObjectBounds(
                object_index=index,
                min_x_mm=box[0],
                min_y_mm=box[1],
                max_x_mm=box[2],
                max_y_mm=box[3],
            )
            for index, box in sorted(boxes.items())
        ),
        inked_area_mm2=area,
    )


def _path_bounds(path_d: str) -> tuple[float, float, float, float] | None:
    """The tight bounds of an emitted path, via a real SVG path parser.

    CONVENTIONS §7: glyph outlines contain ``V``/``H`` commands with a single operand, so scraping
    numbers out of the ``d`` string and assuming they alternate x, y silently mis-measures them.
    """
    pen = BoundsPen(glyphSet=None)
    parse_path(path_d, pen)
    return pen.bounds


def _union(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> tuple[float, float, float, float]:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
