"""Shipping options schemas — the wire contract for ``POST /shipping/options`` (SPEC §10).

The request names a **fulfilment** first. For ``delivery`` it carries the address (city/region) the
matching :class:`~app.models.commerce.ShippingZone` is resolved from, and the response lists that
zone's delivery rates with each one's **effective cost** for this cart — flat, or
free-above-threshold (free once the goods subtotal clears the threshold) — plus the zone's COD cap
so the checkout UI can present cash-on-delivery. For ``pickup`` it carries no address, and the
response lists the in-store pickup rates (always zero, §10) with no zone and no COD terms.

Bilingual rate/zone names are **locale-resolved** in the read layer (like ``schemas.catalogue``);
the client never sees a ``*_ar``/``*_en`` pair. Every money field is integer minor units
(dirham) — no floats (§2); the subtotal the free-above-threshold decision uses is recomputed
server-side, never taken from the client (Rule 2). ``rate_type`` mirrors
:class:`~app.models.commerce.ShippingRateType` as a plain string the client maps to a label.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.pricing import CurrencyOut

#: How the order leaves the shop: brought to the customer, or collected at the counter (§10).
Fulfilment = Literal["delivery", "pickup"]


class ShippingOptionsRequest(BaseModel):
    """The fulfilment asked about, and for a delivery the city its zone is resolved from.

    ``region`` is optional: the checkout picks the city from the shop's delivery list (T42).
    """

    fulfilment: Fulfilment = "delivery"
    city: str | None = Field(default=None, min_length=1)
    region: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _delivery_needs_a_city(self) -> ShippingOptionsRequest:
        if self.fulfilment == "delivery" and self.city is None:
            raise ValueError("a delivery needs a city to resolve its zone")
        return self


class DeliveryCityOut(BaseModel):
    """One city the shop delivers to, named in the request's language, with its delivery fee.

    ``name`` is the value to send back as the address ``city``. ``fee`` is integer dirham (§2).
    """

    name: str
    fee: int


class OtherCityOut(BaseModel):
    """The fee for a city the list does not name — the default zone's delivery rate (Q9)."""

    fee: int


class DeliveryCitiesOut(BaseModel):
    """The checkout's city list (``GET /shipping/cities``). ``other`` is null when there is no
    default zone, in which case the shop delivers only to the cities listed."""

    cities: list[DeliveryCityOut]
    other: OtherCityOut | None = None
    currency: CurrencyOut


class ShippingOptionOut(BaseModel):
    """One shipping choice: the resolved cost for this cart and its display metadata.

    ``cost`` is the effective price for the current subtotal (0 for pickup, or for a
    free-above-threshold rate once the subtotal clears ``free_above_threshold``).
    """

    rate_id: int
    method: str
    rate_type: str
    cost: int
    free_above_threshold: int | None = None


class CodInfoOut(BaseModel):
    """Cash-on-delivery terms for the resolved zone (per-zone value, else global default, §10/Q10).

    ``max_total`` is the order cap above which COD is disallowed (``None`` = no cap). Enforcing it
    against the grand total is the checkout/payment layer's job (T6/T8); this is informational for
    the UI. There is no surcharge: paying on delivery costs the customer nothing extra (product
    owner, 2026-09-15 — see "Deviations from spec").
    """

    max_total: int | None = None


class ZoneRefOut(BaseModel):
    """A lightweight, locale-resolved reference to the resolved shipping zone."""

    id: int
    code: str
    name: str


class ShippingOptionsResponse(BaseModel):
    """The priced options, the zone and COD terms behind them, and the money basis they used.

    ``zone`` and ``cod`` are ``None`` for pickup: no zone is resolved for an order collected at the
    counter, and cash on delivery is not offered for one.
    """

    zone: ZoneRefOut | None = None
    options: list[ShippingOptionOut]
    cod: CodInfoOut | None = None
    subtotal: int
    currency: CurrencyOut
