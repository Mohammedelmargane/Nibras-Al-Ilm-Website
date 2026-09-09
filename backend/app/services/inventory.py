"""Configurator inventory movement (SPEC §11, phase-4 Q7, Rules 3/4).

§11: "automatic decrement on ``in_production`` and restock on cancellation". This is the code
behind §8's "no material is consumed until the customer has approved" — consumption is recorded
exactly when an order enters production, and given back if it is cancelled.

**Two materials, two units.** A stole is a countable item, so its movement is exact:
``StoleBase.stock_qty`` falls by the line quantity. Vinyl comes off a roll and is measured in
**length**, so its movement is an *estimate*: how far down the roll the cut extends. Per distinct
colour that is the height of the colour's own geometry plus a waste margin, times the quantity.

    ⚠ The vinyl figure is approximate by construction (Q7). Real consumption depends on how the
    operator nests the cut on the roll, and the margin is a guess until a shop measures its own
    offcuts. ``inventory.vinyl_waste_margin_mm`` is a Setting for exactly that reason (Rule 4). The
    stole count is exact; only the length is estimated.

**Rule 3.** The geometry comes from the T6 scene rebuilt from the **frozen** ``design_json``, so a
later edit to the design or the catalogue cannot change what an order is recorded as consuming.

**Restock symmetry.** Cancellation recomputes the same figures from the same frozen snapshot and
adds them back, and only for an order that actually reached production (the ``OrderEvent`` log says
so — no extra state to keep in sync). One caveat, stated plainly: if the waste margin is edited
between the decrement and the restock, the restocked length uses the new margin and will differ
slightly from what was taken. A stock count is the cure; the alternative (persisting every
movement) is a ledger, which is more machinery than a single-shop tool needs today.

**Low-stock alerting (phase-7 T15; §11 "with low-stock alerts", Q16/D25).** Movement is only half
of what §11 asks for: stock that falls silently is discovered by an operator finding an empty roll
on press day. Every downward movement is therefore checked against a threshold, and a crossing goes
two places — a banner derived from :func:`inventory_view` (no stored state, so it clears itself when
the shop restocks) and one WhatsApp message through the §10 channel to a recipient held in a
``Setting`` row.

    **"Exactly once" is an edge, not a flag (D26).** The alert fires on the transition from *above*
    the threshold to at-or-below it, measured across a row's own decrement. A second order while
    stock is already low starts below the line and says nothing; a restock past the threshold
    re-arms the next crossing on its own. There is deliberately no ``low_stock_alerted`` column: a
    stored flag is a second piece of state that can disagree with the number it describes, and the
    stock column already carries everything the question needs.

Only **active** rows alert. A retired stole or colour cannot be sold or pressed, so "it is low" is
not a fact anyone can act on — and a retired-at-zero row would pin a banner the shop has no way to
clear.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.configurator import PrintMethod, StoleBase, VinylColor
from app.models.order import Order, OrderItem, OrderStatus
from app.services.notifications.base import NotificationChannelKind
from app.services.notifications.dispatch import enqueue_notification
from app.services.render.settings import load_setting_values, to_float, to_int

if TYPE_CHECKING:
    from collections.abc import Iterable

    from sqlalchemy.ext.asyncio import AsyncSession

# Extra roll length allowed per colour beyond the design's own extent: the operator needs something
# to hold on to while weeding, and the cut is never perfectly nested (Q7, Rule 4).
VINYL_WASTE_MARGIN_SETTING = "inventory.vinyl_waste_margin_mm"
DEFAULT_VINYL_WASTE_MARGIN_MM = 20.0

# --- The §11 low-stock thresholds and where the alert goes (Rule 4) ----------------------------
# A stole is a countable item, so it reuses the row that already bands a product variant
# "low_stock": the unit and the meaning are identical, and one "this many left is low" number is
# easier for a shop to keep true than two. A roll is measured in *length*, and millimetres are not
# a count, so it gets its own row.
STOLE_LOW_STOCK_SETTING = "inventory.low_stock_threshold"
VINYL_LOW_STOCK_SETTING = "inventory.vinyl_low_stock_mm"
LOW_STOCK_RECIPIENT_SETTING = "notifications.low_stock_recipient"

# An absent row alerts at empty rather than at an invented level: the platform has no business
# guessing what "low" means for this shop (Rule 4), but running *out* is always worth saying.
DEFAULT_LOW_STOCK_THRESHOLD = 0

# Millimetres in a metre — the roll unit the shop measures and the template speaks in. Fixed by the
# SI, deliberately not shared with the currency's minor-unit scale, which is configurable (§2).
_MM_PER_M = 1000


class LowStockMaterial(enum.StrEnum):
    """Which material a crossing is about. Structural — two stocked things, not shop data."""

    stole = "stole"
    vinyl = "vinyl"


#: Template per material (§10 registry). Two, not one, because the *unit* is a user-facing word:
#: a stole is counted and a roll is measured in metres, and Rule 5 keeps both out of Python.
_LOW_STOCK_TEMPLATES = {
    LowStockMaterial.stole: "low_stock_stole",
    LowStockMaterial.vinyl: "low_stock_vinyl",
}


@dataclass(slots=True, frozen=True)
class LowStockCrossing:
    """One row that has just fallen from above its threshold to at or below it.

    ``remaining`` and ``threshold`` are in the material's own stored unit — a count for a stole,
    integer millimetres for a roll — and are converted for display at the edges (the notification
    body, the admin screen), never here.
    """

    material: LowStockMaterial
    row_id: int
    name_ar: str
    name_en: str
    remaining: int
    threshold: int
    # The cut a stole is in; empty for vinyl, which comes off a roll and is not cut in a style.
    style_ar: str = ""
    style_en: str = ""


async def _waste_margin_mm(db: AsyncSession) -> float:
    values = await load_setting_values(db, (VINYL_WASTE_MARGIN_SETTING,))
    return to_float(values.get(VINYL_WASTE_MARGIN_SETTING), DEFAULT_VINYL_WASTE_MARGIN_MM)


async def _thresholds(db: AsyncSession) -> tuple[int, int]:
    """The two §11 low-stock levels: ``(stole stock_qty, vinyl stock_length_mm)`` (Rule 4)."""
    values = await load_setting_values(db, (STOLE_LOW_STOCK_SETTING, VINYL_LOW_STOCK_SETTING))
    return (
        to_int(values.get(STOLE_LOW_STOCK_SETTING), DEFAULT_LOW_STOCK_THRESHOLD),
        to_int(values.get(VINYL_LOW_STOCK_SETTING), DEFAULT_LOW_STOCK_THRESHOLD),
    )


def _crossed(before: int, after: int, threshold: int) -> bool:
    """Did this movement take the row *across* the threshold, downwards? (D26)

    Strictly above to at-or-below, so a row that was already low stays quiet however many orders
    consume it, and a restock — where ``after >= before`` — can never satisfy it.
    """
    return before > threshold >= after


def _metres(millimetres: int) -> str:
    """Integer millimetres as the metres the shop measures in — exact, never via a float.

    The inverse of the frontend's ``metresToMillimetres``: the fraction is formatted as an integer
    count of millimetres rather than divided, so 12500 mm is "12.5" and not "12.499999999999998".
    """
    whole, fraction = divmod(millimetres, _MM_PER_M)
    if fraction == 0:
        return str(whole)
    return f"{whole}.{fraction:03d}".rstrip("0")


def _configured_items(order: Order) -> list[OrderItem]:
    return [item for item in order.items if item.design_id is not None]


async def _vinyl_lengths_mm(
    db: AsyncSession,
    item: OrderItem,
    *,
    margin_mm: float,
    fonts_dir: str | Path | None = None,
) -> dict[str, int]:
    """Estimated roll length consumed per colour for one line, from the frozen design (Rule 3)."""
    # Imported here: the render stack is heavy, and a standard order's transition must not pay for
    # it.
    from app.core.panels import canvas_size
    from app.services import stole_layout
    from app.services.production import (
        _clip_art_in,
        _families_in,
        _resolve_clip_art,
        _resolve_fonts,
    )
    from app.services.render.scene import build_scene

    design_json = item.design_json or {}
    canvas_json = design_json.get("canvas_json")
    if not isinstance(canvas_json, dict):
        return {}
    try:
        layout = stole_layout.layout_from_frozen(design_json)
    except stole_layout.StoleLayoutError:
        # Stock estimation is advisory, not a gate: an unreadable layout means we cannot say how
        # much vinyl this consumes, which must not block an order transition.
        return {}

    fonts = await _resolve_fonts(db, _families_in(canvas_json), fonts_dir=fonts_dir)
    clip_art = await _resolve_clip_art(db, _clip_art_in(canvas_json))
    # The whole canvas, every panel at once: this sums the vinyl a *garment* consumes, and all of
    # its panels come off the same roll.
    canvas_width_mm, canvas_height_mm = canvas_size(layout)
    scene = build_scene(
        canvas_json,
        width_mm=canvas_width_mm,
        height_mm=canvas_height_mm,
        fonts=fonts,
        clip_art=clip_art,
    )

    lengths: dict[str, int] = {}
    for color in scene.colors():
        pen = BoundsPen(None)
        for path in scene.subset_by_color(color).paths:
            parse_path(path.path_d, pen)
        if pen.bounds is None:
            continue
        _, min_y, _, max_y = pen.bounds
        lengths[color] = int(round((max_y - min_y + margin_mm) * item.quantity))
    return lengths


async def _movements(
    db: AsyncSession, order: Order, *, fonts_dir: str | Path | None = None
) -> tuple[dict[int, int], dict[str, int]]:
    """What this order consumes: ``({stole_base_id: qty}, {colour_hex: length_mm})``."""
    stoles: dict[int, int] = {}
    vinyl: dict[str, int] = {}
    margin_mm = await _waste_margin_mm(db)

    for item in _configured_items(order):
        design_json = item.design_json or {}
        stole_base_id = design_json.get("stole_base_id")
        if isinstance(stole_base_id, int):
            stoles[stole_base_id] = stoles.get(stole_base_id, 0) + item.quantity
        if design_json.get("method") != PrintMethod.vinyl.value:
            continue
        for color, length in (
            await _vinyl_lengths_mm(db, item, margin_mm=margin_mm, fonts_dir=fonts_dir)
        ).items():
            vinyl[color] = vinyl.get(color, 0) + length
    return stoles, vinyl


async def apply_stock_movement(
    db: AsyncSession,
    stoles: dict[int, int],
    vinyl: dict[str, int],
    *,
    sign: int,
) -> list[LowStockCrossing]:
    """Move stock by ``sign`` (-1 consumes, +1 restocks). Stock never goes below zero.

    Returns the §11 low-stock crossings this movement caused (D26) — the rows that went from above
    their threshold to at or below it. Public rather than private so the crossing rule can be
    exercised directly against stock numbers, without standing up a whole configured order to move
    them: the dedup behaviour is the part that has to be right, and it is a property of the numbers.
    """
    stole_threshold, vinyl_threshold = await _thresholds(db)
    crossings: list[LowStockCrossing] = []

    # Loaded by query rather than `db.get`, and with the pair's two dimensions loaded explicitly:
    # an alert has to name the stole in words, and `db.get` on a row already in the identity map
    # returns it with its relationships untouched, which is a lazy load in an async context.
    stole_rows = await db.execute(
        select(StoleBase)
        .where(StoleBase.id.in_(list(stoles)))
        .options(selectinload(StoleBase.colour), selectinload(StoleBase.style))
    )
    by_id = {stole.id: stole for stole in stole_rows.scalars().all()}
    for stole_base_id, quantity in stoles.items():
        stole = by_id.get(stole_base_id)
        if stole is None:
            continue
        before = stole.stock_qty
        stole.stock_qty = max(0, before + sign * quantity)
        if stole.is_active and _crossed(before, stole.stock_qty, stole_threshold):
            crossings.append(
                LowStockCrossing(
                    material=LowStockMaterial.stole,
                    row_id=stole.id,
                    name_ar=stole.colour.name_ar,
                    name_en=stole.colour.name_en,
                    remaining=stole.stock_qty,
                    threshold=stole_threshold,
                    style_ar=stole.style.name_ar,
                    style_en=stole.style.name_en,
                )
            )

    if not vinyl:
        return crossings
    rows = await db.execute(select(VinylColor))
    by_hex = {color.hex.lower(): color for color in rows.scalars().all()}
    for hex_value, length_mm in vinyl.items():
        color = by_hex.get(hex_value.lower())
        if color is None:
            continue
        before = color.stock_length_mm
        color.stock_length_mm = max(0, before + sign * length_mm)
        if color.is_active and _crossed(before, color.stock_length_mm, vinyl_threshold):
            crossings.append(
                LowStockCrossing(
                    material=LowStockMaterial.vinyl,
                    row_id=color.id,
                    name_ar=color.name_ar,
                    name_en=color.name_en,
                    remaining=color.stock_length_mm,
                    threshold=vinyl_threshold,
                )
            )
    return crossings


def _display(material: LowStockMaterial, value: int) -> str:
    """One stored figure in the unit the alert speaks: a count, or metres off the roll."""
    if material is LowStockMaterial.vinyl:
        return _metres(value)
    return str(value)


async def alert_low_stock(
    db: AsyncSession, order: Order, crossings: Iterable[LowStockCrossing]
) -> None:
    """Send the §11 low-stock alert for each crossing (§10, Q16/D25).

    WhatsApp, like every other notification the shop and its customers get, and enqueued onto the
    worker so an order transition never waits on a send. The recipient is a ``Setting`` row and the
    shop's own number, never a constant; an **empty** row means no message — the dashboard banner is
    derived from current stock and needs no recipient, so the alert degrades to it rather than
    failing.
    """
    crossings = list(crossings)
    if not crossings:
        return
    values = await load_setting_values(db, (LOW_STOCK_RECIPIENT_SETTING,))
    recipient = (values.get(LOW_STOCK_RECIPIENT_SETTING) or "").strip()
    if not recipient:
        return

    # The shop reads this one, not the customer, so it goes in the shop's own default language —
    # `order.language` is the *customer's* preference and would be the wrong choice here.
    locale = settings.default_locale
    arabic = locale == "ar"
    for crossing in crossings:
        enqueue_notification(
            channel=NotificationChannelKind.whatsapp,
            template=_LOW_STOCK_TEMPLATES[crossing.material],
            recipient=recipient,
            context={
                "colour": crossing.name_ar if arabic else crossing.name_en,
                "style": crossing.style_ar if arabic else crossing.style_en,
                "remaining": _display(crossing.material, crossing.remaining),
                "threshold": _display(crossing.material, crossing.threshold),
                "order_number": order.order_number,
            },
            locale=locale,
        )


async def consume_for_order(
    db: AsyncSession, order: Order, *, fonts_dir: str | Path | None = None
) -> tuple[dict[int, int], dict[str, int]]:
    """Decrement stock for an order entering production (§11). Returns what was taken.

    This is the only direction that can cross a threshold downwards, so it is the only one that
    alerts (§11, D25/D26).
    """
    stoles, vinyl = await _movements(db, order, fonts_dir=fonts_dir)
    crossings = await apply_stock_movement(db, stoles, vinyl, sign=-1)
    await alert_low_stock(db, order, crossings)
    return stoles, vinyl


async def restock_for_order(
    db: AsyncSession, order: Order, *, fonts_dir: str | Path | None = None
) -> tuple[dict[int, int], dict[str, int]]:
    """Give stock back for a cancelled order (§11) — only if it ever reached production.

    An order cancelled before ``in_production`` consumed nothing, so restocking it would invent
    material. The event log is the record of whether production was entered.
    """
    if not any(event.to_status == OrderStatus.in_production for event in order.events):
        return {}, {}
    stoles, vinyl = await _movements(db, order, fonts_dir=fonts_dir)
    # Giving stock back can only move a row *up*, so `apply_stock_movement` returns nothing to
    # alert on here by construction — the discard is the rule, not an omission.
    await apply_stock_movement(db, stoles, vinyl, sign=+1)
    return stoles, vinyl


# --- The §11 inventory screen ------------------------------------------------------------------
# "Inventory: stole stock, vinyl roll remaining length with low-stock alerts". The movement above is
# what changes the numbers; this is where the shop reads them, and where the dashboard banner gets
# its answer to "is anything low right now?" — derived from the stock columns every time, so a
# restock clears the banner with no second thing to update.


@dataclass(slots=True, frozen=True)
class StoleStockRow:
    """One purchasable pair and what is left of it. ``is_low`` is banded, the count is exact."""

    id: int
    style_code: str
    style_name_ar: str
    style_name_en: str
    name_ar: str
    name_en: str
    hex: str
    stock_qty: int
    is_low: bool


@dataclass(slots=True, frozen=True)
class VinylStockRow:
    """One vinyl colour and what is left on its roll, in the stored integer millimetres."""

    id: int
    name_ar: str
    name_en: str
    hex: str
    finish: str
    stock_length_mm: int
    is_low: bool


@dataclass(slots=True, frozen=True)
class InventoryView:
    """Everything the §11 inventory screen and the low-stock banner read, in one payload.

    The thresholds ride along so the screen can say what "low" currently means without a second
    round trip, and so the number the shop sees is provably the one the alert used (Rule 4).
    """

    stole_low_stock_qty: int
    vinyl_low_stock_mm: int
    stoles: list[StoleStockRow]
    vinyl: list[VinylStockRow]


async def inventory_view(db: AsyncSession) -> InventoryView:
    """The §11 stock read view: every **active** stole pair and vinyl colour, banded against §11's
    thresholds.

    Active only, for the same reason the alert is (module docstring): a retired row is not being
    sold or pressed, so it cannot be low in any sense the shop can act on. Retired rows remain
    visible — with their stock — on the configurator screens that own them.
    """
    stole_threshold, vinyl_threshold = await _thresholds(db)

    stole_rows = await db.execute(
        select(StoleBase).where(StoleBase.is_active.is_(True)).order_by(StoleBase.id)
    )
    stoles = [
        StoleStockRow(
            id=stole.id,
            style_code=stole.style.code,
            style_name_ar=stole.style.name_ar,
            style_name_en=stole.style.name_en,
            name_ar=stole.colour.name_ar,
            name_en=stole.colour.name_en,
            hex=stole.colour.hex,
            stock_qty=stole.stock_qty,
            is_low=stole.stock_qty <= stole_threshold,
        )
        for stole in stole_rows.scalars().all()
    ]

    vinyl_rows = await db.execute(
        select(VinylColor).where(VinylColor.is_active.is_(True)).order_by(VinylColor.id)
    )
    vinyl = [
        VinylStockRow(
            id=color.id,
            name_ar=color.name_ar,
            name_en=color.name_en,
            hex=color.hex,
            finish=color.finish.value,
            stock_length_mm=color.stock_length_mm,
            is_low=color.stock_length_mm <= vinyl_threshold,
        )
        for color in vinyl_rows.scalars().all()
    ]

    return InventoryView(
        stole_low_stock_qty=stole_threshold,
        vinyl_low_stock_mm=vinyl_threshold,
        stoles=stoles,
        vinyl=vinyl,
    )
