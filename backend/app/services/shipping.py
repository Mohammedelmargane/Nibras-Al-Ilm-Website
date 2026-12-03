"""Shipping service — resolve a delivery zone and price its rates (SPEC §10, Rule 4).

Web-agnostic (no ``Request``/``HTTPException``); the router owns HTTP and maps the domain error
here to a machine ``{"code": …}`` key. Everything this service returns comes from database rows
(Rule 4): the zone is matched from ``ShippingZone.regions``, each option's cost from a
``ShippingRate`` row, and the COD order cap from the zone (with a global ``Setting`` fallback,
Q10). No method name, price or threshold is hardcoded here — those live in the seed / admin data.

**Delivery and in-store pickup are two questions, not one list** (product owner, 2026-09-15). A
delivery rate belongs to the zone an address resolves to, so delivery needs the address first. A
pickup rate is collection at the shop's own counter: where the customer lives changes nothing about
it, and §3 freezes no address for a collected order, so :func:`pickup_options` asks for none and
:func:`shipping_options` — delivery — never offers pickup. Before this split a customer typed a full
delivery address to be offered the option that did not need one.

**A delivery zone is a city** (product owner, 2026-09-16). The shop's delivery table is one zone per
city, each carrying one delivery rate — its fee — and the one ``is_default`` zone is "any other
city". :func:`delivery_cities` is that table as the checkout's city list reads it; the admin screen
that edits it is ``services/admin_shipping``. Nothing about the shape is enforced beyond what the
list needs: a zone with no delivery rate (the in-store pickup zone) is simply not a city.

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
    DeliveryCitiesOut,
    DeliveryCityOut,
    OtherCityOut,
    ShippingOptionOut,
    ShippingOptionsResponse,
    ZoneRefOut,
)
from app.services import pricing
from app.services.catalogue import _pick

# Global COD cap fallback used when a zone leaves its own column null (Rule 4, Q10). The per-zone
# ShippingZone.cod_max_total wins; this Setting row is the shop-wide default.
COD_MAX_TOTAL_SETTING = "shipping.cod_max_total"


class ShippingError(Exception):
    """Base class for shipping domain errors."""


class NoShippingZone(ShippingError):
    """No zone covers the address and there is no default/national zone to fall back to (Q9)."""


def _normalise(value: str) -> str:
    return value.strip().casefold()


def is_pickup(rate: ShippingRate) -> bool:
    """Whether a rate is in-store collection rather than a delivery (§10)."""
    return rate.rate_type == ShippingRateType.pickup


def delivery_rate(zone: ShippingZone, *, active_only: bool = True) -> ShippingRate | None:
    """A zone's delivery fee row: its first non-pickup rate in display order, or ``None``.

    A city in the delivery table carries exactly one, so "first" is only a tie-break for a zone
    built by hand with several. ``active_only=False`` is the admin's view, which must still find the
    row of a fee someone switched off.
    """
    rates = sorted(
        (r for r in zone.rates if not is_pickup(r) and (r.is_active or not active_only)),
        key=lambda r: (r.sort_order, r.id),
    )
    return rates[0] if rates else None


async def resolve_zone(db: AsyncSession, *, city: str, region: str | None = None) -> ShippingZone:
    """Return the active zone covering ``city`` (or ``region``), else the default zone (Q9).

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

    targets = {_normalise(value) for value in (city, region) if value}
    for zone in zones:
        if {_normalise(r) for r in zone.regions} & targets:
            return zone

    default = next((z for z in zones if z.is_default), None)
    if default is not None:
        return default
    raise NoShippingZone(f"{city}/{region}")


async def pickup_rates(db: AsyncSession) -> list[ShippingRate]:
    """Every active in-store pickup rate of an active zone, in display order (§10).

    Not narrowed to a zone: the zone is how a *delivery* is priced, and a customer collecting at the
    counter has no delivery to price. A pickup rate still lives on a zone row because that is where
    the shop edits rates, so a zone switched off takes its pickup rate with it.
    """
    return list(
        (
            await db.scalars(
                select(ShippingRate)
                .join(ShippingZone, ShippingRate.shipping_zone_id == ShippingZone.id)
                .where(
                    ShippingRate.rate_type == ShippingRateType.pickup,
                    ShippingRate.is_active.is_(True),
                    ShippingZone.is_active.is_(True),
                )
                .order_by(ShippingRate.sort_order, ShippingRate.id)
            )
        ).all()
    )


async def pickup_rate(db: AsyncSession, rate_id: int) -> ShippingRate | None:
    """The active pickup rate with this id, or ``None`` when it is not one (or not active)."""
    return next((rate for rate in await pickup_rates(db) if rate.id == rate_id), None)


def _rate_cost(rate: ShippingRate, subtotal: int) -> int:
    """The effective cost of a rate for ``subtotal`` (dirham).

    Pickup is always free (§10); a free-above-threshold rate is free once the subtotal reaches
    its threshold, otherwise it charges ``price``; a flat rate always charges ``price``.
    """
    if is_pickup(rate):
        return 0
    if rate.rate_type == ShippingRateType.free_above_threshold:
        if rate.free_above_threshold is not None and subtotal >= rate.free_above_threshold:
            return 0
        return rate.price
    return rate.price


def _option(rate: ShippingRate, subtotal: int, locale: Locale) -> ShippingOptionOut:
    return ShippingOptionOut(
        rate_id=rate.id,
        method=_pick(rate.name_ar, rate.name_en, locale) or rate.rate_type.value,
        rate_type=rate.rate_type.value,
        cost=_rate_cost(rate, subtotal),
        free_above_threshold=rate.free_above_threshold,
    )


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
    """Resolve COD terms: the zone's own cap, else the global Setting, else no cap (Q10)."""
    max_total = zone.cod_max_total
    if max_total is None:
        max_total = await _setting_int(db, COD_MAX_TOTAL_SETTING)
    return CodInfoOut(max_total=max_total)


async def delivery_cities(db: AsyncSession, *, locale: Locale) -> DeliveryCitiesOut:
    """The checkout's city list: every active city with its delivery fee, and "any other city".

    ``name`` is what the checkout sends back as the address ``city``, and it resolves to the same
    zone because a city's ``regions`` hold both of its names. Cities are ordered by that name in the
    customer's language. ``fee`` is the rate's listed price — what :func:`shipping_options` then
    charges for a flat fee; a free-above-threshold rate may come out lower for a large cart, and the
    options call is the one that says so (Rule 2).
    """
    zones = (
        await db.scalars(
            select(ShippingZone)
            .where(ShippingZone.is_active.is_(True))
            .options(selectinload(ShippingZone.rates))
            .order_by(ShippingZone.id)
        )
    ).all()

    cities: list[DeliveryCityOut] = []
    other: OtherCityOut | None = None
    for zone in zones:
        rate = delivery_rate(zone)
        if rate is None:
            continue
        if zone.is_default:
            other = OtherCityOut(fee=rate.price)
            continue
        name = _pick(zone.name_ar, zone.name_en, locale) or zone.code
        cities.append(DeliveryCityOut(name=name, fee=rate.price))

    cities.sort(key=lambda city: city.name.casefold())
    return DeliveryCitiesOut(
        cities=cities, other=other, currency=await pricing.resolve_currency(db)
    )


async def shipping_options(
    db: AsyncSession,
    *,
    city: str,
    region: str | None = None,
    subtotal: int,
    locale: Locale,
) -> ShippingOptionsResponse:
    """Resolve the zone for an address and list its active **delivery** rates for ``subtotal``.

    Pickup rates are left out: they are offered by :func:`pickup_options`, without an address.
    Raises :class:`NoShippingZone` when the address matches no zone and none is default; the
    router maps it to a machine error code.
    """
    zone = await resolve_zone(db, city=city, region=region)

    options = [
        _option(rate, subtotal, locale)
        for rate in sorted(
            (r for r in zone.rates if r.is_active and not is_pickup(r)),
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


async def pickup_options(
    db: AsyncSession, *, subtotal: int, locale: Locale
) -> ShippingOptionsResponse:
    """The in-store pickup choices, which need no address (§10).

    ``zone`` and ``cod`` are ``None``: no zone was resolved, and cash on delivery is not a way to
    pay for an order nobody delivers. An empty ``options`` list means the shop offers no pickup.
    """
    return ShippingOptionsResponse(
        zone=None,
        options=[_option(rate, subtotal, locale) for rate in await pickup_rates(db)],
        cod=None,
        subtotal=subtotal,
        currency=await pricing.resolve_currency(db),
    )
