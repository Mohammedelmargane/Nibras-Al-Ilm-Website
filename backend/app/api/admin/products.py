"""Admin product CRUD routes (SPEC §11, §13.3, §13.6, §4).

The admin-only write surface for the catalogue: products, their images, price-tier ladders and
variants. Every route is guarded at the router level by ``require_role(admin)`` + ``require_csrf``
(the latter is a no-op on the read GETs). Business logic lives in ``services/admin_catalogue``;
these handlers only bind requests, drive storage for image bytes, and translate domain errors
into machine ``{"code": …}`` responses the client localizes (no user-facing literals in code).

Image uploads are validated by magic bytes, not filename/extension (§13.6), stored via the
``StorageBackend`` abstraction, and only their **URL** is persisted — never base64 (§13.3).
No pricing math (Rule 2); money is carried as integer minor units.
"""

from __future__ import annotations

import uuid

from fastapi import (
    APIRouter,
    Depends,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_csrf, require_role
from app.core.config import settings
from app.core.imagetype import sniff_image
from app.core.storage import get_storage
from app.db.session import get_session
from app.models.catalogue import Product
from app.models.user import UserRole
from app.schemas.admin_catalogue import (
    AdminImageOut,
    AdminPriceTierOut,
    AdminProductListItem,
    AdminProductOut,
    AdminVariantOut,
    PriceTierSet,
    ProductCreate,
    ProductUpdate,
    VariantCreate,
    VariantUpdate,
)
from app.services import admin_catalogue as service

# Maximum bytes read from an upload before rejecting — product imagery, not archives.
_MAX_IMAGE_BYTES = 10 * 1024 * 1024

router = APIRouter(
    prefix="/admin/products",
    tags=["admin"],
    dependencies=[Depends(require_role(UserRole.admin)), Depends(require_csrf)],
)


# --- Error mapping ----------------------------------------------------------

_ERROR_STATUS: dict[type[service.AdminCatalogueError], tuple[int, str]] = {
    service.ProductNotFound: (status.HTTP_404_NOT_FOUND, "admin.product_not_found"),
    service.SlugTaken: (status.HTTP_409_CONFLICT, "admin.product_slug_taken"),
    service.CategoryNotFound: (status.HTTP_400_BAD_REQUEST, "admin.category_not_found"),
    service.VariantNotFound: (status.HTTP_404_NOT_FOUND, "admin.variant_not_found"),
    service.SkuTaken: (status.HTTP_409_CONFLICT, "admin.variant_sku_taken"),
    service.ImageNotFound: (status.HTTP_404_NOT_FOUND, "admin.image_not_found"),
    service.PriceTierInvalid: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "admin.price_tier_invalid",
    ),
}


def _http_error(exc: service.AdminCatalogueError) -> HTTPException:
    code, detail = _ERROR_STATUS[type(exc)]
    return HTTPException(status_code=code, detail={"code": detail})


# --- Output helpers ---------------------------------------------------------


def _product_out(product: Product) -> AdminProductOut:
    """Build the admin representation with children in a stable, human order."""
    out = AdminProductOut.model_validate(product)
    out.images.sort(key=lambda i: (i.sort_order, i.id))
    out.variants.sort(key=lambda v: v.id)
    out.price_tiers.sort(key=lambda t: (t.min_qty, t.id))
    return out


def _storage_key_from_url(url: str) -> str | None:
    """Recover the storage key from a persisted URL (local backend, best-effort).

    Deletion needs the key, not the URL; the local backend serves ``{base_url}/{key}``. If the
    URL was produced by a different backend the prefix will not match and we return ``None`` so
    the caller skips the object delete (the DB row is still removed).
    """
    base = settings.storage_local_base_url.rstrip("/") + "/"
    return url[len(base) :] if url.startswith(base) else None


# --- Products ---------------------------------------------------------------


@router.get("")
async def list_products(
    db: AsyncSession = Depends(get_session),
) -> list[AdminProductListItem]:
    products = await service.list_products(db)
    return [AdminProductListItem.model_validate(p) for p in products]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_product(
    payload: ProductCreate,
    db: AsyncSession = Depends(get_session),
) -> AdminProductOut:
    try:
        product = await service.create_product(db, payload)
    except service.AdminCatalogueError as exc:
        raise _http_error(exc) from exc
    return _product_out(product)


@router.get("/{product_id}")
async def get_product(
    product_id: int,
    db: AsyncSession = Depends(get_session),
) -> AdminProductOut:
    try:
        product = await service.get_product(db, product_id)
    except service.AdminCatalogueError as exc:
        raise _http_error(exc) from exc
    return _product_out(product)


@router.patch("/{product_id}")
async def update_product(
    product_id: int,
    payload: ProductUpdate,
    db: AsyncSession = Depends(get_session),
) -> AdminProductOut:
    try:
        product = await service.update_product(db, product_id, payload)
    except service.AdminCatalogueError as exc:
        raise _http_error(exc) from exc
    return _product_out(product)


@router.delete("/{product_id}")
async def deactivate_product(
    product_id: int,
    db: AsyncSession = Depends(get_session),
) -> AdminProductOut:
    """Deactivate (soft-delete). Returns the updated product; never hard-deletes."""
    try:
        product = await service.deactivate_product(db, product_id)
    except service.AdminCatalogueError as exc:
        raise _http_error(exc) from exc
    return _product_out(product)


# --- Images -----------------------------------------------------------------


@router.post("/{product_id}/images", status_code=status.HTTP_201_CREATED)
async def upload_image(
    product_id: int,
    file: UploadFile,
    alt_ar: str | None = Form(default=None),
    alt_en: str | None = Form(default=None),
    sort_order: int = Form(default=0),
    db: AsyncSession = Depends(get_session),
) -> AdminImageOut:
    data = await file.read(_MAX_IMAGE_BYTES + 1)
    if len(data) > _MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={"code": "admin.image_too_large"},
        )
    sniffed = sniff_image(data)
    if sniffed is None:
        # Validated by content, never by the client-supplied extension (§13.6).
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail={"code": "admin.unsupported_image_type"},
        )
    content_type, extension = sniffed

    storage = get_storage()
    key = f"products/{product_id}/{uuid.uuid4().hex}.{extension}"
    url = storage.save(key, data, content_type=content_type)

    try:
        image = await service.create_image(
            db,
            product_id,
            url=url,
            alt_ar=alt_ar,
            alt_en=alt_en,
            sort_order=sort_order,
        )
    except service.AdminCatalogueError as exc:
        # Product vanished between guard and write — don't leave an orphan object behind.
        storage.delete(key)
        raise _http_error(exc) from exc
    return AdminImageOut.model_validate(image)


@router.delete("/{product_id}/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_image(
    product_id: int,
    image_id: int,
    db: AsyncSession = Depends(get_session),
) -> Response:
    try:
        url = await service.delete_image(db, product_id, image_id)
    except service.AdminCatalogueError as exc:
        raise _http_error(exc) from exc

    key = _storage_key_from_url(url)
    if key is not None:
        get_storage().delete(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Price tiers ------------------------------------------------------------


@router.put("/{product_id}/price-tiers")
async def replace_price_tiers(
    product_id: int,
    payload: PriceTierSet,
    db: AsyncSession = Depends(get_session),
) -> list[AdminPriceTierOut]:
    try:
        tiers = await service.replace_price_tiers(db, product_id, payload.tiers)
    except service.AdminCatalogueError as exc:
        raise _http_error(exc) from exc
    return [AdminPriceTierOut.model_validate(t) for t in tiers]


# --- Variants ---------------------------------------------------------------


@router.post("/{product_id}/variants", status_code=status.HTTP_201_CREATED)
async def create_variant(
    product_id: int,
    payload: VariantCreate,
    db: AsyncSession = Depends(get_session),
) -> AdminVariantOut:
    try:
        variant = await service.create_variant(db, product_id, payload)
    except service.AdminCatalogueError as exc:
        raise _http_error(exc) from exc
    return AdminVariantOut.model_validate(variant)


@router.patch("/{product_id}/variants/{variant_id}")
async def update_variant(
    product_id: int,
    variant_id: int,
    payload: VariantUpdate,
    db: AsyncSession = Depends(get_session),
) -> AdminVariantOut:
    try:
        variant = await service.update_variant(db, product_id, variant_id, payload)
    except service.AdminCatalogueError as exc:
        raise _http_error(exc) from exc
    return AdminVariantOut.model_validate(variant)


@router.delete("/{product_id}/variants/{variant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_variant(
    product_id: int,
    variant_id: int,
    db: AsyncSession = Depends(get_session),
) -> Response:
    try:
        await service.delete_variant(db, product_id, variant_id)
    except service.AdminCatalogueError as exc:
        raise _http_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
