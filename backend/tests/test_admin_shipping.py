"""The delivery-city table, as the shop edits it (SPEC §10, §11 extension, T42).

Each test drives ``/admin/shipping/cities`` and then asks the question the table exists to answer —
**what will a customer in that city be charged at checkout** — through ``services.shipping``, the
code checkout itself calls. A table that saved and listed correctly but never reached the city
resolution would pass every CRUD assertion and change nothing a customer pays.
"""

from __future__ import annotations

import pytest
from app.core.config import settings as app_settings
from app.core.security import hash_password
from app.models.commerce import ShippingRate, ShippingRateType, ShippingZone
from app.models.setting import Setting
from app.models.user import User, UserRole
from app.services import shipping
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db

_CSRF = app_settings.csrf_header_name


@pytest.fixture
async def zones(db_session: AsyncSession) -> dict[str, int]:
    """The seed's shape in miniature: one city, "any other city", and the in-store pickup zone."""
    tripoli = ShippingZone(
        code="tripoli",
        name_ar="طرابلس",
        name_en="Tripoli",
        regions=["طرابلس", "Tripoli"],
        is_default=False,
        is_active=True,
    )
    other = ShippingZone(
        code="national",
        name_ar="مدينة أخرى",
        name_en="Other city",
        regions=[],
        is_default=True,
        is_active=True,
    )
    pickup = ShippingZone(
        code="store-pickup",
        name_ar="الاستلام من المتجر",
        name_en="In-store pickup",
        regions=[],
        is_default=False,
        is_active=True,
    )
    db_session.add_all([tripoli, other, pickup])
    await db_session.flush()
    db_session.add_all(
        [
            ShippingRate(
                shipping_zone_id=tripoli.id,
                name_ar="طرابلس",
                name_en="Tripoli",
                rate_type=ShippingRateType.flat,
                price=15_000,
                sort_order=0,
            ),
            ShippingRate(
                shipping_zone_id=other.id,
                name_ar="مدينة أخرى",
                name_en="Other city",
                rate_type=ShippingRateType.flat,
                price=50_000,
                sort_order=0,
            ),
            ShippingRate(
                shipping_zone_id=pickup.id,
                name_ar="الاستلام من المتجر",
                name_en="In-store pickup",
                rate_type=ShippingRateType.pickup,
                price=0,
                sort_order=0,
            ),
            Setting(key="currency.code", value="LYD"),
            Setting(key="currency.minor_unit_scale", value="1000"),
        ]
    )
    await db_session.flush()
    return {"tripoli": tripoli.id, "other": other.id, "pickup": pickup.id}


async def _login(db: AsyncSession, client: AsyncClient, role: UserRole) -> dict[str, str]:
    email = f"shipping-{role.value}@nibras.test"
    db.add(
        User(
            email=email,
            full_name=role.value,
            phone=None,
            password_hash=hash_password("shipping-pw-123"),
            role=role,
            is_active=True,
        )
    )
    await db.commit()
    resp = await client.post("/auth/login", json={"email": email, "password": "shipping-pw-123"})
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


async def _fee_charged_to(db: AsyncSession, city: str) -> int:
    """What checkout would charge a delivery to ``city`` — through the code checkout calls."""
    options = await shipping.shipping_options(db, city=city, subtotal=0, locale="en")
    assert len(options.options) == 1
    return options.options[0].cost


def _body(**overrides: object) -> dict[str, object]:
    return {"name_ar": "سرت", "name_en": "Sirte", "fee": 35_000, "is_active": True, **overrides}


async def test_the_table_lists_each_city_with_its_fee_and_the_other_city_last(
    auth_client: AsyncClient, db_session: AsyncSession, zones: dict[str, int]
) -> None:
    admin = await _login(db_session, auth_client, UserRole.admin)
    resp = await auth_client.get("/admin/shipping/cities", headers=admin)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # In-store pickup carries no delivery fee, so it is not a city.
    assert [(c["name_en"], c["fee"], c["is_other"]) for c in body["cities"]] == [
        ("Tripoli", 15_000, False),
        ("Other city", 50_000, True),
    ]
    assert body["currency"] == {"code": "LYD", "minor_unit_scale": 1000}


async def test_production_staff_cannot_see_or_change_the_fees(
    auth_client: AsyncClient, db_session: AsyncSession, zones: dict[str, int]
) -> None:
    staff = await _login(db_session, auth_client, UserRole.production_staff)
    assert (await auth_client.get("/admin/shipping/cities", headers=staff)).status_code == 403
    resp = await auth_client.post("/admin/shipping/cities", json=_body(), headers=staff)
    assert resp.status_code == 403


async def test_a_new_city_is_charged_its_own_fee_at_checkout(
    auth_client: AsyncClient, db_session: AsyncSession, zones: dict[str, int]
) -> None:
    admin = await _login(db_session, auth_client, UserRole.admin)
    resp = await auth_client.post("/admin/shipping/cities", json=_body(), headers=admin)
    assert resp.status_code == 201, resp.text
    assert resp.json()["fee"] == 35_000

    # Chosen by either of its names, it resolves to itself — not to "any other city".
    assert await _fee_charged_to(db_session, "Sirte") == 35_000
    assert await _fee_charged_to(db_session, "سرت") == 35_000


async def test_changing_a_fee_changes_what_delivery_costs(
    auth_client: AsyncClient, db_session: AsyncSession, zones: dict[str, int]
) -> None:
    admin = await _login(db_session, auth_client, UserRole.admin)
    resp = await auth_client.put(
        f"/admin/shipping/cities/{zones['tripoli']}",
        json=_body(name_ar="طرابلس", name_en="Tripoli", fee=20_000),
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    assert await _fee_charged_to(db_session, "Tripoli") == 20_000


async def test_a_name_another_zone_answers_to_is_refused(
    auth_client: AsyncClient, db_session: AsyncSession, zones: dict[str, int]
) -> None:
    """Two zones answering to "Tripoli" would charge whichever has the lower id, silently."""
    admin = await _login(db_session, auth_client, UserRole.admin)
    resp = await auth_client.post(
        "/admin/shipping/cities", json=_body(name_en="  tripoli "), headers=admin
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "admin.shipping_city_name_taken"


async def test_the_other_city_can_be_repriced_but_not_switched_off_or_deleted(
    auth_client: AsyncClient, db_session: AsyncSession, zones: dict[str, int]
) -> None:
    admin = await _login(db_session, auth_client, UserRole.admin)
    url = f"/admin/shipping/cities/{zones['other']}"
    other = {"name_ar": "مدينة أخرى", "name_en": "Other city"}

    off = await auth_client.put(url, json=_body(**other, is_active=False), headers=admin)
    assert off.status_code == 422, off.text
    assert off.json()["detail"]["code"] == "admin.shipping_other_city_protected"
    deleted = await auth_client.delete(url, headers=admin)
    assert deleted.status_code == 422, deleted.text

    repriced = await auth_client.put(url, json=_body(**other, fee=60_000), headers=admin)
    assert repriced.status_code == 200, repriced.text
    assert await _fee_charged_to(db_session, "Ghadames") == 60_000


async def test_a_deleted_city_is_charged_the_other_city_fee(
    auth_client: AsyncClient, db_session: AsyncSession, zones: dict[str, int]
) -> None:
    admin = await _login(db_session, auth_client, UserRole.admin)
    resp = await auth_client.delete(f"/admin/shipping/cities/{zones['tripoli']}", headers=admin)
    assert resp.status_code == 204, resp.text
    assert await _fee_charged_to(db_session, "Tripoli") == 50_000


async def test_the_pickup_zone_is_not_a_city(
    auth_client: AsyncClient, db_session: AsyncSession, zones: dict[str, int]
) -> None:
    admin = await _login(db_session, auth_client, UserRole.admin)
    resp = await auth_client.put(
        f"/admin/shipping/cities/{zones['pickup']}", json=_body(), headers=admin
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "admin.shipping_city_not_found"
