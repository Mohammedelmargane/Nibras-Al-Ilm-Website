"""Admin order management schemas — the wire contract for the staff surface (SPEC §8, §10, §11).

The admin/staff counterpart to the T9 customer read model. It carries **more** than the customer
sees: the customer contact details (staff are authorized — unlike the §13.7-redacted tracking view,
though the **email is admin-only**, Phase-7 D7), the T6 ``Payment`` sidecar (receipt URL, amount,
verifier), and the request bodies for
verifying a bank-transfer payment (§10) and driving a §8 status transition (with the
mandatory-on-cancellation note, §11). Money is integer minor units (dirham, §2); every total is a
**frozen** value read off the order, never recomputed (Rule 2).

It also carries §11's **personalisation table** (phase-6 T15): on a class line, every graduate with
the ``{index}_{name}`` folder their artefacts are filed under, read off the frozen snapshot the
order was placed with and not the live roster, which stays editable afterwards (Rule 3).

And §9's **artwork block** (phase-7 T7): on an upload line, the preflight report the order was
accepted under, what the customer acknowledged, and the handle staff open the file with — the
customer's own block widened, not a second one.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.order import OrderStatus
from app.schemas.order import OrderArtworkOut, OrderEventOut, OrderItemOut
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
    # The §11 **print** methods this order needs manufacturing in, read off the frozen design
    # snapshot of each configured line (Q16). Empty for a standard catalogue order — there is
    # nothing to print. Distinct from ``payment_method`` above, which is how the customer paid.
    print_methods: list[str] = Field(default_factory=list)
    # §4's rush request, frozen at checkout. The customer was told rush moves the order to the front
    # of the queue, and the queue is the one place staff would see that it should.
    is_rush: bool = False
    # Whether this order is waiting on the shop to finish artwork the *server* laid out from the
    # customer's answers (T44 — ``admin_design.needs_design``). A guided order arrives with a real
    # design nobody has looked at, and without this the queue shows it exactly like an order whose
    # customer drew their own. Always ``False`` for a design made in the editor.
    needs_design: bool = False


class AdminOrderQueue(BaseModel):
    """The filtered order queue plus the per-status counts for the grouped dashboard view (§11)."""

    orders: list[AdminOrderListItem] = Field(default_factory=list)
    # Counts across the method-filtered set (independent of the status filter) so the UI can show
    # the full status breakdown alongside a narrowed list.
    counts_by_status: dict[str, int] = Field(default_factory=dict)
    currency: CurrencyOut


class AdminPaymentOut(BaseModel):
    """The T6 ``Payment`` sidecar as the admin sees it (amount, receipt URL, verifier)."""

    method: str
    status: str
    amount: int
    receipt_url: str | None = None
    provider_reference: str | None = None
    verified_by: str | None = None
    verified_at: datetime | None = None


class AdminUnitOut(BaseModel):
    """One graduate on a class order, as the §11 personalisation table shows them.

    The customer's :class:`~app.schemas.order.OrderUnitOut` plus ``folder`` — §7 item 6's
    ``{index}_{name}`` directory this graduate's artefacts are filed under. Staff are the audience
    that has to match a table row against a directory on the press-floor machine, which is the same
    reason they see the phone number the §13.7 tracking view redacts.
    """

    unit_index: int
    folder: str
    field_values: dict[str, str] = Field(default_factory=dict)


class AdminPersonalizationOut(BaseModel):
    """§7's roster for one line, read off the **frozen** snapshot (Rule 3, phase-6 Q6).

    ``fields`` is the master's own key list, in canvas order — the table's columns come from it, so
    no field name is written down anywhere in the code or the UI (Rule 4). The substituted
    ``canvas_json`` stays out for the same reason it stays out of the customer view: sixty canvases
    is §13.3's "several megabytes" mistake, and the press files are what staff actually open.
    """

    fields: list[str] = Field(default_factory=list)
    unit_count: int
    units: list[AdminUnitOut] = Field(default_factory=list)


class AdminOrderArtworkOut(OrderArtworkOut):
    """§9's uploaded artwork as the **shop** reads it (phase-7 T7).

    A subclass rather than a sibling, so a field added to the customer's §9 block reaches staff
    too — the same reasoning :class:`AdminOrderItemOut` already applies to the line it hangs on.
    What is added is the handle for the two artwork routes and the three things a press operator
    needs that a customer does not.

    **Nothing here is withheld from ``production_staff``** (D7's pattern, applied rather than
    re-litigated): staff have to open the customer's file to print it, which is the whole job. The
    D7 redaction is about contact details no shop-floor task uses, and this is the opposite case.

    **Still absent, as on the customer's block:** the stored URL and the storage key. An artwork
    object and its preview both live under the non-public ``artwork/`` prefix (§13.5), and the two
    routes below read them back through the ``StorageBackend`` behind this router's role check —
    the ``ProductionFileOut`` precedent, which returns an id and no address for the same reason.
    """

    # The handle the two artwork routes take. A row id behind a staff session is not a secret (the
    # `production-files/{file_id}` precedent) — it is useless without the session, and it is
    # resolved *within the named order*, so it cannot reach another order's file. ``None`` only for
    # a snapshot written before the id was recorded.
    asset_id: str | None = None
    # The sniffed format's human name. An `.ai` is a PDF carrying its own name (D8), and an
    # operator about to open it must be told which of the two they are getting.
    label: str = ""
    size_bytes: int = 0

    # **The one field here that is deliberately not frozen.** Everything else on this block is read
    # off ``OrderItem.artwork_snapshot`` because a dispute asks what the order was accepted under
    # (Rule 3, D10). The scan status is the opposite question — *may I open this now?* — so it is
    # read from the live ``UploadedAsset`` row. A frozen ``pending`` would be a lie the moment the
    # worker answers. ``None`` means the order names an asset the table no longer has.
    virus_scan_status: str | None = None
    # Whether §9's raster preview exists for this file, as a boolean and never as its URL (§13.5).
    # ``False`` for the formats T3 has no rasteriser for — a PDF or an EPS (D11).
    preview_available: bool = False


class AdminOrderBriefSideOut(BaseModel):
    """What the customer asked for on one side of the stole (T43's brief, read by staff at T44).

    ``role`` is the panel's place on the garment — ``LEFT``/``BACK``/… — resolved from the
    **frozen** panel list beside the brief, not from the live style (Rule 3): a style re-cut since
    the sale must not relabel what the customer asked for. It is the same vocabulary the guided
    steps showed them, so the shop reads the answer under the heading the customer answered.
    ``None`` if the frozen snapshot has no panel at that index.
    """

    panel_index: int
    role: str | None = None
    text: str
    font_family: str
    fill: str
    #: This side carries the graduate's name, filled in per stole from the §7 class list.
    personalise: bool = False


class AdminOrderBriefOut(BaseModel):
    """The customer's own answers on a guided line (T43), as the shop reads them (T44).

    Read off the **frozen** ``design_json["brief"]``, never the live ``Design.brief`` — the customer
    can go on editing their design row after checkout, and this has to say what was ordered.

    It sits beside the artwork rather than instead of it, which is the whole reason T43 recorded it:
    staff adjust the design, so *what was asked for* and *what the design now says* are two
    questions, and only one of them is answerable from the canvas.

    **Not carried:** the brief's ``reference_asset_id``. ``POST /designs/from-brief`` accepts one
    but no shipped UI sends one, so a field here would render an id nothing can open — owned by
    **T45**, which is the uploaded-artwork task.
    """

    sides: list[AdminOrderBriefSideOut] = Field(default_factory=list)
    #: Anything the customer wanted the designer to know, free text, in their own words.
    note: str | None = None


class AdminOrderDesignOut(BaseModel):
    """The artwork on a configured line, as the staff editor loads it (T37).

    Present only on a line that carries a design. ``canvas_json`` is the **frozen**
    ``design_json["canvas_json"]`` — Rule 1's re-editing record, never a print file — and is what
    the correction editor opens; ``item_id`` is what a correction is addressed to, since an order
    may carry more than one configured line.

    ``stole_base_id`` and ``method`` are shown so the editor can lock them: a correction may change
    the artwork and nothing else. ``revision_count`` is how many times this line has already been
    corrected, so the screen can say so rather than implying the current artwork is the original.

    ``last_corrected_at`` is when the latest correction was saved, ``None`` if there has been none
    (T39). The screen compares it with the rejection and with ``proof_sent_at``: a rejection the
    shop has already corrected is no longer the open matter, and a correction newer than the last
    proof sent is one the customer has not seen — which is when the send button belongs beside it.
    """

    item_id: uuid.UUID
    stole_base_id: int
    method: str
    canvas_json: dict
    revision_count: int
    last_corrected_at: datetime | None = None
    # The customer's answers, on a line that came from the guided steps (T44); ``None`` on a design
    # drawn in the editor, where the canvas *is* what the customer asked for.
    brief: AdminOrderBriefOut | None = None


class AdminOrderItemOut(OrderItemOut):
    """A frozen order line as staff read it: the customer's line plus the §11 roster table."""

    personalization: AdminPersonalizationOut | None = None
    # Narrowed from the customer's block to the staff one; ``None`` on every line that is not an
    # §9 upload.
    artwork: AdminOrderArtworkOut | None = None
    # The editable artwork (T37); ``None`` on every line that is not a configured design.
    design: AdminOrderDesignOut | None = None


class DesignCorrectionRequest(BaseModel):
    """Correct the artwork on one configured line of a placed order (§8, §11; T37).

    ``note`` is **mandatory and minimum-length** for the same reason T32's attestation note is: this
    edits the render source of an order the customer has already paid for, and a correction with no
    stated reason is the record that cannot be defended when the goods are disputed.
    """

    item_id: uuid.UUID
    canvas_json: dict
    note: str = Field(..., min_length=3, max_length=2000)


class DesignCorrectionOut(BaseModel):
    """The order after a correction, plus what the correction would have cost (T37).

    ``price_delta`` is what §4's three artwork-sensitive terms — printed area, vinyl press passes,
    font licensing — would add up to today minus what they were frozen at. **It is reported, never
    charged:** the order keeps the price it was sold at. A positive number means the shop is
    absorbing a larger job than it sold, which is worth seeing at the moment it is chosen.

    ``invalidated_proof`` says the correction killed a proof link that was live, so the customer can
    no longer approve the superseded document and the shop must send the corrected one.
    """

    order: AdminOrderDetailOut
    price_delta: int
    invalidated_proof: bool


class AdminOrderDetailOut(BaseModel):
    """Full order detail for staff: customer contact, frozen breakdown, snapshots, and history."""

    order_number: str
    status: str
    payment_status: str
    payment_method: str

    # Staff are authorized to see the contact details the §13.7 customer view redacts — with one
    # exception. **``customer_email`` is admin-only** (Phase-7 D7, resolving Q24): it is ``None``
    # for ``production_staff`` whatever the order carries, because it is the one contact detail no
    # shop-floor task uses. The name, phone and delivery address stay, because dispatching a parcel
    # and matching a row against the press-floor directory are the work the role exists to do.
    #
    # A ``None`` here therefore means *either* "no email on file" (guests need not give one) *or*
    # "you are not an admin". Nothing renders differently between the two, which is why one nullable
    # field is the right shape rather than a second response model — but do not read a ``None`` as
    # evidence the customer left no address.
    customer_name: str
    customer_email: str | None = None
    customer_phone: str
    # The optional second number from checkout (T42). Staff and the courier try it when the first
    # does not answer; unlike the email it is not redacted from `production_staff`, whose dispatch
    # work is exactly what it is for.
    customer_phone_alt: str | None = None
    language: str

    shipping_method: str | None = None
    shipping_address: dict | None = None
    waybill_number: str | None = None
    # Whether the customer asked for rush turnaround (§4), frozen at checkout. Without it a rush
    # order reads exactly like any other, and the fee the customer paid buys nothing.
    is_rush: bool = False

    # Frozen totals — the PricingService output at checkout, read not recomputed (Rule 2, §2).
    subtotal: int
    discount: int
    tax: int
    shipping_total: int
    grand_total: int
    currency: CurrencyOut

    payment: AdminPaymentOut | None = None

    # --- Composition + the §8 proof gate (Phase-4 T12) ------------------------------------
    # Whether the order carries a configured-design line, i.e. whether there is anything to
    # manufacture (§6). Not derivable from `items`: OrderItemOut deliberately exposes the frozen
    # product identity, not the design FK. Without it the staff UI cannot tell a configured stole
    # from a plain catalogue line, and would offer production controls on both.
    is_configured: bool = False
    # The §8 gate as timestamps, so the admin surface can show *why* generation is unavailable
    # rather than only that it is.
    proof_sent_at: datetime | None = None
    proof_approved_at: datetime | None = None
    # The tokenised approval link, while one is live (T32). Exposed so the shop can send it through
    # its own channel — §10 makes WhatsApp primary and the platform's own WhatsApp delivery is still
    # a stub, so without this the link the customer needs reaches them by no route at all. The
    # customer clicking it stays the preferred approval: it is the only one that is unforgeable.
    #
    # Not a leak: this is the `admin` surface, already behind the role that can read the customer's
    # full contact details and download the production files.
    #
    # Present whenever a token exists, which is any time after the proof was sent — **including
    # after approval**, because `proof.approve` deliberately leaves the token alive so the customer
    # can re-open the proof they signed off. It is `None` only before the first send and after a
    # rejection, which *does* clear the token (a rejected proof's link must not work again).
    proof_url: str | None = None

    # The legal next statuses from this order's current state, per its composition (§8). Served
    # rather than re-derived client-side: the transition graph is server business logic (Rule 4),
    # and a second copy in TypeScript is a copy that drifts. Notably this never contains
    # `proof_approved` — the customer's token is its only source — so the staff dropdown stops
    # offering a target the server would always answer with 409.
    allowed_transitions: list[str] = Field(default_factory=list)
    # Whether staff may still correct the artwork on this order's configured lines (T37). False
    # once the §8 gate has opened: past ``proof_approved`` the customer has approved a specific
    # document and material may be committed, so an edit there would break the promise the gate
    # exists to make. A rejection is the case this is for.
    design_editable: bool = False
    # Whether the shop still owes this order artwork (T44). True while a guided line's generated
    # draft has had no correction saved against it and the §8 gate has not closed. It is the queue
    # badge's own field, served here too so the order detail says the same thing the row did.
    needs_design: bool = False

    created_at: datetime
    items: list[AdminOrderItemOut] = Field(default_factory=list)
    events: list[OrderEventOut] = Field(default_factory=list)


class PaymentVerifyRequest(BaseModel):
    """Mark a bank-transfer payment verified (§10); the optional bank transaction reference."""

    reference: str | None = Field(default=None, max_length=255)


class OutgoingMessageOut(BaseModel):
    """One message the shop can send the customer now (§10 click-to-send, T35).

    ``wa_url`` is ``None`` when the customer's phone number yields no usable digits — the UI shows
    the body so it can be copied by hand, and offers no link rather than one that opens an empty
    chat.
    """

    template: str
    body: str
    wa_url: str | None = None


class OutgoingMessagesOut(BaseModel):
    messages: list[OutgoingMessageOut]


class ProofApprovalRequest(BaseModel):
    """Record an approval the customer gave out of band (§8, T32).

    ``note`` is **mandatory and minimum-length**, because it is the whole difference between this
    and a self-certifiable gate: it records *how* the customer approved — "confirmed on WhatsApp
    19:40", "approved at the counter" — so the §8 audit log can answer, months later, who attested
    this and on what basis. That is the question a dispute over pressed material asks.
    """

    note: str = Field(..., min_length=3, max_length=2000)


class StatusTransitionRequest(BaseModel):
    """Drive a §8 status transition. ``to_status`` typed as the enum rejects an unknown value (422).

    ``note`` is mandatory when cancelling (§11) — enforced by the service, not the schema, so the
    error is a machine ``{"code": …}`` and not a generic Pydantic validation error.

    ``waybill_number`` is §10's *"local courier's manual waybill number field on the order"*, and it
    rides the transition rather than a route of its own because the moment the shop has a waybill is
    the moment it ships the order — and the ``order_shipped`` notification, fired inside that same
    call, is what carries the number to the customer. A separate endpoint would let an operator ship
    first and record the number second, which sends the message without it. Optional: in-store
    pickup never ships, and a courier does not always issue one. Accepted **only** on the
    ``shipped`` edge — the service refuses it anywhere else rather than dropping it (§13.1).
    """

    to_status: OrderStatus
    note: str | None = Field(default=None, max_length=2000)
    # Matches `Order.waybill_number`'s String(64).
    waybill_number: str | None = Field(default=None, max_length=64)
