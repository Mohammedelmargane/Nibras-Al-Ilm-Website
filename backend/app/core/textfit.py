"""How much run length a platen offers a line of text (SPEC §5.4, §7 item 3).

The **backend twin** of ``frontend/lib/canvas/text-fit.ts`` (the §5.8-7 "one definition" rule
applied to geometry, the same way ``core/panels.py`` mirrors ``lib/canvas/panels.ts``). The editor
caps an auto-fitting text box at this number before it lets the text wrap
(``components/configurator/StoleCanvas.tsx``, ``autoFitWidth``); Phase-6 T3 measures a graduate's
name against the same number to decide whether it fits the field. A disagreement between the two
would be a name the editor drew comfortably and the class table then refused, or the reverse.

**Why not simply "the panel's width".** A stole panel is a tall narrow strip — the seeded ones are
250 x 1600 mm — and a side print is text turned 90°, so the run it has to fill is the panel's
*1600 mm height*, not its 250 mm width. Capping at the width wraps a rotated line six times too
early. The angle decides which axis bounds the run, which is what this module works out.

Both halves of the twin are ported. :func:`platen_run_length` is the room; :func:`fit_box_width`
is the box that goes in it. The second arrived at **phase-6 T16**, when the acceptance run showed
what leaving it out cost: a field's box hugs the *placeholder* the master was drawn with, and a
derived canvas that kept that width had the renderer wrap every longer name at it — mid-word, on a
row the verdict had called ``ok``. The editor sizes the box to the text as the customer types it;
the server has to do the same when it types the name in for them.
"""

from __future__ import annotations

import math

# Rounded away from the axis-aligned cases: ``math.cos(math.pi / 2)`` is 6.1e-17, not 0, which would
# make a 90° box's horizontal limit a finite but astronomical number instead of no limit at all. Far
# below any angle the editor's 1-degree rotation control can express. Mirrors the twin's EPSILON.
_EPSILON = 1e-9


def platen_run_length(
    width_mm: float,
    height_mm: float,
    angle_deg: float,
    cross_axis_mm: float = 0.0,
) -> float:
    """The longest run of text, in mm, a ``width_mm`` x ``height_mm`` print area holds at an angle.

    A text box of run length ``L`` and cross-axis height ``h`` turned ``angle_deg`` from horizontal
    occupies ``L·|cos| + h·|sin|`` horizontally and ``L·|sin| + h·|cos|`` vertically, so both must
    fit::

        L <= (width_mm  - h·|sin|) / |cos|
        L <= (height_mm - h·|cos|) / |sin|

    Either denominator is zero at an axis-aligned angle — the degenerate case where that axis
    imposes no limit — hence infinity rather than a guard clause, so the minimum picks the other
    one. At 0° or 180° this is the panel's width; at 90° or 270° its height, which is the point.

    ``height_mm`` is the panel's *long* axis for a stole, so this is deliberately not "width": the
    caller passes the print area as it is and the angle decides which axis bounds the run.

    A cross-axis taller than the panel makes both terms negative; the result is clamped to 0 rather
    than allowed through, because a negative run length would invert every comparison made against
    it. Zero room is the honest answer — the line does not fit at any length.
    """
    radians = math.radians(angle_deg)
    cos = abs(math.cos(radians))
    sin = abs(math.sin(radians))
    horizontal = math.inf if cos < _EPSILON else (width_mm - cross_axis_mm * sin) / cos
    vertical = math.inf if sin < _EPSILON else (height_mm - cross_axis_mm * cos) / sin
    return max(0.0, min(horizontal, vertical))


# The floor and the padding an auto-fit uses, in millimetres — the twin's ``MIN_TEXT_BOX_MM`` and
# ``CARET_SLACK_MM`` (``frontend/lib/canvas/text-fit.ts``). Not ``Setting`` rows (Rule 4): neither
# is a business rule the shop would configure. One is the width of a caret; the other a floor so an
# empty box stays clickable in the editor — and both must be the *same* numbers on both tiers, or
# the box the customer drew and the box the press wraps against are different widths.
MIN_TEXT_BOX_MM = 20.0
CARET_SLACK_MM = 2.0


def fit_box_width(
    *,
    line_width_mm: float,
    max_width_mm: float,
    min_width_mm: float = MIN_TEXT_BOX_MM,
    slack_mm: float = CARET_SLACK_MM,
) -> float:
    """The width to give an auto-fitting text box: hug the line, floored, then capped.

    The backend twin of ``fitBoxWidth``, character for character — including the order of the two
    clamps, which is not cosmetic: the floor is applied *before* the cap and the cap is itself
    floored (``max(max_width_mm, min_width_mm)``), so a field with less room than the minimum still
    gets a usable box instead of a zero-width one. Divergence here would be a box the editor drew
    at one width and the renderer wrapped at another.

    ``line_width_mm`` is the **shaped advance** of the text in the object's local millimetres —
    Fabric's ``getLineWidth`` in the editor, harfbuzz's pen advance on the server. A zero or
    negative advance means there is nothing to hug, so the floor stands on its own.

    At the cap the text genuinely no longer fits on one line, and the wrap takes over and breaks it
    where the ink runs out. That is the correct outcome, not a failure: it is the same line the
    editor would have shown.
    """
    hugged = line_width_mm + slack_mm if line_width_mm > 0 else min_width_mm
    return min(max(hugged, min_width_mm), max(max_width_mm, min_width_mm))
