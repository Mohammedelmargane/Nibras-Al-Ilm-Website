"""Guided orders — a stole ordered by answering questions (SPEC §5 extension, T43).

``POST /designs/from-brief`` is the stepped alternative to the configurator: the customer says what
goes on each side and the server lays it out. **The test that matters most is that what comes back
is an ordinary design** — validated by the shared Rule-3 validator, priced by §4, proofed by §8 —
because that is the whole reason this flow reuses the design path instead of adding a second kind
of order line.

The fixture is ``test_designs``' own shop, re-exported rather than re-seeded: the same stole, the
same seeded Cairo binary and the same vinyl palette a drawn design is tested against, so a brief
cannot quietly be validated against a friendlier one.
"""

from __future__ import annotations

import pytest
from app.models.design import Design
from app.services import guided, personalization
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import SECOND_PANEL_LEFT_MM, SIDE_W_MM
from tests.test_designs import DesignSeed, _guest, _seed
from tests.test_designs import design_client as _design_client

pytestmark = pytest.mark.db

design_client = _design_client


@pytest.fixture
async def seed(db_session: AsyncSession) -> DesignSeed:
    return await _seed(db_session)


def _side(
    panel_index: int,
    text: str = "خريج 2026",
    *,
    fill: str = "#FFFFFF",
    font_family: str = "Cairo",
    personalise: bool = False,
) -> dict:
    return {
        "panel_index": panel_index,
        "text": text,
        "font_family": font_family,
        "fill": fill,
        "personalise": personalise,
    }


def _brief(seed: DesignSeed, *, sides: list[dict], method: str = "vinyl", **extra) -> dict:
    return {
        "stole_base_id": seed.normal_stole_id,
        "method": method,
        "sides": sides,
        **extra,
    }


async def test_a_brief_becomes_a_design_with_one_text_object_per_side(design_client, seed):
    headers = await _guest(design_client)
    resp = await design_client.post(
        "/designs/from-brief",
        json=_brief(seed, sides=[_side(0, "خريج 2026"), _side(1, "Class of 2026")]),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    objects = resp.json()["canvas_json"]["objects"]
    assert [obj["text"] for obj in objects] == ["خريج 2026", "Class of 2026"]
    # A side strip runs its text along its length — the editor's own default for this panel.
    assert [obj["angle"] for obj in objects] == [90.0, 90.0]
    # Each side's text is laid out on *its* panel, not both on the first.
    assert 0 <= objects[0]["left"] <= SIDE_W_MM
    assert SECOND_PANEL_LEFT_MM <= objects[1]["left"] <= SECOND_PANEL_LEFT_MM + SIDE_W_MM


async def test_the_result_is_validated_exactly_like_a_drawn_design(design_client, seed):
    """A brief is not a way around Rule 3: the dark stole allows vinyl only."""
    headers = await _guest(design_client)
    body = _brief(seed, sides=[_side(0)], method="sublimation")
    body["stole_base_id"] = seed.dark_stole_id

    resp = await design_client.post("/designs/from-brief", json=body, headers=headers)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "design.method_not_allowed"


async def test_a_line_too_long_for_the_panel_is_shrunk_rather_than_refused(design_client, seed):
    """The customer typed a long name; the shop does not want a refusal, it wants smaller text."""
    headers = await _guest(design_client)
    long_name = "عبد الرحمن محمد المبروك الفيتوري الترهوني الزوي بن سعيد المصراتي الشريف"

    resp = await design_client.post(
        "/designs/from-brief",
        json=_brief(seed, sides=[_side(0, long_name)]),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    obj = resp.json()["canvas_json"]["objects"][0]
    # Shrunk from the editor's starting size — and small enough that the design passed its own
    # bounds check, which the 201 above is the proof of.
    assert obj["fontSize"] < guided.DEFAULT_FONT_SIZE_MM


async def test_a_short_line_keeps_the_editors_starting_size(design_client, seed):
    """Auto-shrink, never grow (phase-6 Q10): a short word is not blown up to fill 1.6 m."""
    headers = await _guest(design_client)
    resp = await design_client.post(
        "/designs/from-brief", json=_brief(seed, sides=[_side(0, "خريج")]), headers=headers
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["canvas_json"]["objects"][0]["fontSize"] == guided.DEFAULT_FONT_SIZE_MM


async def test_the_name_side_is_marked_as_a_class_list_field(design_client, seed, db_session):
    """ "A name per graduate" is §7's field — marked here so the existing class list can fill it."""
    headers = await _guest(design_client)
    resp = await design_client.post(
        "/designs/from-brief",
        json=_brief(seed, sides=[_side(0, "اسم الخريج", personalise=True), _side(1, "2026")]),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    canvas = resp.json()["canvas_json"]
    assert canvas["objects"][0]["personalizationField"] == guided.NAME_FIELD_KEY
    assert "personalizationField" not in canvas["objects"][1]
    # The class roster reads its fields off the master's canvas, so this is what opens one.
    assert personalization.fields_in(canvas) == [guided.NAME_FIELD_KEY]


async def test_only_one_side_may_carry_the_graduates_name(design_client, seed):
    headers = await _guest(design_client)
    resp = await design_client.post(
        "/designs/from-brief",
        json=_brief(seed, sides=[_side(0, personalise=True), _side(1, "Name", personalise=True)]),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == guided.TOO_MANY_NAME_FIELDS


async def test_a_side_this_stole_does_not_have_is_refused(design_client, seed):
    headers = await _guest(design_client)
    resp = await design_client.post(
        "/designs/from-brief", json=_brief(seed, sides=[_side(5)]), headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == guided.PANEL_NOT_FOUND


async def test_a_font_the_shop_does_not_have_is_refused_before_anything_is_measured(
    design_client, seed
):
    headers = await _guest(design_client)
    resp = await design_client.post(
        "/designs/from-brief",
        json=_brief(seed, sides=[_side(0, font_family="No Such Font")]),
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == guided.FONT_UNAVAILABLE


async def test_the_customers_own_words_are_kept_beside_the_design(design_client, seed, db_session):
    """Staff adjust the artwork afterwards; what was *asked for* has to survive that."""
    headers = await _guest(design_client)
    resp = await design_client.post(
        "/designs/from-brief",
        json=_brief(
            seed,
            sides=[_side(0, "خريج 2026")],
            note="ضعوا شعار الجامعة فوق الاسم",
        ),
        headers=headers,
    )
    assert resp.status_code == 201, resp.text

    design = await db_session.scalar(select(Design).where(Design.id == resp.json()["id"]))
    assert design.brief["note"] == "ضعوا شعار الجامعة فوق الاسم"
    assert design.brief["sides"] == [
        {
            "panel_index": 0,
            "text": "خريج 2026",
            "font_family": "Cairo",
            "fill": "#FFFFFF",
            "personalise": False,
        }
    ]
