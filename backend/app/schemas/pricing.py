"""Pricing quote schemas — the wire contract for ``POST /pricing/quote`` (SPEC §4).

The response is an **itemised breakdown**, not a bare number, so the UI can show the customer
*why* it costs what it costs (§4). Every money field is integer minor units (dirham) — no floats
(§2); the client treats them as display hints and holds no pricing formula of its own (Rule 2).

Phase 2 quotes are **variant-based**: a line references a ``product_variant_id`` (a standard
product's unit price needs ``product.base_price``/tier + ``variant.price_delta``). ``item_type``
mirrors §4's input and stays ``"standard"`` in Phase 2; the configurator adds ``"design"`` lines
in Phase 3. The product's DB ``type`` is the authoritative check, not this field.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

QuoteItemType = Literal["standard"]


class QuoteLineRequest(BaseModel):
    """One line to price: a chosen variant and a quantity."""

    variant_id: int = Field(..., ge=1)
    quantity: int = Field(..., ge=1)
    item_type: QuoteItemType = "standard"


class QuoteRequest(BaseModel):
    """A cart's worth of lines plus an optional coupon code."""

    lines: list[QuoteLineRequest] = Field(..., min_length=1)
    coupon_code: str | None = None


class PriceComponent(BaseModel):
    """One named contributor to a line's per-unit price (message key + dirham amount).

    Components sum to the line's ``unit_price``. In Phase 2 a standard line has a ``base``
    component (the resolved quantity-tier unit price) and, when non-zero, a ``variant``
    adjustment. The §4 configured-stole surcharges (method, printed area, press pass, …) plug in
    here as extra components in Phase 3 without changing the shape.
    """

    code: str
    amount: int


class QuoteLineOut(BaseModel):
    """A priced line: the resolved unit price, line total, and its itemised components."""

    variant_id: int
    product_id: int
    quantity: int
    unit_price: int
    line_total: int
    components: list[PriceComponent]


class CurrencyOut(BaseModel):
    """The authoritative backend money scale (read from the ``currency.*`` Settings, Rule 4)."""

    code: str
    minor_unit_scale: int


class PriceBreakdown(BaseModel):
    """The full quote: priced lines and the order-level subtotal/discount/tax/shipping/total.

    ``shipping`` is 0 for the bare quote endpoint (no address is known here); the checkout path
    (T8) supplies the resolved shipping cost when it re-prices. ``tax`` is levied on the
    discounted goods subtotal only — shipping is not taxed (Phase-2 decision Q2).
    """

    lines: list[QuoteLineOut]
    subtotal: int
    discount: int
    coupon_code: str | None = None
    tax: int
    shipping: int
    grand_total: int
    currency: CurrencyOut
