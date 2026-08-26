"""Text-stroke geometry — a stroke as closed cut contours (SPEC §5.7, §6, Phase-5 T6, Rule 1).

A cutter cannot interpret a ``stroke`` attribute (§6), so a customer's decorative text stroke must
become **closed filled geometry** in its own colour layer. The shape chosen (with the product owner)
is a **shadow silhouette**: the glyph outline *dilated* outward by the stroke's half-width, cut as a
solid piece in the stroke colour and layered *under* the fill glyphs, so only the border shows. That
is how outlined vinyl lettering is physically produced, and — unlike a true two-sided stroke ring —
it is computable **exactly with no boolean-clipping dependency**, which the render stack does not
carry.

**How the dilation is built without a clipper.** The Minkowski sum of a filled region with a disc of
radius *r* is the union of three families of shapes:

1. the original contours,
2. one rectangle per boundary edge, extruded *outward from the solid* by *r* (the sweep of the pen
   along the edge),
3. one polygonal disc of radius *r* per vertex (the round join filling the gaps between rectangles).

Emitted as a single path under the **nonzero** fill rule, the union falls out for free: every helper
shape (2 and 3) is positively wound and sits only in regions the base leaves empty (outside an outer
contour, inside a hole), so helpers can only *add* filled area — never cancel it into a false hole.
Holes are preserved (an "o" keeps a shrunken counter, so the stroke reads as an outline, not a blob)
contours are re-oriented by even/odd nesting depth (outer positive, hole negative) before emission,
and each edge is extruded toward the empty side, detected per-edge by a point-in-polygon probe.

Coordinates are the caller's — this is pure geometry on an SVG ``d`` string, in whatever units it is
already in (mm, in this pipeline), returned in the same space for the caller to place.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from fontTools.svgLib import parse_path

# Curves are flattened to polylines: the shadow layer is a solid under the exact fill glyph, so a
# polygonal approximation of its *outline* is invisible at print sizes. 8 steps a segment is ample.
_CURVE_STEPS = 8
# A round join is approximated by a regular polygon; 12 sides is smooth enough for a weeded edge.
_JOIN_SIDES = 12

Point = tuple[float, float]


@dataclass(frozen=True)
class StrokeGeometry:
    """A dilated outline plus the source perimeter (the §4 stroke-area input, Phase-5 T6).

    ``path_d`` is the closed silhouette in the caller's coordinate space; ``source_perimeter_mm`` is
    the total length of the original outline, from which the caller prices the stroke band as
    ``perimeter × stroke_width`` — clean and without double-counting the glyph interior the fill
    layer already covers.
    """

    path_d: str
    source_perimeter_mm: float


def stroke_outline(path_d: str, radius_mm: float) -> StrokeGeometry:
    """Dilate a filled ``path_d`` outward by ``radius_mm`` into a closed silhouette (Phase-5 T6).

    ``radius_mm`` is the stroke's **half**-width (Fabric centres a stroke on the outline, so the
    visible border is half the stroke width). A non-positive radius, or a path with no drawable
    contour, returns the input unchanged with its measured perimeter.
    """
    contours = [c for c in (_dedup(c) for c in _flatten(path_d)) if len(c) >= 2]
    perimeter = sum(_perimeter(c) for c in contours)
    if not contours or radius_mm <= 0:
        return StrokeGeometry(path_d, perimeter)

    subpaths: list[str] = []
    depths = [
        sum(1 for j, other in enumerate(contours) if j != i and _point_in_poly(c[0], other))
        for i, c in enumerate(contours)
    ]
    for contour, depth in zip(contours, depths, strict=True):
        is_outer = depth % 2 == 0
        # Canonical winding so the base is unambiguous under nonzero: outer positive, hole negative.
        poly = contour if (_signed_area(contour) > 0) == is_outer else list(reversed(contour))
        subpaths.append(_poly_to_d(poly))
        subpaths.extend(_edge_rectangles(poly, radius_mm, is_outer=is_outer))
        subpaths.extend(_poly_to_d(_disc(vertex, radius_mm)) for vertex in poly)

    return StrokeGeometry(" ".join(subpaths), perimeter)


def _edge_rectangles(poly: list[Point], radius_mm: float, *, is_outer: bool) -> list[str]:
    """One outward-extruded rectangle per edge — the pen sweeping along the boundary."""
    rects: list[str] = []
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        ex, ey = bx - ax, by - ay
        length = math.hypot(ex, ey)
        if length < 1e-9:
            continue
        # Unit perpendicular, then the sign that points *away from the solid*: away from an outer
        # contour's interior, into a hole's interior. Found by probing just off the edge midpoint.
        nx, ny = -ey / length, ex / length
        probe = (ax + bx) / 2 + nx * length * 1e-3, (ay + by) / 2 + ny * length * 1e-3
        toward_interior = _point_in_poly(probe, poly)
        outward = toward_interior != is_outer  # hole: outward == toward its interior
        ox, oy = (nx * radius_mm, ny * radius_mm) if outward else (-nx * radius_mm, -ny * radius_mm)
        rects.append(
            _poly_to_d(_as_positive([(ax, ay), (bx, by), (bx + ox, by + oy), (ax + ox, ay + oy)]))
        )
    return rects


# --- Flattening (curves → polylines) ------------------------------------------------------------


class _FlattenPen:
    """A fontTools pen recording each contour as a flattened point list (curves subdivided)."""

    def __init__(self, steps: int) -> None:
        self._steps = steps
        self.contours: list[list[Point]] = []
        self._current: list[Point] | None = None

    def moveTo(self, pt: Point) -> None:  # noqa: N802 (fontTools pen protocol)
        self._finish()
        self._current = [(pt[0], pt[1])]

    def lineTo(self, pt: Point) -> None:  # noqa: N802
        if self._current is not None:
            self._current.append((pt[0], pt[1]))

    def curveTo(self, *points: Point) -> None:  # noqa: N802
        if self._current is None or not points:
            return
        p0 = self._current[-1]
        if len(points) == 3:  # cubic — the form SVGPathPen emits
            self._current.extend(_flatten_cubic(p0, points[0], points[1], points[2], self._steps))
        else:  # defensive: treat any other arity as straight segments
            self._current.extend((p[0], p[1]) for p in points)

    def qCurveTo(self, *points: Point | None) -> None:  # noqa: N802
        if self._current is None or not points or points[-1] is None:
            return
        cur = self._current[-1]
        offs = list(points[:-1])
        end = points[-1]
        for i, ctrl in enumerate(offs):
            # TrueType implied on-curve points: the midpoint between consecutive off-curve controls.
            target = (
                end
                if i == len(offs) - 1
                else (
                    (ctrl[0] + offs[i + 1][0]) / 2,
                    (ctrl[1] + offs[i + 1][1]) / 2,
                )
            )
            self._current.extend(_flatten_quad(cur, ctrl, target, self._steps))
            cur = target

    def closePath(self) -> None:  # noqa: N802
        self._finish()

    def endPath(self) -> None:  # noqa: N802
        self._finish()

    def _finish(self) -> None:
        if self._current is not None and len(self._current) >= 2:
            self.contours.append(self._current)
        self._current = None


def _flatten(path_d: str) -> list[list[Point]]:
    pen = _FlattenPen(_CURVE_STEPS)
    parse_path(path_d, pen)
    return pen.contours


def _flatten_cubic(p0: Point, p1: Point, p2: Point, p3: Point, steps: int) -> list[Point]:
    out: list[Point] = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append(
            (
                a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1],
            )
        )
    return out


def _flatten_quad(p0: Point, p1: Point, p2: Point, steps: int) -> list[Point]:
    out: list[Point] = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        a, b, c = u * u, 2 * u * t, t * t
        out.append((a * p0[0] + b * p1[0] + c * p2[0], a * p0[1] + b * p1[1] + c * p2[1]))
    return out


# --- Polygon helpers ----------------------------------------------------------------------------


def _dedup(poly: list[Point]) -> list[Point]:
    """Drop consecutive duplicate points (incl. an explicit closing point equal to the start)."""
    out: list[Point] = []
    for pt in poly:
        if not out or abs(pt[0] - out[-1][0]) > 1e-9 or abs(pt[1] - out[-1][1]) > 1e-9:
            out.append(pt)
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) < 1e-9 and abs(out[0][1] - out[-1][1]) < 1e-9:
        out.pop()
    return out


def _perimeter(poly: list[Point]) -> float:
    n = len(poly)
    return sum(math.dist(poly[i], poly[(i + 1) % n]) for i in range(n)) if n >= 2 else 0.0


def _signed_area(poly: list[Point]) -> float:
    n = len(poly)
    return (
        sum(poly[i][0] * poly[(i + 1) % n][1] - poly[(i + 1) % n][0] * poly[i][1] for i in range(n))
        / 2
    )


def _as_positive(poly: list[Point]) -> list[Point]:
    """Force positive winding so a helper shape always *adds* area under nonzero (never cancels)."""
    return poly if _signed_area(poly) > 0 else list(reversed(poly))


def _point_in_poly(pt: Point, poly: list[Point]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _disc(center: Point, radius: float, sides: int = _JOIN_SIDES) -> list[Point]:
    cx, cy = center
    return [
        (
            cx + radius * math.cos(2 * math.pi * k / sides),
            cy + radius * math.sin(2 * math.pi * k / sides),
        )
        for k in range(sides)
    ]


def _poly_to_d(poly: list[Point]) -> str:
    head = f"M {_fmt(poly[0][0])} {_fmt(poly[0][1])}"
    rest = " ".join(f"L {_fmt(x)} {_fmt(y)}" for x, y in poly[1:])
    return f"{head} {rest} Z" if rest else f"{head} Z"


def _fmt(value: float) -> str:
    return f"{value:.6g}"
