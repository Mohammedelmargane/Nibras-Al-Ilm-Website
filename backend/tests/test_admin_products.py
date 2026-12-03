"""Admin product CRUD API over the ASGI transport (SPEC §11, §13.3, §13.6, §4).

These exercise the admin write surface against the throwaway ``nibras_test`` database
(rolled back per test). Coverage: the RBAC + CSRF guard (unauthenticated / wrong-role /
missing-token); the create→public-list loop and slug conflicts; update + soft-delete
(deactivate) semantics; image upload validated by magic bytes with only a URL persisted
(never base64, §13.3/§13.6); price-tier ladder replacement + validation; and variant CRUD.

An admin session is established by inserting a ``role=admin`` user directly (registration
only mints ``customer`` accounts) and then logging in over HTTP — login works for any active
user and returns the CSRF token, and the session cookie is set on the shared client.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.config import settings
from app.core.security import hash_password
from app.models.catalogue import Category, ProductType
from app.models.user import User, UserRole
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db

# A minimal but real PNG magic-byte header — enough for the content sniffer (§13.6).
_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _files_under(root: Path, pattern: str = "*") -> list[Path]:
    """Sync filesystem scan (kept out of the async test bodies for ASYNC240)."""
    return [p for p in root.rglob(pattern) if p.is_file()]


async def _seed_category(db: AsyncSession, slug: str = "graduation") -> Category:
    category = Category(slug=slug, name_ar="تخرج", name_en="Graduation", sort_order=0)
    db.add(category)
    await db.flush()
    return category


async def _login_admin(db: AsyncSession, client: AsyncClient) -> dict[str, str]:
    """Create an admin, log in, and return the CSRF header dict (cookie set on ``client``)."""
    admin = User(
        email="admin@nibras.test",
        full_name="Admin",
        phone=None,
        password_hash=hash_password("admin-pw-123"),
        role=UserRole.admin,
        is_active=True,
    )
    db.add(admin)
    await db.commit()

    resp = await client.post(
        "/auth/login", json={"email": "admin@nibras.test", "password": "admin-pw-123"}
    )
    assert resp.status_code == 200, resp.text
    return {settings.csrf_header_name: resp.json()["csrf_token"]}


def _product_payload(category_id: int, **overrides: object) -> dict:
    payload = {
        "category_id": category_id,
        "slug": "black-stole",
        "name_ar": "شال أسود",
        "name_en": "Black Stole",
        "type": ProductType.standard.value,
        "base_price": 25_000,
        "is_active": True,
    }
    payload.update(overrides)
    return payload


# --- Guards -----------------------------------------------------------------


async def test_create_requires_authentication(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    category = await _seed_category(db_session)
    await db_session.commit()
    resp = await auth_client.post("/admin/products", json=_product_payload(category.id))
    assert resp.status_code == 401
    assert resp.json()["detail"] == {"code": "auth.not_authenticated"}


async def test_create_rejects_non_admin(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    category = await _seed_category(db_session)
    await db_session.commit()
    # Register a customer (sets cookie + returns csrf) then attempt an admin write.
    reg = await auth_client.post(
        "/auth/register",
        json={"email": "c@nibras.test", "password": "customer-pw", "full_name": "Cust"},
    )
    assert reg.status_code == 201, reg.text
    headers = {settings.csrf_header_name: reg.json()["csrf_token"]}
    resp = await auth_client.post(
        "/admin/products", json=_product_payload(category.id), headers=headers
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "auth.forbidden"}


async def test_create_rejects_missing_csrf(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    category = await _seed_category(db_session)
    await _login_admin(db_session, auth_client)  # cookie set, but we omit the CSRF header
    resp = await auth_client.post("/admin/products", json=_product_payload(category.id))
    assert resp.status_code == 403
    assert resp.json()["detail"] == {"code": "auth.csrf_invalid"}


# --- Products ---------------------------------------------------------------


async def test_create_appears_in_public_catalogue(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    category = await _seed_category(db_session)
    headers = await _login_admin(db_session, auth_client)

    resp = await auth_client.post(
        "/admin/products", json=_product_payload(category.id), headers=headers
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["slug"] == "black-stole"
    assert body["name_ar"] == "شال أسود" and body["name_en"] == "Black Stole"

    # The core §15 loop: an active product created by admin shows on the public list.
    public = await auth_client.get(f"/catalogue/categories/{category.slug}/products")
    assert public.status_code == 200, public.text
    assert [p["slug"] for p in public.json()["products"]] == ["black-stole"]


async def test_duplicate_slug_conflicts(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    category = await _seed_category(db_session)
    headers = await _login_admin(db_session, auth_client)
    first = await auth_client.post(
        "/admin/products", json=_product_payload(category.id), headers=headers
    )
    assert first.status_code == 201
    dup = await auth_client.post(
        "/admin/products", json=_product_payload(category.id), headers=headers
    )
    assert dup.status_code == 409
    assert dup.json()["detail"] == {"code": "admin.product_slug_taken"}


async def test_create_unknown_category_rejected(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    await _seed_category(db_session)
    headers = await _login_admin(db_session, auth_client)
    resp = await auth_client.post(
        "/admin/products", json=_product_payload(999_999), headers=headers
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == {"code": "admin.category_not_found"}


async def test_update_and_deactivate(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    category = await _seed_category(db_session)
    headers = await _login_admin(db_session, auth_client)
    created = await auth_client.post(
        "/admin/products", json=_product_payload(category.id), headers=headers
    )
    product_id = created.json()["id"]

    patched = await auth_client.patch(
        f"/admin/products/{product_id}",
        json={"name_en": "Updated Stole", "base_price": 30_000},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name_en"] == "Updated Stole"
    assert patched.json()["base_price"] == 30_000
    assert patched.json()["name_ar"] == "شال أسود"  # untouched field preserved

    # Deactivate → drops out of the public (active-only) list but stays in the admin list.
    deleted = await auth_client.delete(f"/admin/products/{product_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["is_active"] is False

    public = await auth_client.get(f"/catalogue/categories/{category.slug}/products")
    assert public.json()["products"] == []
    admin_list = await auth_client.get("/admin/products", headers=headers)
    assert [p["id"] for p in admin_list.json()] == [product_id]


# --- Images -----------------------------------------------------------------


async def test_image_upload_persists_url_not_base64(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    category = await _seed_category(db_session)
    headers = await _login_admin(db_session, auth_client)
    product_id = (
        await auth_client.post(
            "/admin/products", json=_product_payload(category.id), headers=headers
        )
    ).json()["id"]

    resp = await auth_client.post(
        f"/admin/products/{product_id}/images",
        files={"file": ("logo.png", _PNG_BYTES, "image/png")},
        data={"alt_en": "Logo", "sort_order": "1"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["alt_en"] == "Logo" and body["sort_order"] == 1
    # §13.3: a URL is persisted, never base64.
    assert body["url"].startswith("http")
    assert not body["url"].startswith("data:")
    # The bytes actually landed in storage under the temp root.
    assert _files_under(tmp_path, "*.png"), "uploaded file not written to storage"


async def test_image_upload_rejects_non_image(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    category = await _seed_category(db_session)
    headers = await _login_admin(db_session, auth_client)
    product_id = (
        await auth_client.post(
            "/admin/products", json=_product_payload(category.id), headers=headers
        )
    ).json()["id"]

    # A .png filename carrying non-image bytes — validated by content, not extension (§13.6).
    resp = await auth_client.post(
        f"/admin/products/{product_id}/images",
        files={"file": ("fake.png", b"this is not an image", "image/png")},
        headers=headers,
    )
    assert resp.status_code == 415
    assert resp.json()["detail"] == {"code": "admin.unsupported_image_type"}
    assert not _files_under(tmp_path), "rejected upload must not touch storage"


# --- Price tiers ------------------------------------------------------------


async def test_price_tier_ladder_replaced_and_ordered(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    category = await _seed_category(db_session)
    headers = await _login_admin(db_session, auth_client)
    product_id = (
        await auth_client.post(
            "/admin/products", json=_product_payload(category.id), headers=headers
        )
    ).json()["id"]

    resp = await auth_client.put(
        f"/admin/products/{product_id}/price-tiers",
        json={
            "tiers": [
                {"min_qty": 10, "max_qty": None, "unit_price": 900},
                {"min_qty": 1, "max_qty": 9, "unit_price": 1000},
            ]
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    tiers = resp.json()
    assert [t["min_qty"] for t in tiers] == [1, 10]  # returned sorted
    assert tiers[1]["max_qty"] is None  # open-ended top tier

    # Replacing with a shorter ladder wipes the old rows.
    again = await auth_client.put(
        f"/admin/products/{product_id}/price-tiers",
        json={"tiers": [{"min_qty": 1, "max_qty": None, "unit_price": 950}]},
        headers=headers,
    )
    assert again.status_code == 200
    assert len(again.json()) == 1


async def test_price_tier_overlap_rejected(
    db_session: AsyncSession, auth_client: AsyncClient
) -> None:
    category = await _seed_category(db_session)
    headers = await _login_admin(db_session, auth_client)
    product_id = (
        await auth_client.post(
            "/admin/products", json=_product_payload(category.id), headers=headers
        )
    ).json()["id"]

    resp = await auth_client.put(
        f"/admin/products/{product_id}/price-tiers",
        json={
            "tiers": [
                {"min_qty": 1, "max_qty": 10, "unit_price": 1000},
                {"min_qty": 5, "max_qty": 20, "unit_price": 900},
            ]
        },
        headers=headers,
    )
    assert resp.status_code == 422
    assert resp.json()["detail"] == {"code": "admin.price_tier_invalid"}


# --- Variants ---------------------------------------------------------------


async def test_variant_crud(db_session: AsyncSession, auth_client: AsyncClient) -> None:
    category = await _seed_category(db_session)
    headers = await _login_admin(db_session, auth_client)
    product_id = (
        await auth_client.post(
            "/admin/products", json=_product_payload(category.id), headers=headers
        )
    ).json()["id"]

    created = await auth_client.post(
        f"/admin/products/{product_id}/variants",
        json={"sku": "BS-M", "attributes": {"size": "M"}, "price_delta": -500, "stock_qty": 7},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    variant = created.json()
    assert variant["sku"] == "BS-M" and variant["price_delta"] == -500
    assert variant["stock_qty"] == 7

    dup = await auth_client.post(
        f"/admin/products/{product_id}/variants",
        json={"sku": "BS-M", "stock_qty": 1},
        headers=headers,
    )
    assert dup.status_code == 409
    assert dup.json()["detail"] == {"code": "admin.variant_sku_taken"}

    patched = await auth_client.patch(
        f"/admin/products/{product_id}/variants/{variant['id']}",
        json={"stock_qty": 3},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["stock_qty"] == 3

    deleted = await auth_client.delete(
        f"/admin/products/{product_id}/variants/{variant['id']}", headers=headers
    )
    assert deleted.status_code == 204

    missing = await auth_client.patch(
        f"/admin/products/{product_id}/variants/{variant['id']}",
        json={"stock_qty": 1},
        headers=headers,
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == {"code": "admin.variant_not_found"}
