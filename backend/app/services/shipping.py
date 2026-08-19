"""Shipping service — resolve a delivery zone and price its rates (SPEC §10, Rule 4).

Web-agnostic (no ``Request``/``HTTPException``); the router owns HTTP and maps the domain error
here to a machine ``{"code": …}`` key. Everything this service returns comes from database rows
(Rule 4): the zone is matched from ``ShippingZone.regions``, each option's cost from a
``ShippingRate`` row, and the COD surcharge/cap from the zone (with a global ``Setting`` fallback,
Q10). No method name, price or threshold is hardcoded here — those live in the seed / admin data.

The caller supplies the goods ``subtotal`` (recomputed server-side via the PricingService, never
taken from the client — Rule 2); it decides whether a free-above-threshold rate is free. All money
stays in integer minor units (dirham, §2).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.commerce import ShippingRate, ShippingRateType, ShippingZone
from app.models.setting import Setting
from app.schemas.catalogue import Locale
from app.schemas.shipping import (
    CodInfoOut,
    ShippingOptionOut,
    ShippingOptionsResponse,
    ZoneRefOut,
)
from app.services import pricing
from app.services.catalogue import _pick

# Global COD fallbacks used when a zone leaves its own columns null (Rule 4, Q10). The per-zone
# ShippingZone.cod_surcharge/cod_max_total win; these Setting rows are the shop-wide default.
COD_SURCHARGE_SETTING = "shipping.cod_surcharge"
COD_MAX_TOTAL_SETTING = "shipping.cod_max_total"


class ShippingError(Exception):
    """Base class for shipping domain errors."""


class NoShippingZone(ShippingError):
    """No zone covers the address and there is no default/national zone to fall back to (Q9)."""


def _normalise(value: str) -> str:
    return value.strip().casefold()


async def resolve_zone(db: AsyncSession, *, city: str, region: str) -> ShippingZone:
    """Return the active zone covering ``city``/``region``, else the default zone (Q9).

    An explicit regional match wins: the first active zone whose ``regions`` list contains the
    (case-folded) city or region. With no match, the active ``is_default`` zone is the national
    fallback. With neither, :class:`NoShippingZone` is raised rather than silently returning
    nothing (§13.1). Rates are eager-loaded for the caller.
    """
    zones = (
        await db.scalars(
            select(ShippingZone)
            .where(ShippingZone.is_active.is_(True))
            .options(selectinload(ShippingZone.rates))
            .order_by(ShippingZone.id)
        )
    ).all()

    targets = {_normalise(city), _normalise(region)}
    for zone in zones:
        if {_normalise(r) for r in zone.regions} & targets:
            return zone

    default = next((z for z in zones if z.is_default), None)
    if default is not None:
        return default
    raise NoShippingZone(f"{city}/{region}")


def _rate_cost(rate: ShippingRate, subtotal: int) -> int:
    """The effective cost of a rate for ``subtotal`` (dirham).

    Pickup is always free (§10); a free-above-threshold rate is free once the subtotal reaches
    its threshold, otherwise it charges ``price``; a flat rate always charges ``price``.
    """
    if rate.rate_type == ShippingRateType.pickup:
        return 0
    if rate.rate_type == ShippingRateType.free_above_threshold:
        if rate.free_above_threshold is not None and subtotal >= rate.free_above_threshold:
            return 0
        return rate.price
    return rate.price


async def _setting_int(db: AsyncSession, key: str) -> int | None:
    """Read an integer ``Setting`` value; ``None`` when absent or unparseable (Rule 4)."""
    raw = await db.scalar(select(Setting.value).where(Setting.key == key))
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


async def _resolve_cod(db: AsyncSession, zone: ShippingZone) -> CodInfoOut:
    """Resolve COD terms: the zone's own value, else the global Setting, else 0/None (Q10)."""
    surcharge = zone.cod_surcharge
    if surcharge is None:
        surcharge = await _setting_int(db, COD_SURCHARGE_SETTING) or 0
    max_total = zone.cod_max_total
    if max_total is None:
        max_total = await _setting_int(db, COD_MAX_TOTAL_SETTING)
    return CodInfoOut(surcharge=surcharge, max_total=max_total)


async def shipping_options(
    db: AsyncSession,
    *,
    city: str,
    region: str,
    subtotal: int,
    locale: Locale,
) -> ShippingOptionsResponse:
    """Resolve the zone for an address and list its active rates priced for ``subtotal`` (§10).

    Raises :class:`NoShippingZone` when the address matches no zone and none is default; the
    router maps it to a machine error code.
    """
    zone = await resolve_zone(db, city=city, region=region)

    options = [
        ShippingOptionOut(
            rate_id=rate.id,
            method=_pick(rate.name_ar, rate.name_en, locale) or rate.rate_type.value,
            rate_type=rate.rate_type.value,
            cost=_rate_cost(rate, subtotal),
            free_above_threshold=rate.free_above_threshold,
        )
        for rate in sorted(
            (r for r in zone.rates if r.is_active),
            key=lambda r: (r.sort_order, r.id),
        )
    ]

    return ShippingOptionsResponse(
        zone=ZoneRefOut(
            id=zone.id,
            code=zone.code,
            name=_pick(zone.name_ar, zone.name_en, locale) or zone.code,
        ),
        options=options,
        cod=await _resolve_cod(db, zone),
        subtotal=subtotal,
        currency=await pricing.resolve_currency(db),
    )
