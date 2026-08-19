"""Public site-metadata endpoint (SPEC §2, §12).

A tiny, unauthenticated ``GET /meta`` exposing the configuration the storefront needs before it
can render prices or resolve locales: the currency code and minor-unit scale, plus the default
and supported locales.

Currency is resolved through :func:`app.services.pricing.resolve_currency` — the same single
reader ``PricingService`` uses: the ``currency.*`` DB ``Setting`` rows first, with ``core.config``
as the fallback (Rule 4, Q2). Sharing that reader keeps ``/meta`` and every priced quote agreeing
on the scale; a silent mismatch would multiply or divide every displayed price by ten. The
frontend mirrors these values from its own env and uses this endpoint to assert the two agree.

No pricing math (Rule 2) and no money values live here — only the code and scale.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import get_session
from app.services.pricing import resolve_currency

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
async def site_meta(db: AsyncSession = Depends(get_session)) -> SiteMeta:
    currency = await resolve_currency(db)
    return SiteMeta(
        currency=CurrencyMeta(
            code=currency.code,
            minor_unit_scale=currency.minor_unit_scale,
        ),
        default_locale=settings.default_locale,
        locales=_SUPPORTED_LOCALES,
    )
