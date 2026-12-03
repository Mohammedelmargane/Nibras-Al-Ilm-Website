"""Admin catalogue write/read contract (SPEC §11, §13.3).

The admin surface is deliberately *not* the public one (``schemas/catalogue``): it is a
**bilingual passthrough** (both ``*_ar`` and ``*_en`` are carried, never locale-resolved), it
exposes ``is_active`` and variant ``stock_qty`` (the public schema hides stock behind a derived
band), and it includes inactive products. Editing needs the raw rows, not the storefront view.

Money fields are integer minor units — dirham (SPEC §2); ``base_price``/``unit_price`` are
non-negative, ``price_delta`` is signed. No pricing math (Rule 2) — these only carry values.
Update models make every field optional; the service applies only the fields the client sent
(``model_dump(exclude_unset=True)``), so a partial ``PATCH`` never clobbers untouched columns.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.models.catalogue import ProductType

# Shared field constraints, declared once.
_Slug = Field(min_length=1, max_length=255, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_Name = Field(min_length=1, max_length=255)


# --- Products ---------------------------------------------------------------


class ProductCreate(BaseModel):
    category_id: int
    slug: str = _Slug
    name_ar: str = _Name
    name_en: str = _Name
    description_ar: str | None = None
    description_en: str | None = None
    type: ProductType
    base_price: int = Field(ge=0)
    is_active: bool = True
    meta_title_ar: str | None = Field(default=None, max_length=255)
    meta_title_en: str | None = Field(default=None, max_length=255)
    meta_description_ar: str | None = Field(default=None, max_length=512)
    meta_description_en: str | None = Field(default=None, max_length=512)


class ProductUpdate(BaseModel):
    """Partial update — every field optional; only supplied fields are applied."""

    category_id: int | None = None
    slug: str | None = Field(
        default=None, min_length=1, max_length=255, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
    )
    name_ar: str | None = Field(default=None, min_length=1, max_length=255)
    name_en: str | None = Field(default=None, min_length=1, max_length=255)
    description_ar: str | None = None
    description_en: str | None = None
    type: ProductType | None = None
    base_price: int | None = Field(default=None, ge=0)
    is_active: bool | None = None
    meta_title_ar: str | None = Field(default=None, max_length=255)
    meta_title_en: str | None = Field(default=None, max_length=255)
    meta_description_ar: str | None = Field(default=None, max_length=512)
    meta_description_en: str | None = Field(default=None, max_length=512)


# --- Variants ---------------------------------------------------------------


class VariantCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    attributes: dict = Field(default_factory=dict)
    price_delta: int = 0  # signed minor units
    stock_qty: int = Field(default=0, ge=0)


class VariantUpdate(BaseModel):
    sku: str | None = Field(default=None, min_length=1, max_length=64)
    attributes: dict | None = None
    price_delta: int | None = None
    stock_qty: int | None = Field(default=None, ge=0)


# --- Price tiers (replace-the-whole-set) ------------------------------------


class PriceTierIn(BaseModel):
    min_qty: int = Field(ge=1)
    max_qty: int | None = Field(default=None, ge=1)
    unit_price: int = Field(ge=0)  # minor units


class PriceTierSet(BaseModel):
    """The full ordered tier ladder for a product; replaces all existing rows."""

    tiers: list[PriceTierIn] = Field(default_factory=list)


# --- Images -----------------------------------------------------------------
# Upload fields arrive as multipart form parts, not a JSON body, so there is no
# request schema here — see ``api/admin/products`` for the ``UploadFile`` + ``Form`` params.


# --- Output -----------------------------------------------------------------


class AdminImageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    url: str
    alt_ar: str | None = None
    alt_en: str | None = None
    sort_order: int


class AdminVariantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str
    attributes: dict
    price_delta: int
    stock_qty: int


class AdminPriceTierOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    min_qty: int
    max_qty: int | None = None
    unit_price: int


class AdminProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    slug: str
    name_ar: str
    name_en: str
    description_ar: str | None = None
    description_en: str | None = None
    type: ProductType
    base_price: int
    is_active: bool
    meta_title_ar: str | None = None
    meta_title_en: str | None = None
    meta_description_ar: str | None = None
    meta_description_en: str | None = None
    images: list[AdminImageOut] = Field(default_factory=list)
    variants: list[AdminVariantOut] = Field(default_factory=list)
    price_tiers: list[AdminPriceTierOut] = Field(default_factory=list)


class AdminProductListItem(BaseModel):
    """A lighter row for the product list (no nested children)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    slug: str
    name_ar: str
    name_en: str
    type: ProductType
    base_price: int
    is_active: bool
