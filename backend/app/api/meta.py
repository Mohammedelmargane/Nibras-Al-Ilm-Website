"""Public site-metadata endpoint (SPEC §2, §9, §12).

A tiny, unauthenticated ``GET /meta`` exposing the configuration the storefront needs before it
can render prices, resolve locales or offer a file picker: the currency code and minor-unit scale,
the default and supported locales, and the §9 upload rules.

Currency is resolved through :func:`app.services.pricing.resolve_currency` — the same single
reader ``PricingService`` uses: the ``currency.*`` DB ``Setting`` rows first, with ``core.config``
as the fallback (Rule 4, Q2). Sharing that reader keeps ``/meta`` and every priced quote agreeing
on the scale; a silent mismatch would multiply or divide every displayed price by ten. The
frontend mirrors these values from its own env and uses this endpoint to assert the two agree.

The ``upload`` block is Rule 4 doing its job. §9 names seven artwork formats and a configurable
size cap; phase-7's plan calls hardcoding them "the trap", because a Python tuple beside a
TypeScript array is exactly the drift the rule exists to prevent. So the accepted-type list and the
cap are ``Setting`` rows read through :mod:`app.services.artwork`, and the T6 upload widget builds
its ``accept`` attribute and its size check from this response — there is no ``if (ext === "pdf")``
on either tier. It rides on ``/meta`` rather than ``/configurator/config`` because an upload order
is not a configurator feature, and this is the unauthenticated cacheable read the storefront
already makes before rendering a product page.

No pricing math (Rule 2) and no money values live here — only the code and scale.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.session import get_session
from app.services import artwork as artwork_service
from app.services.pricing import resolve_currency

router = APIRouter(tags=["meta"])

# Locales the platform ships (SPEC §12: Arabic default, English secondary). Kept here rather
# than hardcoded in scattered places; the frontend routing owns its own copy.
_SUPPORTED_LOCALES = ["ar", "en"]


class CurrencyMeta(BaseModel):
    code: str
    minor_unit_scale: int


class AcceptedArtworkType(BaseModel):
    """One §9 artwork format the shop accepts.

    ``format`` is the stable code the server names it by; ``extensions`` is what a customer may
    bring — ``pdf`` carries ``ai`` because a modern ``.ai`` file *is* a PDF (phase-7 D8). The
    extensions are for the picker's ``accept`` attribute and for display only: the server decides
    the type from the file's magic bytes and never from its name (§13.6).
    """

    format: str
    content_type: str
    extensions: list[str]


class UploadMeta(BaseModel):
    accepted_types: list[AcceptedArtworkType]
    max_bytes: int


class SiteMeta(BaseModel):
    currency: CurrencyMeta
    default_locale: str
    locales: list[str]
    upload: UploadMeta


@router.get("/meta", response_model=SiteMeta)
async def site_meta(db: AsyncSession = Depends(get_session)) -> SiteMeta:
    currency = await resolve_currency(db)
    upload = await artwork_service.upload_meta(db)
    return SiteMeta(
        currency=CurrencyMeta(
            code=currency.code,
            minor_unit_scale=currency.minor_unit_scale,
        ),
        default_locale=settings.default_locale,
        locales=_SUPPORTED_LOCALES,
        upload=UploadMeta(
            accepted_types=[
                AcceptedArtworkType(
                    format=accepted.format,
                    content_type=accepted.content_type,
                    extensions=list(accepted.extensions),
                )
                for accepted in upload.accepted_types
            ],
            max_bytes=upload.max_bytes,
        ),
    )
