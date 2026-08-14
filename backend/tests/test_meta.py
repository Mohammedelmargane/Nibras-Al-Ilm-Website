"""The public /meta endpoint (SPEC §2, §12).

Exposes build-time config the storefront needs before rendering prices — currency code and
minor-unit scale — plus the locales. No DB, no auth: a plain config read.
"""

from __future__ import annotations

from app.core.config import settings
from httpx import AsyncClient


async def test_meta_reports_currency_and_locales(client: AsyncClient) -> None:
    resp = await client.get("/meta")
    body = resp.json()

    assert resp.status_code == 200
    # Currency mirrors config exactly — this is the value the frontend asserts its env against.
    assert body["currency"]["code"] == settings.currency_code
    assert body["currency"]["minor_unit_scale"] == settings.currency_minor_unit_scale
    # Scale is an integer (money is integer minor units, §2), never a float.
    assert isinstance(body["currency"]["minor_unit_scale"], int)
    assert body["default_locale"] == settings.default_locale
    assert body["locales"] == ["ar", "en"]


async def test_meta_is_unauthenticated(client: AsyncClient) -> None:
    # No cookie / no CSRF — a pure public read.
    resp = await client.get("/meta")
    assert resp.status_code == 200
