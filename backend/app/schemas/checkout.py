"""Checkout schemas — the wire contract for ``POST /checkout`` (SPEC §3, §4, §10, §13.8).

The request carries the customer identity (incl. the **phone stored for guest lookup**, §13.8), a
delivery address (none for in-store pickup), the chosen shipping rate, the payment method, and the
client's **displayed** grand total. That total is a display hint only (Rule 2, §13.2): the server
re-prices every line from scratch and returns ``409`` with a fresh breakdown if it disagrees (§4).
The coupon is taken from the cart, not the request.

The response echoes the frozen order number + totals and any payment ``instructions`` (e.g. bank
account details — data-driven Setting values, Rule 4; the client labels them, no literals). Money
is integer minor units (dirham) — no floats (§2).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from app.models.order import PaymentMethod
from app.schemas.pricing import CurrencyOut, PriceBreakdown

#: A phone number as the checkout collects it: **digits only** (2026-09-16). The field
#: strips everything else as it is typed and turns Arabic-Indic digits into these, so a request that
#: still carries a space, a dash or a letter did not come from the form and is refused (§13.1).
#: 6–15 covers a local landline through a full international number with its ``00`` prefix.
PhoneDigits = Annotated[str, Field(min_length=6, max_length=15, pattern=r"^[0-9]+$")]


class CheckoutAddress(BaseModel):
    """Delivery address: ``city`` resolves the zone and is frozen on the order (§3).

    ``region`` is optional: the city is chosen from the shop's delivery list (T42), which already
    says everything the zone needs. It is still accepted and frozen when a caller sends one.
    """

    recipient_name: str = Field(..., min_length=1, max_length=255)
    phone: PhoneDigits
    line1: str = Field(..., min_length=1, max_length=512)
    line2: str | None = Field(default=None, max_length=512)
    city: str = Field(..., min_length=1, max_length=128)
    region: str | None = Field(default=None, min_length=1, max_length=128)
    notes: str | None = Field(default=None, max_length=1024)


class CheckoutRequest(BaseModel):
    """Everything needed to freeze a cart into an order."""

    customer_name: str = Field(..., min_length=1, max_length=255)
    # Plain ``str`` (lightly validated), not Pydantic ``EmailStr`` — mirrors ``schemas.auth`` to
    # avoid the ``email-validator`` runtime dependency; a stricter type can swap in later.
    customer_email: str | None = Field(default=None, max_length=320)
    # The phone used at checkout; guest lookup is order_number + this phone (§13.8).
    customer_phone: PhoneDigits
    # An optional second number for staff and the courier (T42) — never a lookup credential.
    customer_phone_alt: PhoneDigits | None = None

    @field_validator("customer_email")
    @classmethod
    def _normalise_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().lower()
        if "@" not in value or value.startswith("@") or value.endswith("@"):
            raise ValueError("invalid email")
        return value

    # Selects the bilingual notification templates + numerals for this order (§12, Q4).
    language: Literal["ar", "en"] = "ar"

    # Required for a delivery rate (``checkout.address_required``) and ignored for in-store pickup,
    # which freezes no address (§3). Whether a rate is a pickup is a DB row, so the service checks.
    shipping_address: CheckoutAddress | None = None
    shipping_rate_id: int = Field(..., ge=1)
    payment_method: PaymentMethod
    # The grand total the client displayed — a hint for the §4 409 tamper-check, never stored money.
    expected_grand_total: int = Field(..., ge=0)


class CheckoutResponse(BaseModel):
    """The placed order: its number, frozen totals, and any payment display instructions."""

    order_number: str
    status: str
    payment_status: str
    payment_method: str

    subtotal: int
    discount: int
    tax: int
    shipping_total: int
    grand_total: int
    # What the customer pays: the grand total. No payment method adds to it.
    amount_due: int
    currency: CurrencyOut

    # Data-driven payment instructions (e.g. bank account details); the client labels them (Rule 4).
    payment_instructions: dict[str, str] = Field(default_factory=dict)


class PriceChangedResponse(BaseModel):
    """The ``409`` body when the re-priced total differs from the client's (§4): fresh breakdown.

    ``code`` is a ``Literal`` rather than a defaulted ``str`` because the client branches on it —
    `lib/api/checkout.ts` parses this shape into a typed ``PriceChangedError`` and shows the
    customer the new price. A value the client does not recognise is a re-confirm prompt that never
    appears, so the constant belongs in the schema where the T20 contract check can see it.
    """

    code: Literal["checkout.price_changed"] = "checkout.price_changed"
    breakdown: PriceBreakdown
    grand_total: int


class PriceChangedEnvelope(BaseModel):
    """``PriceChangedResponse`` as it actually reaches the wire — inside FastAPI's ``detail``.

    The route raises ``HTTPException(409, detail=body.model_dump())``, so the response body is
    ``{"detail": {...}}`` and the client reads ``detail``. This model exists to *document* that
    envelope in the OpenAPI schema: without it the §4 price-conflict body — the one refusal the
    checkout UI has bespoke handling for — is the single response shape the schema does not carry,
    and its Zod mirror would be the one mirror nothing could check (phase-7 T20).
    """

    detail: PriceChangedResponse
