"""Admin inventory read contract (SPEC §11, phase-7 T15).

§11's *"Inventory: stole stock, vinyl roll remaining length with low-stock alerts"* — the read side.
There is no write shape here on purpose: restocking a roll or a pair is editing the row that holds
the number, which is what the configurator-inventory screens already do (``admin_configurator``).
Two write surfaces onto one column is how the two of them drift.

Like every other admin contract this is a **bilingual passthrough** — both ``*_ar`` and ``*_en``
carried, never locale-resolved — because the screen renders in whichever locale the staff member is
reading and the cache entry is shared between them.

**Units are the stored ones.** ``stock_length_mm`` is integer millimetres, exactly as the column
holds it, and the metres the shop measures in are derived at the view layer
(``lib/format/length``) as the vinyl screen already does. The band (``is_low``) is computed
server-side against the ``Setting`` thresholds and shipped alongside them, so the screen never
re-derives "low" from a number of its own and cannot disagree with the alert (Rule 4).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.models.configurator import VinylFinish


class StoleStockOut(BaseModel):
    """One active stole pair — a colour cut in a style — and the count left of it."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    style_code: str
    style_name_ar: str
    style_name_en: str
    name_ar: str
    name_en: str
    hex: str
    stock_qty: int
    is_low: bool


class VinylStockOut(BaseModel):
    """One active vinyl colour and what is left on its roll, in integer millimetres."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name_ar: str
    name_en: str
    hex: str
    # The structural ``VinylFinish`` enum, not an open string — the screen groups by it (T20).
    finish: VinylFinish
    stock_length_mm: int
    is_low: bool


class InventoryOut(BaseModel):
    """The whole §11 inventory screen in one response.

    The thresholds ride along so the screen can state what "low" currently means without a second
    round trip — and so the number the shop reads is provably the one the alert fired against.
    """

    model_config = ConfigDict(from_attributes=True)

    stole_low_stock_qty: int
    vinyl_low_stock_mm: int
    stoles: list[StoleStockOut]
    vinyl: list[VinylStockOut]
