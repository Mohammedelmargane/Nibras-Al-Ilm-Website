"""Public configurator inventory read routes (SPEC §5.1, §5.7, §12).

Unauthenticated, side-effect-free GETs the storefront configurator (later Phase-3 tasks)
consumes: the active stole bases (with their ``allowed_methods``, print-area dims and base
price — the §5.1 rule-engine inputs), the vinyl swatch grid (with stock so out-of-stock
colours grey out), and the font list (filterable by ``supports_arabic``, §5.7). Each takes a
``locale`` (``ar`` default — Arabic is the default locale, SPEC §12); the service resolves
bilingual fields with fallback.

Business logic lives in ``services/configurator`` (CONVENTIONS §2); these handlers are thin.
Responses carry no cookies or per-user data (pure DB reads), so they are inherently cacheable
(SPEC §14) and prove the §15 claim that a new stole colour reaches the UI with no code change.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.schemas.catalogue import Locale
from app.schemas.configurator import (
    ConfiguratorConfigOut,
    FontOut,
    StoleListOut,
    VinylColorListOut,
)
from app.services import configurator as configurator_service

router = APIRouter(prefix="/configurator", tags=["configurator"])


@router.get("/config")
async def get_config(
    locale: Locale = Query(default="ar"),
    db: AsyncSession = Depends(get_session),
) -> ConfiguratorConfigOut:
    return await configurator_service.get_config(db, locale)


@router.get("/stoles")
async def list_stoles(
    locale: Locale = Query(default="ar"),
    db: AsyncSession = Depends(get_session),
) -> StoleListOut:
    return await configurator_service.list_stoles(db, locale)


@router.get("/vinyl-colors")
async def list_vinyl_colors(
    locale: Locale = Query(default="ar"),
    db: AsyncSession = Depends(get_session),
) -> VinylColorListOut:
    return await configurator_service.list_vinyl_colors(db, locale)


@router.get("/fonts")
async def list_fonts(
    supports_arabic: bool | None = Query(default=None),
    db: AsyncSession = Depends(get_session),
) -> list[FontOut]:
    return await configurator_service.list_fonts(db, supports_arabic=supports_arabic)
