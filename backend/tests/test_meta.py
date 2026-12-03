"""The public /meta endpoint (SPEC §2, §9, §12).

Exposes the config the storefront needs before rendering prices — currency code and minor-unit
scale — plus the locales. Currency comes from the same reader ``PricingService`` uses: the
``currency.*`` Setting rows first, with a ``core.config`` fallback (Rule 4, Q2). No auth.

Phase-7 T2 added the §9 ``upload`` block, on the same Setting-first footing and for a sharper
reason: it is the one place the accepted artwork formats and the size cap are published, so the
storefront widget can build its file picker without a single format literal in TypeScript (Rule 4).
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from app.core.artworktype import ALL_FORMATS
from app.core.config import settings
from app.db.session import get_session
from app.main import app
from app.models.setting import Setting
from app.services import artwork as artwork_service
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
async def meta_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = _override_session
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()


@pytest.mark.db
async def test_meta_falls_back_to_config_when_settings_absent(meta_client: AsyncClient) -> None:
    # With no currency.* Setting rows, /meta mirrors core.config — the value the frontend
    # asserts its env against.
    resp = await meta_client.get("/meta")
    body = resp.json()

    assert resp.status_code == 200
    assert body["currency"]["code"] == settings.currency_code
    assert body["currency"]["minor_unit_scale"] == settings.currency_minor_unit_scale
    # Scale is an integer (money is integer minor units, §2), never a float.
    assert isinstance(body["currency"]["minor_unit_scale"], int)
    assert body["default_locale"] == settings.default_locale
    assert body["locales"] == ["ar", "en"]


@pytest.mark.db
async def test_meta_prefers_currency_settings_over_config(
    meta_client: AsyncClient, db_session: AsyncSession
) -> None:
    # The DB Setting rows are authoritative — /meta and the pricing quote read the same source.
    await db_session.merge(Setting(key="currency.code", value="USD"))
    await db_session.merge(Setting(key="currency.minor_unit_scale", value="100"))
    await db_session.flush()

    resp = await meta_client.get("/meta")
    body = resp.json()

    assert resp.status_code == 200
    assert body["currency"]["code"] == "USD"
    assert body["currency"]["minor_unit_scale"] == 100


@pytest.mark.db
async def test_meta_is_unauthenticated(meta_client: AsyncClient) -> None:
    # No cookie / no CSRF — a pure public read.
    resp = await meta_client.get("/meta")
    assert resp.status_code == 200


@pytest.mark.db
async def test_meta_carries_the_upload_rules_from_the_spec_defaults(
    meta_client: AsyncClient,
) -> None:
    # The §9 upload block, Rule 4's answer to "the trap": the storefront widget builds its `accept`
    # attribute and its size check from THIS, so the seven formats live on the server only.
    resp = await meta_client.get("/meta")
    upload = resp.json()["upload"]

    assert {accepted["format"] for accepted in upload["accepted_types"]} == set(ALL_FORMATS)
    by_format = {accepted["format"]: accepted for accepted in upload["accepted_types"]}
    # AI is PDF (D8) — an extension of it, not a seventh entry.
    assert by_format["pdf"]["extensions"] == ["pdf", "ai"]
    assert by_format["pdf"]["content_type"] == "application/pdf"
    assert "ai" not in by_format
    # With no row, §9's own default — 50 MB.
    assert upload["max_bytes"] == 50 * 1024 * 1024


@pytest.mark.db
async def test_meta_upload_rules_follow_the_setting_rows(
    meta_client: AsyncClient, db_session: AsyncSession
) -> None:
    # A shop that cannot process EPS or TIFF narrows the list and raises the cap, with no deploy
    # and no TypeScript change — the whole point of Rule 4 here.
    await db_session.merge(
        Setting(key=artwork_service.ACCEPTED_TYPES_SETTING, value='["pdf", "png", "jpg"]')
    )
    await db_session.merge(
        Setting(key=artwork_service.MAX_UPLOAD_BYTES_SETTING, value=str(20 * 1024 * 1024))
    )
    await db_session.flush()

    resp = await meta_client.get("/meta")
    upload = resp.json()["upload"]

    assert [accepted["format"] for accepted in upload["accepted_types"]] == ["pdf", "png", "jpg"]
    assert upload["max_bytes"] == 20 * 1024 * 1024
