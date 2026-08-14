"""Catalogue read API over the ASGI transport (SPEC §3, §12, §13).

These hit the real router against the throwaway ``nibras_test`` database (rolled back per
test). They cover the §15 read surface: the category tree nests by ``parent_id``/``sort_order``;
product lists return only active products; product detail carries ordered images, tiers and
variants; a missing translation falls back rather than 500-ing; and variant availability is a
derived band — the raw ``stock_qty`` never appears in a response.
"""

from __future__ import annotations

import pytest
from app.models.catalogue import (
    Category,
    PriceTier,
    Product,
    ProductImage,
    ProductType,
    ProductVariant,
)
from app.models.setting import Setting
from app.services.catalogue import LOW_STOCK_THRESHOLD_SETTING
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db


async def _seed_category(db: AsyncSession, **kwargs) -> Category:
    defaults = {"slug": "cat", "name_ar": "فئة", "name_en": "Category", "sort_order": 0}
    category = Category(**{**defaults, **kwargs})
    db.add(category)
    await db.flush()
    return category


async def _seed_product(db: AsyncSession, category: Category, **kwargs) -> Product:
    defaults = {
        "slug": "prod",
        "name_ar": "منتج",
        "name_en": "Product",
        "type": ProductType.standard,
        "base_price": 25_000,
        "is_active": True,
    }
    product = Product(category_id=category.id, **{**defaults, **kwargs})
    db.add(product)
    await db.flush()
    return product


async def test_category_tree_nests_and_orders(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    root = await _seed_category(db_session, slug="graduation", sort_order=0)
    # Children inserted out of order; the tree must return them by sort_order.
    await _seed_category(
        db_session, slug="stoles", parent_id=root.id, name_en="Stoles", sort_order=1
    )
    await _seed_category(db_session, slug="caps", parent_id=root.id, name_en="Caps", sort_order=0)
    await db_session.commit()

    resp = await auth_client.get("/catalogue/categories", params={"locale": "en"})
    assert resp.status_code == 200, resp.text
    tree = resp.json()

    roots = [n for n in tree if n["slug"] == "graduation"]
    assert len(roots) == 1
    children = roots[0]["children"]
    assert [c["slug"] for c in children] == ["caps", "stoles"]  # sort_order 0 then 1
    assert children[0]["name"] == "Caps"


async def test_product_list_excludes_inactive_and_404s_unknown(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    category = await _seed_category(db_session, slug="apparel")
    await _seed_product(db_session, category, slug="active-tee", is_active=True)
    await _seed_product(db_session, category, slug="hidden-tee", is_active=False)
    await db_session.commit()

    resp = await auth_client.get("/catalogue/categories/apparel/products")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["category"]["slug"] == "apparel"
    assert [p["slug"] for p in body["products"]] == ["active-tee"]

    missing = await auth_client.get("/catalogue/categories/nope/products")
    assert missing.status_code == 404
    assert missing.json()["detail"] == {"code": "catalogue.category_not_found"}


async def test_product_detail_returns_images_tiers_variants(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    category = await _seed_category(db_session, slug="printing")
    product = await _seed_product(db_session, category, slug="banner", base_price=12_000)
    db_session.add_all(
        [
            ProductImage(product_id=product.id, url="/i/b.png", sort_order=1, alt_en="Back"),
            ProductImage(product_id=product.id, url="/i/a.png", sort_order=0, alt_en="Front"),
            PriceTier(product_id=product.id, min_qty=1, max_qty=9, unit_price=12_000),
            PriceTier(product_id=product.id, min_qty=10, max_qty=None, unit_price=10_000),
            ProductVariant(product_id=product.id, sku="BN-A4", attributes={"size": "A4"}),
        ]
    )
    await db_session.commit()

    resp = await auth_client.get("/catalogue/products/banner")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert [img["url"] for img in body["images"]] == ["/i/a.png", "/i/b.png"]  # by sort_order
    assert [t["min_qty"] for t in body["price_tiers"]] == [1, 10]
    assert body["price_tiers"][1]["max_qty"] is None
    assert body["base_price"] == 12_000
    assert body["category"]["slug"] == "printing"
    assert len(body["variants"]) == 1
    assert body["variants"][0]["sku"] == "BN-A4"

    missing = await auth_client.get("/catalogue/products/ghost")
    assert missing.status_code == 404
    assert missing.json()["detail"] == {"code": "catalogue.product_not_found"}

    # An inactive product is not reachable via the public detail route either.
    await _seed_product(db_session, category, slug="draft", is_active=False)
    await db_session.commit()
    inactive = await auth_client.get("/catalogue/products/draft")
    assert inactive.status_code == 404


async def test_missing_translation_falls_back(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    category = await _seed_category(db_session, slug="books")
    await _seed_product(
        db_session,
        category,
        slug="quran",
        name_ar="مصحف",
        name_en="Mushaf",
        description_ar="وصف عربي",
        description_en=None,  # missing English translation
    )
    await db_session.commit()

    # English requested, English description missing → falls back to Arabic, not null / 500.
    resp = await auth_client.get("/catalogue/products/quran", params={"locale": "en"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "Mushaf"  # name resolves to the requested locale
    assert body["description"] == "وصف عربي"  # graceful fallback
    assert body["locale"] == "en"


async def test_default_locale_is_arabic(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    await _seed_category(db_session, slug="stationery", name_ar="قرطاسية")
    await db_session.commit()

    resp = await auth_client.get("/catalogue/categories")  # no locale param
    assert resp.status_code == 200, resp.text
    node = next(n for n in resp.json() if n["slug"] == "stationery")
    assert node["name"] == "قرطاسية"


async def test_variant_availability_is_banded_and_hides_stock(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    db_session.add(Setting(key=LOW_STOCK_THRESHOLD_SETTING, value="5"))
    category = await _seed_category(db_session, slug="supplies")
    product = await _seed_product(db_session, category, slug="ink")
    db_session.add_all(
        [
            ProductVariant(product_id=product.id, sku="INK-HI", stock_qty=50),
            ProductVariant(product_id=product.id, sku="INK-LO", stock_qty=3),
            ProductVariant(product_id=product.id, sku="INK-OUT", stock_qty=0),
        ]
    )
    await db_session.commit()

    resp = await auth_client.get("/catalogue/products/ink")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    by_sku = {v["sku"]: v for v in body["variants"]}
    assert by_sku["INK-HI"]["availability"] == "in_stock"
    assert by_sku["INK-LO"]["availability"] == "low_stock"
    assert by_sku["INK-OUT"]["availability"] == "out_of_stock"

    # stock_qty must never appear in any variant payload.
    assert all("stock_qty" not in v for v in body["variants"])
    assert "stock_qty" not in resp.text


async def test_availability_low_band_collapses_without_setting(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    # No inventory.low_stock_threshold Setting → threshold 0 → only in/out of stock.
    category = await _seed_category(db_session, slug="paper")
    product = await _seed_product(db_session, category, slug="a4")
    db_session.add_all(
        [
            ProductVariant(product_id=product.id, sku="A4-1", stock_qty=1),
            ProductVariant(product_id=product.id, sku="A4-0", stock_qty=0),
        ]
    )
    await db_session.commit()

    resp = await auth_client.get("/catalogue/products/a4")
    assert resp.status_code == 200, resp.text
    by_sku = {v["sku"]: v for v in resp.json()["variants"]}
    assert by_sku["A4-1"]["availability"] == "in_stock"  # 1 > 0, no low band
    assert by_sku["A4-0"]["availability"] == "out_of_stock"
