"""Payment record (SPEC §3 Q5 addition, §10 payments).

A **metadata sidecar** for an order's payment, added per Phase-2 decision Q5. ``Order`` keeps the
authoritative ``payment_method``/``payment_status`` columns (§3); this row holds the provider
metadata that would otherwise clutter ``Order`` — the bank-transfer **receipt URL** (never base64,
§13.3), the COD surcharge actually applied, a provider/gateway reference (the card-gateway stub's
home), and who verified the payment and when. One row per order (``order_id`` is unique).

This is a **modelling addition beyond §3's explicit column list** (§3 names no ``Payment`` table);
it is logged as a deviation in BUILD_STATE. Money columns are integer minor units (dirham) — never
floats (§2). The payment provider services (``services/payments``) read and mutate these rows;
the T8 checkout creates them and keeps ``Order.payment_status`` in sync.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, Enum, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPKMixin
from app.models.order import PaymentMethod

if TYPE_CHECKING:
    from app.models.order import Order


class Payment(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "payment"

    # One payment record per order (unique). CASCADE so deleting an order clears its sidecar.
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    # The method this record was taken by. Duplicates Order.payment_method deliberately so the
    # payment record is self-contained (provider metadata + method in one place). Distinct enum
    # `name` from Order's `payment_method` CHECK to avoid any cross-table ambiguity.
    method: Mapped[PaymentMethod] = mapped_column(
        Enum(
            PaymentMethod,
            native_enum=False,
            create_constraint=True,
            name="payment_record_method",
            length=32,
        ),
        nullable=False,
    )

    # Amount to be collected + the COD surcharge folded into it (both integer dirham, §2).
    amount: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    surcharge: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    # Provider/gateway or bank transaction reference (card-gateway stub's home too).
    provider_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Bank-transfer proof of payment — a StorageBackend URL, never base64 (§13.3).
    receipt_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    # Who marked the payment verified, and when (admin identifier / "system").
    verified_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    order: Mapped[Order] = relationship("Order", back_populates="payment")
