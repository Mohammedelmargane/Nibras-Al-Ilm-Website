"""Shipping options schemas — the wire contract for ``POST /shipping/options`` (SPEC §10).

Given a delivery address (city/region) and the current cart, the endpoint resolves the matching
:class:`~app.models.commerce.ShippingZone` and lists its applicable rates with each one's
**effective cost** for this cart — flat, free-above-threshold (free once the goods subtotal
clears the threshold) and in-store pickup (always zero, §10). The response also surfaces the
zone's COD surcharge/cap so the checkout UI (T12) can present cash-on-delivery.

Bilingual rate/zone names are **locale-resolved** in the read layer (like ``schemas.catalogue``);
the client never sees a ``*_ar``/``*_en`` pair. Every money field is integer minor units
(dirham) — no floats (§2); the subtotal the free-above-threshold decision uses is recomputed
server-side, never taken from the client (Rule 2). ``rate_type`` mirrors
:class:`~app.models.commerce.ShippingRateType` as a plain string the client maps to a label.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.pricing import CurrencyOut


class ShippingOptionsRequest(BaseModel):
    """The delivery address fields the zone is resolved from (§10 — zone by city/region)."""

    city: str = Field(..., min_length=1)
    region: str = Field(..., min_length=1)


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

    ``surcharge`` is the fee added when COD is chosen; ``max_total`` is the order cap above which
    COD is disallowed (``None`` = no cap). Enforcing the cap against the grand total is the
    checkout/payment layer's job (T6/T8); this is informational for the UI.
    """

    surcharge: int
    max_total: int | None = None


class ZoneRefOut(BaseModel):
    """A lightweight, locale-resolved reference to the resolved shipping zone."""

    id: int
    code: str
    name: str


class ShippingOptionsResponse(BaseModel):
    """The resolved zone, its priced options, COD terms and the money basis they were built on."""

    zone: ZoneRefOut
    options: list[ShippingOptionOut]
    cod: CodInfoOut
    subtotal: int
    currency: CurrencyOut
