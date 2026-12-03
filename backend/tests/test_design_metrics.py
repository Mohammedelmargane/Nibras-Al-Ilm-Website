"""Exact design measurement (SPEC §13.1, §5.8-5, §4 — Phase-5 T2).

DB-free unit tests for the seam the validator measures through. The claim under test is narrow and
important: these numbers are the *real* extent of the shaped design, not an estimate — so they are
checked against harfbuzz metrics computed independently here, and against the Phase-3 heuristic they
replaced, which is the whole reason §13.1 asks for harfbuzz.
"""

from __future__ import annotations

import pytest
from app.services import design_metrics
from app.services.render import fonts as render_fonts
from app.services.render.shaping import text_extent

CAIRO_SHA = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"
ROBOTO_SHA = "e899ddffc224cb5db4f6c31eb9e3f08adf691a02c0284d2ccad853cce619d138"

WIDTH_MM = 250.0
HEIGHT_MM = 1600.0
WHITE = "#ffffff"

# The Phase-3 conservative estimate this task removed (design_validation._ADVANCE_FACTOR etc.),
# kept here only so a test can show what it got wrong.
_OLD_ADVANCE_FACTOR = 0.7
_OLD_ARABIC_MARGIN = 1.3


@pytest.fixture(scope="module")
def fonts() -> dict[str, render_fonts.ResolvedFont]:
    return {
        "Cairo": render_fonts.resolve_font("Cairo", CAIRO_SHA),
        "Roboto": render_fonts.resolve_font("Roboto", ROBOTO_SHA),
    }


def _obj(**over: object) -> dict:
    obj: dict = {
        "type": "Textbox",
        "text": "Nibras",
        "fontFamily": "Roboto",
        "fontSize": 20,
        "fill": WHITE,
        "left": 0,
        "top": 0,
        "direction": "ltr",
        "textAlign": "left",
    }
    obj.update(over)
    return obj


def _measure(fonts: dict, *objects: dict) -> design_metrics.DesignMetrics:
    return design_metrics.measure_design(
        {"objects": list(objects)}, width_mm=WIDTH_MM, height_mm=HEIGHT_MM, fonts=fonts
    )


def test_measured_width_is_the_harfbuzz_extent(fonts: dict) -> None:
    """The measured box matches the shaper's own ink extent — no margin, no estimate."""
    text = "مبروك للخريجين"
    metrics = _measure(fonts, _obj(text=text, fontFamily="Cairo", direction="rtl", fontSize=40))

    (box,) = metrics.bounds
    expected = text_extent(text, fonts["Cairo"], font_size_mm=40, direction="rtl")
    assert box.max_x_mm - box.min_x_mm == pytest.approx(expected.ink_width_mm, abs=0.01)


def test_the_phase3_estimate_was_more_than_twice_the_truth(fonts: dict) -> None:
    """Why §13.1 insists on harfbuzz: a per-character estimate is very wrong for Arabic.

    Arabic letters join and form ligatures, so character count is a poor proxy for width. The old
    heuristic priced ``مبروك للخريجين`` at 14 × 40 × 0.7 × 1.3 ≈ 510 mm; it inks about 244 mm and
    fits a 250 mm platen with room to spare. Every design between those two numbers was refused for
    a reason that did not exist.
    """
    text = "مبروك للخريجين"
    metrics = _measure(fonts, _obj(text=text, fontFamily="Cairo", direction="rtl", fontSize=40))

    (box,) = metrics.bounds
    measured = box.max_x_mm - box.min_x_mm
    old_estimate = len(text) * 40 * _OLD_ADVANCE_FACTOR * _OLD_ARABIC_MARGIN

    assert measured < WIDTH_MM < old_estimate
    assert old_estimate > 2 * measured


def test_placement_is_reflected_in_absolute_bounds(fonts: dict) -> None:
    """Bounds are absolute print-area mm, so moving an object moves its box by exactly that much."""
    at_origin = _measure(fonts, _obj(left=0, top=0)).bounds[0]
    moved = _measure(fonts, _obj(left=30, top=50)).bounds[0]

    assert moved.min_x_mm - at_origin.min_x_mm == pytest.approx(30.0, abs=0.01)
    assert moved.min_y_mm - at_origin.min_y_mm == pytest.approx(50.0, abs=0.01)


def test_a_multi_line_object_is_measured_as_one_box(fonts: dict) -> None:
    """A text object emits one path per line; the validator asks whether the *object* fits."""
    one = _measure(fonts, _obj(text="Nibras"))
    two = _measure(fonts, _obj(text="Nibras\nAl-Ilm"))

    assert len(two.bounds) == 1  # one object, not one per line
    assert two.bounds[0].max_y_mm > one.bounds[0].max_y_mm  # the second line extends it downward


def test_area_is_inked_outline_not_bounding_box(fonts: dict) -> None:
    """The §4 coverage input is ink: glyph outlines with their counters subtracted by winding."""
    metrics = _measure(fonts, _obj(text="Nibras", fontSize=20))
    (box,) = metrics.bounds
    box_area = (box.max_x_mm - box.min_x_mm) * (box.max_y_mm - box.min_y_mm)

    assert 0 < metrics.inked_area_mm2 < box_area


def test_more_glyphs_ink_more_area(fonts: dict) -> None:
    assert (
        _measure(fonts, _obj(text="Nibras Al-Ilm")).inked_area_mm2
        > _measure(fonts, _obj(text="Nibras")).inked_area_mm2
    )


def test_content_that_inks_nothing_has_no_bounds(fonts: dict) -> None:
    """An empty or whitespace-only object cannot be out of bounds, because it prints nothing."""
    metrics = _measure(fonts, _obj(text="   "), _obj(text=""))
    assert metrics.bounds == ()
    assert metrics.inked_area_mm2 == 0.0


def test_a_design_the_renderer_refuses_cannot_be_measured(fonts: dict) -> None:
    """The seam reports unmeasurable rather than guessing — the validator turns this into a code."""
    with pytest.raises(design_metrics.DesignUnmeasurable):
        _measure(fonts, _obj(fill="rgb(0,0,0)"))


def test_an_unresolvable_font_is_reported_as_unavailable() -> None:
    """A ``DesignFont`` row whose binary is absent or altered cannot be shaped here (§5.8-6)."""

    class _Row:
        family_name = "Cairo"
        file_sha256 = "0" * 64  # the real binary will not match
        supports_arabic = True
        storage_key = None  # and there is nowhere else to fetch a matching one from

    with pytest.raises(design_metrics.FontUnavailable):
        design_metrics.resolve_fonts([_Row()])  # type: ignore[list-item]


# --- Curved/arc text: the extent is the arc's, not the box's (§5.7, Phase-5 T7) -----------------


def test_a_curved_object_is_measured_along_its_arc(fonts: dict) -> None:
    """The seam's half of the T7 claim, stated as geometry rather than as a rejection code.

    Nothing here knows what a curve is — the renderer placed the glyphs on the arc and this reports
    where they landed. That is precisely why the bounds check became path-aware without the
    validator growing a second way to size an object (CONVENTIONS §6).
    """
    flat = _measure(fonts, _obj(text="Nibras Al Ilm", width=200))
    arched = _measure(fonts, _obj(text="Nibras Al Ilm", width=200, curvature=90))

    (flat_box,) = flat.bounds
    (arc_box,) = arched.bounds

    flat_height = flat_box.max_y_mm - flat_box.min_y_mm
    arc_height = arc_box.max_y_mm - arc_box.min_y_mm
    # A near-half-turn on a 200 mm box bends the run through tens of millimetres of rise and fall,
    # none of which the object's own box reports.
    assert arc_height > flat_height * 2
    assert arc_box.min_y_mm < flat_box.min_y_mm
    assert arc_box.max_y_mm > flat_box.max_y_mm


def test_a_straight_object_measures_identically_with_or_without_the_curve_key(fonts: dict) -> None:
    """`curvature: 0` is *no arc*, not a very flat one — the straight branch stays reachable."""
    assert _measure(fonts, _obj(text="Nibras", width=200)) == _measure(
        fonts, _obj(text="Nibras", width=200, curvature=0)
    )
