"""Catalogue models (SPEC §3 "Catalogue").

Category / Product / ProductVariant / ProductImage / PriceTier. These are the internal
catalogue lookup tables — integer PKs (CONVENTIONS §3). Bilingual content is carried as
``*_ar`` / ``*_en`` column pairs (SPEC §12); the missing-translation fallback lives in the
read layer (T5), not here. Money columns (``base_price``, ``price_delta``, ``unit_price``)
are integer minor units — dirham, 1/1000 LYD — never floats (SPEC §2). No pricing math in
Phase 1 (Rule 2 / §4 belong to Phase 2); these columns only store values.
"""

from __future__ import annotations

import enum

from sqlalchemy import (
    BigInteger,
    Boolean,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import IntPKMixin, TimestampMixin


class ProductType(enum.StrEnum):
    """Structural product classification (not a data-driven business rule)."""

    standard = "standard"
    upload = "upload"
    configurable = "configurable"


class Category(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "category"

    slug: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("category.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    parent: Mapped[Category | None] = relationship(
        "Category",
        remote_side="Category.id",
        back_populates="children",
    )
    children: Mapped[list[Category]] = relationship(
        "Category",
        back_populates="parent",
    )
    products: Mapped[list[Product]] = relationship("Product", back_populates="category")


class Product(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "product"

    category_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("category.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    slug: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    description_ar: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    type: Mapped[ProductType] = mapped_column(
        Enum(
            ProductType,
            native_enum=False,
            create_constraint=True,
            name="product_type",
            length=32,
        ),
        nullable=False,
    )
    # Integer minor units (dirham); display hint only in Phase 1 (Rule 2).
    base_price: Mapped[int] = mapped_column(BigInteger, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Minimal per-page SEO metadata (Q8); sitemap/JSON-LD deferred to Phase 7.
    meta_title_ar: Mapped[str | None] = mapped_column(String(255), nullable=True)
    meta_title_en: Mapped[str | None] = mapped_column(String(255), nullable=True)
    meta_description_ar: Mapped[str | None] = mapped_column(String(512), nullable=True)
    meta_description_en: Mapped[str | None] = mapped_column(String(512), nullable=True)

    category: Mapped[Category] = relationship("Category", back_populates="products")
    variants: Mapped[list[ProductVariant]] = relationship(
        "ProductVariant",
        back_populates="product",
        cascade="all, delete-orphan",
    )
    images: Mapped[list[ProductImage]] = relationship(
        "ProductImage",
        back_populates="product",
        cascade="all, delete-orphan",
    )
    price_tiers: Mapped[list[PriceTier]] = relationship(
        "PriceTier",
        back_populates="product",
        cascade="all, delete-orphan",
    )


class ProductVariant(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "product_variant"

    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("product.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sku: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    # Signed integer minor units (a variant may cost more or less than base_price).
    price_delta: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    stock_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    product: Mapped[Product] = relationship("Product", back_populates="variants")


class ProductImage(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "product_image"

    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("product.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # A stored URL, never base64 (SPEC §13.3).
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    alt_ar: Mapped[str | None] = mapped_column(String(255), nullable=True)
    alt_en: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    product: Mapped[Product] = relationship("Product", back_populates="images")


class PriceTier(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "price_tier"

    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("product.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    min_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    # NULL max_qty = open-ended top tier.
    max_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Integer minor units (dirham). Quantity-break pricing consumed by the Phase 2 engine.
    unit_price: Mapped[int] = mapped_column(BigInteger, nullable=False)

    product: Mapped[Product] = relationship("Product", back_populates="price_tiers")
