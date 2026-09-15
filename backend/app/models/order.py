"""Order, OrderItem and OrderEvent (SPEC §3 "Designs and orders", §8 order lifecycle).

Customer-facing rows → UUID primary keys (CONVENTIONS §3) for ``Order``/``OrderItem``;
``OrderEvent`` is an append-only audit log always reached through its parent order, so an integer
PK is appropriate. An ``OrderItem`` is a **frozen snapshot** taken at checkout — it carries the
product/variant details, the design JSON (null in Phase 2, §6), and the itemised price breakdown
as JSONB, so **orders never dereference live catalogue data** (§3). Money columns are integer
minor units (dirham) — never floats (§2); the totals here are frozen results of the T3
``PricingService``, not recomputed at read time.

The status machine (§8) is kept whole (Phase-2 decision Q3): standard orders skip the proof/
production states, but those values stay in the enum, dormant until configured/upload orders. The
legality of a transition is the T10 validator's job, not a schema concern. Payment is modelled as
the two §3 columns on ``Order`` (``payment_method``/``payment_status``); the dedicated ``Payment``
table (Q5) is added in T6.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import IntPKMixin, TimestampMixin, UUIDPKMixin
from app.models.user import User

if TYPE_CHECKING:
    from app.models.payment import Payment
    from app.models.production import ProductionFile


class OrderStatus(enum.StrEnum):
    """The full §8 lifecycle (Q3). Standard orders skip proof/production; those states stay in
    the enum, dormant, for configured/upload orders (Phase 3/4)."""

    draft = "draft"
    awaiting_payment = "awaiting_payment"
    payment_confirmed = "payment_confirmed"
    proof_sent = "proof_sent"
    proof_approved = "proof_approved"
    in_production = "in_production"
    quality_check = "quality_check"
    ready_for_pickup = "ready_for_pickup"
    shipped = "shipped"
    completed = "completed"
    cancelled = "cancelled"
    refunded = "refunded"


class PaymentMethod(enum.StrEnum):
    """§10 payment methods; ``card`` is the T6 hosted-gateway stub."""

    bank_transfer = "bank_transfer"
    cash_on_delivery = "cash_on_delivery"
    cash_on_pickup = "cash_on_pickup"
    card = "card"


class PaymentStatus(enum.StrEnum):
    awaiting_verification = "awaiting_verification"  # bank-transfer receipt uploaded, pending admin
    pending = "pending"
    paid = "paid"
    failed = "failed"
    refunded = "refunded"


class Order(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "order"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Human-readable NB-YYYY-NNNN (generated in the T8 checkout transaction, Q8); unique here.
    order_number: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)

    # Customer snapshot (frozen at checkout — never dereferenced from a live row).
    customer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    # The phone used at checkout; guest lookup is order_number + this phone (§13.8).
    customer_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    # An optional second number, for staff and the courier to try (T42). Never a lookup credential:
    # tracking and notifications use `customer_phone` alone.
    customer_phone_alt: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Which bilingual notification templates + numerals this order uses (§12, Q4).
    language: Mapped[str] = mapped_column(String(8), default="ar", nullable=False)

    # Frozen shipping destination snapshot (null for pickup); never dereferences `address` (§3).
    shipping_address: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Frozen shipping rate label/code — shipping options are data-driven rows (Rule 4), so a
    # frozen string rather than an enum.
    shipping_method: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Local-courier manual waybill number (§10).
    waybill_number: Mapped[str | None] = mapped_column(String(64), nullable=True)

    status: Mapped[OrderStatus] = mapped_column(
        Enum(
            OrderStatus,
            native_enum=False,
            create_constraint=True,
            name="order_status",
            length=32,
        ),
        server_default=OrderStatus.draft.value,
        nullable=False,
    )
    payment_method: Mapped[PaymentMethod] = mapped_column(
        Enum(
            PaymentMethod,
            native_enum=False,
            create_constraint=True,
            name="payment_method",
            length=32,
        ),
        nullable=False,
    )
    payment_status: Mapped[PaymentStatus] = mapped_column(
        Enum(
            PaymentStatus,
            native_enum=False,
            create_constraint=True,
            name="payment_status",
            length=32,
        ),
        server_default=PaymentStatus.pending.value,
        nullable=False,
    )

    # Totals breakdown, integer dirham (§3). Frozen results of the T3 PricingService (Rule 2 —
    # not recomputed at read time). `shipping_total` names §3's "shipping" money column to keep
    # it distinct from `shipping_method`.
    subtotal: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    shipping_total: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    tax: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    discount: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    grand_total: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    # §4's "if requested": whether this order was sold as rush turnaround. Frozen from `Cart
    # .is_rush` at checkout for the same reason the totals above are frozen — the `pricing.rush_fee`
    # Setting moves, and the shop still has to be able to ask which jobs were bought as rush. The
    # money it cost is in the line's `price_breakdown`, not here (Rule 2).
    is_rush: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Proof-approval gate (§8, Q3): one active proof per order. `proof_token` is the tokenised
    # no-login approval credential (minted at `proof_sent`, like Design.share_token but nullable —
    # a proof exists only once sent); a re-proof mints a new token and clears `proof_approved_at`.
    # The proof render + mint/approve/reject flow is T11; T2 only adds the columns.
    proof_token: Mapped[str | None] = mapped_column(
        String(64), unique=True, index=True, nullable=True
    )
    proof_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    proof_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the §8 "proof sitting unapproved for 24 hours" reminder was sent. Stamped so the sweep
    # fires **once** per proof rather than on every scheduler tick; cleared when a new proof is
    # sent.
    proof_reminder_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    items: Mapped[list[OrderItem]] = relationship(
        "OrderItem",
        back_populates="order",
        cascade="all, delete-orphan",
    )
    events: Mapped[list[OrderEvent]] = relationship(
        "OrderEvent",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderEvent.id",
    )
    user: Mapped[User | None] = relationship("User")
    # Payment metadata sidecar (Q5): one row holding the receipt URL / surcharge / verifier.
    # payment_status above stays the authoritative status column (§3).
    payment: Mapped[Payment | None] = relationship(
        "Payment",
        back_populates="order",
        uselist=False,
        cascade="all, delete-orphan",
    )


class OrderItem(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "order_item"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_order_item_quantity_positive"),)

    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Reporting linkage only — NO FK: the snapshot is authoritative, and this must not block a
    # variant hard-delete (T6). Same for design_id (Design is Phase 3) and uploaded_asset_id
    # (Phase-7 T5): the cart side of each carries a real FK because a live line must not outlive
    # what it points at, but an order is a record of what was bought and outlives everything.
    product_variant_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    design_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # The §9 artwork this line prints (Phase-7 T5, D10). Read by `virusscan.order_asset_ids`, so
    # an upload order cannot reach `in_production` until its file has cleared the scan.
    uploaded_asset_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    # Frozen product+variant catalogue data at purchase time (names, sku, attributes, prices).
    product_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # Frozen design record; null in Phase 2 (no configurator yet — §3/§6).
    design_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Frozen §9 artwork record (Phase-7 T5, D10); null on every non-upload line. Its own column
    # rather than a key inside `product_snapshot`, because it is neither catalogue data nor a
    # design: it is the file, the preflight the server computed, and what the customer accepted.
    # **Frozen, not dereferenced** (Rule 3) — the asset row can be re-preflighted, re-uploaded or
    # judged against a recalibrated threshold afterwards, and a live read would then answer "what
    # do the warnings say now", which is a different question from the one a dispute asks.
    artwork_snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Frozen itemised breakdown from the T3 PricingService (§4).
    price_breakdown: Mapped[dict] = mapped_column(JSONB, nullable=False)

    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # Frozen integer dirham.
    unit_price: Mapped[int] = mapped_column(BigInteger, nullable=False)
    line_total: Mapped[int] = mapped_column(BigInteger, nullable=False)

    order: Mapped[Order] = relationship("Order", back_populates="items")
    # Rendered artefacts (T7–T10) hang off the frozen snapshot; delete-orphan with the item.
    production_files: Mapped[list[ProductionFile]] = relationship(
        "ProductionFile",
        back_populates="order_item",
        cascade="all, delete-orphan",
    )
    # What the artwork said before each staff correction (T37), newest last.
    design_revisions: Mapped[list[OrderItemDesignRevision]] = relationship(
        "OrderItemDesignRevision",
        back_populates="order_item",
        cascade="all, delete-orphan",
        order_by="OrderItemDesignRevision.id",
    )


class OrderNumberCounter(Base):
    """Per-year sequence backing the ``NB-YYYY-NNNN`` order number (Q8).

    A structural support table (not business data): one row per year, ``next_value`` the last
    sequence handed out. Checkout allocates the next number with a single atomic upsert-increment
    (``INSERT … ON CONFLICT (year) DO UPDATE SET next_value = next_value + 1``), so concurrent
    checkouts serialise on the year row-lock rather than racing a ``COUNT(*)+1`` (Q8 — a modelling
    addition beyond §3's explicit column list, logged in BUILD_STATE).
    """

    __tablename__ = "order_number_counter"

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # The last sequence number handed out for ``year`` (dirham-unrelated — a plain counter).
    next_value: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class OrderEvent(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "order_event"

    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Nullable: the creation event has no prior status. Distinct enum `name`s per column so the
    # two auto-generated CHECK constraints don't collide within this table.
    from_status: Mapped[OrderStatus | None] = mapped_column(
        Enum(
            OrderStatus,
            native_enum=False,
            create_constraint=True,
            name="order_event_from_status",
            length=32,
        ),
        nullable=True,
    )
    to_status: Mapped[OrderStatus] = mapped_column(
        Enum(
            OrderStatus,
            native_enum=False,
            create_constraint=True,
            name="order_event_to_status",
            length=32,
        ),
        nullable=False,
    )
    # "system" / "customer" / an admin identifier — who caused the transition (§3/§8).
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    # Mandatory-on-cancellation is enforced by the T10 service, not the DB.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    order: Mapped[Order] = relationship("Order", back_populates="events")


class OrderItemDesignRevision(IntPKMixin, TimestampMixin, Base):
    """The artwork a placed order carried **before** a staff correction (§8, §11; T37).

    **Why the previous canvas is kept rather than overwritten.** §8's proof gate exists so that the
    document the customer approved is the document that gets pressed. A staff correction after a
    rejection edits `OrderItem.design_json`, which is the render source for every artefact — so
    without this row the order would carry no evidence of what it used to say, and "the stole does
    not match what I approved" would be unanswerable. `OrderEvent` records *that* a correction
    happened, who made it and why; this records **what it was before**, which is the half that
    settles a dispute.

    One row per correction, never updated and never deleted while the order lives. `canvas_json` is
    the superseded `design_json["canvas_json"]` and nothing else: a correction may only change the
    artwork (the stole, the method, the frozen panel geometry and the personalisation units are not
    editable), so the rest of the snapshot is invariant across revisions and storing it again would
    imply it could have differed.

    Rule 1 still holds: this is a re-editing record, never a print file.
    """

    __tablename__ = "order_item_design_revision"

    order_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order_item.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # The superseded `design_json["canvas_json"]` — what the order said before this correction.
    canvas_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # The staff identifier that made the correction. Never "customer": a customer's own edit is a
    # new design on a new order, not a revision of a placed one.
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    # Why — mandatory at the service boundary, because a correction with no reason is exactly the
    # record that cannot be defended later.
    note: Mapped[str] = mapped_column(Text, nullable=False)

    order_item: Mapped[OrderItem] = relationship("OrderItem", back_populates="design_revisions")
