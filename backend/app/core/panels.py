"""Stole panel geometry — where the print areas sit in canvas space (SPEC §5.4, §3).

A graduation stole hangs as **two panels**, one down each side, and a shop presses each of them
separately: the platen limit in ``StoleBase.print_area_width_mm/height_mm`` is the limit of *one*
panel, not of the garment. So a stole's drawing surface is ``panel_count`` copies of that platen
laid out side by side, and every tier — the editor's clamp, the validator's bounds check, the
renderer's page — has to agree on exactly where each one starts.

That agreement is this module, mirrored in ``frontend/lib/canvas/panels.ts`` (the same §5.8-7
"one detection function" argument the Arabic block list is held to: change one, change the other).

**Canvas space.** Panel *i* occupies ``x in [i * (width + gap), i * (width + gap) + width]``,
``y in [0, height]`` — millimetres, y-down, origin at the first panel's top-left, which is the
space ``canvas.toJSON()`` coordinates are already expressed in (§5.4's 1-unit-per-mm rule). A
one-panel stole is therefore *exactly* what it was before this existed: a single rect at the
origin, no offset, no gap. That is why the columns default to ``panel_count=1`` / ``panel_gap_mm=0``
and why every pre-existing design and frozen order keeps validating and rendering unchanged.

**The gap is canvas-space layout, not a physical dimension.** The two panels are pressed as two
separate jobs, so nothing is ever printed *in* the gap — it exists so the editor can show two
distinct surfaces and so an object's panel is unambiguous. It still has to be a row value rather
than a constant here, because both tiers derive panel positions from it and a design's coordinates
mean nothing without it (which is also why the checkout freezes it into ``design_json``).
"""

from __future__ import annotations

from dataclasses import dataclass

# A stole with no panel layout recorded is a single platen at the origin — the pre-panel behaviour,
# and the shape of every design and frozen order created before the columns existed.
DEFAULT_PANEL_COUNT = 1
DEFAULT_PANEL_GAP_MM = 0


@dataclass(frozen=True)
class Box:
    """An axis-aligned rectangle in canvas millimetres (y-down)."""

    min_x_mm: float
    min_y_mm: float
    max_x_mm: float
    max_y_mm: float


@dataclass(frozen=True)
class Panel:
    """One print area — a single pressing — at its position in canvas space."""

    index: int
    left_mm: float
    top_mm: float
    width_mm: float
    height_mm: float

    @property
    def right_mm(self) -> float:
        return self.left_mm + self.width_mm

    @property
    def bottom_mm(self) -> float:
        return self.top_mm + self.height_mm

    def contains(self, box: Box) -> bool:
        """Whether ``box`` lies wholly inside this panel.

        Wholly, with no tolerance: the panel *is* the platen limit, and ink that leaves it is ink
        the press cannot lay down (§5.4). The editor clamps by the object's box, which is the more
        generous measure, so anything it allowed is comfortably inside what this asks.
        """
        return (
            box.min_x_mm >= self.left_mm
            and box.min_y_mm >= self.top_mm
            and box.max_x_mm <= self.right_mm
            and box.max_y_mm <= self.bottom_mm
        )


def panel_layout(
    *,
    panel_width_mm: float,
    panel_height_mm: float,
    panel_count: int = DEFAULT_PANEL_COUNT,
    panel_gap_mm: float = DEFAULT_PANEL_GAP_MM,
) -> tuple[Panel, ...]:
    """The stole's panels, left to right, in canvas millimetres.

    ``panel_count`` is floored at 1: a stole with no panels is not a thing a customer can buy, and
    returning an empty layout would make every design vacuously out of bounds.
    """
    count = max(1, int(panel_count))
    gap = max(0.0, float(panel_gap_mm))
    width = float(panel_width_mm)
    height = float(panel_height_mm)
    return tuple(
        Panel(
            index=index,
            left_mm=index * (width + gap),
            top_mm=0.0,
            width_mm=width,
            height_mm=height,
        )
        for index in range(count)
    )


def canvas_size(panels: tuple[Panel, ...]) -> tuple[float, float]:
    """The full drawing surface the panels span — the page a scene is built on."""
    if not panels:
        return (0.0, 0.0)
    return (panels[-1].right_mm, max(panel.bottom_mm for panel in panels))


def panel_of(box: Box, panels: tuple[Panel, ...]) -> Panel | None:
    """The panel wholly containing ``box``, or ``None``.

    ``None`` means the design cannot be manufactured as drawn, and covers both ways that happens:
    ink past a platen edge, and ink stranded across the gap between two panels. They are the same
    answer to the customer — *this will not print where you put it* — so they share one code
    (``design.object_out_of_bounds``) rather than splitting a distinction the customer cannot act
    on differently.
    """
    for panel in panels:
        if panel.contains(box):
            return panel
    return None
