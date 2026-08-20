"""Admin order management schemas — the wire contract for the staff surface (SPEC §8, §10, §11).

The admin/staff counterpart to the T9 customer read model. It carries **more** than the customer
sees: the full customer contact details (admin is authorized — unlike the §13.7-redacted tracking
view), the T6 ``Payment`` sidecar (receipt URL, surcharge, verifier), and the request bodies for
verifying a bank-transfer payment (§10) and driving a §8 status transition (with the
mandatory-on-cancellation note, §11). Money is integer minor units (dirham, §2); every total is a
**frozen** value read off the order, never recomputed (Rule 2).
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.models.order import OrderStatus
from app.schemas.order import OrderEventOut, OrderItemOut
from app.schemas.pricing import CurrencyOut


class AdminOrderListItem(BaseModel):
    """One row in the admin order queue (§11) — the at-a-glance fields, not the full detail."""

    order_number: str
    status: str
    payment_status: str
    payment_method: str
    customer_name: str
    grand_total: int
    created_at: datetime


class AdminOrderQueue(BaseModel):
    """The filtered order queue plus the per-status counts for the grouped dashboard view (§11)."""

    orders: list[AdminOrderListItem] = Field(default_factory=list)
    # Counts across the method-filtered set (independent of the status filter) so the UI can show
    # the full status breakdown alongside a narrowed list.
    counts_by_status: dict[str, int] = Field(default_factory=dict)
    currency: CurrencyOut


class AdminPaymentOut(BaseModel):
    """The T6 ``Payment`` sidecar as the admin sees it (receipt URL, surcharge, verifier)."""

    method: str
    status: str
    amount: int
    surcharge: int
    receipt_url: str | None = None
    provider_reference: str | None = None
    verified_by: str | None = None
    verified_at: datetime | None = None


class AdminOrderDetailOut(BaseModel):
    """Full order detail for staff: customer contact, frozen breakdown, snapshots, and history."""

    order_number: str
    status: str
    payment_status: str
    payment_method: str

    # Admin is authorized to see the contact details the §13.7 customer view redacts.
    customer_name: str
    customer_email: str | None = None
    customer_phone: str
    language: str

    shipping_method: str | None = None
    shipping_address: dict | None = None
    waybill_number: str | None = None

    # Frozen totals — the PricingService output at checkout, read not recomputed (Rule 2, §2).
    subtotal: int
    discount: int
    tax: int
    shipping_total: int
    grand_total: int
    currency: CurrencyOut

    payment: AdminPaymentOut | None = None

    created_at: datetime
    items: list[OrderItemOut] = Field(default_factory=list)
    events: list[OrderEventOut] = Field(default_factory=list)


class PaymentVerifyRequest(BaseModel):
    """Mark a bank-transfer payment verified (§10); the optional bank transaction reference."""

    reference: str | None = Field(default=None, max_length=255)


class StatusTransitionRequest(BaseModel):
    """Drive a §8 status transition. ``to_status`` typed as the enum rejects an unknown value (422).

    ``note`` is mandatory when cancelling (§11) — enforced by the service, not the schema, so the
    error is a machine ``{"code": …}`` and not a generic Pydantic validation error.
    """

    to_status: OrderStatus
    note: str | None = Field(default=None, max_length=2000)
