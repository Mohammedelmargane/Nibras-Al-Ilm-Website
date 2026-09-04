"""Stole panel geometry (SPEC §5.4, §3) — the layout both tiers derive their print areas from.

DB-free unit tests for ``app.core.panels``. The frontend twin is asserted separately in
``frontend/lib/canvas/panels.test.ts``; the two must agree on where a panel starts, because the
editor clamps into these rects and the validator refuses anything outside them.
"""

from __future__ import annotations

import pytest
from app.core import panels

SIDE = (250.0, 1600.0)
BACK = (450.0, 450.0)
GAP = 40.0


def _box(min_x: float, min_y: float, max_x: float, max_y: float) -> panels.Box:
    return panels.Box(min_x, min_y, max_x, max_y)


def _side(role: panels.PanelRole) -> panels.PanelSpec:
    return panels.side_panel_spec(role, *SIDE)


def _back() -> panels.PanelSpec:
    """The yoke: wide, short, horizontal, centred, wrapping on purpose."""
    return panels.PanelSpec(
        role=panels.PanelRole.back,
        width_mm=BACK[0],
        height_mm=BACK[1],
        orientation=panels.TextOrientation.horizontal,
        line_policy=panels.LinePolicy.multi_line_wrap,
        default_align=panels.TextAlign.center,
    )


def _standard() -> tuple[panels.Panel, ...]:
    return panels.panel_layout(
        (_side(panels.PanelRole.left), _side(panels.PanelRole.right)), gap_mm=GAP
    )


def _three_place() -> tuple[panels.Panel, ...]:
    return panels.panel_layout(
        (_side(panels.PanelRole.left), _side(panels.PanelRole.right), _back()), gap_mm=GAP
    )


def test_a_single_panel_sits_at_the_origin() -> None:
    """The American band, and the geometry every pre-style design assumed."""
    (panel,) = panels.panel_layout((_side(panels.PanelRole.band),))

    assert (panel.left_mm, panel.top_mm) == (0.0, 0.0)
    assert (panel.width_mm, panel.height_mm) == SIDE
    assert panels.canvas_size((panel,)) == SIDE


def test_two_panels_sit_side_by_side_with_the_gap_between_them() -> None:
    layout = _standard()

    assert [panel.left_mm for panel in layout] == [0.0, 290.0]
    assert [panel.right_mm for panel in layout] == [250.0, 540.0]
    assert [panel.role for panel in layout] == [panels.PanelRole.left, panels.PanelRole.right]
    # The canvas spans both panels and the gap between them, and gains no height.
    assert panels.canvas_size(layout) == (540.0, 1600.0)


def test_a_wider_panel_packs_by_its_own_width_not_a_uniform_stride() -> None:
    """The reason per-panel dimensions exist: the 450 mm back panel is not a 250 mm side panel."""
    layout = _three_place()

    assert [panel.left_mm for panel in layout] == [0.0, 290.0, 580.0]
    assert layout[2].width_mm == 450.0 and layout[2].height_mm == 450.0
    # 580 + 450: the back panel's own width decides where the canvas ends.
    assert panels.canvas_size(layout) == (1030.0, 1600.0)


def test_the_back_panel_is_top_aligned_by_default() -> None:
    """Step 5: the yoke sits high on the garment, so top alignment shows where the text lands."""
    top = _three_place()
    centred = panels.panel_layout(
        (_side(panels.PanelRole.left), _side(panels.PanelRole.right), _back()),
        gap_mm=GAP,
        cross_align=panels.CrossAlign.center,
    )

    assert [panel.top_mm for panel in top] == [0.0, 0.0, 0.0]
    # Centred puts the short panel halfway down the tallest — the one value the constant flips.
    assert centred[2].top_mm == pytest.approx((1600.0 - 450.0) / 2)
    assert [panel.top_mm for panel in centred[:2]] == [0.0, 0.0]


def test_a_panel_carries_its_own_text_behaviour() -> None:
    """A consumer reads policy off the panel rather than re-deciding it (§5.4, step 3)."""
    left, _right, back = _three_place()

    assert left.orientation is panels.TextOrientation.along_length
    assert left.line_policy is panels.LinePolicy.single_line_autofit
    assert not left.wraps
    assert back.orientation is panels.TextOrientation.horizontal
    assert back.wraps
    assert back.default_align is panels.TextAlign.center


def test_uniform_specs_reproduce_the_pre_style_geometry() -> None:
    """The compatibility shim: a legacy snapshot's count + size lays out exactly as it used to."""
    specs = panels.uniform_specs(width_mm=250, height_mm=1600, panel_count=2)
    layout = panels.panel_layout(specs, gap_mm=GAP)

    assert [panel.left_mm for panel in layout] == [0.0, 290.0]
    assert [panel.role for panel in layout] == [panels.PanelRole.left, panels.PanelRole.right]
    assert all(not panel.wraps for panel in layout)
    # A lone panel is a BAND — what a one-panel stole always was.
    (single,) = panels.uniform_specs(width_mm=250, height_mm=1600, panel_count=1)
    assert single.role is panels.PanelRole.band


@pytest.mark.parametrize("count", [0, -3])
def test_panel_count_is_floored_at_one(count: int) -> None:
    """A stole with no panels is not purchasable; an empty layout invalidates every design."""
    assert len(panels.uniform_specs(width_mm=250, height_mm=1600, panel_count=count)) == 1


def test_panel_of_places_a_box_on_the_panel_that_contains_it() -> None:
    layout = _three_place()

    assert panels.panel_of(_box(10, 10, 200, 100), layout).role is panels.PanelRole.left
    assert panels.panel_of(_box(300, 10, 500, 100), layout).role is panels.PanelRole.right
    assert panels.panel_of(_box(600, 10, 1000, 400), layout).role is panels.PanelRole.back


def test_ink_in_the_gap_or_past_an_edge_belongs_to_no_panel() -> None:
    """Both are the same answer to the customer: this will not print where you put it."""
    layout = _three_place()

    # Stranded between two panels — on the garment's seam, on neither platen.
    assert panels.panel_of(_box(255, 10, 285, 100), layout) is None
    # Straddling the gap.
    assert panels.panel_of(_box(200, 10, 320, 100), layout) is None
    # Past the back panel's outer edge, and past its (much shallower) bottom.
    assert panels.panel_of(_box(1000, 10, 1060, 100), layout) is None
    assert panels.panel_of(_box(600, 10, 700, 500), layout) is None


def test_containment_has_no_tolerance_at_the_panel_edge() -> None:
    """A panel is the platen limit: flush is inside, a hair over is not (§5.4)."""
    (panel,) = panels.panel_layout((_side(panels.PanelRole.band),))

    assert panel.contains(_box(0, 0, 250, 1600))
    assert not panel.contains(_box(0, 0, 250.01, 1600))
    assert not panel.contains(_box(-0.01, 0, 250, 1600))


def test_panel_by_role_is_how_a_style_change_matches_panels() -> None:
    """Step 6 carries content across by role, so the lookup has to be by role, not position."""
    standard = _standard()
    three = _three_place()

    assert panels.panel_by_role(standard, panels.PanelRole.left) is standard[0]
    assert panels.panel_by_role(standard, panels.PanelRole.back) is None
    assert panels.panel_by_role(three, panels.PanelRole.back) is three[2]


# --- How far off, not just whether (phase-7 T1) -------------------------------------------------


def test_a_contained_box_overshoots_by_nothing() -> None:
    assert panels.overshoot_mm(_box(10, 10, 100, 100), _standard()) == 0.0


def test_the_overshoot_is_the_distance_past_the_edge_that_is_actually_missed() -> None:
    """The number the customer is shown, so it has to be the one they would have to move."""
    layout = _standard()

    assert panels.overshoot_mm(_box(-0.204, 640, 67.1, 890), layout) == pytest.approx(0.204)
    assert panels.overshoot_mm(_box(10, 10, 100, 1600.5), layout) == pytest.approx(0.5, abs=1e-9)


def test_the_nearest_panel_wins_rather_than_the_first() -> None:
    """A box past the LEFT panel's right edge is measured against RIGHT, which it nearly fits."""
    layout = _standard()  # LEFT x=[0,250], RIGHT x=[290,540] with the 40 mm gap
    just_short_of_right = _box(289.5, 10, 400, 100)

    assert panels.panel_of(just_short_of_right, layout) is None
    assert panels.overshoot_mm(just_short_of_right, layout) == pytest.approx(0.5, abs=1e-9)


def test_a_layout_with_no_panels_has_nothing_to_miss() -> None:
    """`panel_of` has already told the caller there is nothing to press; this adds no second
    story."""
    assert panels.overshoot_mm(_box(0, 0, 10, 10), ()) == 0.0
