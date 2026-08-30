"""§7 item 3's row verdicts — does this graduate's name fit, and can the font draw it (Phase-6 T3).

*"System validates: row count, empty cells, characters unsupported by the chosen font, and names
too long for the field's bounding box at minimum legible size. Show a per-row preview with
warnings."* Three of those four live here; the row **count** is the set's, not the row's, and is
enforced where rows arrive (``personalization.max_rows``, phase-6 Q8, T4/T5).

**The unit of trust is the row.** A class link is a URL a hundred strangers hold, so every value
that arrives through it is an untrusted string that will end up on fabric. Whether it fits is
decided here, on the server, by shaping it with harfbuzz — never by the table UI, and never by
``len()``, which for Arabic is not even monotonic in the printed width (§5.8-5, Rule 3).

**How much room a field has.** §7 says "the field's bounding box", but the editor's ``autoFitWidth``
(``components/configurator/StoleCanvas.tsx``) makes a field's Textbox **hug its own placeholder**,
capped at the platen's run length — so the master's ``width`` is a consequence of the placeholder
text, not a frame around it. Measuring against it would flag every name longer than the placeholder,
including ones the shop prints without noticing. The room is therefore the run length the field's
**panel** offers at the object's own angle (:func:`~app.core.textfit.platen_run_length`), which is
the number the editor already caps the box at: 1600 mm down a side strip, 450 mm across a back yoke.
Decided with the product owner, 2026-08-30.

**Two overflow tiers** (phase-6 Q9), which is what reconciles §7's "warnings" with §5.4's *"must be
impossible to submit"*. A name that fits only by shrinking, but stays at or above
``configurator.min_text_height_mm``, is a **warning** the representative may accept. One that cannot
fit even at that minimum is a **row error**, carrying the size it would have needed. Both surface in
the same column; only the second stops an order.

**Collect, never raise.** :mod:`app.services.design_validation` stops at the first failure because
it guards one submission and the customer should be told the most actionable thing. A row verdict is
the opposite situation: the representative is fixing a table of sixty, so every problem in a row is
reported at once.

**Cost.** One :func:`~app.services.design_metrics.measure_design` per *set* (~17 ms) locates each
field on its panel; each *row* then costs a couple of shaping advances (well under a millisecond),
because :func:`~app.services.render.shaping.advance_mm` measures the pen without drawing outlines.
A 200-row set (Q8's cap) is therefore tens of milliseconds, not the ~3.5 s a scene build per row
would have cost.

Pure — no ORM, no HTTP, no rendering — like :mod:`app.services.personalization`. The caller resolves
the fonts, the panel layout and the §5.4 minimum from the database and passes them in (T5).
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.core import panels, textfit
from app.core.fabric import canvas_objects, fnum, is_text, personalization_field
from app.services import design_metrics
from app.services.render import scene
from app.services.render.fonts import ResolvedFont
from app.services.render.scene import (
    FABRIC_DEFAULT_LINE_HEIGHT,
    FABRIC_FONT_SIZE_MULT,
    ImageSource,
)
from app.services.render.shaping import advance_mm, unsupported_characters

# --- Error codes (machine keys the client localizes; no user-facing literals) ------------------

ROW_FIELD_EMPTY = "personalization.row_field_empty"
ROW_UNSUPPORTED_CHARACTERS = "personalization.row_unsupported_characters"
ROW_TEXT_SHRUNK = "personalization.row_text_shrunk"
ROW_TEXT_OVERFLOW = "personalization.row_text_overflow"

Severity = Literal["warning", "error"]
RowStatus = Literal["ok", "warning", "error"]

# The solved shrink is verified by re-measuring, and nudged down if a rounding left it a hair wide.
# Bounded rather than a loop: the advance is proportional to the size (harfbuzz advances are font
# units and Fabric's `charSpacing` is 1/1000 **em**), so the closed form is already exact and this
# only ever absorbs a float's last bit. A loop here would hide a real non-linearity instead.
_VERIFY_STEPS = 3
_VERIFY_SHRINK = 0.999

# Below this, a direction component is treated as not moving along that axis at all — the same
# rounding-away-from-the-right-angle the twin's ``platen_run_length`` makes, for the same reason:
# ``cos(pi / 2)`` is 6.1e-17, not 0, and dividing by it invents an astronomical headroom.
_AXIS_EPSILON = 1e-9


@dataclass(frozen=True)
class FieldSlot:
    """One marked text object in the master: what it is set in, and how much room it has.

    Resolved **once per set** and reused for every row, because none of it depends on the value —
    which is what keeps a sixty-row pass to sixty shaping calls rather than sixty scene builds.

    ``run_length_mm`` is already in canvas millimetres, with the object's ``scaleX`` divided out at
    the point of comparison rather than here, so the number stays the panel's own fact.
    """

    object_index: int
    key: str
    panel_index: int
    font_family: str
    font_size_mm: float
    scale_x: float
    char_spacing: float
    declared_direction: str
    run_length_mm: float


@dataclass(frozen=True)
class RowIssue:
    """One thing wrong with one row, in one field (§7 item 3).

    ``characters`` names the glyphs the font cannot draw; ``fitted_size_mm`` is the size a shrunk
    name will be pressed at; ``required_size_mm`` is the size an over-long name *would* have needed,
    which is below the §5.4 minimum by definition — it is reported so the representative can see how
    far past the limit the name is rather than being told only that it failed.
    """

    code: str
    severity: Severity
    field: str
    object_index: int
    characters: tuple[str, ...] = ()
    fitted_size_mm: float | None = None
    required_size_mm: float | None = None


@dataclass(frozen=True)
class RowVerdict:
    """What the server has to say about one graduate's row.

    ``fitted_sizes`` maps a master object index to the font size that object must be pressed at for
    this row (phase-6 Q10 — auto-shrink, never grow). Only objects whose size actually changed
    appear; an absent index means the master's own size stands. T7 bakes these into the derived
    canvas, so the preview, the proof and the cut file all carry one number.
    """

    row_index: int
    issues: tuple[RowIssue, ...] = ()
    fitted_sizes: Mapping[int, float] = field(default_factory=dict)

    @property
    def status(self) -> RowStatus:
        """``error`` beats ``warning`` beats ``ok`` — the single word the table's row shows."""
        if any(issue.severity == "error" for issue in self.issues):
            return "error"
        if self.issues:
            return "warning"
        return "ok"

    @property
    def blocks_checkout(self) -> bool:
        """Whether this row stops the order (phase-6 Q9's second tier, plus an unfillable field)."""
        return self.status == "error"


def field_slots(
    master_canvas: dict,
    *,
    layout: tuple[panels.Panel, ...],
    fonts: Mapping[str, ResolvedFont],
    clip_art: Mapping[int, str] | None = None,
    images: Mapping[uuid.UUID, ImageSource] | None = None,
) -> tuple[FieldSlot, ...]:
    """Locate every personalised field in the master and work out the room it has.

    One :func:`~app.services.design_metrics.measure_design` of the master, whose per-object extents
    place each field on a panel (:func:`~app.core.panels.panel_of`) — the same measured geometry the
    validator's bounds check uses, so a field is judged against the panel it will actually print on
    rather than one derived from the coordinates the client declared (Rule 3).

    **A field that inks nothing in the master has no measured box**, which happens whenever the
    placeholder is blank — a perfectly reasonable way to draw a name field. Its panel is then taken
    from its placement point, which is where the substituted text will start.

    A field whose object sits on no panel at all is **skipped**: the design is already
    unmanufacturable and :func:`~app.services.design_validation.validate_design` says so with
    ``design.object_out_of_bounds``. Reporting it again per row, sixty times, would bury the row
    problems the representative can actually act on.

    Objects the renderer skips are skipped here too (``visible is False``), so a hidden field cannot
    block a checkout over ink that is never laid down.

    **The room is the panel's run, capped by where the field actually sits.** The editor's own cap
    (:func:`~app.core.textfit.platen_run_length`) is the panel's ceiling and knows nothing about
    position — the editor does not need it to, because it *clamps a growing box back inside the
    panel*, which the server cannot do to a name it is only measuring. So the ceiling is taken
    together with :func:`_forward_headroom`: how far the run can still travel before it leaves the
    panel. Without that, a field anchored near a panel's far edge would be told it has the whole
    1600 mm strip, and the row would pass the table only for T7's validator to refuse the derived
    design with ``design.object_out_of_bounds`` — a checkout blocked by a message about the design
    when the fact is about the row.
    """
    width_mm, height_mm = panels.canvas_size(layout)
    metrics = design_metrics.measure_design(
        master_canvas,
        width_mm=width_mm,
        height_mm=height_mm,
        fonts=fonts,
        clip_art=dict(clip_art or {}),
        images=dict(images or {}),
    )
    boxes = {bounds.object_index: bounds for bounds in metrics.bounds}

    slots: list[FieldSlot] = []
    for index, obj in enumerate(canvas_objects(master_canvas)):
        key = personalization_field(obj)
        if key is None or not is_text(obj) or obj.get("visible") is False:
            continue
        panel = _panel_of_object(obj, boxes.get(index), layout)
        if panel is None:
            continue
        font_size_mm = fnum(obj, "fontSize", 0.0)
        if font_size_mm <= 0:
            continue  # inks nothing at any value; the renderer drops it too
        family = str(obj.get("fontFamily") or "").strip()
        angle_deg = fnum(obj, "angle", 0.0)
        scale_x = abs(fnum(obj, "scaleX", 1.0)) or 1.0
        ceiling = textfit.platen_run_length(
            panel.width_mm, panel.height_mm, angle_deg, _cross_axis_mm(obj, font_size_mm)
        )
        spent = _master_run_mm(obj, fonts.get(family), font_size_mm, scale_x)
        headroom = _forward_headroom(obj, boxes.get(index), panel, angle_deg)
        slots.append(
            FieldSlot(
                object_index=index,
                key=key,
                panel_index=panel.index,
                font_family=family,
                font_size_mm=font_size_mm,
                scale_x=scale_x,
                char_spacing=fnum(obj, "charSpacing", 0.0),
                declared_direction=str(obj.get("direction") or "").lower(),
                run_length_mm=min(ceiling, spent + headroom),
            )
        )
    return tuple(slots)


def _master_run_mm(
    obj: dict, font: ResolvedFont | None, font_size_mm: float, scale_x: float
) -> float:
    """How much run the master's own placeholder already spends, in canvas millimetres.

    The headroom below is measured from the *ink the master already lays down*, so the room a
    substituted name has is that ink's run plus whatever is left in front of it. Measured through
    the shaper, like everything else here; a master with no font resolved (a caller error the
    validator reports as ``design.font_not_found``) spends nothing, which understates the room and
    so errs toward flagging a row rather than passing one.

    Measured as **one run**, which is what a name field is. A placeholder long enough to wrap would
    be counted as though it were on one line and so overstate the room — bounded by the panel's own
    ceiling, and not a case a field the customer intends to fill with a name can reach.
    """
    if font is None:
        return 0.0
    text = str(obj.get("text") or "")
    if not text:
        return 0.0
    return (
        advance_mm(
            text,
            font,
            font_size_mm=font_size_mm,
            direction=scene.resolve_direction(text, str(obj.get("direction") or "").lower()),
            letter_spacing_mm=scene.tracking_mm(fnum(obj, "charSpacing", 0.0), font_size_mm),
        )
        * scale_x
    )


def _forward_headroom(
    obj: dict,
    bounds: design_metrics.ObjectBounds | None,
    panel: panels.Panel,
    angle_deg: float,
) -> float:
    """How much further the run can travel before it leaves ``panel``, in canvas millimetres.

    **Forward only, along the object's own baseline.** Fabric pins a Textbox by its ``left``/``top``
    and grows its *width*, so a longer line extends away from the anchor in the object's local +x —
    which the placement transform turns into ``(cos angle, sin angle)`` in canvas space. That holds
    whatever the alignment: a right-aligned line ends at the box's right edge, and the right edge is
    what moves. (Verified against the renderer in ``tests/test_personalization_rows.py``, which
    measures the same object at two lengths and checks which corner moved.)

    Growing by ``L`` moves the leading edge ``L·|cos|`` horizontally and ``L·|sin|`` vertically, so
    each axis contributes ``headroom / |component|`` and the axis that runs out first wins. An axis
    the run does not move along imposes no limit, which is why the axis-aligned case reduces to a
    single term — the same degenerate handling :func:`~app.core.textfit.platen_run_length` makes.
    """
    radians = math.radians(angle_deg)
    ux = math.cos(radians)
    uy = math.sin(radians)
    if bounds is not None:
        min_x, min_y = bounds.min_x_mm, bounds.min_y_mm
        max_x, max_y = bounds.max_x_mm, bounds.max_y_mm
    else:
        # A blank placeholder inks nothing, so the run starts at the object's own anchor.
        min_x = max_x = fnum(obj, "left", 0.0)
        min_y = max_y = fnum(obj, "top", 0.0)

    horizontal = math.inf
    if ux > _AXIS_EPSILON:
        horizontal = (panel.right_mm - max_x) / ux
    elif ux < -_AXIS_EPSILON:
        horizontal = (min_x - panel.left_mm) / -ux

    vertical = math.inf
    if uy > _AXIS_EPSILON:
        vertical = (panel.bottom_mm - max_y) / uy
    elif uy < -_AXIS_EPSILON:
        vertical = (min_y - panel.top_mm) / -uy

    return max(0.0, min(horizontal, vertical))


def _panel_of_object(
    obj: dict, bounds: design_metrics.ObjectBounds | None, layout: tuple[panels.Panel, ...]
) -> panels.Panel | None:
    """The panel this field prints on — from its measured ink, or its anchor when it inks none."""
    if bounds is not None:
        box = panels.Box(bounds.min_x_mm, bounds.min_y_mm, bounds.max_x_mm, bounds.max_y_mm)
    else:
        left = fnum(obj, "left", 0.0)
        top = fnum(obj, "top", 0.0)
        box = panels.Box(left, top, left, top)
    return panels.panel_of(box, layout)


def _cross_axis_mm(obj: dict, font_size_mm: float) -> float:
    """One line's height across the run, in canvas mm — the same figure the editor feeds the cap.

    The editor passes ``textbox.getScaledHeight()``; for the single line a name field holds, that is
    Fabric's own line height (``fontSize × 1.16 × lineHeight``) times ``scaleY``. Feeding it in is
    what stops a tall line of type being promised run length it would have to leave the panel to
    use.
    """
    line_height = fnum(obj, "lineHeight", FABRIC_DEFAULT_LINE_HEIGHT)
    return font_size_mm * FABRIC_FONT_SIZE_MULT * line_height * abs(fnum(obj, "scaleY", 1.0))


def verdict_for_row(
    slots: Sequence[FieldSlot],
    values: Mapping[str, str],
    *,
    fonts: Mapping[str, ResolvedFont],
    min_text_height_mm: float,
    row_index: int = 0,
) -> RowVerdict:
    """Judge one graduate's row against the master's fields (§7 item 3).

    ``values`` maps a field key to this row's string. A key the master does not declare is ignored
    here — mapping a spreadsheet's headers onto field keys is the import step's job (T4), and a
    stray column is not a fact about the graduate.

    ``min_text_height_mm`` is the §5.4 ``configurator.min_text_height_mm`` Setting (Rule 4). **Zero
    means the hard tier is off**, exactly as the validator's own threshold reader treats an absent
    row: what counts as too small to press is measured on the shop's equipment, and with no number
    recorded every overflow is a shrink warning rather than a block.
    """
    issues: list[RowIssue] = []
    fitted: dict[int, float] = {}

    for slot in slots:
        value = str(values.get(slot.key, "") or "").strip()
        if not value:
            # An unfilled field is not left blank on the garment — `substitute` leaves the object
            # exactly as the master drew it, so the *placeholder* is what gets pressed. A stole
            # reading "اسم الخريج" is unfixable once the press has closed, so this blocks the order
            # rather than warning about it (decided with the product owner, 2026-08-30).
            issues.append(
                RowIssue(
                    code=ROW_FIELD_EMPTY,
                    severity="error",
                    field=slot.key,
                    object_index=slot.object_index,
                )
            )
            continue

        font = fonts.get(slot.font_family)
        if font is None:
            # The master's own font is missing from the resolved set — a caller error, not a row
            # error, and one `design_validation` already refuses with `design.font_not_found`.
            # Silently skipping is the only alternative that does not blame the graduate.
            continue

        missing = unsupported_characters(
            value, font, direction=scene.resolve_direction(value, slot.declared_direction)
        )
        if missing:
            issues.append(
                RowIssue(
                    code=ROW_UNSUPPORTED_CHARACTERS,
                    severity="error",
                    field=slot.key,
                    object_index=slot.object_index,
                    characters=missing,
                )
            )

        size = _fitted_size(slot, value, font)
        if size is None:
            continue  # fits as drawn
        if size >= min_text_height_mm:
            issues.append(
                RowIssue(
                    code=ROW_TEXT_SHRUNK,
                    severity="warning",
                    field=slot.key,
                    object_index=slot.object_index,
                    fitted_size_mm=size,
                )
            )
            fitted[slot.object_index] = size
        else:
            issues.append(
                RowIssue(
                    code=ROW_TEXT_OVERFLOW,
                    severity="error",
                    field=slot.key,
                    object_index=slot.object_index,
                    required_size_mm=size,
                )
            )
            # Recorded at the floor, not at the size that would have fitted: the row is blocked, so
            # nothing will be pressed from it, and a preview (T13) should show the smallest legible
            # type rather than something no press could hold.
            fitted[slot.object_index] = min_text_height_mm

    return RowVerdict(row_index=row_index, issues=tuple(issues), fitted_sizes=fitted)


def verdicts_for_rows(
    slots: Sequence[FieldSlot],
    rows: Iterable[Mapping[str, str]],
    *,
    fonts: Mapping[str, ResolvedFont],
    min_text_height_mm: float,
) -> list[RowVerdict]:
    """One verdict per row, in order — the whole table's answer (§7 item 3)."""
    return [
        verdict_for_row(
            slots,
            values,
            fonts=fonts,
            min_text_height_mm=min_text_height_mm,
            row_index=row_index,
        )
        for row_index, values in enumerate(rows)
    ]


def _fitted_size(slot: FieldSlot, value: str, font: ResolvedFont) -> float | None:
    """The font size this value needs to fit the field's run, or ``None`` if it fits as drawn.

    **Auto-shrink, never grow** (phase-6 Q10): a short name is not blown up to fill the panel, which
    would make a three-letter name enormous beside its neighbours.

    Solved in closed form rather than searched. A run's advance is *proportional* to the font size —
    harfbuzz advances are font units scaled by ``size / upem``, and Fabric's ``charSpacing`` is
    1/1000 **em**, so the tracking scales with the size too — which makes the required size simply
    ``size × room / advance``. The result is then verified by re-measuring, and nudged down a
    hair's breadth at most :data:`_VERIFY_STEPS` times, so a float's last bit cannot leave a name
    one micrometre over the platen.
    """
    room = slot.run_length_mm / slot.scale_x
    if room <= 0:
        return None  # no room at any size; the design's own bounds check owns this failure
    at_master = _advance(slot, value, font, slot.font_size_mm)
    if at_master <= 0 or at_master <= room:
        return None

    size = slot.font_size_mm * room / at_master
    for _ in range(_VERIFY_STEPS):
        if _advance(slot, value, font, size) <= room:
            break
        size *= _VERIFY_SHRINK
    return size


def _advance(slot: FieldSlot, value: str, font: ResolvedFont, font_size_mm: float) -> float:
    """The shaped pen advance of ``value`` at ``font_size_mm``, in the object's local millimetres.

    Read through the renderer's own direction and tracking rules
    (:func:`~app.services.render.scene.resolve_direction`,
    :func:`~app.services.render.scene.tracking_mm`) so the name is measured exactly as it will be
    drawn — the §5.8-5 requirement that the bounds be recomputed with harfbuzz metrics, applied to
    the one string the master never saw.
    """
    if not math.isfinite(font_size_mm) or font_size_mm <= 0:
        return math.inf
    return advance_mm(
        value,
        font,
        font_size_mm=font_size_mm,
        direction=scene.resolve_direction(value, slot.declared_direction),
        letter_spacing_mm=scene.tracking_mm(slot.char_spacing, font_size_mm),
    )
