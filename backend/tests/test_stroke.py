"""Stroke dilation geometry (SPEC §5.7 / §6, Phase-5 T6).

DB-free unit tests for :mod:`app.services.render.stroke`, the module that turns a customer's
decorative stroke into the **closed contours** a cutter can actually follow (§6 — a ``stroke``
attribute is meaningless to a cutting plotter). Every claim is asserted by **re-parsing the emitted
``d`` string** through a ``BoundsPen`` or by sampling the winding number, never by eye — the same
rule the rest of the production pipeline's tests follow.

The shape under test is a *shadow silhouette*: the outline dilated outward by the stroke's
half-width, cut as a solid in the stroke colour and layered under the fill glyphs so only the border
shows. So the properties that matter are: it is closed, it grew outward by exactly the radius, it
never shrinks below the original, and a counter (the hole in an "o") survives rather than fills in.
"""

from __future__ import annotations

import math

import pytest
from app.services.render.stroke import StrokeGeometry, stroke_outline
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path

# A 40 mm square at the origin — every extent assertion is then exact arithmetic, not a tolerance.
SQUARE = "M0 0H40V40H0Z"
SQUARE_SIDE = 40.0
# The same square with a 20 mm square counter punched out of its middle (opposite winding), the
# topological shape of an "o" or a "D".
RING = "M0 0H40V40H0Z M10 10V30H30V10Z"


def _bounds(path_d: str) -> tuple[float, float, float, float]:
    """(xMin, yMin, xMax, yMax) of a ``d`` string, read back through fontTools."""
    pen = BoundsPen(glyphSet=None)
    parse_path(path_d, pen)
    assert pen.bounds is not None, "path drew nothing"
    return pen.bounds


def _subpaths(path_d: str) -> list[str]:
    """Split a multi-contour ``d`` string into its individual ``M …`` subpaths."""
    chunks = [chunk.strip() for chunk in path_d.split("M") if chunk.strip()]
    return [f"M{chunk}" for chunk in chunks]


def _winding(point: tuple[float, float], path_d: str) -> int:
    """The nonzero winding number of ``path_d`` about ``point`` — how a renderer decides "filled".

    Counts signed crossings of a ray cast in +x. Non-zero means the point is inside the filled
    region; zero means it is a hole (or outside). This is what actually decides whether the "o"'s
    counter survives, so the hole test asserts on it rather than on extents.
    """
    x, y = point
    winding = 0
    for subpath in _subpaths(path_d):
        poly = _polygon(subpath)
        for i in range(len(poly)):
            (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % len(poly)]
            if y0 == y1:
                continue
            if min(y0, y1) <= y < max(y0, y1):
                crossing_x = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
                if crossing_x > x:
                    winding += 1 if y1 > y0 else -1
    return winding


def _polygon(path_d: str) -> list[tuple[float, float]]:
    """A single flattened subpath as a point list (the module emits polylines, so this is exact)."""
    pen = _PointPen()
    parse_path(path_d, pen)
    return pen.points


class _PointPen:
    """Collects every on-curve point a path visits (fontTools pen protocol)."""

    def __init__(self) -> None:
        self.points: list[tuple[float, float]] = []

    def moveTo(self, pt: tuple[float, float]) -> None:  # noqa: N802
        self.points.append((pt[0], pt[1]))

    def lineTo(self, pt: tuple[float, float]) -> None:  # noqa: N802
        self.points.append((pt[0], pt[1]))

    def curveTo(self, *points: tuple[float, float]) -> None:  # noqa: N802
        self.points.extend((p[0], p[1]) for p in points)

    def qCurveTo(self, *points: tuple[float, float] | None) -> None:  # noqa: N802
        self.points.extend((p[0], p[1]) for p in points if p is not None)

    def closePath(self) -> None:  # noqa: N802
        pass

    def endPath(self) -> None:  # noqa: N802
        pass


# --- The core property: it grows outward by exactly the radius ----------------------------------


def test_a_dilated_square_grows_by_the_radius_on_every_side() -> None:
    """The silhouette of a 40 mm square stroked 6 mm wide is a 46 mm square (3 mm each side).

    ``radius`` is the stroke's **half**-width because Fabric centres a stroke on the outline, so a
    6 mm stroke puts 3 mm outside the glyph — which is the part that shows as a border.
    """
    geometry = stroke_outline(SQUARE, 3.0)
    x_min, y_min, x_max, y_max = _bounds(geometry.path_d)

    assert x_min == pytest.approx(-3.0, abs=0.01)
    assert y_min == pytest.approx(-3.0, abs=0.01)
    assert x_max == pytest.approx(SQUARE_SIDE + 3.0, abs=0.01)
    assert y_max == pytest.approx(SQUARE_SIDE + 3.0, abs=0.01)


def test_the_silhouette_always_contains_the_original() -> None:
    """It is a *shadow* under the fill, not a ring: the fill glyph must sit entirely on top of it.

    If the dilation ever shrank below the original outline the fill would overhang its border and
    the weeded piece would not line up on the press.
    """
    geometry = stroke_outline(SQUARE, 2.0)
    for corner in [(1.0, 1.0), (39.0, 1.0), (39.0, 39.0), (1.0, 39.0), (20.0, 20.0)]:
        assert _winding(corner, geometry.path_d) != 0, f"{corner} fell outside the silhouette"


def test_every_emitted_contour_is_closed() -> None:
    """§6: a cutter needs closed outlines. Every subpath ends in ``Z``, with no open polyline."""
    geometry = stroke_outline(RING, 2.0)
    subpaths = _subpaths(geometry.path_d)

    assert subpaths, "the dilation emitted nothing"
    for subpath in subpaths:
        assert subpath.rstrip().endswith("Z"), f"open contour: {subpath[:60]}…"


# --- Holes survive, so a stroke reads as an outline rather than a blob --------------------------


def test_a_counter_survives_dilation_rather_than_filling_in() -> None:
    """The "o" test: dilating a ring must leave a (shrunken) hole, not a solid slab.

    The 20 mm counter dilated by 4 mm shrinks to 12 mm but must stay empty — its centre unfilled and
    a point just inside the old counter edge now filled. Without the per-contour re-orientation and
    the per-edge outward probe this is exactly where the geometry collapses.
    """
    geometry = stroke_outline(RING, 4.0)

    # Dead centre of the counter: still a hole.
    assert _winding((20.0, 20.0), geometry.path_d) == 0
    # Just inside the old counter boundary: the dilation has eaten into it, so now filled.
    assert _winding((12.0, 20.0), geometry.path_d) != 0
    # The ring body itself, and the newly grown outer border.
    assert _winding((5.0, 20.0), geometry.path_d) != 0
    assert _winding((-2.0, 20.0), geometry.path_d) != 0


def test_a_ring_keeps_its_outer_growth_while_the_hole_closes_in() -> None:
    """Both edges move *away from the vinyl*: the outer boundary out, the counter's boundary in."""
    geometry = stroke_outline(RING, 4.0)
    x_min, y_min, x_max, y_max = _bounds(geometry.path_d)

    assert (x_min, y_min) == pytest.approx((-4.0, -4.0), abs=0.01)
    assert (x_max, y_max) == pytest.approx((44.0, 44.0), abs=0.01)


# --- Degenerate input is returned unchanged rather than raising ---------------------------------


def test_a_non_positive_radius_returns_the_input_untouched() -> None:
    """A zero-width stroke draws nothing, so there is nothing to dilate — and no exception."""
    for radius in (0.0, -1.0):
        geometry = stroke_outline(SQUARE, radius)
        assert geometry.path_d == SQUARE


def test_a_path_with_no_drawable_contour_returns_the_input_untouched() -> None:
    """An empty or degenerate ``d`` must not raise: the renderer calls this on every stroked."""
    assert stroke_outline("", 3.0) == StrokeGeometry("", 0.0)
    assert stroke_outline("M10 10", 3.0).path_d == "M10 10"


# --- The perimeter, which is what prices the stroke band ----------------------------------------


def test_the_reported_perimeter_is_the_source_outlines_length() -> None:
    """``source_perimeter_mm`` × stroke width is the §4 area of the band the stroke adds.

    Measuring the *source* perimeter (not the dilated one) keeps the stroke's priced area from
    double-counting the glyph interior the fill layer already covers.
    """
    assert stroke_outline(SQUARE, 3.0).source_perimeter_mm == pytest.approx(4 * SQUARE_SIDE)
    # The ring's two contours both count: the 40 mm outer square plus the 20 mm counter.
    assert stroke_outline(RING, 3.0).source_perimeter_mm == pytest.approx(4 * 40.0 + 4 * 20.0)


def test_the_perimeter_is_reported_even_when_nothing_is_dilated() -> None:
    """A zero radius still measures — the caller prices from this whatever the geometry does."""
    assert stroke_outline(SQUARE, 0.0).source_perimeter_mm == pytest.approx(4 * SQUARE_SIDE)


def test_curves_are_flattened_before_dilation() -> None:
    """Glyph outlines are cubics; the dilation works on polylines, so curves must be subdivided.

    A circle of radius 20 dilated by 5 becomes a circle of radius 25. The flattened polygon is
    slightly inside the true curve, so the assertion carries a tolerance rather than pretending
    the approximation is exact.
    """
    # A circle of radius 20 centred at (20, 20), as four cubic arcs.
    k = 20.0 * 0.5522847498
    circle = (
        f"M20 0 C{20 + k} 0 40 {20 - k} 40 20 C40 {20 + k} {20 + k} 40 20 40 "
        f"C{20 - k} 40 0 {20 + k} 0 20 C0 {20 - k} {20 - k} 0 20 0 Z"
    )
    geometry = stroke_outline(circle, 5.0)
    x_min, y_min, x_max, y_max = _bounds(geometry.path_d)

    assert x_min == pytest.approx(-5.0, abs=0.3)
    assert y_min == pytest.approx(-5.0, abs=0.3)
    assert x_max == pytest.approx(45.0, abs=0.3)
    assert y_max == pytest.approx(45.0, abs=0.3)
    assert geometry.source_perimeter_mm == pytest.approx(2 * math.pi * 20.0, rel=0.02)
