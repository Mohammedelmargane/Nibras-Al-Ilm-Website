"""Model metadata assertions (SPEC §2, §3, §12).

These are DB-free: they inspect ``Base.metadata`` and the mapped classes, so they run
without Postgres. The real ``upgrade head`` / ``downgrade base`` round-trip is a manual
verification step (see the T3 plan / BUILD_STATE). What we assert here are the invariants
that are cheap to regress: the Phase-1 table set, money columns as integers, UUID PKs on
customer-facing rows, bilingual column pairs, and the constrained product ``type``.
"""

from __future__ import annotations

import app.models  # noqa: F401  (register tables on Base.metadata)
import sqlalchemy as sa
from app.db.base import Base
from app.models import Address, Category, PriceTier, Product, ProductImage, ProductVariant, User
from app.models.catalogue import ProductType

PHASE_1_TABLES = {
    "category",
    "product",
    "product_variant",
    "product_image",
    "price_tier",
    "user",
    "address",
    "setting",
}


def test_phase1_table_set_exact() -> None:
    # Exactly the Q2 subset — no placeholder tables for future phases.
    assert set(Base.metadata.tables) == PHASE_1_TABLES


def test_money_columns_are_integers() -> None:
    # Money is integer minor units (dirham) — never Float/Numeric (SPEC §2).
    money_columns = [
        Product.__table__.c.base_price,
        ProductVariant.__table__.c.price_delta,
        PriceTier.__table__.c.unit_price,
    ]
    for column in money_columns:
        assert isinstance(column.type, sa.Integer), column
        assert not isinstance(column.type, (sa.Float, sa.Numeric)), column


def test_customer_facing_pks_are_uuid() -> None:
    for model in (User, Address):
        pk = model.__table__.c.id
        assert isinstance(pk.type, sa.Uuid), model
        assert pk.primary_key


def test_catalogue_pks_are_integer() -> None:
    for model in (Category, Product, ProductVariant, ProductImage, PriceTier):
        assert isinstance(model.__table__.c.id.type, sa.Integer), model


def test_bilingual_column_pairs_present() -> None:
    # Bilingual at the DB level (SPEC §12).
    assert {"name_ar", "name_en"} <= set(Category.__table__.c.keys())
    assert {"name_ar", "name_en", "description_ar", "description_en"} <= set(
        Product.__table__.c.keys()
    )
    assert {"alt_ar", "alt_en"} <= set(ProductImage.__table__.c.keys())


def test_product_type_is_constrained_non_native_enum() -> None:
    type_column = Product.__table__.c.type
    assert isinstance(type_column.type, sa.Enum)
    # VARCHAR + CHECK, not a native PG type (keeps downgrade clean).
    assert type_column.type.native_enum is False
    assert type_column.type.create_constraint is True
    assert set(type_column.type.enums) == {t.value for t in ProductType}
