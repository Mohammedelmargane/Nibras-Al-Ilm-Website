"""Admin delivery-city routes (SPEC §10, §11 extension, T42).

The table of cities the shop delivers to and the fee each is charged. **Beyond §11's list of admin
surfaces, and deliberately so** — the product owner asked for it on 2026-09-16, so that a fee is a
browser edit rather than a change to ``scripts/seed.py`` and a re-seed.

**`admin` only**, like settings and reports: these are prices, and §11 scopes ``production_staff``
to the order queue and files. What a city *is* lives in ``services/admin_shipping``; this layer
binds the path, maps the domain errors to codes, and serialises.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_csrf, require_role
from app.db.session import get_session
from app.models.commerce import ShippingZone
from app.models.user import UserRole
from app.schemas.admin_shipping import ShippingCityListOut, ShippingCityOut, ShippingCityRequest
from app.services import admin_shipping as service
from app.services import pricing

router = APIRouter(
    prefix="/admin/shipping",
    tags=["admin"],
    dependencies=[Depends(require_role(UserRole.admin)), Depends(require_csrf)],
)

_ERROR_STATUS: dict[type[service.AdminShippingError], tuple[int, str]] = {
    service.CityNotFound: (status.HTTP_404_NOT_FOUND, "admin.shipping_city_not_found"),
    service.CityNameTaken: (status.HTTP_409_CONFLICT, "admin.shipping_city_name_taken"),
    service.OtherCityProtected: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "admin.shipping_other_city_protected",
    ),
}


def _http_error(exc: service.AdminShippingError) -> HTTPException:
    code, detail = _ERROR_STATUS[type(exc)]
    return HTTPException(status_code=code, detail={"code": detail})


def _out(zone: ShippingZone) -> ShippingCityOut:
    return ShippingCityOut(
        id=zone.id,
        name_ar=zone.name_ar,
        name_en=zone.name_en,
        fee=service.city_fee_rate(zone).price,
        is_active=zone.is_active,
        is_other=zone.is_default,
    )


def _input(payload: ShippingCityRequest) -> service.CityInput:
    return service.CityInput(
        name_ar=payload.name_ar,
        name_en=payload.name_en,
        fee=payload.fee,
        is_active=payload.is_active,
    )


@router.get("/cities")
async def list_cities(db: AsyncSession = Depends(get_session)) -> ShippingCityListOut:
    """Every city with its fee, "any other city" last, and the currency the fees are in."""
    zones = await service.list_cities(db)
    return ShippingCityListOut(
        cities=[_out(zone) for zone in zones], currency=await pricing.resolve_currency(db)
    )


@router.post("/cities", status_code=status.HTTP_201_CREATED)
async def create_city(
    payload: ShippingCityRequest, db: AsyncSession = Depends(get_session)
) -> ShippingCityOut:
    try:
        zone = await service.create_city(db, _input(payload))
    except service.AdminShippingError as exc:
        raise _http_error(exc) from exc
    out = _out(zone)
    await db.commit()
    return out


@router.put("/cities/{zone_id}")
async def update_city(
    zone_id: int, payload: ShippingCityRequest, db: AsyncSession = Depends(get_session)
) -> ShippingCityOut:
    try:
        zone = await service.update_city(db, zone_id, _input(payload))
    except service.AdminShippingError as exc:
        raise _http_error(exc) from exc
    # Serialised before the commit, which expires the loaded rows (T38's lazy-load trap).
    out = _out(zone)
    await db.commit()
    return out


@router.delete("/cities/{zone_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_city(zone_id: int, db: AsyncSession = Depends(get_session)) -> Response:
    try:
        await service.delete_city(db, zone_id)
    except service.AdminShippingError as exc:
        raise _http_error(exc) from exc
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
