"""The public /meta endpoint (SPEC §2, §12).

Exposes the config the storefront needs before rendering prices — currency code and minor-unit
scale — plus the locales. Currency comes from the same reader ``PricingService`` uses: the
``currency.*`` Setting rows first, with a ``core.config`` fallback (Rule 4, Q2). No auth.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from app.core.config import settings
from app.db.session import get_session
from app.main import app
from app.models.setting import Setting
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
