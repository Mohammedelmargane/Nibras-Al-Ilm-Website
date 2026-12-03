"""Catalogue read schemas — the public wire contract (SPEC §3, §12).

Responses are **locale-resolved**: the read layer (``services/catalogue``) resolves each
bilingual ``*_ar``/``*_en`` pair to a single value for the requested locale, falling back to
the other locale when the requested one is missing (SPEC §12 — the fallback lives here, not in
the DB and not on the client). Every response echoes the ``locale`` it was resolved for.

Money fields (``base_price``, ``price_delta``, ``unit_price``) are integer minor units —
dirham — passed straight through; no pricing math in Phase 1 (Rule 2). Inventory is never
exposed as a raw count: ``PublicVariantOut`` carries a derived ``availability`` band and
deliberately has **no** ``stock_qty`` field, so stock levels cannot leak (SPEC §13). It is a
separate schema rather than a field-exclusion on an admin model, so a later added column does
not silently start leaking.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Locale = Literal["ar", "en"]
Availability = Literal["in_stock", "low_stock", "out_of_stock"]


class CategoryNode(BaseModel):
    """A node in the category tree; ``children`` nests the same shape (SPEC §3)."""

    id: int
    slug: str
    name: str
    image_url: str | None = None
    sort_order: int
    children: list[CategoryNode] = []


class CategoryRef(BaseModel):
    """A lightweight category reference (breadcrumb / list header)."""

    id: int
    slug: str
    name: str


class ProductImageOut(BaseModel):
    id: int
    url: str
    alt: str | None = None
    sort_order: int


class PublicVariantOut(BaseModel):
    """A variant as seen publicly. Carries a derived ``availability`` band, never stock_qty."""

    id: int
    sku: str
    attributes: dict
    price_delta: int
    availability: Availability


class PriceTierOut(BaseModel):
    id: int
    min_qty: int
    max_qty: int | None = None
    unit_price: int


class ProductSummary(BaseModel):
    """A product as it appears in a category listing (card)."""

    id: int
    slug: str
    name: str
    type: str
    base_price: int
    images: list[ProductImageOut] = []


class ProductDetail(BaseModel):
    """The full product page payload."""

    id: int
    slug: str
    name: str
    description: str | None = None
    type: str
    base_price: int
    is_active: bool
    meta_title: str | None = None
    meta_description: str | None = None
    category: CategoryRef
    images: list[ProductImageOut] = []
    variants: list[PublicVariantOut] = []
    price_tiers: list[PriceTierOut] = []
    locale: Locale


class ProductListResponse(BaseModel):
    """A category header plus its active products."""

    category: CategoryRef
    locale: Locale
    products: list[ProductSummary] = []
