"""The §5.7 text arc — one formula, shared by the editor's twin and the production render.

*"curve/arc along a path (very common on stoles)"* (§5.7), **Latin only** (§5.8 item 4, ADR-001 Q1:
curved Arabic is not demanded, so there is no branch for it here or anywhere else).

**The canvas carries a number, not geometry** (phase-5 T7, the same Rule-3 shape as clip art's
``clipArtId``). A curved text object serializes a ``curvature`` percentage and, incidentally, the
``path`` Fabric drew it along; both tiers ignore that path and re-derive the arc *here* from the
curvature and the object's own box width. So a customer cannot inject arbitrary path data into a
print file, and the arc the shop manufactures cannot drift from the arc the platform knows.

**Why the box width is the arc length.** Fabric lays text on a path by walking arc distance
(``_measureLine`` + ``_setGraphemeOnPath``), and the editor generates the path from the box it
already has. Taking ``width`` as the length means both tiers derive the *same* arc from a number
that is already in the payload — no harfbuzz/``measureText`` parity question enters the geometry at
all. Where the two tiers can still differ is where the glyphs land *on* that arc, which is the
ordinary §5.5 divergence the proof gate exists to surface.

**Geometry.** With ``L`` the arc length, ``c`` the curvature percentage and the apex at the origin::

    θ = (c / 100) · π          |θ| ≤ π          c = 0 → no arc at all
    R = L / θ                  signed: θ < 0 arcs downward (a ∪), θ > 0 upward (a ∩)
    φ(s) = s/R − θ/2           s ∈ [0, L], the arc distance from the start
    P(s) = (R·sin φ, R·(1 − cos φ))
    tangent angle at s = φ(s)

``P`` is symmetric about ``x = 0`` and passes through the origin at ``φ = 0``. The unit-speed check
is ``dP/ds = (cos φ, sin φ)`` for either sign of ``R``, which is what makes ``s`` a true arc length
and the tangent angle simply ``φ``. Coordinates are millimetres, y-down (§5.4), matching every
other module in this package.

The **frontend twin** is ``frontend/lib/canvas/curve.ts``, which emits the same arc as cubic
Béziers for Fabric to draw. Change one, change the other.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import cos, pi, sin

from app.core.fabric import MAX_CURVATURE

# The half-turn a curvature of ±100 % describes. Chosen because a semicircle is the point past
# which text starts to run back over itself, so it is the natural end of the control's travel.
MAX_SWEEP_RAD = pi


@dataclass(frozen=True)
class Arc:
    """A circular arc of a known length, in millimetres, y-down, with its apex at the origin.

    ``radius_mm`` is **signed** — negative arcs downward — which is what lets one set of formulae
    cover both directions without a branch. ``sweep_rad`` is the total turn, same sign.
    """

    length_mm: float
    radius_mm: float
    sweep_rad: float

    def point_at(self, distance_mm: float) -> tuple[float, float, float]:
        """The ``(x_mm, y_mm, angle_rad)`` at ``distance_mm`` along the arc from its start.

        ``angle_rad`` is the tangent direction, which is what a grapheme placed here is rotated by.
        Distances outside ``[0, length_mm]`` are not clamped: Fabric wraps them around the path
        (``_measureLine``), and the caller does the wrapping so this stays pure geometry.
        """
        phi = distance_mm / self.radius_mm - self.sweep_rad / 2
        return (self.radius_mm * sin(phi), self.radius_mm * (1 - cos(phi)), phi)

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        """``(min_x, min_y, max_x, max_y)`` in mm — exact, with no sampling.

        ``|φ| ≤ π/2`` over the whole arc (the sweep is capped at a half turn), and both ``sin`` and
        ``cos`` are monotonic there, so the extremes are the two endpoints and the apex. Computing
        it in closed form rather than by flattening is why the frontend and the server agree on the
        arc's box to the last bit.
        """
        half_x = abs(self.radius_mm * sin(self.sweep_rad / 2))
        far_y = self.radius_mm * (1 - cos(self.sweep_rad / 2))
        return (-half_x, min(0.0, far_y), half_x, max(0.0, far_y))

    def apex_in(self, box_width_mm: float, box_height_mm: float) -> tuple[float, float]:
        """Where the arc's origin sits in a text object's **top-left local space**.

        Fabric aligns a text path by its *bounding-box centre* — ``_setGraphemeOnPath`` subtracts
        ``path.pathOffset``, which ``Path`` sets to the box centre — so the arc's box is centred on
        the object's box. This converts that into the top-left space every other placement in
        :mod:`app.services.render.scene` is expressed in, so a curved object's transform composes
        with ``_placement`` exactly like a straight one's.
        """
        min_x, min_y, max_x, max_y = self.bbox
        return (
            box_width_mm / 2 - (min_x + max_x) / 2,
            box_height_mm / 2 - (min_y + max_y) / 2,
        )


def arc_for(box_width_mm: float, curvature: float) -> Arc | None:
    """The arc a text object of this box width and curvature is laid along, or ``None`` if straight.

    ``None`` means *"there is no path"* — not "a very flat one". A straight object must go down the
    ordinary layout branch and render byte-identically to what it did before curves existed, so the
    absence is modelled rather than approximated by a huge radius.
    """
    if box_width_mm <= 0:
        return None
    sweep = max(-MAX_CURVATURE, min(MAX_CURVATURE, curvature)) / MAX_CURVATURE * MAX_SWEEP_RAD
    if sweep == 0.0:
        return None
    return Arc(length_mm=box_width_mm, radius_mm=box_width_mm / sweep, sweep_rad=sweep)
