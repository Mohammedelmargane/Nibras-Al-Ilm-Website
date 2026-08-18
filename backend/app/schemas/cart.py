"""Cart wire contract for the ``/cart`` routes (SPEC §3, §4, §12).

The cart is a display surface: its money always comes from the T3 ``PricingService`` (Rule 2 /
§13.2), never from the client, and every field is integer minor units — dirham (§2). Each read
returns the freshly recomputed itemised breakdown (the same shape as ``PriceBreakdown``, flattened
onto :class:`CartOut`) so the UI can show the customer *why* it costs what it costs (§4). Product
names are locale-resolved with fallback (§12); the client sends no price of its own.

Phase 2 lines are **variant-based** (Q1): a request references a ``product_variant_id`` (standard
products only, Q7). ``design_id`` lines arrive with the configurator in Phase 3.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field

from app.schemas.pricing import CurrencyOut, PriceComponent


class AddItemRequest(BaseModel):
    """Add a variant line (or increase an existing line by ``quantity``)."""

    variant_id: int = Field(..., ge=1)
    quantity: int = Field(1, ge=1)


class UpdateItemRequest(BaseModel):
    """Set a line's quantity outright (removal is ``DELETE``, so ``quantity`` stays ``>= 1``)."""

    quantity: int = Field(..., ge=1)


class ApplyCouponRequest(BaseModel):
    """Apply a coupon code to the cart (validated server-side by the PricingService, Rule 4)."""

    code: str = Field(..., min_length=1)


class CartItemOut(BaseModel):
    """One priced cart line: identity, locale-resolved display, and its itemised components.

    ``unit_price``/``line_total`` are the server-computed values persisted onto the ``CartItem``
    as a display cache (never trusted — checkout re-prices, Rule 2). ``components`` sum to
    ``unit_price`` (§4).
    """

    id: uuid.UUID
    variant_id: int
    product_id: int
    product_slug: str
    product_name: str | None
    variant_sku: str
    variant_attributes: dict
    quantity: int
    unit_price: int
    line_total: int
    components: list[PriceComponent]


class CartOut(BaseModel):
    """The full cart: priced lines plus the order-level breakdown (SPEC §4).

    The breakdown fields mirror ``PriceBreakdown`` flattened onto the cart. ``shipping`` is 0 here
    (no address is known until checkout); ``tax`` is levied on the discounted goods subtotal only
    (Phase-2 decision Q2). An empty cart returns zeroed totals with the currency from Settings.
    """

    id: uuid.UUID
    items: list[CartItemOut]
    subtotal: int
    discount: int
    coupon_code: str | None = None
    tax: int
    shipping: int
    grand_total: int
    currency: CurrencyOut
