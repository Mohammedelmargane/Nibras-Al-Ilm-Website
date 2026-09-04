"""The §7 class link — self-service name entry from a session that owns nothing (Phase-6 T9).

The representative shares one URL and each graduate types their own name into it. That URL is the
widest untrusted input surface in the project: **unauthenticated, unauthored, freely forwardable**,
and the text it accepts is pressed onto a garment. So this suite is mostly about what the two
routes *refuse* and *withhold*, and every claim is made at the HTTP boundary where the classmate
actually stands.

Two clients over one app and one fakeredis: ``rep`` holds a guest session and owns the roster,
``visitor`` has **never called** ``/auth/guest`` and carries no cookie and no CSRF token. Sharing
one Redis is deliberate — both look like the same client IP under ASGI transport, which is what
lets the two rate-limit buckets be shown to be genuinely separate rather than merely differently
named.

The geometry is ``tests/personalization_factory``'s three-place cut with the name on the back yoke,
so every fit number here is the same harfbuzz measurement the T5 and T7 suites assert against
rather than a number typed into a second fixture.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core.config import settings
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.configurator import StoleBase
from app.models.personalization import PersonalizationSet
from app.models.setting import Setting
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.personalization_factory import (
    FITS,
    OVERFLOWS,
    cairo_font,
    canvas,
    create_master,
    create_set,
    name_field,
    personalization_settings,
    put_rows,
)
from tests.stole_factory import colour, three_place_style

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name

# The whole public contract, keyed. Asserted as an exact set rather than field-by-field, because
# what makes these two responses safe is everything they do **not** carry (phase-6 Q12) — a
# field-by-field check would pass happily the day someone adds `row_count` back.
_LINK_KEYS = {"fields", "stole_name_ar", "stole_name_en", "thumbnail_url", "entries_open"}
_ENTRY_KEYS = {"values", "status", "blocks_checkout", "issues", "fitted_sizes", "fitted_widths"}


@dataclass
class Rig:
    """One roster, its owner, and a stranger holding nothing but the link."""

    rep: AsyncClient
    headers: dict[str, str]
    visitor: AsyncClient
    db: AsyncSession
    stole_id: int


async def _seed(db: AsyncSession) -> int:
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
    db.add(cairo_font())
    db.add_all(personalization_settings())
    await db.flush()
    return stole.id


@pytest.fixture
async def rig(db_session: AsyncSession) -> AsyncIterator[Rig]:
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

    stole_id = await _seed(db_session)
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as rep,
        AsyncClient(transport=transport, base_url="http://test") as visitor,
    ):
        guest = await rep.post("/auth/guest")
        assert guest.status_code == 200, guest.text
        try:
            yield Rig(
                rep=rep,
                headers={_CSRF: guest.json()["csrf_token"]},
                visitor=visitor,
                db=db_session,
                stole_id=stole_id,
            )
        finally:
            app.dependency_overrides.clear()


async def _roster(rig: Rig, *names: str, canvas_json: dict | None = None) -> dict:
    """The representative's setup: a master with a marked field, a set, and the names so far."""
    master = await create_master(rig.rep, rig.headers, rig.stole_id, canvas_json=canvas_json)
    created = await create_set(rig.rep, rig.headers, master["id"])
    if names:
        await put_rows(rig.rep, rig.headers, created["id"], list(names))
    return created


async def _table(rig: Rig, set_id: str) -> dict:
    resp = await rig.rep.get(f"/personalization-sets/{set_id}/rows", headers=rig.headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _setting(rig: Rig, key: str, value: str) -> None:
    """Move a Rule-4 row under the running app — the shop's knob, not a code path."""
    row = await rig.db.scalar(select(Setting).where(Setting.key == key))
    assert row is not None, key
    row.value = value
    await rig.db.flush()


# --- The capability itself (§7 supporting, §13.8) -----------------------------------------------


async def test_a_stranger_with_only_the_link_appends_exactly_one_row(rig: Rig) -> None:
    """The task's claim: no session, no CSRF token, one row appended, nobody else disclosed."""
    created = await _roster(rig, *FITS[:3])
    token = created["share_token"]

    link = await rig.visitor.get(f"/class/{token}")
    assert link.status_code == 200, link.text
    assert set(link.json()) == _LINK_KEYS
    assert link.json()["fields"] == ["name"]
    assert link.json()["entries_open"] is True

    submitted = await rig.visitor.post(
        f"/class/{token}/entries", json={"values": {"name": "منى بن سالم"}}
    )

    assert submitted.status_code == 201, submitted.text
    # No cookie was ever set on this client, and no CSRF header was ever sent — asserted, because
    # "the public routes need no session" is the capability, not an implementation detail.
    assert rig.visitor.cookies.get(settings.session_cookie_name) is None
    assert set(submitted.json()) == _ENTRY_KEYS
    assert submitted.json()["values"] == {"name": "منى بن سالم"}
    assert submitted.json()["status"] == "ok"

    # Exactly one row appended, at the end, marked as the class link's own source.
    table = await _table(rig, created["id"])
    assert table["row_count"] == 4
    assert [row["values"]["name"] for row in table["rows"]][-1] == "منى بن سالم"
    assert table["rows"][-1]["source"] == "self_service"
    assert [row["row_index"] for row in table["rows"]] == [0, 1, 2, 3]


async def test_the_response_contains_no_other_graduates_row(rig: Rig) -> None:
    """Q12's privacy claim, asserted against the **bytes**, not against the model.

    A class list is personal data and this link is forwardable, so the test is the crude one on
    purpose: no classmate's name may appear anywhere in what a stranger gets back, whatever shape a
    future field takes.
    """
    roster = ["زينب الورفلي", "خالد أبو شعالة", "نورهان القذافي"]
    created = await _roster(rig, *roster)
    token = created["share_token"]

    link = await rig.visitor.get(f"/class/{token}")
    submitted = await rig.visitor.post(f"/class/{token}/entries", json={"values": {"name": "سارة"}})
    assert submitted.status_code == 201, submitted.text

    for body in (link.text, submitted.text):
        for classmate in roster:
            assert classmate not in body
    # Nor the size of the class, nor the credentials that would open the editor on the master.
    assert "row_count" not in link.text
    assert created["master_design_id"] not in link.text
    assert created["id"] not in link.text


async def test_the_verdict_comes_back_measured_not_echoed(rig: Rig) -> None:
    """Q9 tier 1: a name that fits only by shrinking is stored, and the person is told the size.

    This is the classmate's one chance to shorten it — Q13 gives them no way to edit afterwards —
    so the shrink has to be in *their* response and not only in the representative's table.
    """
    created = await _roster(rig)

    submitted = await rig.visitor.post(
        f"/class/{created['share_token']}/entries", json={"values": {"name": OVERFLOWS[0]}}
    )

    assert submitted.status_code == 201, submitted.text
    body = submitted.json()
    assert body["status"] == "warning"
    assert body["blocks_checkout"] is False
    assert body["issues"][0]["code"] == "personalization.row_text_shrunk"
    # Measured through harfbuzz against the yoke, so it is a real size and below the drawn 40 mm.
    fitted = body["issues"][0]["fitted_size_mm"]
    assert 0 < fitted < 40
    assert body["fitted_sizes"] == {"0": pytest.approx(fitted)}
    assert (await _table(rig, created["id"]))["row_count"] == 1


# --- What the link refuses (§13.1, Rule 3) ------------------------------------------------------


async def test_a_name_that_cannot_fit_at_the_minimum_is_refused_not_stored(rig: Rig) -> None:
    """Q9 tier 2, and the one place it behaves differently from the representative's table.

    The table *stores* a blocking row and lets checkout refuse it, because the representative can
    see it and fix it. A classmate cannot: Q13 makes their submission one-shot, so a stored
    blocking row would be one only the representative can repair, that the person who typed it is
    never told about, and that silently blocks the whole class's checkout. Refusing hands the one
    chance back to the only person holding the correct spelling — which is why the refusal carries
    the whole verdict rather than a bare code.
    """
    created = await _roster(rig)
    # The §5.4 floor at the master's own drawn size: now any shrink at all is a block.
    await _setting(rig, "configurator.min_text_height_mm", "40")

    refused = await rig.visitor.post(
        f"/class/{created['share_token']}/entries", json={"values": {"name": OVERFLOWS[0]}}
    )

    assert refused.status_code == 422, refused.text
    detail = refused.json()["detail"]
    assert detail["code"] == "personalization.row_text_overflow"
    assert detail["issues"][0]["field"] == "name"
    assert detail["issues"][0]["required_size_mm"] is not None
    assert (await _table(rig, created["id"]))["row_count"] == 0

    # A name that fits as drawn still goes in, so the floor blocks the row and not the link.
    ok = await rig.visitor.post(
        f"/class/{created['share_token']}/entries", json={"values": {"name": FITS[0]}}
    )
    assert ok.status_code == 201, ok.text
    assert (await _table(rig, created["id"]))["row_count"] == 1


async def test_a_value_over_the_cell_cap_is_refused_not_truncated(rig: Rig) -> None:
    """The abuse bound, re-checked at this entry point because it is a different door (Rule 3)."""
    created = await _roster(rig)
    await _setting(rig, "personalization.max_cell_length", "10")

    refused = await rig.visitor.post(
        f"/class/{created['share_token']}/entries", json={"values": {"name": "ا" * 11}}
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "personalization.cell_too_long"
    # Not silently shortened to ten characters and pressed onto a stole (§13.1).
    assert (await _table(rig, created["id"]))["row_count"] == 0


async def test_a_key_the_master_does_not_declare_is_refused(rig: Rig) -> None:
    """The field-key allowlist is the master's canvas, and the public form does not widen it."""
    created = await _roster(rig)

    refused = await rig.visitor.post(
        f"/class/{created['share_token']}/entries",
        json={"values": {"name": FITS[0], "department": "الهندسة"}},
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "personalization.unknown_field"
    assert (await _table(rig, created["id"]))["row_count"] == 0


async def test_an_empty_submission_is_refused(rig: Rig) -> None:
    """An unfilled field prints the master's *placeholder*, so a blank row is a blocked row.

    A stole reading "اسم الخريج" is unfixable once the press has closed, and appending one from a
    form nobody is accountable for is exactly what an open link invites.
    """
    created = await _roster(rig)

    refused = await rig.visitor.post(
        f"/class/{created['share_token']}/entries", json={"values": {}}
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "personalization.row_field_empty"
    assert (await _table(rig, created["id"]))["row_count"] == 0


async def test_the_row_cap_is_enforced_at_the_public_form(rig: Rig) -> None:
    """Q8's cap bounds the whole roster, so it has to hold at the door the shop does not watch."""
    created = await _roster(rig, FITS[0], FITS[1])
    await _setting(rig, "personalization.max_rows", "2")

    refused = await rig.visitor.post(
        f"/class/{created['share_token']}/entries", json={"values": {"name": FITS[2]}}
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "personalization.too_many_rows"
    assert (await _table(rig, created["id"]))["row_count"] == 2


async def test_a_closed_link_refuses_with_its_own_code(rig: Rig) -> None:
    """ "You are too late" and "that link never existed" are different things to be told.

    ``entries_open`` is turned off inside checkout's freeze
    (``services/checkout``; asserted there in ``tests/test_checkout.py``), and it is flipped
    directly here so the claim under test is the *link's* behaviour and not checkout's.
    """
    created = await _roster(rig, FITS[0])
    roster_row = await rig.db.scalar(
        select(PersonalizationSet).where(PersonalizationSet.id == created["id"])
    )
    assert roster_row is not None
    roster_row.entries_open = False
    await rig.db.flush()

    # The page still loads and says so, rather than 404ing at someone holding a working link.
    link = await rig.visitor.get(f"/class/{created['share_token']}")
    assert link.status_code == 200, link.text
    assert link.json()["entries_open"] is False

    refused = await rig.visitor.post(
        f"/class/{created['share_token']}/entries", json={"values": {"name": FITS[1]}}
    )

    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "personalization.entries_closed"
    assert (await _table(rig, created["id"]))["row_count"] == 1


async def test_unknown_and_malformed_tokens_are_the_same_flat_404(rig: Rig) -> None:
    """The token is the only credential, so a distinguishable refusal is an oracle to guess at.

    Every value below reaches the route as a ``share_token``, including the ones that are not the
    shape a ``secrets.token_urlsafe`` token takes at all: longer than the ``VARCHAR(64)`` column,
    whitespace, Arabic, and a quote that would end a string literal if the lookup were built by
    concatenation (§13.7 — ORM-only queries). Each must answer exactly as a token that is merely
    wrong: a 500 on a malformed one would be as good an oracle as a distinct 400.
    """
    await _roster(rig, FITS[0])

    for token in (
        "-",
        "not-a-real-token",
        "a" * 200,
        "%20",
        "%D8%B3%D8%A7%D8%B1%D8%A9",
        "%27%20OR%201%3D1--",
    ):
        read = await rig.visitor.get(f"/class/{token}")
        assert read.status_code == 404, (token, read.status_code, read.text)
        assert read.json()["detail"]["code"] == "personalization.set_not_found"

        submit = await rig.visitor.post(
            f"/class/{token}/entries", json={"values": {"name": FITS[0]}}
        )
        assert submit.status_code == 404, (token, submit.status_code, submit.text)
        assert submit.json()["detail"]["code"] == "personalization.set_not_found"


# --- §13.4: the form the spec names, in its own bucket -------------------------------------------


async def test_the_public_form_is_rate_limited(rig: Rig, monkeypatch) -> None:
    """§13.4 names this form explicitly, and a submission is not cheap: one scene build per name."""
    created = await _roster(rig)
    token = created["share_token"]
    monkeypatch.setattr(settings, "class_link_rate_limit_max", 2)

    assert (await rig.visitor.get(f"/class/{token}")).status_code == 200
    assert (await rig.visitor.get(f"/class/{token}")).status_code == 200
    resp = await rig.visitor.get(f"/class/{token}")

    assert resp.status_code == 429, resp.text
    assert resp.json()["detail"]["code"] == "personalization.rate_limited"
    # The POST shares the budget: what is bounded is the shaping work an IP can ask for.
    submit = await rig.visitor.post(f"/class/{token}/entries", json={"values": {"name": FITS[0]}})
    assert submit.status_code == 429, submit.text
    assert (await _table(rig, created["id"]))["row_count"] == 0


async def test_the_class_link_and_the_roster_hold_separate_budgets(rig: Rig, monkeypatch) -> None:
    """Neither audience may exhaust the other's budget — the reason this bucket is its own.

    Both clients look like the same IP under ASGI transport, so a shared counter would fail this.
    """
    created = await _roster(rig)
    token = created["share_token"]
    monkeypatch.setattr(settings, "class_link_rate_limit_max", 1)

    assert (await rig.visitor.get(f"/class/{token}")).status_code == 200
    assert (await rig.visitor.get(f"/class/{token}")).status_code == 429

    # A class that has burned through its own budget has not touched the representative's table.
    assert (await _table(rig, created["id"]))["row_count"] == 0


async def test_a_busy_representative_does_not_lock_the_class_out(rig: Rig, monkeypatch) -> None:
    """And the same in the other direction — the half that a shared counter would also break."""
    created = await _roster(rig)
    monkeypatch.setattr(settings, "personalization_rate_limit_max", 0)

    exhausted = await rig.rep.get(
        f"/personalization-sets/{created['id']}/rows", headers=rig.headers
    )
    assert exhausted.status_code == 429, exhausted.text

    link = await rig.visitor.get(f"/class/{created['share_token']}")
    assert link.status_code == 200, link.text


# --- The other credential this link is deliberately not (phase-6 Q11) ---------------------------


async def test_the_master_designs_share_token_does_not_open_the_class_link(rig: Rig) -> None:
    """A design token opens the **editor** on the whole design; a class link opens a name form.

    Different capabilities, different audiences, and revoking one must not revoke the other — so
    the two token spaces must not be interchangeable in either direction.
    """
    master = await create_master(rig.rep, rig.headers, rig.stole_id, canvas_json=canvas())
    created = await create_set(rig.rep, rig.headers, master["id"])
    assert created["share_token"] != master["share_token"]

    # The design token still opens the design for a session that has one, which is what makes the
    # two genuinely separate rather than one of them simply being dead.
    resumed = await rig.rep.get(f"/designs/shared/{master['share_token']}", headers=rig.headers)
    assert resumed.status_code == 200, resumed.text

    read = await rig.visitor.get(f"/class/{master['share_token']}")

    assert read.status_code == 404, read.text
    assert read.json()["detail"]["code"] == "personalization.set_not_found"


async def test_two_marked_panels_are_measured_and_stored_as_one_field(rig: Rig) -> None:
    """A key is a *field*, not an object (Q1) — a stole hangs as two panels and the name is on both.

    Asserted from the public side because this is the shape a classmate actually submits: **one**
    value typed into **one** form field, and a fit verdict per object, each judged against the panel
    that object will actually print on. The two panels here are deliberately different sizes, so
    two different fitted sizes is the proof that both were measured rather than one being assumed
    to match the other.
    """
    both_panels = canvas(name_field(), name_field(left=20.0, top=600.0))
    created = await _roster(rig, canvas_json=both_panels)

    submitted = await rig.visitor.post(
        f"/class/{created['share_token']}/entries", json={"values": {"name": OVERFLOWS[-1]}}
    )

    assert submitted.status_code == 201, submitted.text
    link = await rig.visitor.get(f"/class/{created['share_token']}")
    assert link.json()["fields"] == ["name"]  # one column on the form, not two
    body = submitted.json()
    assert body["values"] == {"name": OVERFLOWS[-1]}
    assert {issue["object_index"] for issue in body["issues"]} == {0, 1}
    assert {issue["field"] for issue in body["issues"]} == {"name"}
    sizes = body["fitted_sizes"]
    assert set(sizes) == {"0", "1"}
    # The narrow side panel squeezes the name harder than the 450 mm yoke does.
    assert sizes["1"] < sizes["0"]
