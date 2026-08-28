"""Stole panel geometry (SPEC §5.4, §3) — the layout both tiers derive their print areas from.

DB-free unit tests for ``app.core.panels``. The frontend twin is asserted separately in
``frontend/lib/canvas/panels.test.ts``; the two must agree on where a panel starts, because the
editor clamps into these rects and the validator refuses anything outside them.
"""

from __future__ import annotations

import pytest
from app.core import panels


def _box(min_x: float, min_y: float, max_x: float, max_y: float) -> panels.Box:
    return panels.Box(min_x, min_y, max_x, max_y)


def test_default_layout_is_the_pre_panel_geometry() -> None:
    """One panel at the origin — what every design and frozen order predating panels assumed."""
    layout = panels.panel_layout(panel_width_mm=250, panel_height_mm=1600)

    assert len(layout) == 1
    assert (layout[0].left_mm, layout[0].top_mm) == (0.0, 0.0)
    assert (layout[0].width_mm, layout[0].height_mm) == (250.0, 1600.0)
    assert panels.canvas_size(layout) == (250.0, 1600.0)


def test_two_panels_sit_side_by_side_with_the_gap_between_them() -> None:
    layout = panels.panel_layout(
        panel_width_mm=250, panel_height_mm=1600, panel_count=2, panel_gap_mm=40
    )

    assert [panel.left_mm for panel in layout] == [0.0, 290.0]
    assert [panel.right_mm for panel in layout] == [250.0, 540.0]
    # Every panel is the same platen; only its offset differs.
    assert {panel.width_mm for panel in layout} == {250.0}
    assert {panel.top_mm for panel in layout} == {0.0}
    # The canvas spans both panels and the gap between them, and gains no height.
    assert panels.canvas_size(layout) == (540.0, 1600.0)


@pytest.mark.parametrize("count", [0, -3])
def test_panel_count_is_floored_at_one(count: int) -> None:
    """A stole with no panels is not purchasable; an empty layout invalidates every design."""
    layout = panels.panel_layout(panel_width_mm=250, panel_height_mm=1600, panel_count=count)
    assert len(layout) == 1


def test_panel_of_places_a_box_on_the_panel_that_contains_it() -> None:
    layout = panels.panel_layout(
        panel_width_mm=250, panel_height_mm=1600, panel_count=2, panel_gap_mm=40
    )

    on_left = panels.panel_of(_box(10, 10, 200, 100), layout)
    on_right = panels.panel_of(_box(300, 10, 500, 100), layout)

    assert on_left is not None and on_left.index == 0
    assert on_right is not None and on_right.index == 1


def test_ink_in_the_gap_or_past_an_edge_belongs_to_no_panel() -> None:
    """Both are the same answer to the customer: this will not print where you put it."""
    layout = panels.panel_layout(
        panel_width_mm=250, panel_height_mm=1600, panel_count=2, panel_gap_mm=40
    )

    # Stranded between the two panels — on the garment's seam, on neither platen.
    assert panels.panel_of(_box(255, 10, 285, 100), layout) is None
    # Straddling the gap: inside the union of the panels' x-range, inside neither panel.
    assert panels.panel_of(_box(200, 10, 320, 100), layout) is None
    # Past the second panel's outer edge.
    assert panels.panel_of(_box(500, 10, 560, 100), layout) is None
    # Past the bottom of the platen.
    assert panels.panel_of(_box(10, 1500, 200, 1700), layout) is None


def test_containment_has_no_tolerance_at_the_panel_edge() -> None:
    """A panel is the platen limit: flush is inside, a hair over is not (§5.4)."""
    (panel,) = panels.panel_layout(panel_width_mm=250, panel_height_mm=1600)

    assert panel.contains(_box(0, 0, 250, 1600))
    assert not panel.contains(_box(0, 0, 250.01, 1600))
    assert not panel.contains(_box(-0.01, 0, 250, 1600))
