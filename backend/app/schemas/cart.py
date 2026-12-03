"""Cart wire contract for the ``/cart`` routes (SPEC §3, §4, §12).

The cart is a display surface: its money always comes from the T3 ``PricingService`` (Rule 2 /
§13.2), never from the client, and every field is integer minor units — dirham (§2). Each read
returns the freshly recomputed itemised breakdown (the same shape as ``PriceBreakdown``, flattened
onto :class:`CartOut`) so the UI can show the customer *why* it costs what it costs (§4). Product
names are locale-resolved with fallback (§12); the client sends no price of its own.

Phase 2 lines are **variant-based** (Q1): a request references a ``product_variant_id`` (standard
products only, Q7). ``design_id`` lines arrive with the configurator in Phase 3, Phase 6 adds a
third shape — a **personalised** line, one class roster sold N times (§7 item 5) — and Phase-7 T5 a
fourth: an §9 **upload** line, which is a variant line naming the artwork it prints (D3/D10).

**The upload line sends two things about its file and neither is trusted** (Rule 3): the asset id,
re-resolved under this session's ownership, and ``acknowledged_warnings``, which is checked against
the findings the server recomputes and is never itself a reason to skip a check.

**What a personalised line does not carry is the point** (Rule 2/3). The request names a
``personalization_set_id`` and nothing else — not the master design (the set knows it) and not a
quantity, which *is* the roster's row count and is derived server-side on every read (phase-6 Q5).
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field, model_validator

from app.schemas.pricing import CurrencyOut, PriceComponent


class AddItemRequest(BaseModel):
    """Add a line: **exactly one** of a ``variant_id`` (a standard product, or an §9 upload order
    when it names artwork), a ``design_id`` (configured stole, Phase 3) or a
    ``personalization_set_id`` (a class roster, Phase 6 §7 item 5).

    Adding the same variant, design or set again merges into the existing line rather than opening a
    second one — for a roster because §7 item 5 says *"a single line item"*, and for the other two
    because the service bumps the quantity.

    **``quantity`` may not be sent with a roster** (phase-6 Q5). Its quantity is the row count,
    derived server-side; accepting the field and overwriting it would be exactly the silent
    correction §13.1 forbids — sixty names at quantity 2 is either 120 stoles or a bug, and the
    payload cannot say which. Detected through ``model_fields_set`` so the default still stands for
    the two line shapes that do take one.
    """

    variant_id: int | None = Field(default=None, ge=1)
    design_id: uuid.UUID | None = None
    personalization_set_id: uuid.UUID | None = None
    quantity: int = Field(1, ge=1)
    # The §9 artwork this line prints (Phase-7 T5). Required by the *service* when the variant's
    # product is an upload one and refused when it is not — the type is a database fact, so the
    # schema cannot know it and does not pretend to (Rule 4).
    uploaded_asset_id: uuid.UUID | None = None
    # Which §9 warnings the customer ticked. A record that they clicked, never a reason to skip a
    # check: the service recomputes every finding and holds the request to those (Rule 3, D10).
    acknowledged_warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _exactly_one_target(self) -> AddItemRequest:
        targets = (self.variant_id, self.design_id, self.personalization_set_id)
        if sum(target is not None for target in targets) != 1:
            raise ValueError(
                "exactly one of variant_id, design_id or personalization_set_id is required"
            )
        if self.personalization_set_id is not None and "quantity" in self.model_fields_set:
            raise ValueError("quantity is derived from the personalization set's row count")
        if self.variant_id is None and (self.uploaded_asset_id or self.acknowledged_warnings):
            raise ValueError("artwork belongs to a variant line")
        return self


class UpdateItemRequest(BaseModel):
    """Set a line's quantity outright (removal is ``DELETE``, so ``quantity`` stays ``>= 1``).

    A **personalised** line refuses this outright (``cart.quantity_derived``, phase-6 Q5): its
    quantity is the roster's row count, and the way to change it is to change the roster.
    """

    quantity: int = Field(..., ge=1)


class ApplyCouponRequest(BaseModel):
    """Apply a coupon code to the cart (validated server-side by the PricingService, Rule 4)."""

    code: str = Field(..., min_length=1)


class SetRushRequest(BaseModel):
    """Ask for, or cancel, §4 rush turnaround on the cart.

    A flag and nothing else: what rush *costs* is the ``pricing.rush_fee`` Setting the next
    re-price reads (Rule 2/4), so there is no amount here for a client to supply. One ``PUT`` with
    a boolean rather than the coupon's ``POST``/``DELETE`` pair, because a toggle has one state to
    set, not a resource to create and destroy.
    """

    rush: bool


class CartItemOut(BaseModel):
    """One priced cart line: identity, locale-resolved display, and its itemised components.

    A **variant** line carries ``variant_id``/``product_id``/``product_slug``/``variant_sku``/
    ``variant_attributes``; a **design** line (Phase 3) carries ``design_id``/``stole_base_id``/
    ``method``/``thumbnail_url`` instead (the other side is ``None``). ``item_type`` says which;
    ``product_name`` is the locale-resolved product/stole name in both cases.

    An **upload** line (``item_type == "upload"``, Phase-7 T5) is a variant line plus the artwork
    it prints: the size variant carries the price and the ordered dimensions as any variant does,
    and ``uploaded_asset_id``/``artwork_filename``/``artwork_acknowledged`` say which file, what the
    customer called it, and which §9 warnings they accepted when they added it.

    A **personalised** line (``item_type == "personalized"``, Phase 6) is a design line plus a
    ``personalization_set_id``: it keeps every master-design field, because that is the stole being
    printed, and adds the roster it is sold N times against. Its ``quantity`` is the roster's row
    count (phase-6 Q5), which is why the cart renders it as *"60 names"* rather than as a stepper.

    ``unit_price``/``line_total`` are the server-computed values persisted onto the ``CartItem``
    as a display cache (never trusted — checkout re-prices, Rule 2). ``components`` sum to
    ``unit_price`` (§4); ``line_components`` are the one-off charges §4 adds to ``line_total``
    instead — ``setup_fee`` and ``rush_fee`` — so they are shown once on the line and never
    multiplied by the quantity. Both are passed straight through from ``QuoteLineOut``.
    """

    id: uuid.UUID
    item_type: str = "standard"
    product_name: str | None
    quantity: int
    unit_price: int
    line_total: int
    components: list[PriceComponent]
    line_components: list[PriceComponent] = Field(default_factory=list)
    # Variant lines (standard products).
    variant_id: int | None = None
    product_id: int | None = None
    product_slug: str | None = None
    variant_sku: str | None = None
    variant_attributes: dict | None = None
    # Design lines (configured stoles, Phase 3).
    design_id: uuid.UUID | None = None
    stole_base_id: int | None = None
    method: str | None = None
    thumbnail_url: str | None = None
    # Personalised lines (class rosters, Phase 6 §7) — set on top of the design fields above.
    personalization_set_id: uuid.UUID | None = None
    # Upload lines (§9, Phase-7 T5) — set on top of the variant fields above. `artwork_acknowledged`
    # is the acknowledgement recorded on the asset, so a customer returning to their cart sees what
    # they already accepted; `None` means the file has never been acknowledged.
    uploaded_asset_id: uuid.UUID | None = None
    artwork_filename: str | None = None
    artwork_acknowledged: list[str] | None = None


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
    # §4's rush-turnaround request, the cart's other order-level modifier beside the coupon. The
    # flag, never the fee — the money it added is on each design line's ``line_components``.
    is_rush: bool = False
    tax: int
    shipping: int
    grand_total: int
    currency: CurrencyOut
