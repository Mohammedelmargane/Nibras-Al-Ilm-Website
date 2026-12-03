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
from app.schemas.upload import OrderedSizeOut, PreflightFindingOut


class OrderLookupRequest(BaseModel):
    """Guest lookup credentials: the order number **plus** the phone used at checkout (§13.8)."""

    order_number: str = Field(..., min_length=1, max_length=32)
    phone: str = Field(..., min_length=1, max_length=32)


class OrderUnitOut(BaseModel):
    """One graduate on a class order: their place in the roster and the values frozen for them.

    ``unit_index`` is 1-based — the same number §7 item 6 zero-pads into
    ``order/NB-2026-0417/{index}_{name}/``, so the customer reading this list and the press operator
    reading the ZIP are looking at the same graduate under the same number.
    """

    unit_index: int
    field_values: dict[str, str] = Field(default_factory=dict)


class OrderPersonalizationOut(BaseModel):
    """§7's roster as the **order** holds it — the customer's own copy, read never recomputed.

    Sourced entirely from ``OrderItem.design_json['personalization']``, the snapshot checkout froze
    (Rule 3): the roster behind it can be edited, a graduate's name corrected, the master redrawn,
    and none of it may change what this order says it bought.

    **Absent on purpose**, each one a decision rather than an omission: the units'
    ``canvas_json`` — sixty substituted canvases in a tracking response is §13.3's "several
    megabytes" mistake in a new place, and a customer tracking an order wants the names, not the
    artwork — and the ``design_id``/``entry_id`` provenance, which identifies rows in tables this
    audience cannot read anyway.
    """

    fields: list[str] = Field(default_factory=list)
    unit_count: int
    units: list[OrderUnitOut] = Field(default_factory=list)


class OrderArtworkOut(BaseModel):
    """The §9 file this line prints, as the customer's own tracking page shows it (Phase-7 T5).

    Read entirely off the **frozen** ``OrderItem.artwork_snapshot`` (Rule 3, D10): the asset row can
    be re-preflighted or judged against a threshold the shop moves next month, and a tracking page
    that dereferenced it would show the customer verdicts that are not the ones their order was
    accepted under.

    **Absent on purpose:** the stored URL and the storage key. An artwork object lives under the
    non-public ``artwork/`` prefix (§13.5) — the customer already has their own file, and a link
    they cannot follow is worse than none. Signed, expiring URLs are T9/T10's subject.
    """

    filename: str
    # The findings this order was accepted under, ``ok`` and ``not_checked`` included — a list that
    # kept only the warnings would read as a clean bill of health for what could not be inspected.
    findings: list[PreflightFindingOut] = Field(default_factory=list)
    # Which of them the customer accepted, and when (§9's "record the customer's acknowledgement").
    acknowledged: list[str] = Field(default_factory=list)
    acknowledged_at: str | None = None
    # The millimetres the DPI check was measured against, or ``None`` if the file was never sized.
    ordered_size: OrderedSizeOut | None = None


class OrderItemOut(BaseModel):
    """A frozen order line: the snapshot's product identity + the itemised price breakdown (§4).

    ``personalization`` is set on a §7 class line and ``None`` on every other kind of line; on a
    class line ``quantity`` is that roster's row count (phase-6 Q5), so it and ``unit_count`` are
    two names for the same number and neither is derived from the other here.

    ``artwork`` is set on an §9 upload line and ``None`` elsewhere. The two never appear together:
    a class order prints designs the customer configured, an upload order prints a file they sent.
    """

    product_name: str
    product_slug: str
    variant_sku: str | None = None
    variant_attributes: dict = Field(default_factory=dict)
    quantity: int
    unit_price: int
    line_total: int
    components: list[PriceComponent] = Field(default_factory=list)
    personalization: OrderPersonalizationOut | None = None
    artwork: OrderArtworkOut | None = None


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
