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

Only :func:`platen_run_length` is ported. The twin's ``fitBoxWidth`` sizes an editor box, and the
server does not size boxes in T3: baking the derived canvas is T7's job (phase-6 Q10).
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
