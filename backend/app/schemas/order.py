"""Order tracking schemas — the wire contract for the read surface (SPEC §8, §11, §13.8).

The customer proves ownership with **order number + phone** (§13.8) and reads back their order: the
frozen totals, the itemised per-line breakdown (§4), and the ``OrderEvent`` status timeline (§8,
each with an actor + timestamp). Money is integer minor units (dirham) — no floats (§2) — and every
value is a **frozen** result read off the order, never recomputed (Rule 2).

The response deliberately omits the stored phone/email (§13.7 — no PII echoed back); the customer
already supplied the phone, and a tracking page needs only their name + delivery destination.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.pricing import CurrencyOut, PriceComponent


class OrderLookupRequest(BaseModel):
    """Guest lookup credentials: the order number **plus** the phone used at checkout (§13.8)."""

    order_number: str = Field(..., min_length=1, max_length=32)
    phone: str = Field(..., min_length=1, max_length=32)


class OrderItemOut(BaseModel):
    """A frozen order line: the snapshot's product identity + the itemised price breakdown (§4)."""

    product_name: str
    product_slug: str
    variant_sku: str | None = None
    variant_attributes: dict = Field(default_factory=dict)
    quantity: int
    unit_price: int
    line_total: int
    components: list[PriceComponent] = Field(default_factory=list)


class OrderEventOut(BaseModel):
    """One entry in the status timeline (§8): the transition, who caused it, and when."""

    from_status: str | None = None
    to_status: str
    actor: str
    note: str | None = None
    created_at: datetime


class ReceiptUploadResponse(BaseModel):
    """The stored bank-transfer receipt: its **URL only** (§13.3 — never bytes/base64).

    The order stays ``awaiting_verification`` — an admin still confirms the transfer (§10); the
    response echoes ``payment_status`` so the UI can reflect the pending-verification state.
    """

    receipt_url: str
    payment_status: str


class OrderDetailOut(BaseModel):
    """The tracked order: identity, frozen totals, itemised lines, and the status history."""

    order_number: str
    status: str
    payment_status: str
    payment_method: str

    customer_name: str
    language: str
    shipping_method: str | None = None
    # Frozen delivery snapshot (null for pickup); never dereferences the live address table (§3).
    shipping_address: dict | None = None
    waybill_number: str | None = None

    # Frozen totals — the PricingService output at checkout, read not recomputed (Rule 2, §2).
    subtotal: int
    discount: int
    tax: int
    shipping_total: int
    grand_total: int
    currency: CurrencyOut

    created_at: datetime
    items: list[OrderItemOut] = Field(default_factory=list)
    events: list[OrderEventOut] = Field(default_factory=list)
