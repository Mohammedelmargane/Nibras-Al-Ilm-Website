"""Admin settings read/write (SPEC §11 extension, §13.1, T29).

The surface that did not exist. Sixteen `Setting` rows ship at zero or blank because only the shop
can know them, and five gap-register entries disposed of real requirements with *"the shop sets a
row"* — which the shop could not do, because nothing in the application wrote a `Setting`.

Two of these tests are load-bearing beyond the feature:

* :func:`test_every_seeded_key_is_classified` is the guard on the **blocklist** the product owner
  chose over a whitelist (2026-09-12). A blocklist fails *open*: a `Setting` added later is editable
  unless someone remembers to block it. This converts that silent exposure into a failing test, so
  the runtime rule stays "everything not blocked" while a new row still cannot arrive unexamined.
* :func:`test_a_blocked_row_is_refused_not_hidden` pins the pair of decisions that make the
  blocklist safe to look at: blocked rows are **listed** (the shop sees what the platform holds) and
  **refused on write** (403), and the refusal is about authority, so it is reported before the value
  is even parsed.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from app.core.config import settings as app_settings
from app.core.security import hash_password
from app.models.setting import Setting
from app.models.user import User, UserRole
from app.services import admin_settings as service
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db

_CSRF = app_settings.csrf_header_name


@pytest.fixture
async def seeded(db_session: AsyncSession) -> AsyncIterator[None]:
    """A representative slice of the real seed: one of each kind, plus a blocked row."""
    db_session.add_all(
        [
            Setting(key="pricing.rush_fee", value="0", description="rush"),
            Setting(key="configurator.min_vinyl_stroke_mm", value="0", description="weeding"),
            Setting(key="production.vinyl.mirror_cut", value="true", description="mirror"),
            Setting(
                key="production.sublimation.correction.swatches", value="{}", description="swatch"
            ),
            Setting(key="reports.timezone", value="Africa/Tripoli", description="zone"),
            Setting(key="reports.period_presets", value="7,30,90,365", description="presets"),
            Setting(key="shop.hours", value="9-6", description="hours"),
            # Blocked: a money definition, not a money amount.
            Setting(key="currency.minor_unit_scale", value="1000", description="scale"),
        ]
    )
    await db_session.flush()
    yield


async def _admin(db: AsyncSession, client: AsyncClient) -> dict[str, str]:
    db.add(
        User(
            email="settings-admin@nibras.test",
            full_name="Admin",
            phone=None,
            password_hash=hash_password("admin-pw-123"),
            role=UserRole.admin,
            is_active=True,
        )
    )
    await db.commit()
    resp = await client.post(
        "/auth/login", json={"email": "settings-admin@nibras.test", "password": "admin-pw-123"}
    )
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


async def _staff(db: AsyncSession, client: AsyncClient) -> dict[str, str]:
    db.add(
        User(
            email="settings-staff@nibras.test",
            full_name="Staff",
            phone=None,
            password_hash=hash_password("staff-pw-123"),
            role=UserRole.production_staff,
            is_active=True,
        )
    )
    await db.commit()
    resp = await client.post(
        "/auth/login", json={"email": "settings-staff@nibras.test", "password": "staff-pw-123"}
    )
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


# --- The classification guard (see the module docstring) ----------------------------------------


def test_every_seeded_key_is_classified() -> None:
    """A new `Setting` row must be blocked or typed — the blocklist's open default, made loud.

    The runtime rule is a blocklist, so an unclassified key **is** editable and falls back to
    `text`. That is the hole this closes at development time: adding a row to `scripts/seed.py`
    fails here until someone has decided whether the shop owns it, and if so what shape it is.
    """
    import scripts.seed as seed

    seeded_keys = {key for key, _value, _description in seed._SETTINGS}
    unclassified = sorted(seeded_keys - service.BLOCKED - set(service.KINDS))
    assert not unclassified, (
        "these seeded Setting keys are neither blocked nor typed in "
        "services/admin_settings, so the admin screen would expose them as free text:\n  "
        + "\n  ".join(unclassified)
    )


def test_the_blocklist_and_the_kinds_do_not_overlap() -> None:
    """A key is the shop's or it is not. Declaring a kind for a blocked key is a contradiction."""
    both = sorted(service.BLOCKED & set(service.KINDS))
    assert not both, f"blocked keys must not also declare a kind: {both}"


def test_every_blocked_key_actually_exists() -> None:
    """A blocklist entry for a key nobody seeds is dead weight that reads as protection."""
    import scripts.seed as seed

    seeded_keys = {key for key, _value, _description in seed._SETTINGS}
    phantom = sorted(service.BLOCKED - seeded_keys)
    assert not phantom, f"blocked keys that no longer exist: {phantom}"


# --- Reading ------------------------------------------------------------------------------------


async def test_the_list_carries_the_kind_and_the_editable_flag(
    auth_client: AsyncClient, db_session: AsyncSession, seeded: None
) -> None:
    headers = await _admin(db_session, auth_client)
    resp = await auth_client.get("/admin/settings", headers=headers)
    assert resp.status_code == 200, resp.text
    rows = {row["key"]: row for row in resp.json()["settings"]}

    assert rows["pricing.rush_fee"]["kind"] == "integer"
    assert rows["configurator.min_vinyl_stroke_mm"]["kind"] == "decimal"
    assert rows["production.vinyl.mirror_cut"]["kind"] == "boolean"
    assert rows["production.sublimation.correction.swatches"]["kind"] == "json_object"
    assert rows["reports.timezone"]["kind"] == "timezone"
    assert rows["reports.period_presets"]["kind"] == "csv_integers"
    assert rows["shop.hours"]["kind"] == "text"
    # The description ships with the code and is documentation, so it is readable and not writable.
    assert rows["shop.hours"]["description"] == "hours"


async def test_rows_come_back_in_key_order(
    auth_client: AsyncClient, db_session: AsyncSession, seeded: None
) -> None:
    """A stable order, so the screen does not reshuffle between reads."""
    headers = await _admin(db_session, auth_client)
    keys = [
        r["key"]
        for r in (await auth_client.get("/admin/settings", headers=headers)).json()["settings"]
    ]
    assert keys == sorted(keys)


# --- Writing ------------------------------------------------------------------------------------


async def test_writing_a_fee_reaches_the_row(
    auth_client: AsyncClient, db_session: AsyncSession, seeded: None
) -> None:
    """The whole point: a shop-owned number changes without a developer (Rule 4, Rule 2)."""
    headers = await _admin(db_session, auth_client)
    resp = await auth_client.put(
        "/admin/settings/pricing.rush_fee", json={"value": "25000"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["value"] == "25000"
    row = await db_session.get(Setting, "pricing.rush_fee")
    assert row.value == "25000"


@pytest.mark.parametrize(
    ("key", "sent", "stored"),
    [
        # The response is the *stored* value, so the screen shows what was saved, not what was
        # typed.
        ("pricing.rush_fee", "  25000  ", "25000"),
        ("configurator.min_vinyl_stroke_mm", "0.80", "0.80"),
        ("production.vinyl.mirror_cut", "TRUE", "true"),
        ("production.vinyl.mirror_cut", "0", "false"),
        ("reports.period_presets", " 7 , 30 ,90 ", "7,30,90"),
        # A hand-typed JSON map is re-serialised into one shape whatever the spacing.
        (
            "production.sublimation.correction.swatches",
            '{"#1D3B8B": "#16327a"}',
            '{"#1D3B8B":"#16327a"}',
        ),
        ("shop.hours", "  9am-6pm  ", "9am-6pm"),
    ],
)
async def test_values_are_normalised_on_the_way_in(
    auth_client: AsyncClient,
    db_session: AsyncSession,
    seeded: None,
    key: str,
    sent: str,
    stored: str,
) -> None:
    headers = await _admin(db_session, auth_client)
    resp = await auth_client.put(f"/admin/settings/{key}", json={"value": sent}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["value"] == stored


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("pricing.rush_fee", "25000.5"),  # a fee is whole dirham
        ("pricing.rush_fee", "0.8mm"),
        ("pricing.rush_fee", ""),
        ("configurator.min_vinyl_stroke_mm", "0.8mm"),
        ("configurator.min_vinyl_stroke_mm", "NaN"),
        ("production.vinyl.mirror_cut", "maybe"),
        ("production.sublimation.correction.swatches", "{not json}"),
        ("production.sublimation.correction.swatches", "[1,2]"),  # an array, not a map
        ("reports.timezone", "Mars/Olympus"),
        ("reports.period_presets", "7,thirty"),
        ("reports.period_presets", "7,-30"),
        ("reports.period_presets", ""),
    ],
)
async def test_a_value_that_does_not_parse_is_refused(
    auth_client: AsyncClient, db_session: AsyncSession, seeded: None, key: str, bad: str
) -> None:
    """§13.1, and the reason this router types anything at all.

    The readers in `render/settings` are forgiving — `to_int`/`to_float`/`to_bool` fall back to a
    default rather than raise — which is right for a render path and wrong as the only check on a
    human's input: the shop would type `"0.8mm"`, see it accepted, and never learn the check it
    thought it had enabled is still off.
    """
    headers = await _admin(db_session, auth_client)
    before = (await db_session.get(Setting, key)).value
    resp = await auth_client.put(f"/admin/settings/{key}", json={"value": bad}, headers=headers)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "admin.setting_invalid"
    # …and the row is untouched.
    await db_session.refresh(await db_session.get(Setting, key))
    assert (await db_session.get(Setting, key)).value == before


async def test_a_blocked_row_is_refused_not_hidden(
    auth_client: AsyncClient, db_session: AsyncSession, seeded: None
) -> None:
    """Blocked rows are listed and unwritable — see the module docstring.

    `currency.minor_unit_scale` is the divisor every stored price is expressed in. Editing it
    converts nothing; it silently reinterprets every integer in the database by a factor of a
    thousand. So it is visible (the shop can see what the platform holds and that a developer owns
    it) and refused with **403** — the refusal is about authority, not about the value.
    """
    headers = await _admin(db_session, auth_client)

    listed = (await auth_client.get("/admin/settings", headers=headers)).json()["settings"]
    blocked = next(r for r in listed if r["key"] == "currency.minor_unit_scale")
    assert blocked["editable"] is False
    assert blocked["value"] == "1000"  # shown, not withheld

    resp = await auth_client.put(
        "/admin/settings/currency.minor_unit_scale", json={"value": "100"}, headers=headers
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "admin.setting_blocked"
    assert (await db_session.get(Setting, "currency.minor_unit_scale")).value == "1000"


async def test_a_blocked_row_reports_blocked_before_it_reports_invalid(
    auth_client: AsyncClient, db_session: AsyncSession, seeded: None
) -> None:
    """Authority is checked before the value, so a refusal leaks nothing about what would parse."""
    headers = await _admin(db_session, auth_client)
    resp = await auth_client.put(
        "/admin/settings/currency.minor_unit_scale",
        json={"value": "not a number at all"},
        headers=headers,
    )
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "admin.setting_blocked"


async def test_an_unknown_key_is_a_404_and_is_never_created(
    auth_client: AsyncClient, db_session: AsyncSession, seeded: None
) -> None:
    """The key set belongs to the code that reads it, so this route never invents a row."""
    headers = await _admin(db_session, auth_client)
    resp = await auth_client.put(
        "/admin/settings/pricing.invented_fee", json={"value": "1"}, headers=headers
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "admin.setting_not_found"
    assert (
        await db_session.scalar(select(Setting).where(Setting.key == "pricing.invented_fee"))
        is None
    )


# --- Guards -------------------------------------------------------------------------------------


async def test_settings_require_authentication(auth_client: AsyncClient, seeded: None) -> None:
    assert (await auth_client.get("/admin/settings")).status_code == 401


async def test_production_staff_cannot_read_or_write_settings(
    auth_client: AsyncClient, db_session: AsyncSession, seeded: None
) -> None:
    """§11 scopes `production_staff` to "order queue and files only".

    These rows carry every pricing rate and the shop's bank account, so the shop floor sees none of
    it — the same posture as `admin/reports`.
    """
    headers = await _staff(db_session, auth_client)
    assert (await auth_client.get("/admin/settings", headers=headers)).status_code == 403
    resp = await auth_client.put(
        "/admin/settings/pricing.rush_fee", json={"value": "25000"}, headers=headers
    )
    assert resp.status_code == 403


async def test_writing_without_csrf_is_rejected(
    auth_client: AsyncClient, db_session: AsyncSession, seeded: None
) -> None:
    await _admin(db_session, auth_client)  # cookie set, CSRF header omitted
    resp = await auth_client.put("/admin/settings/pricing.rush_fee", json={"value": "25000"})
    assert resp.status_code == 403
    assert (await db_session.get(Setting, "pricing.rush_fee")).value == "0"
