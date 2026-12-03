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

**The same measurement also sizes the derived box** (phase-6 T16). Not measuring against the
master's ``width`` was right; *keeping* it was not. A derived canvas that inherited the
placeholder-hugging width had the renderer wrap every longer name at it — mid-word on a side panel,
because ``splitByGrapheme`` is on there — on rows this module had called ``ok``. So a verdict now
also answers "how wide is this graduate's box", with :func:`~app.core.textfit.fit_box_width`, the
twin of the editor's own auto-fit. The cap is the same ``run_length_mm``, which is what makes the
widening safe: a box that cannot exceed the room its field was measured against cannot push ink off
the panel that room was measured from.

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
from app.core.fabric import (
    canvas_objects,
    curvature,
    fnum,
    is_text,
    is_textbox,
    personalization_field,
)
from app.services import design_metrics
from app.services.render import scene
from app.services.render.fonts import ResolvedFont
from app.services.render.scene import (
    FABRIC_DEFAULT_LINE_HEIGHT,
    FABRIC_FONT_SIZE_MULT,
    ImageSource,
)
from app.services.render.shaping import advance_mm, face_metrics, unsupported_characters

# --- Error codes (machine keys the client localizes; no user-facing literals) ------------------

ROW_FIELD_EMPTY = "personalization.row_field_empty"
ROW_UNSUPPORTED_CHARACTERS = "personalization.row_unsupported_characters"
ROW_TEXT_SHRUNK = "personalization.row_text_shrunk"
ROW_TEXT_OVERFLOW = "personalization.row_text_overflow"
ROW_OFF_PANEL = "personalization.row_off_panel"
ROW_NO_INK = "personalization.row_no_ink"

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
    # Whether this field's box is re-sized to the graduate's name in the derived canvas (T16).
    # Resolved in :func:`field_slots`; see there for the four things that turn it off.
    refits_box: bool = False
    # Whether the master breaks this field's lines by grapheme (a side panel's §5.4 single-line
    # auto-fit) or by word. The renderer's wrap tokenises by it, so the box width must too.
    split_by_grapheme: bool = False
    # The master's own object, as `canvas_objects` yields it. Carried so :func:`derived_object` can
    # rebuild exactly what `personalization.derive_canvas` will write for this row and measure that
    # (T1) — a placement check on a reconstruction of the object would be a second model of the very
    # disagreement this check exists to catch. Read-only: `derived_object` copies before writing.
    master_object: dict = field(default_factory=dict)


@dataclass(frozen=True)
class RowIssue:
    """One thing wrong with one row, in one field (§7 item 3).

    ``characters`` names the glyphs the font cannot draw; ``fitted_size_mm`` is the size a shrunk
    name will be pressed at; ``required_size_mm`` is the size an over-long name *would* have needed,
    which is below the §5.4 minimum by definition — it is reported so the representative can see how
    far past the limit the name is rather than being told only that it failed.
    ``off_panel_mm`` is how far this graduate's ink would fall outside every print area (T1) — the
    same measure ``design.stale_placement`` reads, reported here because "outside" and "outside by a
    tenth of a millimetre" call for different actions from the person reading the table.
    """

    code: str
    severity: Severity
    field: str
    object_index: int
    characters: tuple[str, ...] = ()
    fitted_size_mm: float | None = None
    required_size_mm: float | None = None
    off_panel_mm: float | None = None


@dataclass(frozen=True)
class RowVerdict:
    """What the server has to say about one graduate's row.

    ``fitted_sizes`` maps a master object index to the font size that object must be pressed at for
    this row (phase-6 Q10 — auto-shrink, never grow). Only objects whose size actually changed
    appear; an absent index means the master's own size stands. T7 bakes these into the derived
    canvas, so the preview, the proof and the cut file all carry one number.

    ``fitted_widths`` maps the same index space to the **box width** that object gets for this row
    (T16), which is what stops the renderer wrapping a name at the width the master's placeholder
    happened to need. Unlike ``fitted_sizes`` it is present whenever the field re-fits and the row
    has a value, including when nothing shrank — a name that fits at full size is exactly the case
    that used to come off the press on three lines.
    """

    row_index: int
    issues: tuple[RowIssue, ...] = ()
    fitted_sizes: Mapping[int, float] = field(default_factory=dict)
    fitted_widths: Mapping[int, float] = field(default_factory=dict)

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

    **And by where the box starts** — a third term, added at T16 with the box re-fit. The headroom
    above is measured forward from the master's *ink*, on the assumption that the ink's run is the
    advance :func:`_master_run_mm` measures. That assumption fails for a placeholder long enough to
    wrap in its own box: the wrapped ink is only one line long down the run while the advance counts
    the whole string, and the difference is room the field does not have. Taking the headroom from
    the object's **anchor** as well bounds it from the other side — the box starts there whatever
    the ink does. The two agree to within a glyph's bearing on any field the editor drew (the
    anchored term is the tighter by that bearing, so the room is conservative by a couple of
    millimetres rather than optimistic by thirty). It matters because the same number now sizes the
    derived box: without it, a name shrunk to fill an overstated run was measured ending 1630.9 mm
    down a 1600 mm strip.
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
            panel.width_mm,
            panel.height_mm,
            angle_deg,
            _cross_axis_mm(obj, font_size_mm, fonts.get(family)),
        )
        spent = _master_run_mm(obj, fonts.get(family), font_size_mm, scale_x)
        headroom = _forward_headroom(obj, boxes.get(index), panel, angle_deg)
        anchored = _forward_headroom(obj, None, panel, angle_deg)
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
                run_length_mm=min(ceiling, spent + headroom, anchored),
                refits_box=_refits_box(obj, panel),
                split_by_grapheme=bool(obj.get("splitByGrapheme")),
                master_object=obj,
            )
        )
    return tuple(slots)


def _refits_box(obj: dict, panel: panels.Panel) -> bool:
    """Whether this field's box is re-sized to the graduate's name (T16).

    The editor's own auto-fit rule, read off the master rather than re-decided
    (``components/configurator/StoleCanvas.tsx``, ``autoFitWidth``). Four things turn it off, and
    each of them is a case where the master's ``width`` is a **choice** rather than a leftover:

    * **Not a ``Textbox``.** ``Text`` and ``IText`` never wrap, so ``width`` does not bound a line;
      writing one would only move an alignment offset.
    * **``autoFitWidth`` is ``False``.** Dragging the ml/mr handle is the editor's deliberate
      "I want this width" gesture, and it is serialized precisely so it survives to here.
    * **The panel wraps** (the back yoke). There the editor sets the box to the panel's *whole* run
      and lets the text break at word boundaries, which is the intended layout for a wide centred
      panel; hugging would defeat it and turn a two-line inscription into one long line.
    * **The text is curved.** An arc's length *is* the box width
      (:func:`~app.services.render.curve.arc_for`), so re-sizing the box moves every glyph onto a
      different circle — and this module's run-length model describes a straight line, not an arc.
      Curved fields therefore keep exactly the behaviour they had before T16. (Curve is Latin-only,
      §5.8-4, so this is rare rather than theoretical.)
    """
    if not is_textbox(obj):
        return False
    if obj.get("autoFitWidth") is False:
        return False
    if panel.wraps:
        return False
    return curvature(obj) == 0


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


def _cross_axis_mm(obj: dict, font_size_mm: float, font: ResolvedFont | None) -> float:
    """One line's ink height across the run, in canvas mm — what the editor now feeds the cap.

    :func:`~app.core.textfit.cross_axis_band` at the object's own size and ``lineHeight``, times
    ``scaleY`` — the same band ``StoleCanvas.inkBand`` reserves, so a name the editor drew and a
    name this module measures are promised the same room.

    **It used to be Fabric's line box** (``fontSize × 1.13 × lineHeight``), which for the seeded
    Amiri at 50 mm is 65.5 mm against the band's 87.9 — the height a line of type *declares* rather
    than the height it *inks*. Understating it promised a diagonal run length it would have to leave
    the panel to use. (At the axis-aligned angles a stole print actually uses,
    :func:`~app.core.textfit.platen_run_length` drops the cross term entirely, so this changes
    nothing there; it tightens the diagonals, correctly.)

    A field whose font the caller did not resolve falls back to Fabric's line box: it is a design
    ``design.font_not_found`` already refuses, and inventing metrics for a face this server does not
    have would be worse than the estimate.
    """
    line_height = fnum(obj, "lineHeight", FABRIC_DEFAULT_LINE_HEIGHT)
    scale_y = abs(fnum(obj, "scaleY", 1.0))
    if font is None:
        return font_size_mm * FABRIC_FONT_SIZE_MULT * line_height * scale_y
    metrics = face_metrics(font, font_size_mm=font_size_mm)
    top, bottom = textfit.cross_axis_band(
        font_size_mm=font_size_mm,
        line_height=line_height,
        ascent_mm=metrics.ascent_mm,
        descent_mm=metrics.descent_mm,
    )
    return (bottom - top) * scale_y


def verdict_for_row(
    slots: Sequence[FieldSlot],
    values: Mapping[str, str],
    *,
    fonts: Mapping[str, ResolvedFont],
    layout: tuple[panels.Panel, ...],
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

    ``layout`` is the master's panel geometry, and it is here for the *last* question this asks:
    once the name has been sized and boxed, does its ink still land on a panel
    (:func:`_placement_issue`, phase-7 T1)? Every other check measures the run the name grows
    **along**; that one measures the axis it is tall **in**, and its absence is what let six
    graduates of sixty reach the press with no cut file and nothing anywhere saying so.
    """
    issues: list[RowIssue] = []
    fitted: dict[int, float] = {}
    widths: dict[int, float] = {}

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
            pressed_size = slot.font_size_mm  # fits as drawn
        elif size >= min_text_height_mm:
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
            pressed_size = size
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
            pressed_size = min_text_height_mm

        # **The box, not just the type** (T16). Solved at the size that will actually be pressed —
        # the shrink above, or the master's own — because a box hugging the name at one size is the
        # wrong width at another. Computed for every row that has a value, including the ones with
        # no issue at all: a name longer than the placeholder but well inside its panel is precisely
        # the row that used to press on three lines with a clean verdict beside it.
        box = _fitted_width(slot, value, font, pressed_size)
        if box is not None:
            widths[slot.object_index] = box

        # **And finally the other axis** (T1). Everything above measures the run the name grows
        # along; this asks whether the ink it lays down still lands on a panel. Skipped when the
        # field has already failed: the size recorded then is the §5.4 floor rather than anything
        # that will be pressed, so placing a name at it would report a millimetre figure about a
        # stole nobody is making. The run-axis refusal is the one the representative acts on.
        if not any(issue.severity == "error" for issue in issues if issue.field == slot.key):
            placement = _placement_issue(
                slot,
                value,
                font=font,
                font_size_mm=fitted.get(slot.object_index),
                width_mm=widths.get(slot.object_index),
                layout=layout,
            )
            if placement is not None:
                issues.append(placement)

    return RowVerdict(
        row_index=row_index,
        issues=tuple(issues),
        fitted_sizes=fitted,
        fitted_widths=widths,
    )


def verdicts_for_rows(
    slots: Sequence[FieldSlot],
    rows: Iterable[Mapping[str, str]],
    *,
    fonts: Mapping[str, ResolvedFont],
    layout: tuple[panels.Panel, ...],
    min_text_height_mm: float,
) -> list[RowVerdict]:
    """One verdict per row, in order — the whole table's answer (§7 item 3)."""
    return [
        verdict_for_row(
            slots,
            values,
            fonts=fonts,
            layout=layout,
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


def _fitted_width(
    slot: FieldSlot, value: str, font: ResolvedFont, font_size_mm: float
) -> float | None:
    """The box width this value gets in the derived canvas, or ``None`` to leave the master's (T16).

    :func:`~app.core.textfit.fit_box_width` over the width the name needs to stay on one line —
    the same call the editor makes while the customer types, on the same two constants, so a name
    typed into the editor and a name substituted from a spreadsheet produce the same box.

    **That width is :func:`~app.services.render.scene.single_line_width_mm`, not the run's
    advance.** The renderer's wrap is greedy and measures prefixes, and a shaped Arabic advance is
    not monotonic in prefix length, so a box hugged to the whole run can still break one letter from
    the end. Asking the module that owns the wrap is what keeps the two from disagreeing.

    **Capped at the field's own room, which is what makes widening safe.** It is the same
    ``run_length_mm`` the *name* was judged against, and using one number for both is the point: a
    box that cannot exceed the room its content was measured against cannot carry ink past the
    panel edge either, so T7's re-validation of the derived design
    (``design.object_out_of_bounds``) sees nothing new. That is also why :func:`field_slots` bounds
    that room by the anchor as well as by the ink — see there. The slack sits between the last
    glyph and the box edge and inks nothing, so it does not enter the bounds check at all.

    ``None`` in the two degenerate cases: a field the caller has already decided not to re-fit, and
    a field with no room at all — the latter is a design whose own bounds check is failing, and
    clamping its box to the 20 mm floor would be this module answering a question it was not asked.
    """
    if not slot.refits_box:
        return None
    room = slot.run_length_mm / slot.scale_x
    if room <= 0:
        return None
    return textfit.fit_box_width(
        line_width_mm=scene.single_line_width_mm(
            value,
            font,
            font_size_mm=font_size_mm,
            direction=scene.resolve_direction(value, slot.declared_direction),
            letter_spacing_mm=scene.tracking_mm(slot.char_spacing, font_size_mm),
            split_by_grapheme=slot.split_by_grapheme,
        ),
        max_width_mm=room,
    )


def derived_object(
    slot: FieldSlot,
    value: str,
    *,
    font_size_mm: float | None = None,
    width_mm: float | None = None,
) -> dict:
    """The object ``personalization.derive_canvas`` will write for this row, on its own (T1).

    The same three writes that function makes over a whole canvas — the substituted ``text``, and
    the solved ``fontSize`` / ``width`` when the verdict solved one — applied to the single object
    this slot stands for. ``tests/test_personalization_rows.py`` pins the two against each other,
    because a placement check run on a *reconstruction* of the derived object would be a second
    model of exactly the ink/box disagreement it exists to catch.

    Non-finite and non-positive numbers are ignored rather than written, matching ``derive_canvas``:
    an object that inks nothing is a case the renderer already handles, and it must not become one
    by way of a bad float.

    The master's object is copied, never mutated — one master is derived into dozens of rows.
    """
    obj = dict(slot.master_object)
    obj["text"] = value
    for prop, number in (("fontSize", font_size_mm), ("width", width_mm)):
        if number is not None and math.isfinite(number) and number > 0:
            obj[prop] = number
    return obj


def _placement_issue(
    slot: FieldSlot,
    value: str,
    *,
    font: ResolvedFont,
    font_size_mm: float | None,
    width_mm: float | None,
    layout: tuple[panels.Panel, ...],
) -> RowIssue | None:
    """What is wrong with where this row's ink lands, or ``None`` when nothing is (T1).

    **The check the class flow was missing.** ``field_slots`` measures how much *run* a field has
    and :func:`_fitted_size` shrinks the name into it; neither asks what happens across the run.
    On the seeded Amiri the renderer inks 0.30 mm further across that axis than the placement left
    room for (:func:`~app.core.textfit.cross_axis_band`), and on a side print that axis is canvas x,
    so six graduates of sixty inked to x = −0.10 mm against a panel starting at x = 0,
    :func:`~app.core.panels.panel_of` answered ``None``, and the renderer emitted no cut file for
    them while still emitting a weeding guide. Nothing refused the order, because nothing measured
    this.

    **Two steps, and the order is what keeps it both correct and affordable.**
    :func:`~app.services.render.scene.text_ink_bound` is a cheap over-estimate; if *it* fits a panel
    the ink certainly does, and a correctly placed roster of sixty answers here for about 3 ms. Only
    a row the bound cannot clear is measured through
    :func:`~app.services.design_metrics.measure_design` — the renderer itself, which decides.
    **No graduate is ever refused on the estimate**, which matters: a false refusal at a quarter
    of a millimetre would be the same defect as the one this fixes, aimed at the customer instead
    of the shop.

    **And a value that draws no glyphs at all is refused here too**, with ``ROW_NO_INK``. It is the
    same defect one step further on: the cell is not empty, so the empty-cell rule above passes it,
    but the stole comes off the press blank and the class arrives fifty-nine strong. The usual cause
    is an invisible mark — a lone right-to-left override, a stray zero-width joiner pasted out of a
    spreadsheet — which ``str.strip()`` does not remove and no font draws.
    """
    obj = derived_object(slot, value, font_size_mm=font_size_mm, width_mm=width_mm)

    bound = scene.text_ink_bound(obj, font)
    if bound is not None and panels.panel_of(bound, layout) is not None:
        return None

    canvas_width_mm, canvas_height_mm = panels.canvas_size(layout)
    metrics = design_metrics.measure_design(
        {"objects": [obj]},
        width_mm=canvas_width_mm,
        height_mm=canvas_height_mm,
        fonts={slot.font_family: font},
    )
    if not metrics.bounds:
        return RowIssue(
            code=ROW_NO_INK,
            severity="error",
            field=slot.key,
            object_index=slot.object_index,
        )

    measured = metrics.bounds[0]
    box = panels.Box(measured.min_x_mm, measured.min_y_mm, measured.max_x_mm, measured.max_y_mm)
    if panels.panel_of(box, layout) is not None:
        return None
    return RowIssue(
        code=ROW_OFF_PANEL,
        severity="error",
        field=slot.key,
        object_index=slot.object_index,
        off_panel_mm=panels.overshoot_mm(box, layout),
    )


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
