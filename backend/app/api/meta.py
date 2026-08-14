"""Public site-metadata endpoint (SPEC §2, §12).

A tiny, unauthenticated ``GET /meta`` exposing build-time configuration the storefront needs
before it can render prices or resolve locales: the currency code and minor-unit scale, plus
the default and supported locales.

Currency here is **build-time config** (``core.config``), not a DB ``Setting`` row — the
frontend mirrors the same values from its own env, and this endpoint is what lets the client
assert the two agree (a silent scale mismatch would multiply or divide every displayed price
by ten). If currency ever becomes DB-driven / multi-currency, this is the seam to move it to.

No pricing math (Rule 2) and no money values live here — only the code and scale.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import settings

router = APIRouter(tags=["meta"])

# Locales the platform ships (SPEC §12: Arabic default, English secondary). Kept here rather
# than hardcoded in scattered places; the frontend routing owns its own copy.
_SUPPORTED_LOCALES = ["ar", "en"]


class CurrencyMeta(BaseModel):
    code: str
    minor_unit_scale: int


class SiteMeta(BaseModel):
    currency: CurrencyMeta
    default_locale: str
    locales: list[str]


@router.get("/meta", response_model=SiteMeta)
async def site_meta() -> SiteMeta:
    return SiteMeta(
        currency=CurrencyMeta(
            code=settings.currency_code,
            minor_unit_scale=settings.currency_minor_unit_scale,
        ),
        default_locale=settings.default_locale,
        locales=_SUPPORTED_LOCALES,
    )
