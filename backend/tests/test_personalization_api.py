"""The §7 class-roster API — create a set, fill its table, read its verdicts (Phase-6 T5).

The task's own claim, and the one the §15 Phase-6 acceptance makes, is asserted first and at the
**API boundary**: sixty names go in over HTTP and sixty verdicts come back, exactly three of them
flagged, with the three being the long ones. Everything else here guards the boundary that makes
that safe to expose — a foreign set is a 404 and never a 403, a row may only carry a field the
master declares, the caps are ``Setting`` rows, and an uploaded file is *reviewed* rather than
silently committed (phase-6 Q16).

The master is created through ``POST /designs`` rather than inserted, so the design carrying a
marked field is proven to pass the T1 validator on the way in — the two tasks meet here or nowhere.

The stole is the three-place cut and the name field sits on the **back yoke**: 450 x 450 mm of
platen at 40 mm type, where a graduate's given name fits and their full patronymic does not. That
is the real shape of §7 item 3's warning, and it is measured through harfbuzz on the seeded Cairo
binary — not estimated from ``len()``, which for Arabic is not even monotonic in printed width.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core.config import settings
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.configurator import DesignFont, StoleBase
from app.models.personalization import PersonalizationSet
from app.models.setting import Setting
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, three_place_style

# The seeded Cairo binary's sha256 (assets/fonts/cairo.woff2) — the validator and the verdicts both
# resolve and hash-verify the real font, so the fit numbers below are the shop's own metrics.
CAIRO_SHA256 = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name

# The back yoke of the three-place style: x 580…1030, y 0…450 (two 250 mm sides + two 40 mm gaps).
_YOKE_LEFT = 600.0

# Names that fit the yoke at 40 mm, and names that do not. Measured, not guessed — see the module
# docstring; the boundary sits a little above twenty characters for this face at this size.
_FITS = ("سارة", "أحمد الفيتوري", "سارة المبروك", "فاطمة الزهراء بن عيسى")
_OVERFLOWS = (
    "عبد الرحمن بن محمد الشريف",
    "عبد الرحمن بن محمد بن عبد الله الطرابلسي",
    "فاطمة الزهراء بنت عبد السلام المبروك الطرابلسية",
)


@dataclass
class SetSeed:
    stole_id: int


async def _seed(db: AsyncSession) -> SetSeed:
    style = three_place_style()
    db.add(style)
    await db.flush()
    fabric = colour("yoke", allowed_methods=["sublimation", "vinyl"])
    db.add(fabric)
    stole = StoleBase(
        colour=fabric,
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=10,
        is_active=True,
    )
    db.add(stole)
    db.add(
        DesignFont(
            family_name="Cairo",
            supports_arabic=True,
            file_path="fonts/cairo.woff2",
            file_sha256=CAIRO_SHA256,
        )
    )
    db.add_all(
        [
            Setting(key="personalization.max_fields", value="5"),
            Setting(key="personalization.max_rows", value="200"),
            Setting(key="personalization.max_cell_length", value="200"),
            # The §5.4 minimum ships at 0 = "the hard tier is off" (Rule 4), which is what makes
            # every overflow below a *shrink warning* rather than a block — phase-6 Q9's first tier.
            Setting(key="configurator.min_text_height_mm", value="0"),
        ]
    )
    await db.flush()
    return SetSeed(stole_id=stole.id)


@pytest.fixture
async def seed(db_session: AsyncSession) -> SetSeed:
    return await _seed(db_session)


def _make_client(db_session: AsyncSession) -> AsyncClient:
    """A fresh ASGI client sharing the test DB session + one fakeredis (distinct guest session)."""
    fake_redis = fake_aioredis.FakeRedis(decode_responses=True)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _override_store() -> AsyncIterator[SessionStore]:
        yield SessionStore(fake_redis)

    async def _override_redis() -> AsyncIterator[object]:
        yield fake_redis

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_session_store] = _override_store
    app.dependency_overrides[get_redis_client] = _override_redis
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async with _make_client(db_session) as ac:
        try:
            yield ac
        finally:
            app.dependency_overrides.clear()


async def _guest(client: AsyncClient) -> dict[str, str]:
    resp = await client.post("/auth/guest")
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


def _field(**over: object) -> dict:
    """A name field on the back yoke: horizontal, 40 mm, right-aligned Arabic."""
    obj: dict = {
        "type": "textbox",
        "text": "اسم الخريج",
        "fontFamily": "Cairo",
        "fontSize": 40,
        "fill": "#ffffff",
        "left": _YOKE_LEFT,
        "top": 200,
        "angle": 0,
        "direction": "rtl",
        "textAlign": "right",
        "width": 200,
        "personalizationField": "name",
    }
    obj.update(over)
    return obj


def _canvas(*objects: dict) -> dict:
    return {"version": "6.9.1", "objects": list(objects or (_field(),))}


async def _master(client: AsyncClient, headers: dict[str, str], seed: SetSeed, **over: object):
    """Create the master design through the real save route (Rule 3 runs on the way in)."""
    resp = await client.post(
        "/designs",
        json={
            "stole_base_id": seed.stole_id,
            "method": "sublimation",
            "canvas_json": over.get("canvas_json", _canvas()),
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _set(client: AsyncClient, headers: dict[str, str], seed: SetSeed) -> dict:
    master = await _master(client, headers, seed)
    resp = await client.post(
        "/personalization-sets", json={"master_design_id": master["id"]}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json() | {"master": master}


def _rows(*names: str) -> list[dict]:
    return [{"values": {"name": name}} for name in names]


def _sixty_names() -> list[str]:
    """Fifty-seven names that fit the yoke and three that do not — the §15 acceptance's table."""
    fitting = [_FITS[index % len(_FITS)] for index in range(57)]
    return fitting + list(_OVERFLOWS)


# --- The acceptance shape ----------------------------------------------------------------------


async def test_sixty_rows_in_sixty_verdicts_out_three_flagged(client, seed):
    """§15: sixty names, sixty verdicts, exactly three flagged — asserted over HTTP."""
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    assert created["fields"] == ["name"]
    assert created["row_count"] == 0
    # The class link is the set's own credential, never the master design's (phase-6 Q11).
    assert created["share_token"] and created["share_token"] != created["master"]["share_token"]

    resp = await client.put(
        f"/personalization-sets/{created['id']}/rows",
        json={"source": "inline", "rows": _rows(*_sixty_names())},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["row_count"] == 60
    assert len(body["rows"]) == 60
    assert body["flagged_count"] == 3
    # A shrink is phase-6 Q9's *first* tier: the representative may accept it, so the order stands.
    assert body["blocks_checkout"] is False

    flagged = [row for row in body["rows"] if row["status"] != "ok"]
    assert [row["values"]["name"] for row in flagged] == list(_OVERFLOWS)
    for row in flagged:
        assert row["status"] == "warning"
        assert [issue["code"] for issue in row["issues"]] == ["personalization.row_text_shrunk"]
        # The size it will actually be pressed at, computed server-side and baked in by T7 (Q10).
        fitted = row["issues"][0]["fitted_size_mm"]
        assert fitted is not None and 0 < fitted < 40
        assert row["fitted_sizes"] == {"0": pytest.approx(fitted)}

    # And the stored table reads back the same way, re-measured rather than remembered.
    again = await client.get(f"/personalization-sets/{created['id']}/rows", headers=headers)
    assert again.status_code == 200, again.text
    assert again.json()["flagged_count"] == 3
    assert [row["row_index"] for row in again.json()["rows"]] == list(range(60))
    assert {row["source"] for row in again.json()["rows"]} == {"inline"}
    assert {row["design_id"] for row in again.json()["rows"]} == {None}  # materialised at checkout


async def test_empty_cell_blocks_checkout(client, seed):
    """An unfilled field prints the *placeholder*, so it is an error, not a warning.

    Decided with the product owner at T3: `substitute` leaves an unfilled object exactly as the
    master drew it, so the garment is pressed reading "اسم الخريج".
    """
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    resp = await client.put(
        f"/personalization-sets/{created['id']}/rows",
        json={"rows": _rows("سارة", "")},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["blocks_checkout"] is True
    assert body["rows"][1]["status"] == "error"
    assert body["rows"][1]["issues"][0]["code"] == "personalization.row_field_empty"


# --- Creating a set ----------------------------------------------------------------------------


async def test_master_with_no_fields_is_refused(client, seed):
    """Nothing to fill in: a roster here would price N identical stoles through the §7 flow."""
    headers = await _guest(client)
    plain = _field()
    del plain["personalizationField"]
    master = await _master(client, headers, seed, canvas_json=_canvas(plain))
    resp = await client.post(
        "/personalization-sets", json={"master_design_id": master["id"]}, headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "personalization.master_has_no_fields"


async def test_unknown_master_is_not_found(client, seed):
    headers = await _guest(client)
    resp = await client.post(
        "/personalization-sets",
        json={"master_design_id": "00000000-0000-0000-0000-000000000000"},
        headers=headers,
    )
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "personalization.set_not_found"


# --- The ownership boundary (§13, anti-enumeration) ---------------------------------------------


async def test_another_session_gets_404_never_403(client, db_session, seed):
    """A foreign master and a foreign set answer exactly as missing ones do."""
    headers = await _guest(client)
    created = await _set(client, headers, seed)

    async with _make_client(db_session) as stranger:
        other = await _guest(stranger)

        from_master = await stranger.post(
            "/personalization-sets",
            json={"master_design_id": created["master"]["id"]},
            headers=other,
        )
        assert from_master.status_code == 404, from_master.text

        read = await stranger.get(f"/personalization-sets/{created['id']}", headers=other)
        assert read.status_code == 404
        assert read.json()["detail"]["code"] == "personalization.set_not_found"

        rows = await stranger.get(f"/personalization-sets/{created['id']}/rows", headers=other)
        assert rows.status_code == 404

        write = await stranger.put(
            f"/personalization-sets/{created['id']}/rows",
            json={"rows": _rows("سارة")},
            headers=other,
        )
        assert write.status_code == 404, write.text


# --- The resume lookup (phase-7 T23) ------------------------------------------------------------
#
# `GET /personalization-sets?master_design_id=…`, and the defect it closes is not visible in the
# roster it returns — it is visible in the *second* roster that used to appear beside it. The editor
# remembered the set it created for as long as the page lived; a reload ended that, and the next
# click created an empty table next to the sixty names, with the class link the graduates hold
# still pointing at the first.


async def test_the_roster_a_reload_forgot_is_found_by_its_master(client, seed):
    """The question the editor now asks before creating: does this master already have a roster?"""
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    filled = await client.put(
        f"/personalization-sets/{created['id']}/rows",
        json={"rows": _rows(*_FITS)},
        headers=headers,
    )
    assert filled.status_code == 200, filled.text

    found = await client.get(
        "/personalization-sets",
        params={"master_design_id": created["master"]["id"]},
        headers=headers,
    )
    assert found.status_code == 200, found.text
    body = found.json()
    assert [row["id"] for row in body] == [created["id"]]
    # The same roster, with the names still in it — and the same class link, which is the half the
    # graduates already hold and the reason a second roster is not an acceptable answer.
    assert body[0]["row_count"] == len(_FITS)
    assert body[0]["share_token"] == created["share_token"]
    assert body[0]["fields"] == ["name"]


async def test_a_master_with_two_rosters_lists_the_original_first(client, db_session, seed):
    """Oldest first: the older roster is the one holding the names and the shared link.

    Duplicates already exist in the wild — the defect made them — so the lookup has to be *decided*
    about which one leads, not merely return both. The two ``created_at`` values are pushed apart
    here because the column defaults to ``func.now()``, the **transaction** clock, and these two
    requests share one transaction.
    """
    headers = await _guest(client)
    first = await _set(client, headers, seed)
    original = await db_session.get(PersonalizationSet, uuid.UUID(first["id"]))
    original.created_at = original.created_at - timedelta(hours=1)
    await db_session.flush()

    duplicate = await client.post(
        "/personalization-sets",
        json={"master_design_id": first["master"]["id"]},
        headers=headers,
    )
    assert duplicate.status_code == 201, duplicate.text

    found = await client.get(
        "/personalization-sets",
        params={"master_design_id": first["master"]["id"]},
        headers=headers,
    )
    assert found.status_code == 200, found.text
    assert [row["id"] for row in found.json()] == [first["id"], duplicate.json()["id"]]


async def test_a_master_with_no_roster_yet_lists_nothing(client, seed):
    """An empty list, not a 404: "no roster yet" is the precondition ``POST`` exists for."""
    headers = await _guest(client)
    master = await _master(client, headers, seed)
    found = await client.get(
        "/personalization-sets", params={"master_design_id": master["id"]}, headers=headers
    )
    assert found.status_code == 200, found.text
    assert found.json() == []


async def test_the_lookup_hides_a_foreign_master_behind_the_same_404(client, db_session, seed):
    """A stranger's master is the generic ``set_not_found``, never an empty list.

    An empty list would answer a question this route must not answer — whether that design id is
    real (§13.1). Unknown and foreign are the same sentence here, exactly as they are on ``POST``.
    """
    headers = await _guest(client)
    created = await _set(client, headers, seed)

    async with _make_client(db_session) as stranger:
        other = await _guest(stranger)
        foreign = await stranger.get(
            "/personalization-sets",
            params={"master_design_id": created["master"]["id"]},
            headers=other,
        )
        assert foreign.status_code == 404, foreign.text
        assert foreign.json()["detail"]["code"] == "personalization.set_not_found"

        unknown = await stranger.get(
            "/personalization-sets",
            params={"master_design_id": "00000000-0000-0000-0000-000000000000"},
            headers=other,
        )
        assert unknown.status_code == 404
        assert unknown.json() == foreign.json()


async def test_the_lookup_refuses_to_list_without_a_master(client, seed):
    """The filter is the route's whole subject — it is a lookup, not a listing of the session."""
    headers = await _guest(client)
    resp = await client.get("/personalization-sets", headers=headers)
    assert resp.status_code == 422, resp.text


# --- The write path's refusals (§13.1: reject, never silently correct) ---------------------------


async def test_row_count_above_the_cap_is_refused(client, db_session, seed):
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    cap = await db_session.get(Setting, "personalization.max_rows")
    cap.value = "3"
    await db_session.flush()

    resp = await client.put(
        f"/personalization-sets/{created['id']}/rows",
        json={"rows": _rows("سارة", "سارة", "سارة", "سارة")},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "personalization.too_many_rows"


async def test_key_the_master_does_not_declare_is_refused(client, seed):
    """Storing it would be data the shop can never print; dropping it would lose it silently."""
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    resp = await client.put(
        f"/personalization-sets/{created['id']}/rows",
        json={"rows": [{"values": {"name": "سارة", "nickname": "سوسو"}}]},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "personalization.unknown_field"


async def test_cell_above_the_length_cap_is_refused(client, db_session, seed):
    """The abuse bound, not a fit rule — and refused rather than truncated onto a stole."""
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    cap = await db_session.get(Setting, "personalization.max_cell_length")
    cap.value = "20"
    await db_session.flush()

    resp = await client.put(
        f"/personalization-sets/{created['id']}/rows",
        json={"rows": _rows("س" * 21)},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "personalization.cell_too_long"


async def test_a_declared_field_the_row_omits_is_stored_empty(client, seed):
    """Rectangular in, rectangular out — the missing value surfaces as that row's verdict."""
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    resp = await client.put(
        f"/personalization-sets/{created['id']}/rows", json={"rows": [{}]}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["rows"][0]["values"] == {"name": ""}


async def test_replacing_rows_replaces_the_table_and_never_the_master(client, seed):
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    before = created["master"]["canvas_json"]

    first = await client.put(
        f"/personalization-sets/{created['id']}/rows",
        json={"rows": _rows("سارة", "أحمد الفيتوري", "سارة المبروك")},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["row_count"] == 3

    # Read the table before replacing it: the rows are now in the session's identity map, which is
    # where a bulk delete that did not synchronise would leave stale objects behind.
    assert (
        await client.get(f"/personalization-sets/{created['id']}/rows", headers=headers)
    ).json()["row_count"] == 3

    second = await client.put(
        f"/personalization-sets/{created['id']}/rows",
        json={"source": "import", "rows": _rows("سارة المبروك")},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    assert second.json()["row_count"] == 1
    assert [row["row_index"] for row in second.json()["rows"]] == [0]
    assert second.json()["rows"][0]["source"] == "import"

    # The set's size follows its table, and the master is untouched by any of it.
    meta = await client.get(f"/personalization-sets/{created['id']}", headers=headers)
    assert meta.json()["row_count"] == 1
    master = await client.get(f"/designs/{created['master']['id']}", headers=headers)
    assert master.json()["canvas_json"] == before


# --- §13.4 rate limiting ------------------------------------------------------------------------


async def test_rows_endpoint_is_rate_limited(client, seed, monkeypatch):
    """A verdict pass shapes the whole table, so the read is limited like a write.

    One budget covers the whole router, which is why the ``POST`` that opened the set counts
    against it: what is being bounded is the shaping work an IP can ask for, not any one route.
    """
    headers = await _guest(client)
    monkeypatch.setattr(settings, "personalization_rate_limit_max", 3)
    created = await _set(client, headers, seed)  # the create is the first of the three

    url = f"/personalization-sets/{created['id']}/rows"
    assert (await client.get(url, headers=headers)).status_code == 200
    assert (await client.get(url, headers=headers)).status_code == 200
    resp = await client.get(url, headers=headers)
    assert resp.status_code == 429, resp.text
    assert resp.json()["detail"]["code"] == "personalization.rate_limited"


# --- Import: reviewed, never silently committed (§7 item 2, phase-6 Q16) ------------------------


def _csv_from_excel(*names: str) -> bytes:
    """What Excel on an Arabic Windows exports: a UTF-8 BOM and CRLF line endings."""
    body = "name\r\n" + "".join(f"{name}\r\n" for name in names)
    return b"\xef\xbb\xbf" + body.encode("utf-8")


async def test_import_returns_measured_rows_and_commits_nothing(client, seed):
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    await client.put(
        f"/personalization-sets/{created['id']}/rows",
        json={"rows": _rows("سارة")},
        headers=headers,
    )

    upload = await client.post(
        f"/personalization-sets/{created['id']}/import",
        files={"file": ("names.csv", _csv_from_excel(*_FITS, _OVERFLOWS[0]), "text/csv")},
        headers=headers,
    )
    assert upload.status_code == 200, upload.text
    preview = upload.json()
    assert preview["source_format"] == "csv"
    assert preview["row_count"] == len(_FITS) + 1
    # No BOM glyph leaked onto the header, so the column resolved and the first name is a name.
    assert preview["rows"][0]["values"] == {"name": _FITS[0]}
    # The review carries the warnings, which is the entire reason it is a review.
    assert preview["flagged_count"] == 1
    assert preview["rows"][-1]["issues"][0]["code"] == "personalization.row_text_shrunk"
    # A preview row is not a stored row: it has no source and no place in the table yet.
    assert preview["rows"][0]["source"] is None

    stored = await client.get(f"/personalization-sets/{created['id']}/rows", headers=headers)
    assert stored.json()["row_count"] == 1
    assert stored.json()["rows"][0]["values"] == {"name": "سارة"}


async def test_import_column_the_master_does_not_declare_is_refused(client, seed):
    """A header is matched to a field key, never guessed at (T4) — and the refusal names it."""
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    resp = await client.post(
        f"/personalization-sets/{created['id']}/import",
        files={"file": ("names.csv", "الاسم\r\nسارة\r\n".encode(), "text/csv")},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "personalization.import_unknown_column"
    assert detail["column"] == "الاسم"
    assert detail["row"] == 1


async def test_import_decides_the_format_by_content_not_by_name(client, seed):
    """A ``.csv`` whose bytes are a ZIP is never mis-parsed as text (§13.6)."""
    headers = await _guest(client)
    created = await _set(client, headers, seed)
    resp = await client.post(
        f"/personalization-sets/{created['id']}/import",
        files={"file": ("names.csv", b"PK\x03\x04 not really a workbook", "text/csv")},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "personalization.import_not_tabular"
