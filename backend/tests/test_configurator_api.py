"""Configurator inventory read API over the ASGI transport (SPEC §5.1, §5.7, §12, §15).

These hit the real public router against the throwaway ``nibras_test`` database (rolled back
per test). They cover the §5.1 rule-engine read surface: active stoles carry their
``allowed_methods`` (a dark stole excludes sublimation), the vinyl grid exposes stock so an
out-of-stock colour is distinguishable, fonts filter by ``supports_arabic`` (§5.7), bilingual
names fall back rather than 500-ing (§12), money rides an echoed ``currency`` — and a stole row
inserted directly appears in the API with no code change (the §15 data-driven claim).
"""

from __future__ import annotations

import pytest
from app.models.configurator import DesignFont, StoleBase, VinylColor, VinylFinish
from app.models.setting import Setting
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db


async def _seed_stole(db: AsyncSession, **kwargs) -> StoleBase:
    defaults = {
        "name_ar": "وشاح",
        "name_en": "Stole",
        "hex": "#111111",
        "fabric_type": "polyester",
        "allowed_methods": ["sublimation", "vinyl"],
        "print_area_width_mm": 250,
        "print_area_height_mm": 1600,
        "base_price": 120_000,
        "stock_qty": 10,
        "is_active": True,
    }
    stole = StoleBase(**{**defaults, **kwargs})
    db.add(stole)
    await db.flush()
    return stole


async def _seed_vinyl(db: AsyncSession, **kwargs) -> VinylColor:
    defaults = {
        "name_ar": "لون",
        "name_en": "Colour",
        "hex": "#FFFFFF",
        "finish": VinylFinish.standard,
        "price_per_press": 5_000,
        "stock_length_mm": 25_000,
        "is_active": True,
    }
    vinyl = VinylColor(**{**defaults, **kwargs})
    db.add(vinyl)
    await db.flush()
    return vinyl


async def _seed_font(db: AsyncSession, **kwargs) -> DesignFont:
    defaults = {
        "family_name": "Cairo",
        "supports_arabic": True,
        "file_path": "/media/fonts/cairo.woff2",
        "google_font_name": "Cairo",
        "is_active": True,
    }
    font = DesignFont(**{**defaults, **kwargs})
    db.add(font)
    await db.flush()
    return font


async def test_stoles_list_active_with_allowed_methods(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    # A dark stole that excludes sublimation (the §5.1 rule-engine scenario), a light one, and
    # an inactive one that must not surface.
    await _seed_stole(
        db_session, name_en="Black", hex="#111111", allowed_methods=["vinyl"], base_price=120_000
    )
    await _seed_stole(
        db_session, name_en="White", hex="#FFFFFF", allowed_methods=["sublimation", "vinyl"]
    )
    await _seed_stole(db_session, name_en="Hidden", is_active=False)

    resp = await auth_client.get("/configurator/stoles", params={"locale": "en"})
    assert resp.status_code == 200
    body = resp.json()

    names = {s["name"] for s in body["stoles"]}
    assert names == {"Black", "White"}  # inactive excluded
    black = next(s for s in body["stoles"] if s["name"] == "Black")
    # The data-driven rule input: sublimation is absent from a dark stole (§5.1).
    assert "sublimation" not in black["allowed_methods"]
    assert black["allowed_methods"] == ["vinyl"]
    assert black["print_area_width_mm"] == 250 and black["print_area_height_mm"] == 1600
    assert black["base_price"] == 120_000  # integer dirham, passed straight through (Rule 2)
    # Currency is echoed from the currency.* Settings (or the config fallback under test).
    assert set(body["currency"]) == {"code", "minor_unit_scale"}
    assert body["locale"] == "en"


async def _seed_setting(db: AsyncSession, key: str, value: str) -> None:
    db.add(Setting(key=key, value=value))
    await db.flush()


async def test_config_exposes_cap_and_locale_resolved_reasons(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    # The §5.1 config the UI can't derive from a stole row: the vinyl cap (Q8) + per-method
    # disabled-reason tooltips (Q9), all Rule-4 Setting rows. Only the Arabic sublimation reason and
    # the English vinyl reason are seeded, to prove the §12 bilingual fallback.
    await _seed_setting(db_session, "configurator.max_vinyl_colors", "4")
    await _seed_setting(
        db_session,
        "configurator.method_disabled_reason.sublimation.ar",
        "التسامي لا يعمل على الأقمشة الداكنة",
    )
    await _seed_setting(
        db_session,
        "configurator.method_disabled_reason.sublimation.en",
        "Sublimation does not work on dark fabrics",
    )
    await _seed_setting(
        db_session, "configurator.method_disabled_reason.vinyl.en", "Vinyl is not available"
    )

    resp = await auth_client.get("/configurator/config", params={"locale": "en"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["max_vinyl_colors"] == 4  # the shared cap the T5 validator also reads (Rule 4)
    reasons = body["method_disabled_reasons"]
    assert reasons["sublimation"] == "Sublimation does not work on dark fabrics"
    assert reasons["vinyl"] == "Vinyl is not available"
    assert body["locale"] == "en"

    # Arabic resolves the .ar sublimation row; vinyl has no .ar row, so it falls back to en (§12).
    resp_ar = await auth_client.get("/configurator/config", params={"locale": "ar"})
    reasons_ar = resp_ar.json()["method_disabled_reasons"]
    assert reasons_ar["sublimation"] == "التسامي لا يعمل على الأقمشة الداكنة"
    assert reasons_ar["vinyl"] == "Vinyl is not available"  # en fallback


async def test_vinyl_colors_expose_stock_for_greying(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    await _seed_vinyl(db_session, name_en="Gold", stock_length_mm=12_000)
    await _seed_vinyl(db_session, name_en="Silver", stock_length_mm=0)  # out of stock
    await _seed_vinyl(db_session, name_en="Hidden", is_active=False)

    resp = await auth_client.get("/configurator/vinyl-colors", params={"locale": "en"})
    assert resp.status_code == 200
    body = resp.json()

    by_name = {c["name"]: c for c in body["colors"]}
    assert set(by_name) == {"Gold", "Silver"}  # inactive excluded
    # Integer mm passed straight through; the out-of-stock swatch is 0, the in-stock one > 0.
    assert by_name["Silver"]["stock_length_mm"] == 0
    assert by_name["Gold"]["stock_length_mm"] == 12_000
    assert by_name["Gold"]["price_per_press"] == 5_000
    assert set(body["currency"]) == {"code", "minor_unit_scale"}


async def test_fonts_filter_by_supports_arabic(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    await _seed_font(db_session, family_name="Cairo", supports_arabic=True)
    await _seed_font(db_session, family_name="Roboto", supports_arabic=False)
    await _seed_font(db_session, family_name="Hidden", supports_arabic=True, is_active=False)

    all_resp = await auth_client.get("/configurator/fonts")
    assert {f["family_name"] for f in all_resp.json()} == {"Cairo", "Roboto"}  # inactive excluded

    arabic = await auth_client.get("/configurator/fonts", params={"supports_arabic": "true"})
    assert [f["family_name"] for f in arabic.json()] == ["Cairo"]
    assert arabic.json()[0]["supports_arabic"] is True

    latin = await auth_client.get("/configurator/fonts", params={"supports_arabic": "false"})
    assert [f["family_name"] for f in latin.json()] == ["Roboto"]


async def test_stole_name_falls_back_when_translation_missing(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    # An empty ``name_ar`` → an ``ar`` request falls back to ``name_en`` rather than blanking (§12).
    await _seed_stole(db_session, name_ar="", name_en="Only English")

    resp = await auth_client.get("/configurator/stoles", params={"locale": "ar"})
    assert resp.status_code == 200
    assert resp.json()["stoles"][0]["name"] == "Only English"


async def test_default_locale_is_arabic(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    await _seed_stole(db_session, name_ar="أسود", name_en="Black")

    resp = await auth_client.get("/configurator/stoles")  # no locale param
    assert resp.status_code == 200
    assert resp.json()["locale"] == "ar"
    assert resp.json()["stoles"][0]["name"] == "أسود"


async def test_new_stole_row_appears_without_code_change(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    # The §15 claim: adding a stole colour to the DB changes the API (and so the UI) with no code.
    before = await auth_client.get("/configurator/stoles", params={"locale": "en"})
    assert before.json()["stoles"] == []

    await _seed_stole(db_session, name_en="Emerald", hex="#0B6E4F")

    after = await auth_client.get("/configurator/stoles", params={"locale": "en"})
    assert [s["name"] for s in after.json()["stoles"]] == ["Emerald"]
