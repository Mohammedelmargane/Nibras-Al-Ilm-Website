"""The delivery-city table, as the shop edits it (SPEC §10, §11 extension, T42).

§10 prices delivery as ``ShippingZone`` × ``ShippingRate`` and the platform had no screen for
either: every zone and fee came from ``scripts/seed.py``, which on a shop with real orders also
resets prices and stock. The product owner asked for a table of cities with a fee each, editable in
the browser as well as in the seed list (2026-09-16). This module is that table.

**A city is a zone with a delivery rate — nothing new is modelled.** Creating one writes a zone
whose ``regions`` hold its two names (so the checkout's city resolves to it) and one flat rate
carrying the fee; editing a fee edits that rate's ``price``. The zone with no delivery rate —
in-store pickup — is not a city and is never listed here. The one ``is_default`` zone is "any
other city": it can be renamed and re-priced, but not switched off or deleted, because every
unlisted city depends on it.

**Names must be unique across every zone**, case-folded, in either language. Two zones answering to
"Tripoli" would make :func:`services.shipping.resolve_zone` pick whichever has the lower id, so the
customer would be charged a fee the table does not show against that name.

Deleting a city deletes its rates with it. A placed order is not affected: it froze its shipping
method's name and cost at checkout (§3) and names no rate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.commerce import ShippingRate, ShippingRateType, ShippingZone
from app.services import shipping


class AdminShippingError(Exception):
    """Base class for delivery-table errors."""


class CityNotFound(AdminShippingError):
    """No zone with this id, or it is not a city (it carries no delivery rate)."""


class CityNameTaken(AdminShippingError):
    """Another zone already answers to one of these names."""


class OtherCityProtected(AdminShippingError):
    """The "any other city" zone cannot be switched off or deleted."""


@dataclass(frozen=True, slots=True)
class CityInput:
    name_ar: str
    name_en: str
    fee: int
    is_active: bool


async def _zones(db: AsyncSession) -> list[ShippingZone]:
    return list(
        (
            await db.scalars(
                select(ShippingZone)
                .options(selectinload(ShippingZone.rates))
                .order_by(ShippingZone.id)
                # Rows this session already holds are re-read with their rates, so no relationship
                # is left to lazy-load in async code after a create or an edit.
                .execution_options(populate_existing=True)
            )
        ).all()
    )


def _is_city(zone: ShippingZone) -> bool:
    return shipping.delivery_rate(zone, active_only=False) is not None


def city_fee_rate(zone: ShippingZone) -> ShippingRate:
    """The rate a city's fee lives on. Only called for a zone :func:`list_cities` returned."""
    rate = shipping.delivery_rate(zone, active_only=False)
    if rate is None:
        raise CityNotFound(str(zone.id))
    return rate


async def list_cities(db: AsyncSession) -> list[ShippingZone]:
    """Every city, in the order they were added, with "any other city" last."""
    cities = [zone for zone in await _zones(db) if _is_city(zone)]
    return sorted(cities, key=lambda zone: (zone.is_default, zone.id))


async def _get_city(db: AsyncSession, zone_id: int) -> ShippingZone:
    zone = next((z for z in await _zones(db) if z.id == zone_id), None)
    if zone is None or not _is_city(zone):
        raise CityNotFound(str(zone_id))
    return zone


async def _check_names_free(
    db: AsyncSession, data: CityInput, *, exclude_id: int | None = None
) -> None:
    wanted = {shipping._normalise(data.name_ar), shipping._normalise(data.name_en)}
    for zone in await _zones(db):
        if zone.id == exclude_id:
            continue
        taken = {shipping._normalise(n) for n in (*zone.regions, zone.name_ar, zone.name_en)}
        if wanted & taken:
            raise CityNameTaken(zone.code)


def _slug(name_en: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name_en.casefold()).strip("-")[:48] or "city"


async def _free_code(db: AsyncSession, base: str) -> str:
    code, suffix = base, 2
    while await db.scalar(select(ShippingZone.id).where(ShippingZone.code == code)) is not None:
        code = f"{base}-{suffix}"
        suffix += 1
    return code


async def create_city(db: AsyncSession, data: CityInput) -> ShippingZone:
    """Add a city: a zone answering to both its names, and one flat rate carrying its fee."""
    await _check_names_free(db, data)
    zone = ShippingZone(
        code=await _free_code(db, _slug(data.name_en)),
        name_ar=data.name_ar,
        name_en=data.name_en,
        regions=[data.name_ar, data.name_en],
        is_default=False,
        is_active=data.is_active,
    )
    db.add(zone)
    await db.flush()
    db.add(
        ShippingRate(
            shipping_zone_id=zone.id,
            # The rate is named after its city: the checkout lists it under that name.
            name_ar=data.name_ar,
            name_en=data.name_en,
            rate_type=ShippingRateType.flat,
            price=data.fee,
            sort_order=0,
            is_active=True,
        )
    )
    await db.flush()
    return await _get_city(db, zone.id)


async def update_city(db: AsyncSession, zone_id: int, data: CityInput) -> ShippingZone:
    """Rename, re-price, or switch a city on or off."""
    zone = await _get_city(db, zone_id)
    if zone.is_default and not data.is_active:
        raise OtherCityProtected(zone.code)
    await _check_names_free(db, data, exclude_id=zone.id)

    zone.name_ar = data.name_ar
    zone.name_en = data.name_en
    # "Any other city" answers to no name — it is what an unmatched city falls through to.
    if not zone.is_default:
        zone.regions = [data.name_ar, data.name_en]
    zone.is_active = data.is_active

    rate = city_fee_rate(zone)
    rate.name_ar = data.name_ar
    rate.name_en = data.name_en
    rate.price = data.fee
    await db.flush()
    return await _get_city(db, zone.id)


async def delete_city(db: AsyncSession, zone_id: int) -> None:
    """Remove a city and its rates. Placed orders froze their shipping and are untouched (§3)."""
    zone = await _get_city(db, zone_id)
    if zone.is_default:
        raise OtherCityProtected(zone.code)
    await db.delete(zone)
    await db.flush()
