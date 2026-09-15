"""Admin delivery-city table wire shapes (SPEC §10 zones × rates, §11 extension, T42)."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.schemas.pricing import CurrencyOut


class ShippingCityOut(BaseModel):
    """One row of the table: a delivery zone and the fee its delivery rate charges.

    ``id`` is the zone's. ``is_other`` marks the default zone — the fee for every city the table
    does not name — which may be renamed and re-priced but never switched off or deleted, because
    without it an unlisted city could not be delivered to at all.
    """

    id: int
    name_ar: str
    name_en: str
    #: Integer dirham (§2); the screen converts to and from LYD at its own boundary.
    fee: int
    is_active: bool
    is_other: bool


class ShippingCityListOut(BaseModel):
    cities: list[ShippingCityOut]
    currency: CurrencyOut


class ShippingCityRequest(BaseModel):
    """A city's whole editable state — the body of both create (``POST``) and edit (``PUT``)."""

    name_ar: str = Field(..., min_length=1, max_length=255)
    name_en: str = Field(..., min_length=1, max_length=255)
    fee: int = Field(..., ge=0)
    is_active: bool = True

    @field_validator("name_ar", "name_en")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("a city needs a name")
        return value
