"""Coupon, ShippingZone and ShippingRate (SPEC §3 "Commerce support", §10).

Admin-configured rule/lookup tables → integer primary keys (CONVENTIONS §3, like the
catalogue tables). These rows are the **data** behind Rule 4: coupons, shipping rates and the
COD surcharge/cap all live here, never hardcoded in code. This module only *stores* the values;
all validation and arithmetic (coupon window/uses/percent range, tier/shipping/tax math,
banker's rounding) is the T3 ``PricingService``'s job (Rule 2 / §4).

``discount_type`` and ``rate_type`` are non-native enums (VARCHAR + CHECK), matching the
``ProductType`` / ``UserRole`` pattern — structural classifications, not the colour/method/price
business data Rule 4 governs. Money columns are integer minor units (dirham) — never floats (§2).
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import IntPKMixin, TimestampMixin


class DiscountType(enum.StrEnum):
    """How a coupon's ``value`` is interpreted (Phase-2 decision Q6)."""

    percent = "percent"  # whole integer percent, 0–100
    fixed_amount = "fixed_amount"  # integer dirham


class ShippingRateType(enum.StrEnum):
    """Shipping rate shapes shipped in Phase 2 (Phase-2 decision Q9). ``weight_based`` is
    deferred (no product weight data exists yet); the enum leaves room to add it later."""

    flat = "flat"
    free_above_threshold = "free_above_threshold"
    pickup = "pickup"  # in-store collection, zero cost (§10)


class Coupon(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "coupon"
    __table_args__ = (
        # Percent range (0–100) and window/uses validity are the PricingService's job (Rule 4);
        # the DB only guards the sign.
        CheckConstraint("value >= 0", name="ck_coupon_value_nonneg"),
    )

    # Upper-cased on save by the service layer; the DB just enforces uniqueness.
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    discount_type: Mapped[DiscountType] = mapped_column(
        Enum(
            DiscountType,
            native_enum=False,
            create_constraint=True,
            name="coupon_discount_type",
            length=32,
        ),
        nullable=False,
    )
    # Canonical units by type (Q6): percent → whole int 0–100; fixed_amount → dirham.
    value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Minimum taxable base for eligibility, in dirham (nullable = no minimum).
    min_order_total: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    used_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ShippingZone(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "shipping_zone"

    # Stable natural key for idempotent seeding (T5), like Category/Product ``slug``.
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    # City/region names this zone covers; the T5 service matches an address against these
    # (data-driven, Rule 4). One default/national zone (``is_default``) is the fallback (Q9).
    regions: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # COD surcharge and order cap live per-zone (§10, Q10), in dirham; nullable = fall back to a
    # global Setting default at pricing time.
    cod_surcharge: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cod_max_total: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    rates: Mapped[list[ShippingRate]] = relationship(
        "ShippingRate",
        back_populates="zone",
        cascade="all, delete-orphan",
    )


class ShippingRate(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "shipping_rate"

    shipping_zone_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("shipping_zone.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    rate_type: Mapped[ShippingRateType] = mapped_column(
        Enum(
            ShippingRateType,
            native_enum=False,
            create_constraint=True,
            name="shipping_rate_type",
            length=32,
        ),
        nullable=False,
    )
    # Integer minor units (dirham). Pickup = 0; for free_above_threshold this is the cost below
    # the threshold.
    price: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    # Subtotal (dirham) at/above which this rate is free; only meaningful for free_above_threshold.
    free_above_threshold: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    zone: Mapped[ShippingZone] = relationship("ShippingZone", back_populates="rates")
