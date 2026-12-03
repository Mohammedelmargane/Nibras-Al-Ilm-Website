"""Cart and CartItem (SPEC §3 "Designs and orders" — Cart/CartItem).

Customer-facing rows → UUID primary keys (CONVENTIONS §3). A cart belongs to a registered
``user_id`` **or** a guest ``session_id`` (Redis session id) — never neither (§13 guest carts;
Phase-2 decision Q12). A ``CartItem`` references a ``product_variant_id`` **or** a ``design_id``
(SPEC §3; Phase-2 decision Q1 — no ``product_id`` column). ``design_id`` now carries its foreign
key to ``design.id`` (Phase-3 T2 — the ``Design`` table exists), and ``personalization_set_id``
carries its own to ``personalization_set.id`` (Phase-6 T2 — the table exists; the column was
dormant from Phase 2 until then).

**A personalised line carries both**: ``design_id`` = the **master** design and
``personalization_set_id`` = the class roster it is sold N times against (§7 item 5). The XOR is
between *variant* and *design*, so it holds unchanged.

**An §9 upload line is a variant line plus an artwork reference** (Phase-7 T5, D3/D10):
``product_variant_id`` = the size the customer chose (``PRINT-UPLOAD-A4/A3/A2``) and
``uploaded_asset_id`` = the finished print file they supplied. It hangs off a *variant* rather than
the product because that is where the price and the ordered size live (D3/D12), so the XOR holds
here too — the artwork is a second reference on the variant side, never a third branch of it.

Money columns (``unit_price``, ``line_total``) are integer minor units — dirham, 1/1000 LYD —
never floats (SPEC §2). They are **server-computed display caches**, recomputed from scratch by
the pricing path (T3/T4) on every mutation and never trusted from the client (Rule 2). No
pricing math lives here.
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.asset import UploadedAsset
from app.models.base import TimestampMixin, UUIDPKMixin
from app.models.catalogue import ProductVariant
from app.models.commerce import Coupon
from app.models.design import Design
from app.models.personalization import PersonalizationSet
from app.models.user import User


class Cart(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "cart"
    __table_args__ = (
        # A cart always has an owner: a registered user or a guest session (§13, Q12).
        CheckConstraint(
            "user_id IS NOT NULL OR session_id IS NOT NULL",
            name="ck_cart_owner_present",
        ),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Guest owner: the opaque Redis session id (Phase-1 §13.7 session store).
    session_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # The applied coupon, if any (validated server-side by the T3 PricingService, Rule 4).
    coupon_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("coupon.id", ondelete="SET NULL"),
        nullable=True,
    )
    # §4's `rush_fee(if requested)` — whether this cart is asking for rush turnaround. It lives
    # here, beside `coupon_id`, because both are *order-level pricing modifiers* and `price_cart`
    # is what re-prices them: a flag carried only on the checkout request would price an order the
    # customer never saw a total for, and trip the §4 409 re-confirm on every rush purchase. The
    # amount is never here — that is the `pricing.rush_fee` Setting (Rule 2/4).
    is_rush: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    items: Mapped[list[CartItem]] = relationship(
        "CartItem",
        back_populates="cart",
        cascade="all, delete-orphan",
    )
    coupon: Mapped[Coupon | None] = relationship("Coupon")
    user: Mapped[User | None] = relationship("User")


class CartItem(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "cart_item"
    __table_args__ = (
        # Exactly one of variant / design per line (SPEC §3). In Phase 2 only the variant
        # branch is ever satisfied (no Design table yet); the constraint is written whole so
        # it stays correct once design lines arrive in Phase 3.
        CheckConstraint(
            "(product_variant_id IS NOT NULL AND design_id IS NULL) "
            "OR (product_variant_id IS NULL AND design_id IS NOT NULL)",
            name="ck_cart_item_variant_xor_design",
        ),
        # An §9 artwork reference is only meaningful beside the variant that names its size
        # (D3/D12) — a design line prints what the customer drew, not a file they uploaded.
        CheckConstraint(
            "uploaded_asset_id IS NULL OR product_variant_id IS NOT NULL",
            name="ck_cart_item_artwork_needs_variant",
        ),
        CheckConstraint("quantity > 0", name="ck_cart_item_quantity_positive"),
    )

    cart_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cart.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # CASCADE: a hard-deleted variant (T6) removes the line, never leaving both XOR sides null.
    product_variant_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("product_variant.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # CASCADE: a hard-deleted design (T6) removes the line, never leaving both XOR sides null —
    # mirroring the product_variant_id reasoning above.
    design_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("design.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # The class roster this line is sold against (§7 item 5); null on an ordinary line. CASCADE:
    # a personalised line's identity *is* its set — its quantity is the row count (Q5) — so a line
    # whose set is gone is unfulfillable and goes with it, mirroring design_id above. SET NULL was
    # rejected: it would silently turn a sixty-stole line into a one-stole line (Rule 2).
    personalization_set_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("personalization_set.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # The §9 finished artwork this line prints (Phase-7 T5, D10); null on every other line shape.
    # CASCADE: an upload line whose file is gone is unfulfillable, exactly as a design line whose
    # design is gone — the alternative, SET NULL, would silently turn a print job into an empty
    # one. The **order** side deliberately carries no FK; see ``OrderItem.uploaded_asset_id``.
    uploaded_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("uploaded_asset.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # Integer minor units (dirham); nullable = "not yet priced". Server-computed cache only.
    unit_price: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    line_total: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    cart: Mapped[Cart] = relationship("Cart", back_populates="items")
    variant: Mapped[ProductVariant | None] = relationship("ProductVariant")
    design: Mapped[Design | None] = relationship("Design")
    personalization_set: Mapped[PersonalizationSet | None] = relationship("PersonalizationSet")
    uploaded_asset: Mapped[UploadedAsset | None] = relationship("UploadedAsset")
