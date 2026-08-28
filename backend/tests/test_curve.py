"""The §5.7 text arc (Phase-5 T7) — pure geometry, no fonts, no DB.

The claims under test are the ones every other tier leans on: ``s`` really is an arc length (so the
editor and the server step through a run the same way), the tangent angle really is the direction of
travel (so a grapheme rotated by it sits *on* the curve), the closed-form bbox really is the box (so
the frontend's cubic approximation can be checked against it), and ``curvature = 0`` really is *no
arc* rather than a very flat one — the last being what keeps straight text on its original,
byte-identical path.
"""

from __future__ import annotations

from math import atan2, hypot, isclose, pi

import pytest
from app.core.fabric import MAX_CURVATURE, curvature
from app.services.render.curve import MAX_SWEEP_RAD, arc_for

WIDTH_MM = 200.0


def test_zero_curvature_has_no_arc() -> None:
    """Straight is the absence of an arc, not a large radius — the straight branch stays live."""
    assert arc_for(WIDTH_MM, 0) is None
    assert arc_for(WIDTH_MM, 0.0) is None


def test_a_zero_width_box_has_no_arc() -> None:
    assert arc_for(0.0, 50) is None
    assert arc_for(-10.0, 50) is None


@pytest.mark.parametrize("curve", [5, 25, 50, 100, -5, -25, -50, -100])
def test_the_arc_length_is_the_box_width(curve: float) -> None:
    """`s` is a true arc length: walking it in small steps covers the box width, not the chord."""
    arc = arc_for(WIDTH_MM, curve)
    assert arc is not None
    assert arc.length_mm == WIDTH_MM

    steps = 2000
    walked = 0.0
    previous = arc.point_at(0.0)[:2]
    for i in range(1, steps + 1):
        point = arc.point_at(WIDTH_MM * i / steps)[:2]
        walked += hypot(point[0] - previous[0], point[1] - previous[1])
        previous = point
    # A polyline under-measures a curve; 2000 chords over a half turn is well inside a hair of it.
    assert isclose(walked, WIDTH_MM, rel_tol=1e-6)


@pytest.mark.parametrize("curve", [10, 60, 100, -10, -60, -100])
def test_the_tangent_angle_is_the_direction_of_travel(curve: float) -> None:
    """A grapheme rotated by `angle` sits on the curve — the whole reason the angle is returned."""
    arc = arc_for(WIDTH_MM, curve)
    assert arc is not None
    delta = 0.01
    for fraction in (0.1, 0.35, 0.5, 0.8, 0.95):
        distance = WIDTH_MM * fraction
        angle = arc.point_at(distance)[2]
        x0, y0, _ = arc.point_at(distance - delta)
        x1, y1, _ = arc.point_at(distance + delta)
        # A circle's chord about a midpoint is exactly parallel to the tangent there, so this is
        # an equality up to float noise rather than a finite-difference approximation.
        assert isclose(atan2(y1 - y0, x1 - x0), angle, abs_tol=1e-12)


@pytest.mark.parametrize("curve", [15, 100, -15, -100])
def test_the_arc_is_symmetric_about_its_apex(curve: float) -> None:
    """The apex is the origin and the ends mirror it — what `apex_in` centring assumes."""
    arc = arc_for(WIDTH_MM, curve)
    assert arc is not None
    start_x, start_y, _ = arc.point_at(0.0)
    end_x, end_y, _ = arc.point_at(WIDTH_MM)
    mid_x, mid_y, mid_angle = arc.point_at(WIDTH_MM / 2)

    assert isclose(mid_x, 0.0, abs_tol=1e-9)
    assert isclose(mid_y, 0.0, abs_tol=1e-9)
    assert isclose(mid_angle, 0.0, abs_tol=1e-9)  # horizontal at the apex
    assert isclose(start_x, -end_x, abs_tol=1e-9)
    assert isclose(start_y, end_y, abs_tol=1e-9)
    assert start_x < 0 < end_x  # the run always travels left to right


def test_positive_curvature_arcs_upward_and_negative_downward() -> None:
    """The sign convention the slider depends on, in the y-down canvas space of §5.4."""
    up = arc_for(WIDTH_MM, 50)
    down = arc_for(WIDTH_MM, -50)
    assert up is not None and down is not None
    # y is down, and the apex is the origin: an arch puts its ends *below* the apex.
    assert up.point_at(0.0)[1] > 0  # ∩ — the run rises to the middle
    assert down.point_at(0.0)[1] < 0  # ∪ — the run dips to the middle


@pytest.mark.parametrize("curve", [8, 45, 100, -8, -45, -100])
def test_the_bbox_is_exact(curve: float) -> None:
    """The closed-form box matches a dense sampling — no flattening needed on either tier."""
    arc = arc_for(WIDTH_MM, curve)
    assert arc is not None
    points = [arc.point_at(WIDTH_MM * i / 4000) for i in range(4001)]
    min_x, min_y, max_x, max_y = arc.bbox
    assert isclose(min_x, min(p[0] for p in points), abs_tol=1e-9)
    assert isclose(max_x, max(p[0] for p in points), abs_tol=1e-9)
    assert isclose(min_y, min(p[1] for p in points), abs_tol=1e-9)
    assert isclose(max_y, max(p[1] for p in points), abs_tol=1e-9)


def test_a_full_curvature_is_a_half_turn() -> None:
    """±100 % is a semicircle: the end of the control's travel, where text would double back."""
    arc = arc_for(WIDTH_MM, MAX_CURVATURE)
    assert arc is not None
    assert isclose(arc.sweep_rad, MAX_SWEEP_RAD)
    assert isclose(arc.radius_mm, WIDTH_MM / pi)
    # A semicircle's chord is its diameter, and its height is the radius.
    start_x, start_y, _ = arc.point_at(0.0)
    end_x, _, _ = arc.point_at(WIDTH_MM)
    assert isclose(end_x - start_x, 2 * arc.radius_mm, abs_tol=1e-9)
    assert isclose(abs(start_y), arc.radius_mm, abs_tol=1e-9)


def test_the_apex_sits_at_the_box_centre_offset_by_half_the_arc() -> None:
    """Fabric centres a text path's *bounding box* on the object's box (`pathOffset`)."""
    arc = arc_for(WIDTH_MM, 100)
    assert arc is not None
    apex_x, apex_y = arc.apex_in(WIDTH_MM, 60.0)
    min_x, min_y, max_x, max_y = arc.bbox
    # The arc's box, placed at the apex, is centred on the object's box.
    assert isclose(apex_x + (min_x + max_x) / 2, WIDTH_MM / 2)
    assert isclose(apex_y + (min_y + max_y) / 2, 60.0 / 2)


def test_out_of_range_curvature_clamps_rather_than_refusing() -> None:
    """A stale or forged number reads as the nearest buildable arc, not as a rejection."""
    assert arc_for(WIDTH_MM, 500) == arc_for(WIDTH_MM, MAX_CURVATURE)
    assert arc_for(WIDTH_MM, -500) == arc_for(WIDTH_MM, -MAX_CURVATURE)


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({}, 0.0),
        ({"curvature": None}, 0.0),
        ({"curvature": "wobbly"}, 0.0),
        ({"curvature": True}, 0.0),  # bool is an int subclass; `true` is not "curve by 1"
        ({"curvature": float("nan")}, 0.0),
        ({"curvature": 40}, 40.0),
        ({"curvature": -40.5}, -40.5),
        ({"curvature": 1e9}, MAX_CURVATURE),
        ({"curvature": -1e9}, -MAX_CURVATURE),
    ],
)
def test_the_shared_reader_is_tolerant_and_clamped(payload: dict, expected: float) -> None:
    """Client canvas JSON is never trusted (Rule 3): both tiers read a curve through this."""
    assert curvature(payload) == expected


def test_the_frontend_twin_declares_the_same_range() -> None:
    """`frontend/lib/canvas/curve.ts` is the other half of this formula (§5.8-7, one utility).

    Read out of the source rather than duplicated as a literal, so the two cannot drift silently —
    the same parity discipline `app.core.arabic` and `lib/arabic.ts` keep.
    """
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2] / "frontend" / "lib" / "canvas" / "curve.ts"
    ).read_text(encoding="utf-8")
    assert f"export const MAX_CURVATURE = {MAX_CURVATURE:g};" in source
    assert "const MAX_SWEEP_RAD = Math.PI;" in source
    assert isclose(MAX_SWEEP_RAD, pi)
