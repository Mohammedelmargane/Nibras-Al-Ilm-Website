"""Public catalogue read routes (SPEC §3, §12, §14).

Unauthenticated, side-effect-free GETs the storefront (T9) consumes: the category tree, the
product list for a category, and product detail. Each takes a ``locale`` (``ar`` default —
Arabic is the default locale, SPEC §12); the service resolves bilingual fields with fallback.

Business logic lives in ``services/catalogue`` (CONVENTIONS §2); these handlers only translate
"not found" into a machine ``{"code": …}`` error the client localizes. Responses carry no
cookies or per-user data, so they are inherently cacheable (SPEC §14); explicit cache headers +
invalidation are Phase 7.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.schemas.catalogue import (
    CategoryNode,
    Locale,
    ProductDetail,
    ProductListResponse,
)
from app.services import catalogue as catalogue_service

router = APIRouter(prefix="/catalogue", tags=["catalogue"])


@router.get("/categories")
async def category_tree(
    locale: Locale = Query(default="ar"),
    db: AsyncSession = Depends(get_session),
) -> list[CategoryNode]:
    return await catalogue_service.get_category_tree(db, locale)


@router.get("/categories/{slug}/products")
async def products_in_category(
    slug: str,
    locale: Locale = Query(default="ar"),
    db: AsyncSession = Depends(get_session),
) -> ProductListResponse:
    result = await catalogue_service.list_products_in_category(db, slug, locale)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "catalogue.category_not_found"},
        )
    return result


@router.get("/products/{slug}")
async def product_detail(
    slug: str,
    locale: Locale = Query(default="ar"),
    db: AsyncSession = Depends(get_session),
) -> ProductDetail:
    result = await catalogue_service.get_product_detail(db, slug, locale)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "catalogue.product_not_found"},
        )
    return result
