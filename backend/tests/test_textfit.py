"""How much run length a platen offers a line of text (SPEC §5.4 — Phase-6 T3).

The **twin's** cases, ported from ``frontend/lib/canvas/text-fit.test.ts``. The editor caps an
auto-fitting text box at this number and the row verdict measures a graduate's name against it, so
the two tiers must return the same millimetres for the same panel and angle — a disagreement is a
name the editor drew comfortably and the class table then refused.
"""

from __future__ import annotations

import math

import pytest
from app.core.textfit import platen_run_length

# A seeded side panel: a tall narrow strip, which is the whole reason the angle matters.
W = 250.0
H = 1600.0


def test_axis_aligned_gives_the_panel_width() -> None:
    assert platen_run_length(W, H, 0) == pytest.approx(W, abs=1e-6)
    assert platen_run_length(W, H, 180) == pytest.approx(W, abs=1e-6)


def test_a_quarter_turn_gives_the_panel_height() -> None:
    """The case the editor's 250 mm cap got wrong: a side print has 1600 mm of run, not 250."""
    assert platen_run_length(W, H, 90) == pytest.approx(H, abs=1e-6)
    assert platen_run_length(W, H, 270) == pytest.approx(H, abs=1e-6)


@pytest.mark.parametrize("angle", [-30, 150, 210, 330])
def test_the_limit_is_symmetric_in_the_angle(angle: float) -> None:
    """Only |sin| and |cos| matter, so mirrored angles offer the same run."""
    assert platen_run_length(W, H, angle) == pytest.approx(platen_run_length(W, H, 30), abs=1e-6)


def test_a_diagonal_run_is_bounded_by_the_short_axis() -> None:
    """At 45° on a tall panel the width is what runs out first: ``W·√2``, not ``H·√2``."""
    assert platen_run_length(W, H, 45) == pytest.approx(W * math.sqrt(2), abs=1e-6)


def test_a_cross_axis_costs_nothing_when_axis_aligned() -> None:
    """A horizontal line's height is bounded by the panel's height, never by its run."""
    assert platen_run_length(W, H, 0, 40) == pytest.approx(W, abs=1e-6)
    assert platen_run_length(W, H, 90, 40) == pytest.approx(H, abs=1e-6)


def test_a_cross_axis_shortens_a_diagonal_run() -> None:
    assert platen_run_length(W, H, 45, 40) < platen_run_length(W, H, 45)


def test_an_impossible_cross_axis_gives_no_room_rather_than_negative_room() -> None:
    """A negative run length would invert every comparison made against it (the twin's note)."""
    assert platen_run_length(W, H, 45, 5000) == 0
    # ...but only where the cross axis actually bites: at 0° it does not enter the horizontal term.
    assert platen_run_length(W, H, 0, 5000) == pytest.approx(W, abs=1e-6)


def test_the_epsilon_covers_a_floating_point_right_angle() -> None:
    """``cos(pi/2)`` is 6.1e-17, not 0 — without the epsilon this returns an astronomical number."""
    assert platen_run_length(W, H, 90) < H * 1.000001
