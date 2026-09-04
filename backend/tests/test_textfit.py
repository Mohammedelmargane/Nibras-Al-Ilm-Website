"""How much run length a platen offers a line of text (SPEC §5.4 — Phase-6 T3).

The **twin's** cases, ported from ``frontend/lib/canvas/text-fit.test.ts``. The editor caps an
auto-fitting text box at this number and the row verdict measures a graduate's name against it, so
the two tiers must return the same millimetres for the same panel and angle — a disagreement is a
name the editor drew comfortably and the class table then refused.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from app.core.textfit import (
    FABRIC_DEFAULT_LINE_HEIGHT,
    FABRIC_FONT_SIZE_MULT,
    cross_axis_band,
    platen_run_length,
)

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


# --- The cross-axis band (phase-7 T1) -----------------------------------------------------------
#
# The seeded faces' hhea metrics at 50 mm, which are also what the browser reports as
# `fontBoundingBoxAscent`/`Descent` — the pair both tiers feed the band.
AMIRI = (56.20, 31.70)
CAIRO = (65.15, 28.55)


def test_the_band_starts_at_the_renderer_s_first_baseline_not_at_the_pivot() -> None:
    """The whole defect in one assertion (phase-7 T1).

    The editor used to reserve ``[0, ascent + descent]`` measured down from the object's pivot. The
    renderer inks ``[1.13·fs − ascent, 1.13·fs + descent]``. For the seeded Amiri at 50 mm those are
    the same *height* and **0.30 mm apart**, and on a side print that 0.30 mm is canvas x — enough
    to put a graduate's deepest glyph off a platen starting at x = 0 and lose their cut file.
    """
    ascent, descent = AMIRI
    top, bottom = cross_axis_band(font_size_mm=50.0, ascent_mm=ascent, descent_mm=descent)

    assert top == pytest.approx(0.30, abs=1e-9)
    assert bottom == pytest.approx(88.20, abs=1e-9)
    # Same height as the old model, in a different place — which is why padding could not fix it.
    assert bottom - top == pytest.approx(ascent + descent, abs=1e-9)


def test_a_face_whose_ascent_exceeds_the_em_box_inks_above_its_own_pivot() -> None:
    """Cairo's offset is **negative**: the old model was wrong in the other direction too."""
    top, bottom = cross_axis_band(font_size_mm=50.0, ascent_mm=CAIRO[0], descent_mm=CAIRO[1])

    assert top == pytest.approx(-8.65, abs=1e-9)
    assert bottom == pytest.approx(85.05, abs=1e-9)


def test_the_band_scales_with_the_size() -> None:
    """Every term is linear in ``font_size_mm``, which is what makes an auto-shrink safe: a name
    pressed smaller cannot reach further across the panel than it did at full size."""
    ascent, descent = AMIRI
    full = cross_axis_band(font_size_mm=50.0, ascent_mm=ascent, descent_mm=descent)
    half = cross_axis_band(font_size_mm=25.0, ascent_mm=ascent / 2, descent_mm=descent / 2)

    assert half[0] == pytest.approx(full[0] / 2, abs=1e-9)
    assert half[1] == pytest.approx(full[1] / 2, abs=1e-9)


def test_extra_lines_stack_downward_and_never_move_the_top() -> None:
    """The first line's ascender is the highest ink whatever follows it."""
    ascent, descent = AMIRI
    one = cross_axis_band(font_size_mm=50.0, ascent_mm=ascent, descent_mm=descent)
    three = cross_axis_band(font_size_mm=50.0, line_count=3, ascent_mm=ascent, descent_mm=descent)

    assert three[0] == pytest.approx(one[0], abs=1e-9)
    advance = 50.0 * FABRIC_FONT_SIZE_MULT * FABRIC_DEFAULT_LINE_HEIGHT
    assert three[1] == pytest.approx(one[1] + 2 * advance, abs=1e-9)


@pytest.mark.parametrize("count", [0, -3])
def test_a_nonsensical_line_count_is_read_as_one_line(count: int) -> None:
    """An object always draws at least the line it has; a negative count must not lift the floor."""
    ascent, descent = AMIRI
    assert cross_axis_band(
        font_size_mm=50.0, line_count=count, ascent_mm=ascent, descent_mm=descent
    ) == cross_axis_band(font_size_mm=50.0, line_count=1, ascent_mm=ascent, descent_mm=descent)


# --- Two-tier parity ----------------------------------------------------------------------------


def test_the_frontend_twin_declares_the_same_constants_and_formula() -> None:
    """``frontend/lib/canvas/text-fit.ts`` is the other half of this module (§5.8-7, ADR-001).

    Read out of the source rather than duplicated as a literal — the same discipline
    ``test_curve.py`` keeps for ``MAX_CURVATURE``. A drift in either constant is a band the editor
    clamps to and the renderer does not ink to, which is the phase-7 T1 defect, re-created.
    """
    source = (
        Path(__file__).resolve().parents[2] / "frontend" / "lib" / "canvas" / "text-fit.ts"
    ).read_text(encoding="utf-8")

    assert f"export const FABRIC_FONT_SIZE_MULT = {FABRIC_FONT_SIZE_MULT:g};" in source
    assert f"export const FABRIC_DEFAULT_LINE_HEIGHT = {FABRIC_DEFAULT_LINE_HEIGHT:g};" in source
    assert "export function crossAxisBand(" in source
    # The two lines that *are* the formula, so a rewrite of one tier cannot quietly change it.
    assert "const firstBaseline = fontSizeMm * FABRIC_FONT_SIZE_MULT;" in source
    assert "return { top: firstBaseline - ascentMm, bottom: lastBaseline + descentMm };" in source
