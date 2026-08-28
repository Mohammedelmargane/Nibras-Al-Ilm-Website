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
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path
from sqlalchemy import select

from app.models.configurator import PrintMethod, StoleBase, VinylColor
from app.models.order import Order, OrderItem, OrderStatus
from app.services.render.settings import load_setting_values, to_float

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Extra roll length allowed per colour beyond the design's own extent: the operator needs something
# to hold on to while weeding, and the cut is never perfectly nested (Q7, Rule 4).
VINYL_WASTE_MARGIN_SETTING = "inventory.vinyl_waste_margin_mm"
DEFAULT_VINYL_WASTE_MARGIN_MM = 20.0


async def _waste_margin_mm(db: AsyncSession) -> float:
    values = await load_setting_values(db, (VINYL_WASTE_MARGIN_SETTING,))
    return to_float(values.get(VINYL_WASTE_MARGIN_SETTING), DEFAULT_VINYL_WASTE_MARGIN_MM)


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
    from app.core.panels import DEFAULT_PANEL_COUNT, DEFAULT_PANEL_GAP_MM, canvas_size, panel_layout
    from app.services.production import (
        _clip_art_in,
        _families_in,
        _resolve_clip_art,
        _resolve_fonts,
    )
    from app.services.render.scene import build_scene

    design_json = item.design_json or {}
    canvas_json = design_json.get("canvas_json")
    width_mm = design_json.get("print_area_width_mm")
    height_mm = design_json.get("print_area_height_mm")
    if not isinstance(canvas_json, dict) or width_mm is None or height_mm is None:
        return {}

    fonts = await _resolve_fonts(db, _families_in(canvas_json), fonts_dir=fonts_dir)
    clip_art = await _resolve_clip_art(db, _clip_art_in(canvas_json))
    # The whole canvas, every panel at once: this sums the vinyl a *garment* consumes, and both
    # panels come off the same roll. Read tolerantly for orders frozen before panels existed.
    canvas_width_mm, canvas_height_mm = canvas_size(
        panel_layout(
            panel_width_mm=float(width_mm),
            panel_height_mm=float(height_mm),
            panel_count=int(design_json.get("panel_count") or DEFAULT_PANEL_COUNT),
            panel_gap_mm=float(design_json.get("panel_gap_mm") or DEFAULT_PANEL_GAP_MM),
        )
    )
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


async def _apply(
    db: AsyncSession,
    stoles: dict[int, int],
    vinyl: dict[str, int],
    *,
    sign: int,
) -> None:
    """Move stock by ``sign`` (-1 consumes, +1 restocks). Stock never goes below zero."""
    for stole_base_id, quantity in stoles.items():
        stole = await db.get(StoleBase, stole_base_id)
        if stole is not None:
            stole.stock_qty = max(0, stole.stock_qty + sign * quantity)

    if not vinyl:
        return
    rows = await db.execute(select(VinylColor))
    by_hex = {color.hex.lower(): color for color in rows.scalars().all()}
    for hex_value, length_mm in vinyl.items():
        color = by_hex.get(hex_value.lower())
        if color is not None:
            color.stock_length_mm = max(0, color.stock_length_mm + sign * length_mm)


async def consume_for_order(
    db: AsyncSession, order: Order, *, fonts_dir: str | Path | None = None
) -> tuple[dict[int, int], dict[str, int]]:
    """Decrement stock for an order entering production (§11). Returns what was taken."""
    stoles, vinyl = await _movements(db, order, fonts_dir=fonts_dir)
    await _apply(db, stoles, vinyl, sign=-1)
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
    await _apply(db, stoles, vinyl, sign=+1)
    return stoles, vinyl
