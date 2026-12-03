"""Pricing quote schemas — the wire contract for ``POST /pricing/quote`` (SPEC §4).

The response is an **itemised breakdown**, not a bare number, so the UI can show the customer
*why* it costs what it costs (§4). Every money field is integer minor units (dirham) — no floats
(§2); the client treats them as display hints and holds no pricing formula of its own (Rule 2).

A quote line is one of two shapes: a **variant** line (a standard product, or an §9 upload order —
both need ``product.base_price``/tier + ``variant.price_delta``) or a **design** line (a configured
stole — priced by the §4 formula from its ``stole_base_id`` + ``method`` + ``canvas_json``,
Phase 3). The two are a **smart union**, not a discriminated one: existing quote bodies omit
``item_type`` and the shapes have disjoint required fields (``variant_id`` vs ``stole_base_id`` +
``canvas_json``), so Pydantic routes them unambiguously. The DB ``type`` / the design validator are
the authoritative checks, not this hint.
"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.models.configurator import PrintMethod

# The client's hint at what a variant line is, never the authority: the DB `type` column decides
# (see the module docstring). `upload` joins it at Phase-7 T5 so a storefront that echoes back the
# line it was quoted is not refused for being accurate.
QuoteItemType = Literal["standard", "upload"]


class QuoteLineRequest(BaseModel):
    """One variant line to price: a chosen variant and a quantity.

    Both purchasable variant shapes travel as this one request: a standard product, and an §9
    upload order, which is a size variant plus artwork (D3). **The artwork is not named here** —
    it changes no money, and pricing has no business resolving a file's ownership. Requiring it,
    and re-validating it, is ``services/cart``'s job at cart-add and again at checkout (Rule 3).
    """

    variant_id: int = Field(..., ge=1)
    quantity: int = Field(..., ge=1)
    item_type: QuoteItemType = "standard"


class QuoteDesignLineRequest(BaseModel):
    """One configured-stole line to price (Phase 3, §4).

    Carries the design's configuration inline (the storefront quotes a live, unsaved design): the
    ``stole_base_id`` and ``method`` it is built on and the ``canvas_json`` (``canvas.toJSON()``)
    the T5 validator re-checks and prices. Mirrors the ``Design`` columns so a saved design
    re-prices through the identical path (T6).

    ``personalization_set_id`` names the class roster this line is priced for (§7 item 5, Phase-6
    T6). Naming it is the **only** thing the client gets to say about it: the server re-resolves
    the set under the caller's ownership and reads the per-unit fee from a ``Setting`` row, so a
    payload can neither invent a fee nor dodge one (Rule 2/3). The row *count* is not read here
    either — a personalised line's quantity is derived server-side from the set at the cart (Q5).
    """

    quantity: int = Field(..., ge=1)
    stole_base_id: int = Field(..., ge=1)
    method: PrintMethod
    canvas_json: dict = Field(default_factory=dict)
    personalization_set_id: uuid.UUID | None = None
    item_type: Literal["design"] = "design"


class QuoteRequest(BaseModel):
    """A cart's worth of lines (variant and/or design) plus the order-level modifiers.

    ``rush`` is §4's ``rush_fee(if requested)`` — a request for rush turnaround, never an amount
    (Rule 2): the fee comes from the ``pricing.rush_fee`` Setting, and a shop with no such row
    charges nothing. Like ``coupon_code`` it is order-level and is stored on the **cart**, so the
    total the customer is looking at and the total checkout re-computes are the same number.
    """

    lines: list[QuoteLineRequest | QuoteDesignLineRequest] = Field(..., min_length=1)
    coupon_code: str | None = None
    rush: bool = False


class PriceComponent(BaseModel):
    """One named contributor to a line's per-unit price (message key + dirham amount).

    Components sum to the line's ``unit_price``. In Phase 2 a standard line has a ``base``
    component (the resolved quantity-tier unit price) and, when non-zero, a ``variant``
    adjustment. The §4 configured-stole surcharges (method, printed area, press pass, …) plug in
    here as extra components in Phase 3 without changing the shape.

    ``amount`` is **signed**: a configured line's ``quantity_tier`` component is negative at a
    volume break (Phase-6 T6), which is what lets a discount be shown as its own line rather than
    silently shrinking ``base``. A renderer must not assume components are positive.
    """

    code: str
    amount: int


class QuoteLineOut(BaseModel):
    """A priced line: the resolved unit price, line total, and its itemised components.

    A **variant** line carries ``variant_id``/``product_id``; a **design** line carries
    ``stole_base_id``/``method`` instead (the other pair is ``None``). ``item_type`` says which,
    and on a variant line it is the product's own ``type`` — ``"standard"`` or, for an §9 upload
    order, ``"upload"`` (Phase-7 T5).

    **Two component lists, because §4 has two kinds of charge.** ``components`` sum to
    ``unit_price`` — the per-unit terms, multiplied by the quantity. ``line_components`` are the
    one-off charges §4 puts inside ``line_total`` instead: ``setup_fee``, and ``rush_fee`` when the
    cart asked for rush. So ``line_total == unit_price * quantity + sum(line_components)``, and a
    renderer must not add the second list into the first — that would charge a per-order fee once
    per stole. Empty on a variant line, which has neither.
    """

    item_type: str = "standard"
    quantity: int
    unit_price: int
    line_total: int
    components: list[PriceComponent]
    line_components: list[PriceComponent] = Field(default_factory=list)
    # Variant lines (standard products).
    variant_id: int | None = None
    product_id: int | None = None
    # Design lines (configured stoles, Phase 3).
    stole_base_id: int | None = None
    method: str | None = None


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
