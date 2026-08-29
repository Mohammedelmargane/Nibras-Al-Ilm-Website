"""Configurator inventory read API over the ASGI transport (SPEC §5.1, §5.7, §12, §15).

These hit the real public router against the throwaway ``nibras_test`` database (rolled back
per test). They cover the §5.1 rule-engine read surface: active stoles carry their
``allowed_methods`` (a dark stole excludes sublimation), the vinyl grid exposes stock so an
out-of-stock colour is distinguishable, fonts filter by ``supports_arabic`` (§5.7), bilingual
names fall back rather than 500-ing (§12), money rides an echoed ``currency`` — and a stole row
inserted directly appears in the API with no code change (the §15 data-driven claim).

The **template** list (§5.7, T11) is held to a stricter rule than the others: every card must be a
template a customer can actually load, so a template whose stole was retired — or whose method the
fabric no longer allows — is not listed at all.
"""

from __future__ import annotations

import pytest
from app.models.configurator import (
    ClipArt,
    DesignFont,
    PrintMethod,
    StoleBase,
    StoleStyle,
    VinylColor,
    VinylFinish,
)
from app.models.setting import Setting
from app.models.template import DesignTemplate
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, uniform_style

pytestmark = pytest.mark.db


async def _style(db: AsyncSession, code: str = "TWO", **kwargs) -> StoleStyle:
    """Get-or-create a style by code, so a test can offer one colour in two cuts."""
    style = await db.scalar(select(StoleStyle).where(StoleStyle.code == code))
    if style is None:
        style = uniform_style(code, panel_count=2, **kwargs)
        db.add(style)
        await db.flush()
    return style


async def _seed_stole(
    db: AsyncSession,
    *,
    name_en: str = "Stole",
    hex_: str = "#111111",
    allowed_methods: list[str] | None = None,
    style: StoleStyle | None = None,
    colour_active: bool = True,
    **kwargs,
) -> StoleBase:
    """One cell of the style x colour matrix, creating the colour it needs."""
    fabric = colour(name_en, hex_=hex_, allowed_methods=allowed_methods, is_active=colour_active)
    db.add(fabric)
    await db.flush()
    defaults = {"base_price": 120_000, "stock_qty": 10, "is_active": True}
    stole = StoleBase(
        stole_colour_id=fabric.id,
        stole_style_id=(style or await _style(db)).id,
        **{**defaults, **kwargs},
    )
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


async def _seed_clip_art(db: AsyncSession, **kwargs) -> ClipArt:
    defaults = {
        "name_ar": "قبعة التخرج",
        "name_en": "Mortarboard",
        "svg_path": "M0 0 L100 0 L100 60 L0 60 Z",
        "category": "graduation",
        "view_width_mm": 100,
        "view_height_mm": 60,
        "content_sha256": "0" * 64,
        "is_active": True,
    }
    mark = ClipArt(**{**defaults, **kwargs})
    db.add(mark)
    await db.flush()
    return mark


async def test_clip_art_search_matches_arabic_and_english_names(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    # §12: an Arabic search term must find a mark whose name_ar matches, not only name_en.
    await _seed_clip_art(db_session, name_ar="نجمة", name_en="Star", category="shapes")
    await _seed_clip_art(db_session, name_ar="شرابة", name_en="Tassel", category="graduation")

    resp = await auth_client.get("/configurator/clip-art", params={"locale": "ar", "q": "نجمة"})
    assert resp.status_code == 200
    body = resp.json()
    assert [m["name"] for m in body["items"]] == ["نجمة"]  # locale-resolved to Arabic
    assert body["total"] == 1
    assert body["items"][0]["svg_path"] == "M0 0 L100 0 L100 60 L0 60 Z"
    assert body["items"][0]["view_width_mm"] == 100

    # The English name of the same mark is searchable too (bilingual OR).
    en = await auth_client.get("/configurator/clip-art", params={"locale": "en", "q": "Star"})
    assert [m["name"] for m in en.json()["items"]] == ["Star"]


async def test_clip_art_category_filter_and_categories_chip_list(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    await _seed_clip_art(db_session, name_en="Star", category="shapes")
    await _seed_clip_art(db_session, name_en="Mortarboard", category="graduation")
    await _seed_clip_art(db_session, name_en="Tassel", category="graduation")
    await _seed_clip_art(db_session, name_en="Hidden", category="retired", is_active=False)

    resp = await auth_client.get(
        "/configurator/clip-art", params={"locale": "en", "category": "graduation"}
    )
    body = resp.json()
    assert {m["name"] for m in body["items"]} == {"Mortarboard", "Tassel"}
    assert body["total"] == 2
    # categories is the *unfiltered* distinct active set (stable chips) — no inactive "retired".
    assert body["categories"] == ["graduation", "shapes"]


async def test_clip_art_pagination(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    for i in range(5):
        await _seed_clip_art(db_session, name_en=f"Mark {i}", category="graduation")

    page = await auth_client.get(
        "/configurator/clip-art", params={"locale": "en", "limit": 2, "offset": 2}
    )
    body = page.json()
    assert body["total"] == 5  # full match count, not the page size
    assert len(body["items"]) == 2
    assert [m["name"] for m in body["items"]] == ["Mark 2", "Mark 3"]  # ordered, offset applied


async def test_clip_art_excludes_inactive_and_defaults_to_arabic(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    await _seed_clip_art(db_session, name_ar="نجمة", name_en="Star")
    await _seed_clip_art(db_session, name_en="Retired", is_active=False)

    resp = await auth_client.get("/configurator/clip-art")  # no locale param
    body = resp.json()
    assert body["locale"] == "ar"
    assert [m["name"] for m in body["items"]] == ["نجمة"]  # inactive excluded, ar resolved


async def test_clip_art_name_falls_back_when_translation_missing(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    await _seed_clip_art(db_session, name_ar="", name_en="Only English")

    resp = await auth_client.get("/configurator/clip-art", params={"locale": "ar"})
    assert resp.json()["items"][0]["name"] == "Only English"  # §12 fallback


async def test_stoles_list_active_with_allowed_methods(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    # A dark colour that excludes sublimation (the §5.1 rule-engine scenario), a light one, and an
    # inactive offering that must not surface.
    await _seed_stole(
        db_session, name_en="Black", hex_="#111111", allowed_methods=["vinyl"], base_price=120_000
    )
    await _seed_stole(
        db_session, name_en="White", hex_="#FFFFFF", allowed_methods=["sublimation", "vinyl"]
    )
    await _seed_stole(db_session, name_en="Hidden", is_active=False)

    resp = await auth_client.get("/configurator/stoles", params={"locale": "en"})
    assert resp.status_code == 200
    body = resp.json()

    # Two dimensions plus the matrix: the picker renders styles and colours, not twelve swatches.
    names = {c["name"] for c in body["colours"]}
    assert names == {"Black", "White"}  # the inactive offering's colour is not listed either
    black = next(c for c in body["colours"] if c["name"] == "Black")
    # The data-driven rule input: sublimation is absent from a dark fabric (§5.1).
    assert black["allowed_methods"] == ["vinyl"]

    # The geometry travels on the style — dimensions and how text behaves on each panel — so the
    # editor needs no second call to lay the canvas out.
    style = next(s for s in body["styles"] if s["code"] == "TWO")
    assert [p["role"] for p in style["panels"]] == ["LEFT", "RIGHT"]
    assert style["panels"][0]["print_area_width_mm"] == 250

    # Every listed pair resolves to a real style and colour, and carries the price of that pair.
    assert len(body["stoles"]) == 2
    for pair in body["stoles"]:
        assert pair["style_id"] == style["id"]
        assert pair["colour_id"] in {c["id"] for c in body["colours"]}
        assert pair["base_price"] == 120_000
    # Currency is echoed from the currency.* Settings (or the config fallback under test).
    assert set(body["currency"]) == {"code", "minor_unit_scale"}
    assert body["locale"] == "en"


async def test_one_colour_offered_in_two_cuts_is_two_pairs_and_one_swatch(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """The point of the split: three cuts in four colours is 3 + 4 choices, not twelve swatches."""
    standard = await _style(db_session, "STD")
    band = await _style(db_session, "BAND")
    fabric = colour("Navy", hex_="#1b2a4a")
    db_session.add(fabric)
    await db_session.flush()
    db_session.add_all(
        [
            StoleBase(
                stole_colour_id=fabric.id,
                stole_style_id=standard.id,
                base_price=120_000,
                stock_qty=5,
                is_active=True,
            ),
            StoleBase(
                stole_colour_id=fabric.id,
                stole_style_id=band.id,
                base_price=100_000,
                stock_qty=5,
                is_active=True,
            ),
        ]
    )
    await db_session.flush()

    body = (await auth_client.get("/configurator/stoles", params={"locale": "en"})).json()

    assert [c["name"] for c in body["colours"]] == ["Navy"]
    assert {s["code"] for s in body["styles"]} == {"STD", "BAND"}
    # Price rides the pair, so the same fabric costs differently depending on the cut.
    assert sorted(pair["base_price"] for pair in body["stoles"]) == [100_000, 120_000]


async def test_a_pair_the_shop_does_not_sell_is_simply_absent(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """Availability is the presence of a row — there is no flag to get out of step with (step 4)."""
    standard = await _style(db_session, "STD")
    await _style(db_session, "BAND")
    await _seed_stole(db_session, name_en="Maroon", hex_="#7B1E3B", style=standard)

    body = (await auth_client.get("/configurator/stoles", params={"locale": "en"})).json()

    maroon = next(c for c in body["colours"] if c["name"] == "Maroon")
    offered = {(p["colour_id"], p["style_id"]) for p in body["stoles"]}
    assert (maroon["id"], standard.id) in offered
    # BAND has no offering at all, so it is not even listed as a style that leads nowhere.
    assert {s["code"] for s in body["styles"]} == {"STD"}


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
    fabric = colour("Only English")
    fabric.name_ar = ""
    db_session.add(fabric)
    await db_session.flush()
    db_session.add(
        StoleBase(
            stole_colour_id=fabric.id,
            stole_style_id=(await _style(db_session)).id,
            base_price=120_000,
            stock_qty=1,
            is_active=True,
        )
    )
    await db_session.flush()

    resp = await auth_client.get("/configurator/stoles", params={"locale": "ar"})
    assert resp.status_code == 200
    assert resp.json()["colours"][0]["name"] == "Only English"


async def test_default_locale_is_arabic(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    fabric = colour("Black")
    fabric.name_ar = "أسود"
    db_session.add(fabric)
    await db_session.flush()
    db_session.add(
        StoleBase(
            stole_colour_id=fabric.id,
            stole_style_id=(await _style(db_session)).id,
            base_price=120_000,
            stock_qty=1,
            is_active=True,
        )
    )
    await db_session.flush()

    resp = await auth_client.get("/configurator/stoles")  # no locale param
    assert resp.status_code == 200
    assert resp.json()["locale"] == "ar"
    assert resp.json()["colours"][0]["name"] == "أسود"


async def test_new_stole_row_appears_without_code_change(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    # The §15 claim: adding a stole colour to the DB changes the API (and so the UI) with no code.
    before = await auth_client.get("/configurator/stoles", params={"locale": "en"})
    assert before.json()["stoles"] == [] and before.json()["colours"] == []

    await _seed_stole(db_session, name_en="Emerald", hex_="#0B6E4F")

    after = await auth_client.get("/configurator/stoles", params={"locale": "en"})
    assert [c["name"] for c in after.json()["colours"]] == ["Emerald"]


# --- Templates (§5.7) -------------------------------------------------------


async def _seed_template(
    db: AsyncSession,
    stole: StoleBase,
    *,
    name_en: str = "Classic",
    name_ar: str = "كلاسيكي",
    method: PrintMethod = PrintMethod.sublimation,
    category: str = "graduation",
    sort_order: int = 0,
    is_active: bool = True,
) -> DesignTemplate:
    """A template row inserted directly — the read layer's job is to decide whether to offer it."""
    template = DesignTemplate(
        name_ar=name_ar,
        name_en=name_en,
        stole_base_id=stole.id,
        method=method,
        canvas_json={"objects": []},
        thumbnail_url=None,
        category=category,
        sort_order=sort_order,
        is_active=is_active,
    )
    db.add(template)
    await db.flush()
    return template


async def test_templates_are_locale_resolved_and_sorted(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    stole = await _seed_stole(db_session, name_en="White", allowed_methods=["sublimation"])
    await _seed_template(db_session, stole, name_en="Second", name_ar="الثاني", sort_order=1)
    await _seed_template(db_session, stole, name_en="First", name_ar="الأول", sort_order=0)

    arabic = await auth_client.get("/configurator/templates?locale=ar")
    assert arabic.status_code == 200, arabic.text
    body = arabic.json()
    # The shop's own order, not insertion order.
    assert [item["name"] for item in body["items"]] == ["الأول", "الثاني"]
    assert body["locale"] == "ar"
    assert body["items"][0]["stole_base_id"] == stole.id
    assert body["items"][0]["method"] == "sublimation"

    english = await auth_client.get("/configurator/templates?locale=en")
    assert [item["name"] for item in english.json()["items"]] == ["First", "Second"]


async def test_template_is_not_offered_when_its_stole_is_deactivated(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """The §11 acceptance case: retiring the stole retires every template built on it.

    Nothing edits the template — the offer disappears because the thing it is built on is gone,
    which is the only honest answer while the row still has to exist for the admin.
    """
    stole = await _seed_stole(db_session, name_en="Retiring", allowed_methods=["sublimation"])
    await _seed_template(db_session, stole)
    assert len((await auth_client.get("/configurator/templates?locale=en")).json()["items"]) == 1

    stole.is_active = False
    await db_session.flush()

    body = (await auth_client.get("/configurator/templates?locale=en")).json()
    assert body["items"] == [] and body["categories"] == []


async def test_template_is_not_offered_when_its_method_is_no_longer_allowed(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """Rule 4: the §5.1 gate is a row, so a fabric that stops taking sublimation retires the
    sublimation templates on it — with nobody editing a template."""
    stole = await _seed_stole(
        db_session, name_en="Turning Dark", allowed_methods=["sublimation", "vinyl"]
    )
    await _seed_template(db_session, stole, method=PrintMethod.sublimation)
    await _seed_template(db_session, stole, name_en="Cut", name_ar="قص", method=PrintMethod.vinyl)
    assert len((await auth_client.get("/configurator/templates?locale=en")).json()["items"]) == 2

    stole.colour.allowed_methods = ["vinyl"]
    await db_session.flush()

    items = (await auth_client.get("/configurator/templates?locale=en")).json()["items"]
    assert [item["name"] for item in items] == ["Cut"]


async def test_templates_filter_by_category_but_chips_stay_stable(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    """``categories`` covers the whole offerable set, so no chip ever leads to an empty grid."""
    stole = await _seed_stole(db_session, name_en="Ivory", allowed_methods=["sublimation"])
    await _seed_template(db_session, stole, name_en="Grad", category="graduation")
    await _seed_template(db_session, stole, name_en="Plain", name_ar="بسيط", category="simple")

    filtered = await auth_client.get("/configurator/templates?locale=en&category=simple")
    body = filtered.json()
    assert [item["name"] for item in body["items"]] == ["Plain"]
    assert body["categories"] == ["graduation", "simple"]


async def test_inactive_template_is_not_offered(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    stole = await _seed_stole(db_session, name_en="Cream", allowed_methods=["sublimation"])
    await _seed_template(db_session, stole, is_active=False)
    assert (await auth_client.get("/configurator/templates?locale=en")).json()["items"] == []
