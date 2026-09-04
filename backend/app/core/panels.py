"""Stole panel geometry — the print areas a style offers, and where they sit (SPEC §5.4, §3).

A stole is sold in **styles**, and a style is a named set of **panels**, each of which is one
pressing on the shop's platen. The three the shop sells:

===============  ==========================================  ================================
style            panels                                      why they differ
===============  ==========================================  ================================
``STANDARD``     LEFT + RIGHT, 250 x 1600                     the two sides that hang down
``THREE_PLACE``  LEFT + RIGHT + BACK, the back 450 x 450      the back sits across the yoke
``AMERICAN``     a single BAND, 250 x 1600                    one side only
===============  ==========================================  ================================

**A panel is not just a rectangle.** A side panel is a tall strip whose text runs along its length
(rotated) and must never wrap — a wrapped side print is a failure, so text auto-fits to one line.
The back panel is wide and short, its text runs horizontally, centred, and wrapping is *intended*.
Those are properties of the panel, so they travel with it (:class:`PanelSpec`) rather than being
re-decided by each consumer.

**Structural facts are enums here; dimensions are DB rows.** Which orientations and line policies
exist is a capability of the platform — the same argument that makes ``PrintMethod`` an enum while
``allowed_methods`` is data (Rule 4). How big a panel is, and how far apart panels sit, is shop
data: a new platen must be a row, never a deploy. So this module defines the vocabulary and the
placement maths, and the values arrive from ``stole_panel`` / ``stole_style`` rows.

**Canvas space.** Panels are laid out left to right in millimetres, y-down, origin at the first
panel's top-left — the space ``canvas.toJSON()`` coordinates are already in (§5.4's 1-unit-per-mm
rule). Panel *i* starts after the widths of everything before it plus one gap per boundary. Panels
of differing heights are aligned on the cross axis by :class:`CrossAlign`.

Mirrored in ``frontend/lib/canvas/panels.ts`` (the §5.8-7 "one definition" rule applied to
geometry): the editor clamps into these rects and the validator refuses anything outside them, so a
disagreement is a design that looks placed and is then rejected.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass

# A stole with no recorded style is a single platen at the origin — the pre-style geometry, and the
# shape of every design and frozen order created before panels existed.
DEFAULT_PANEL_GAP_MM = 0


class PanelRole(enum.StrEnum):
    """What a panel *is* on the garment — the identity that survives a style change (step 6).

    Structural, not data: the roles are the physical places a stole can be printed, and each one
    carries different manufacturing behaviour. A role is how a design's content is carried across
    when the customer switches style, so it must be stable and comparable, never a free-form label.
    """

    left = "LEFT"
    right = "RIGHT"
    back = "BACK"
    band = "BAND"


class TextOrientation(enum.StrEnum):
    """Which way text runs on a panel.

    ``along_length`` is a side print: the text is turned 90° and runs down the strip, so the run it
    has to fit is the panel's *height*. ``horizontal`` is the back yoke: ordinary left-to-right (or
    right-to-left) text bounded by the panel's *width*.
    """

    along_length = "ALONG_LENGTH"
    horizontal = "HORIZONTAL"


class LinePolicy(enum.StrEnum):
    """Whether wrapping is a feature or a failure on this panel.

    ``single_line_autofit`` — a side panel or the American band. A wrapped side print is wrong, so
    text is fitted down to one line instead of being broken.
    ``multi_line_wrap`` — the back panel, which is wide and short and *expects* several lines.
    """

    single_line_autofit = "SINGLE_LINE_AUTOFIT"
    multi_line_wrap = "MULTI_LINE_WRAP"


class TextAlign(enum.StrEnum):
    """A panel's default alignment, in **logical** terms (Rule 5 — never left/right).

    ``start``/``end`` resolve against the text's own direction, so an Arabic run on a side panel
    ends at the edge a reader expects without the panel needing to know the script. §5.8 keeps
    *direction* derived from content; this decides *alignment*, which is a panel property (the back
    yoke is centred, a side print is not).
    """

    start = "start"
    center = "center"
    end = "end"


class CrossAlign(enum.StrEnum):
    """How panels of differing heights line up across the canvas (step 5).

    ``top`` is what a three-place stole uses: the back yoke physically sits high on the garment, so
    top-aligning it communicates where the customer's text actually lands. Kept as a named value —
    a ``stole_style`` column, so it flips without touching layout code.
    """

    top = "TOP"
    center = "CENTER"


@dataclass(frozen=True)
class Box:
    """An axis-aligned rectangle in canvas millimetres (y-down)."""

    min_x_mm: float
    min_y_mm: float
    max_x_mm: float
    max_y_mm: float


@dataclass(frozen=True)
class PanelSpec:
    """One print area's description, before it is placed on the canvas.

    This is the descriptor a ``stole_panel`` row loads into: what the panel is, how big, and how
    text behaves on it. Placement (``left``/``top``) is not here because it is derived from the
    style's whole panel list, not from any one panel.
    """

    role: PanelRole
    width_mm: float
    height_mm: float
    orientation: TextOrientation
    line_policy: LinePolicy
    default_align: TextAlign


@dataclass(frozen=True)
class Panel:
    """A :class:`PanelSpec` placed in canvas space — one print area, one pressing."""

    index: int
    role: PanelRole
    left_mm: float
    top_mm: float
    width_mm: float
    height_mm: float
    orientation: TextOrientation
    line_policy: LinePolicy
    default_align: TextAlign

    @property
    def right_mm(self) -> float:
        return self.left_mm + self.width_mm

    @property
    def bottom_mm(self) -> float:
        return self.top_mm + self.height_mm

    @property
    def wraps(self) -> bool:
        """Whether text on this panel is allowed to break onto another line (§5.4, step 3)."""
        return self.line_policy is LinePolicy.multi_line_wrap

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


def side_panel_spec(role: PanelRole, width_mm: float, height_mm: float) -> PanelSpec:
    """A tall strip hanging down the garment: text along its length, one line, aligned to start.

    ``start`` rather than a physical edge is what the editor has always done — Arabic right, Latin
    left — so a newly inserted side-panel run lands exactly where it did before styles existed.

    The behaviour every panel had before styles existed, so it is also what a legacy snapshot's
    bare dimensions reconstruct into (:func:`uniform_specs`).
    """
    return PanelSpec(
        role=role,
        width_mm=float(width_mm),
        height_mm=float(height_mm),
        orientation=TextOrientation.along_length,
        line_policy=LinePolicy.single_line_autofit,
        default_align=TextAlign.start,
    )


# The roles a uniform, pre-style layout takes, in order. A single panel is a BAND (the American
# style's shape, and what a one-panel stole always was); two or more start LEFT, RIGHT.
_UNIFORM_ROLES = (PanelRole.left, PanelRole.right, PanelRole.back)


def uniform_specs(*, width_mm: float, height_mm: float, panel_count: int) -> tuple[PanelSpec, ...]:
    """``panel_count`` identical side panels — the pre-style geometry, reconstructed.

    This is the compatibility shim, and the only place that still thinks in "a count of identical
    platens": a design or an order frozen before ``stole_panel`` existed carries bare dimensions
    plus a count, and it must keep laying out **exactly** as it did (the acceptance rule that saved
    STANDARD designs open and render identically). New code passes real specs.
    """
    count = max(1, int(panel_count))
    if count == 1:
        return (side_panel_spec(PanelRole.band, width_mm, height_mm),)
    return tuple(
        side_panel_spec(
            _UNIFORM_ROLES[index] if index < len(_UNIFORM_ROLES) else PanelRole.back,
            width_mm,
            height_mm,
        )
        for index in range(count)
    )


def panel_layout(
    specs: tuple[PanelSpec, ...] | list[PanelSpec],
    *,
    gap_mm: float = DEFAULT_PANEL_GAP_MM,
    cross_align: CrossAlign = CrossAlign.top,
) -> tuple[Panel, ...]:
    """Place ``specs`` left to right in canvas millimetres.

    Each panel starts after everything before it plus one gap per boundary, so panels of differing
    widths pack correctly — a 450 mm back panel does not leave the hole a uniform stride would. On
    the cross axis, ``top`` puts every panel at y=0 and ``center`` centres the short ones against
    the tallest, which is the one line of code step 5's constant flips.

    An empty ``specs`` yields an empty layout rather than a fabricated panel: unlike a bad count,
    "this style has no panels" is a configuration error the caller must see, not paper over.
    """
    gap = max(0.0, float(gap_mm))
    tallest = max((spec.height_mm for spec in specs), default=0.0)

    panels: list[Panel] = []
    cursor = 0.0
    for index, spec in enumerate(specs):
        top = 0.0 if cross_align is CrossAlign.top else (tallest - spec.height_mm) / 2
        panels.append(
            Panel(
                index=index,
                role=spec.role,
                left_mm=cursor,
                top_mm=top,
                width_mm=spec.width_mm,
                height_mm=spec.height_mm,
                orientation=spec.orientation,
                line_policy=spec.line_policy,
                default_align=spec.default_align,
            )
        )
        cursor += spec.width_mm + gap
    return tuple(panels)


def canvas_size(panels: tuple[Panel, ...]) -> tuple[float, float]:
    """The full drawing surface the panels span — the page a scene is built on."""
    if not panels:
        return (0.0, 0.0)
    return (
        max(panel.right_mm for panel in panels),
        max(panel.bottom_mm for panel in panels),
    )


def panel_of(box: Box, panels: tuple[Panel, ...]) -> Panel | None:
    """The panel wholly containing ``box``, or ``None``.

    ``None`` means the design cannot be manufactured as drawn, and covers both ways that happens:
    ink past a platen edge, and ink stranded in the gap between two panels. They are the same
    answer to the customer — *this will not print where you put it* — so they share one code
    (``design.object_out_of_bounds``) rather than splitting a distinction the customer cannot act
    on differently.
    """
    for panel in panels:
        if panel.contains(box):
            return panel
    return None


def overshoot_mm(box: Box, panels: tuple[Panel, ...]) -> float:
    """How far ``box`` reaches outside the **nearest** panel, in mm — 0.0 when one contains it.

    The companion to :func:`panel_of`: that answers *whether* a design can be pressed where it is,
    this answers *by how much it misses*, which is the only number that makes the refusal
    actionable. Two callers need it, for different reasons, which is why it lives here rather than
    beside either — :mod:`app.services.design_validation` uses the size of the miss to choose
    between ``design.object_out_of_bounds`` and ``design.stale_placement`` (phase-7 D4), and
    :mod:`app.services.personalization_rows` reports it to the class representative as the
    millimetres a graduate's name would run off the platen (phase-7 T1).

    "Nearest" is by overshoot, not by distance: a box straddling the gap between two panels is
    measured against whichever it is closest to fitting, because that is the one moving it a little
    would put it on. An empty layout has no panel to miss and returns 0.0; the caller has already
    learned there is nothing to press from :func:`panel_of`.
    """
    if not panels:
        return 0.0
    return min(_overshoot_of(box, panel) for panel in panels)


def _overshoot_of(box: Box, panel: Panel) -> float:
    """How far ``box`` reaches outside one ``panel`` — 0.0 when wholly contained."""
    return max(
        0.0,
        panel.left_mm - box.min_x_mm,
        panel.top_mm - box.min_y_mm,
        box.max_x_mm - panel.right_mm,
        box.max_y_mm - panel.bottom_mm,
    )


def panel_by_role(panels: tuple[Panel, ...], role: PanelRole) -> Panel | None:
    """The placed panel filling ``role``, or ``None`` — how a style change matches panels."""
    for panel in panels:
        if panel.role is role:
            return panel
    return None
