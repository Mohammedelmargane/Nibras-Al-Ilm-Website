"""The §11 low-stock alert and the inventory read view (phase-7 T15, Q16/D25/D26).

§11 asks for *"stole stock, vinyl roll remaining length with low-stock alerts"*. The movement half
has been built since Phase 4; these cover the two halves T15 adds.

**The crossing rule is tested against the numbers, not against orders.** The property that has to
hold — *one* alert per fall past the threshold, and none while stock is already low — is a property
of the stock column and its threshold, so it is exercised directly through
:func:`apply_stock_movement` rather than by standing up a configured order, a frozen design and a
render per case. One end-to-end pass through ``transition_order`` then proves the wiring is real.

Delivery is enqueued onto the RQ worker, so like ``test_admin_orders`` these assert the **enqueue**,
never a send.
"""

from __future__ import annotations

import pytest
from app.core.config import settings
from app.core.security import hash_password
from app.models.configurator import StoleBase, VinylColor, VinylFinish
from app.models.order import OrderStatus
from app.models.setting import Setting
from app.models.user import User, UserRole
from app.services import admin_orders as admin_orders_service
from app.services import inventory
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, uniform_style
from tests.test_production import _seed_order

pytestmark = pytest.mark.db


async def _setting(db: AsyncSession, key: str, value: str) -> None:
    row = await db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value, description=key))
    else:
        row.value = value
    await db.flush()


async def _thresholds(db: AsyncSession, *, stole: int, vinyl_mm: int) -> None:
    await _setting(db, inventory.STOLE_LOW_STOCK_SETTING, str(stole))
    await _setting(db, inventory.VINYL_LOW_STOCK_SETTING, str(vinyl_mm))


async def _seed_stole(db: AsyncSession, *, stock_qty: int, is_active: bool = True) -> StoleBase:
    """One purchasable pair with a known count."""
    style = uniform_style("T15_STYLE", panel_count=2)
    fabric = colour("Emerald", hex_="#0B6E4F")
    db.add_all([style, fabric])
    await db.flush()
    stole = StoleBase(
        stole_colour_id=fabric.id,
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=stock_qty,
        is_active=is_active,
    )
    db.add(stole)
    await db.flush()
    return stole


async def _seed_vinyl(
    db: AsyncSession,
    *,
    stock_length_mm: int,
    hex_: str = "#1D3B8B",
    is_active: bool = True,
) -> VinylColor:
    color = VinylColor(
        name_ar="أزرق",
        name_en="Blue",
        hex=hex_,
        finish=VinylFinish.standard,
        price_per_press=5_000,
        stock_length_mm=stock_length_mm,
        is_active=is_active,
    )
    db.add(color)
    await db.flush()
    return color


# --- The crossing rule (D26) ------------------------------------------------


async def test_falling_past_the_threshold_is_a_crossing(db_session: AsyncSession) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    stole = await _seed_stole(db_session, stock_qty=7)

    crossings = await inventory.apply_stock_movement(db_session, {stole.id: 3}, {}, sign=-1)

    assert [c.row_id for c in crossings] == [stole.id]
    assert crossings[0].material is inventory.LowStockMaterial.stole
    assert (crossings[0].remaining, crossings[0].threshold) == (4, 5)
    assert stole.stock_qty == 4


async def test_a_fall_that_stays_above_the_threshold_is_not(db_session: AsyncSession) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    stole = await _seed_stole(db_session, stock_qty=20)

    assert await inventory.apply_stock_movement(db_session, {stole.id: 3}, {}, sign=-1) == []
    assert stole.stock_qty == 17


async def test_a_second_consume_while_already_low_says_nothing(db_session: AsyncSession) -> None:
    """The whole point of D26: a busy day sends one message, not forty."""
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    stole = await _seed_stole(db_session, stock_qty=7)

    first = await inventory.apply_stock_movement(db_session, {stole.id: 3}, {}, sign=-1)
    second = await inventory.apply_stock_movement(db_session, {stole.id: 1}, {}, sign=-1)
    third = await inventory.apply_stock_movement(db_session, {stole.id: 1}, {}, sign=-1)

    assert len(first) == 1
    assert second == []
    assert third == []
    assert stole.stock_qty == 2


async def test_restocking_past_the_threshold_re_arms_the_next_crossing(
    db_session: AsyncSession,
) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    stole = await _seed_stole(db_session, stock_qty=7)

    assert len(await inventory.apply_stock_movement(db_session, {stole.id: 3}, {}, sign=-1)) == 1
    # Back above the line...
    assert await inventory.apply_stock_movement(db_session, {stole.id: 20}, {}, sign=+1) == []
    assert stole.stock_qty == 24
    # ...and the next fall past it alerts again.
    assert len(await inventory.apply_stock_movement(db_session, {stole.id: 20}, {}, sign=-1)) == 1


async def test_restocking_never_crosses(db_session: AsyncSession) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    stole = await _seed_stole(db_session, stock_qty=1)

    assert await inventory.apply_stock_movement(db_session, {stole.id: 2}, {}, sign=+1) == []


async def test_a_zero_threshold_alerts_when_the_last_one_goes(db_session: AsyncSession) -> None:
    """An absent or zero row is not "off": running out is always worth saying."""
    await _thresholds(db_session, stole=0, vinyl_mm=0)
    stole = await _seed_stole(db_session, stock_qty=1)

    crossings = await inventory.apply_stock_movement(db_session, {stole.id: 1}, {}, sign=-1)

    assert len(crossings) == 1
    assert crossings[0].remaining == 0


async def test_an_empty_row_stays_quiet_however_often_it_is_consumed(
    db_session: AsyncSession,
) -> None:
    await _thresholds(db_session, stole=0, vinyl_mm=0)
    stole = await _seed_stole(db_session, stock_qty=0)

    assert await inventory.apply_stock_movement(db_session, {stole.id: 4}, {}, sign=-1) == []
    assert stole.stock_qty == 0


async def test_a_roll_crossing_carries_millimetres_and_its_colour(
    db_session: AsyncSession,
) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    color = await _seed_vinyl(db_session, stock_length_mm=2_500)

    crossings = await inventory.apply_stock_movement(db_session, {}, {color.hex: 800}, sign=-1)

    assert len(crossings) == 1
    assert crossings[0].material is inventory.LowStockMaterial.vinyl
    assert (crossings[0].name_en, crossings[0].remaining, crossings[0].threshold) == (
        "Blue",
        1_700,
        2_000,
    )
    # A roll is not cut in a style; only a stole carries one.
    assert crossings[0].style_en == ""


async def test_a_retired_row_does_not_alert(db_session: AsyncSession) -> None:
    """It cannot be sold or pressed, so "it is low" is not a fact anyone can act on."""
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    stole = await _seed_stole(db_session, stock_qty=7, is_active=False)
    color = await _seed_vinyl(db_session, stock_length_mm=2_500, is_active=False)

    crossings = await inventory.apply_stock_movement(
        db_session, {stole.id: 3}, {color.hex: 800}, sign=-1
    )

    assert crossings == []
    # The stock still moved — the material was consumed, only the alert is withheld.
    assert (stole.stock_qty, color.stock_length_mm) == (4, 1_700)


# --- Where the alert goes (D25) ---------------------------------------------


class _Order:
    """The one field :func:`alert_low_stock` reads off an order."""

    order_number = "NB-2026-0042"


async def test_a_crossing_enqueues_one_whatsapp_alert(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    await _setting(db_session, inventory.LOW_STOCK_RECIPIENT_SETTING, "218911234567")
    color = await _seed_vinyl(db_session, stock_length_mm=2_500)

    enqueued: list[dict] = []
    monkeypatch.setattr(inventory, "enqueue_notification", lambda **kwargs: enqueued.append(kwargs))

    crossings = await inventory.apply_stock_movement(db_session, {}, {color.hex: 800}, sign=-1)
    await inventory.alert_low_stock(db_session, _Order(), crossings)  # type: ignore[arg-type]

    assert len(enqueued) == 1
    call = enqueued[0]
    assert call["template"] == "low_stock_vinyl"
    assert call["channel"].value == "whatsapp"
    assert call["recipient"] == "218911234567"
    # The shop reads this one, so it goes in the shop's language — not the customer's.
    assert call["locale"] == settings.default_locale
    # Millimetres are stored; metres are what the shop measures and what the template says.
    assert call["context"]["remaining"] == "1.7"
    assert call["context"]["threshold"] == "2"
    assert call["context"]["order_number"] == "NB-2026-0042"


async def test_an_empty_recipient_row_sends_nothing_and_is_not_an_error(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ships empty (D25): the banner still shows, and no message goes to an invented number."""
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    await _setting(db_session, inventory.LOW_STOCK_RECIPIENT_SETTING, "   ")
    stole = await _seed_stole(db_session, stock_qty=7)

    enqueued: list[dict] = []
    monkeypatch.setattr(inventory, "enqueue_notification", lambda **kwargs: enqueued.append(kwargs))

    crossings = await inventory.apply_stock_movement(db_session, {stole.id: 3}, {}, sign=-1)
    await inventory.alert_low_stock(db_session, _Order(), crossings)  # type: ignore[arg-type]

    assert len(crossings) == 1
    assert enqueued == []


async def test_a_stole_alert_names_the_cut_and_the_colour(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    await _setting(db_session, inventory.LOW_STOCK_RECIPIENT_SETTING, "218911234567")
    stole = await _seed_stole(db_session, stock_qty=7)

    enqueued: list[dict] = []
    monkeypatch.setattr(inventory, "enqueue_notification", lambda **kwargs: enqueued.append(kwargs))

    crossings = await inventory.apply_stock_movement(db_session, {stole.id: 3}, {}, sign=-1)
    await inventory.alert_low_stock(db_session, _Order(), crossings)  # type: ignore[arg-type]

    assert enqueued[0]["template"] == "low_stock_stole"
    assert enqueued[0]["context"]["style"] == "T15_STYLE"
    assert enqueued[0]["context"]["colour"] == "Emerald"
    # A count, not metres.
    assert enqueued[0]["context"]["remaining"] == "4"


async def test_sending_a_real_order_to_production_raises_the_alert(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wiring, end to end: §11's decrement is what trips §11's alert.

    ``_seed_order`` seeds ten stoles and the line is for three, so a threshold of eight puts the
    fall (10 → 7) squarely across it — the same edge the unit cases above assert, reached the way
    the shop actually reaches it.
    """
    order = await _seed_order(db_session, method="sublimation")
    await _thresholds(db_session, stole=8, vinyl_mm=2_000)
    await _setting(db_session, inventory.LOW_STOCK_RECIPIENT_SETTING, "218911234567")

    enqueued: list[dict] = []
    monkeypatch.setattr(inventory, "enqueue_notification", lambda **kwargs: enqueued.append(kwargs))
    # The customer's own §8 notification is not what this test is about.
    monkeypatch.setattr(admin_orders_service, "enqueue_notification", lambda **kwargs: None)

    await admin_orders_service.transition_order(
        db_session, order, to_status=OrderStatus.in_production, actor="admin@nibras.test"
    )

    assert len(enqueued) == 1
    assert enqueued[0]["template"] == "low_stock_stole"
    assert enqueued[0]["context"]["order_number"] == order.order_number
    assert enqueued[0]["context"]["remaining"] == "7"


async def test_no_crossing_reads_no_setting_and_sends_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    enqueued: list[dict] = []
    monkeypatch.setattr(inventory, "enqueue_notification", lambda **kwargs: enqueued.append(kwargs))
    await inventory.alert_low_stock(db_session, _Order(), [])  # type: ignore[arg-type]
    assert enqueued == []


# --- The read view (§11's screen) -------------------------------------------


async def test_inventory_view_bands_against_the_settings(db_session: AsyncSession) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    low_stole = await _seed_stole(db_session, stock_qty=5)
    healthy = await _seed_vinyl(db_session, stock_length_mm=20_000, hex_="#1D3B8B")
    low_roll = await _seed_vinyl(db_session, stock_length_mm=1_500, hex_="#8B1D3B")

    view = await inventory.inventory_view(db_session)

    assert (view.stole_low_stock_qty, view.vinyl_low_stock_mm) == (5, 2_000)
    by_id = {row.id: row for row in view.stoles}
    assert by_id[low_stole.id].is_low is True
    assert by_id[low_stole.id].style_code == "T15_STYLE"
    vinyl_by_id = {row.id: row for row in view.vinyl}
    assert vinyl_by_id[healthy.id].is_low is False
    assert vinyl_by_id[low_roll.id].is_low is True
    # Millimetres travel exactly as stored; metres are derived at the view layer.
    assert vinyl_by_id[low_roll.id].stock_length_mm == 1_500


async def test_inventory_view_omits_retired_rows(db_session: AsyncSession) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    retired_stole = await _seed_stole(db_session, stock_qty=0, is_active=False)
    retired_roll = await _seed_vinyl(db_session, stock_length_mm=0, is_active=False)

    view = await inventory.inventory_view(db_session)

    assert retired_stole.id not in {row.id for row in view.stoles}
    assert retired_roll.id not in {row.id for row in view.vinyl}


# --- The route --------------------------------------------------------------


async def _login(db: AsyncSession, client: AsyncClient, role: UserRole) -> dict[str, str]:
    user = User(
        email=f"{role.value}@nibras.test",
        full_name=role.value,
        phone=None,
        password_hash=hash_password("staff-pw-123"),
        role=role,
        is_active=True,
    )
    db.add(user)
    await db.commit()
    resp = await client.post("/auth/login", json={"email": user.email, "password": "staff-pw-123"})
    assert resp.status_code == 200, resp.text
    return {settings.csrf_header_name: resp.json()["csrf_token"]}


async def test_inventory_route_requires_authentication(auth_client: AsyncClient) -> None:
    resp = await auth_client.get("/admin/inventory")
    assert resp.status_code == 401


async def test_inventory_route_refuses_production_staff(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """§11 scopes production_staff to the order queue and files — not to managing stock."""
    headers = await _login(db_session, auth_client, UserRole.production_staff)
    resp = await auth_client.get("/admin/inventory", headers=headers)
    assert resp.status_code == 403


async def test_inventory_route_returns_the_banded_view(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    await _thresholds(db_session, stole=5, vinyl_mm=2_000)
    await _seed_stole(db_session, stock_qty=2)
    await _seed_vinyl(db_session, stock_length_mm=1_500)
    headers = await _login(db_session, auth_client, UserRole.admin)

    resp = await auth_client.get("/admin/inventory", headers=headers)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["stole_low_stock_qty"] == 5
    assert body["vinyl_low_stock_mm"] == 2_000
    assert body["stoles"][0]["is_low"] is True
    assert body["stoles"][0]["style_name_en"] == "T15_STYLE"
    assert body["vinyl"][0]["stock_length_mm"] == 1_500
    assert body["vinyl"][0]["is_low"] is True
