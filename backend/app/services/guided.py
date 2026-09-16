"""Guided orders — a stole ordered by answering questions instead of drawing (T43).

**Why this exists.** The configurator (§5) asks the customer to design. Plenty of customers want a
personal stole and not a design tool, and the product owner asked for a stepped flow for them
(2026-09-16): pick the cut, the colour and the print method, say what goes on each side, pick the
colours, order. The shop then finishes the artwork — in the store's own editor, or by hand in a
cutter/design app.

**The answers become a real design, and that is the whole idea.** This module lays the customer's
text out on the stole's panels and hands the result to :func:`app.services.design.create_design`,
so a guided order *is* a configured-design order from that point on: the same Rule-3 validation, the
same §4 pricing, the same cart line, the same §8 proof gate and the same §6 production files. A
second kind of order line — priced, proofed and manufactured by a parallel path — would have been
far more code and a second place for every one of those rules to drift.

**The layout mirrors the editor's, deliberately.** ``StoleCanvas.addText`` + ``applyPanelDefaults``
turn text along a side strip and leave it horizontal on a back yoke, auto-fit the box to its
content, and cap it at the platen run (``lib/canvas/text-fit.ts``). The same three decisions are
made here, from the same panel geometry, so what the shop opens in the editor is a design that looks
drawn rather than generated — and the customer's own words are kept beside it (:class:`Brief`) so
staff can always see what was asked for, however much the artwork is then adjusted.

**What this module does not decide.** Whether the stole exists, whether the method is allowed on it,
whether a font is real, whether a vinyl colour is in stock or within the §5.1 cap, whether the ink
lands inside the print area: every one of those is ``design_validation``'s (Rule 3), reached through
``create_design``. This module refuses only what it alone can see — a panel that is not on this
stole, and a brief with nothing to print.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import panels as panel_geometry
from app.core import textfit
from app.core.panels import TextAlign, TextOrientation
from app.models.configurator import DesignFont, PrintMethod, StoleBase, StoleStyle
from app.models.design import Design
from app.services import design as design_service
from app.services import design_metrics, stole_layout
from app.services.render import scene

#: A quarter turn: what ``ALONG_LENGTH`` means as an angle. The twin of ``ALONG_LENGTH_ANGLE`` in
#: ``lib/canvas/panels.ts``, and the definition is ``core/panels``'s own — *"a side print: the text
#: is turned 90° and runs down the strip"*.
ALONG_LENGTH_ANGLE_DEG = 90.0

#: The size a new text box starts at, in millimetres — ``DEFAULT_FONT_SIZE_MM`` in ``StoleCanvas``.
#: Text only ever shrinks from here (the editor's auto-fit rule, phase-6 Q10): a short word is not
#: blown up to fill a 1.6 m strip.
DEFAULT_FONT_SIZE_MM = 50.0

#: The margin kept between the customer's text and the platen edge, in millimetres. The seeded
#: templates start their text 20 mm down a side strip; matching them is what makes a generated draft
#: sit where a shop-authored one does. It is also the slack that absorbs the difference between this
#: module's estimate of a line's height and the renderer's exact measurement of it.
PANEL_INSET_MM = 20.0

#: The §7 field key a "one name per graduate" side is marked with. One key, because the guided flow
#: asks for one name; the editor remains the way to mark anything more elaborate.
NAME_FIELD_KEY = "name"

#: Fabric's ``textAlign`` for each panel's ``default_align`` (``core/panels``). The editor stamps
#: the same mapping in ``applyPanelDefaults``; the names differ because one vocabulary is logical
#: (start/end, which flips under RTL) and Fabric's is physical.
_ALIGN = {TextAlign.start: "left", TextAlign.center: "center", TextAlign.end: "right"}

#: How many times a solved font size is re-measured and nudged down — ``personalization_rows``'s
#: verify loop, for the same reason: a float's last bit must not leave text a micrometre over the
#: platen.
_VERIFY_STEPS = 3
_VERIFY_SHRINK = 0.999


class GuidedError(Exception):
    """A brief this module can refuse on its own. ``code`` is the machine key the router maps."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


PANEL_NOT_FOUND = "guided.panel_not_found"
NOTHING_TO_PRINT = "guided.nothing_to_print"
TOO_MANY_NAME_FIELDS = "guided.too_many_name_fields"
FONT_UNAVAILABLE = "guided.font_unavailable"


@dataclass(frozen=True)
class SideBrief:
    """What the customer asked for on one side of the stole."""

    panel_index: int
    text: str
    font_family: str
    fill: str
    #: Whether this side carries the graduate's name — the §7 field a class list fills in per stole.
    personalise: bool = False


@dataclass(frozen=True)
class Brief:
    """The customer's answers, kept beside the design they produced.

    Frozen onto the order at checkout (``services/checkout``), so staff read the request itself
    rather than inferring it from artwork that has since been adjusted.
    """

    sides: tuple[SideBrief, ...]
    note: str | None = None
    #: A logo or sketch the customer uploaded for the shop to work from. **Not placed on the
    #: canvas**: on vinyl it cannot be printed at all (§5.7 allows images on sublimation only), so
    #: it travels as a reference for the designer rather than as ink nobody validated.
    reference_asset_id: uuid.UUID | None = None

    def as_dict(self) -> dict:
        return {
            "sides": [
                {
                    "panel_index": side.panel_index,
                    "text": side.text,
                    "font_family": side.font_family,
                    "fill": side.fill,
                    "personalise": side.personalise,
                }
                for side in self.sides
            ],
            "note": self.note,
            "reference_asset_id": (
                str(self.reference_asset_id) if self.reference_asset_id is not None else None
            ),
        }


async def _load_stole(db: AsyncSession, stole_base_id: int) -> StoleBase | None:
    """The stole with the panel geometry this module lays text out on, or ``None``.

    Not a validation: ``create_design`` re-reads the row and refuses an unknown or retired stole
    with its own ``design.*`` code. This load only needs the style to build against.
    """
    return await db.scalar(
        select(StoleBase)
        .where(StoleBase.id == stole_base_id)
        .options(selectinload(StoleBase.style).selectinload(StoleStyle.panels))
    )


async def _resolve_fonts(db: AsyncSession, families: set[str]) -> dict[str, object]:
    """The verified server binaries for ``families``, so text can be measured before it is placed.

    A family with no row, or no resolvable binary, raises :data:`FONT_UNAVAILABLE` here rather than
    being laid out at a guessed width — the size this module solves *is* a measurement, and one made
    against the wrong font would put ink off the platen for the validator to refuse a step later
    with a message about the design instead of about the font.
    """
    rows = (
        (
            await db.execute(
                select(DesignFont).where(
                    DesignFont.family_name.in_(families), DesignFont.is_active.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    if families - {row.family_name for row in rows}:
        raise GuidedError(FONT_UNAVAILABLE)
    try:
        return design_metrics.resolve_fonts(list(rows))
    except design_metrics.FontUnavailable as exc:
        raise GuidedError(FONT_UNAVAILABLE) from exc


def _line_band_mm(font_size_mm: float) -> float:
    """How tall one line of text stands, across the run — Fabric's own line box.

    The editor asks the object; this module has no Fabric, so it computes the same product
    (``core/textfit``'s two constants, which exist because both tiers need this number). It is an
    estimate by a fraction of a millimetre, which :data:`PANEL_INSET_MM` absorbs — and the
    authority on where ink actually lands remains the validator's measured bounds check (Rule 3).
    """
    return font_size_mm * textfit.FABRIC_FONT_SIZE_MULT * textfit.FABRIC_DEFAULT_LINE_HEIGHT


def _fitted_size_mm(
    text: str,
    font: object,
    *,
    run_mm: float,
    direction: object,
    split_by_grapheme: bool,
) -> float:
    """The font size this text needs to stay inside ``run_mm`` — never larger than the default.

    Solved in closed form and then verified, exactly as ``personalization_rows._fitted_size`` does:
    a shaped run's advance is proportional to the size, so the size the room implies is
    ``size x room / advance``.
    """
    size = DEFAULT_FONT_SIZE_MM
    advance = scene.single_line_width_mm(
        text,
        font,  # type: ignore[arg-type]
        font_size_mm=size,
        direction=direction,  # type: ignore[arg-type]
        letter_spacing_mm=0.0,
        split_by_grapheme=split_by_grapheme,
    )
    if advance <= 0 or advance <= run_mm:
        return size

    size = size * run_mm / advance
    for _ in range(_VERIFY_STEPS):
        if (
            scene.single_line_width_mm(
                text,
                font,  # type: ignore[arg-type]
                font_size_mm=size,
                direction=direction,  # type: ignore[arg-type]
                letter_spacing_mm=0.0,
                split_by_grapheme=split_by_grapheme,
            )
            <= run_mm
        ):
            break
        size *= _VERIFY_SHRINK
    return size


def _text_object(side: SideBrief, panel: panel_geometry.Panel, font: object) -> dict:
    """One side's text as a Fabric object, placed and sized for that panel.

    **Placement follows the panel's own geometry**, which is what keeps the draft inside the print
    area without a clamp: a side strip runs the text along its length (a quarter turn, the run being
    the panel's height) and centres the line band across its width; a back yoke leaves the text
    horizontal and centres it vertically. Both keep :data:`PANEL_INSET_MM` off every edge.

    The two custom properties the editor serialises ride along — ``autoFitWidth`` so the box keeps
    hugging its content when staff retype it, and ``panelRole`` so a later style switch can match
    this side to the same side of another cut.
    """
    along = panel.orientation is TextOrientation.along_length
    angle = ALONG_LENGTH_ANGLE_DEG if along else 0.0
    split_by_grapheme = not panel.wraps
    direction = scene.resolve_direction(side.text, "rtl")

    run_mm = max(0.0, (panel.height_mm if along else panel.width_mm) - 2 * PANEL_INSET_MM)
    font_size_mm = _fitted_size_mm(
        side.text,
        font,
        run_mm=run_mm,
        direction=direction,
        split_by_grapheme=split_by_grapheme,
    )
    band_mm = _line_band_mm(font_size_mm)
    width_mm = textfit.fit_box_width(
        line_width_mm=scene.single_line_width_mm(
            side.text,
            font,  # type: ignore[arg-type]
            font_size_mm=font_size_mm,
            direction=direction,  # type: ignore[arg-type]
            letter_spacing_mm=0.0,
            split_by_grapheme=split_by_grapheme,
        ),
        max_width_mm=run_mm,
    )

    if along:
        # Turned 90°, the box grows down the strip from its anchor and reaches *back* across it by
        # one line band, so the anchor sits one band past the centre line.
        left = panel.left_mm + (panel.width_mm + band_mm) / 2
        top = panel.top_mm + PANEL_INSET_MM
    else:
        left = panel.left_mm + PANEL_INSET_MM
        top = panel.top_mm + (panel.height_mm - band_mm) / 2

    obj: dict = {
        "type": "textbox",
        "text": side.text,
        "fontFamily": side.font_family,
        "fontSize": font_size_mm,
        "fill": side.fill,
        "left": left,
        "top": top,
        "width": width_mm,
        "angle": angle,
        "textAlign": _ALIGN.get(panel.default_align, "left"),
        "direction": direction,
        "splitByGrapheme": split_by_grapheme,
        # §5.8 item 2: tracking is locked to 0 for Arabic, and nothing sets it for Latin either.
        "charSpacing": 0,
        "autoFitWidth": True,
        "panelRole": panel.role.value,
    }
    if side.personalise:
        obj["personalizationField"] = NAME_FIELD_KEY
    return obj


async def build_canvas(db: AsyncSession, *, stole: StoleBase, brief: Brief) -> dict:
    """The canvas a brief describes: one text object per side the customer filled in.

    Raises :class:`GuidedError` for a panel this stole does not have, a brief that would print
    nothing, or more than one name field.
    """
    if not brief.sides:
        raise GuidedError(NOTHING_TO_PRINT)
    if sum(1 for side in brief.sides if side.personalise) > 1:
        raise GuidedError(TOO_MANY_NAME_FIELDS)

    layout = stole_layout.layout_of_stole(stole)
    for side in brief.sides:
        if side.panel_index < 0 or side.panel_index >= len(layout):
            raise GuidedError(PANEL_NOT_FOUND)

    fonts = await _resolve_fonts(db, {side.font_family for side in brief.sides})
    objects = [
        _text_object(side, layout[side.panel_index], fonts[side.font_family])
        for side in brief.sides
    ]
    # The version Fabric writes, so a canvas built here loads in the editor exactly as a saved one
    # does (`scripts/seed.py` writes the same on every template).
    return {"objects": objects, "version": "6.0.0"}


async def create_guided_design(
    db: AsyncSession,
    owner: design_service.DesignOwner,
    *,
    stole_base_id: int,
    method: PrintMethod,
    brief: Brief,
) -> Design:
    """Lay a brief out and save it as an ordinary design (Rule 3 — validated on the way in).

    Raises :class:`GuidedError` for what this module refuses, and
    :class:`~app.services.design_validation.DesignValidationError` for everything the shared
    validator refuses — the stole, the method, the fonts, the vinyl colours, the bounds.
    """
    stole = await _load_stole(db, stole_base_id)
    if stole is None:
        # Not this module's refusal to make: `create_design` answers a missing or retired stole with
        # `design.stole_not_found`, and one code for one fact is what the customer should be told.
        canvas: dict = {"objects": [], "version": "6.0.0"}
    else:
        canvas = await build_canvas(db, stole=stole, brief=brief)

    return await design_service.create_design(
        db,
        owner,
        stole_base_id=stole_base_id,
        method=method,
        canvas_json=canvas,
        brief=brief.as_dict(),
    )
