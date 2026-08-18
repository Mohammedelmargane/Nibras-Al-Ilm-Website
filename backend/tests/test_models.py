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
from app.models import (
    Address,
    Cart,
    CartItem,
    Category,
    Coupon,
    PriceTier,
    Product,
    ProductImage,
    ProductVariant,
    ShippingRate,
    ShippingZone,
    User,
)
from app.models.catalogue import ProductType
from app.models.commerce import DiscountType, ShippingRateType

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

# Phase-2 T1 additive subset (SPEC §3 Cart/CartItem/Coupon/ShippingZone/ShippingRate).
PHASE_2_T1_TABLES = {
    "cart",
    "cart_item",
    "coupon",
    "shipping_zone",
    "shipping_rate",
}


def test_table_set_exact() -> None:
    # Exactly the Phase-1 subset plus the T1 additive tables — no placeholders for later phases.
    assert set(Base.metadata.tables) == PHASE_1_TABLES | PHASE_2_T1_TABLES


def test_money_columns_are_integers() -> None:
    # Money is integer minor units (dirham) — never Float/Numeric (SPEC §2).
    money_columns = [
        Product.__table__.c.base_price,
        ProductVariant.__table__.c.price_delta,
        PriceTier.__table__.c.unit_price,
        CartItem.__table__.c.unit_price,
        CartItem.__table__.c.line_total,
        Coupon.__table__.c.value,
        Coupon.__table__.c.min_order_total,
        ShippingZone.__table__.c.cod_surcharge,
        ShippingZone.__table__.c.cod_max_total,
        ShippingRate.__table__.c.price,
        ShippingRate.__table__.c.free_above_threshold,
    ]
    for column in money_columns:
        assert isinstance(column.type, sa.Integer), column
        assert not isinstance(column.type, (sa.Float, sa.Numeric)), column


def test_customer_facing_pks_are_uuid() -> None:
    # Cart/CartItem are customer-facing rows → UUID PKs (CONVENTIONS §3).
    for model in (User, Address, Cart, CartItem):
        pk = model.__table__.c.id
        assert isinstance(pk.type, sa.Uuid), model
        assert pk.primary_key


def test_catalogue_pks_are_integer() -> None:
    for model in (Category, Product, ProductVariant, ProductImage, PriceTier):
        assert isinstance(model.__table__.c.id.type, sa.Integer), model


def test_commerce_rule_table_pks_are_integer() -> None:
    # Admin-configured rule/lookup tables → integer PKs, like the catalogue tables.
    for model in (Coupon, ShippingZone, ShippingRate):
        assert isinstance(model.__table__.c.id.type, sa.Integer), model


def test_cart_item_variant_xor_design_constraint_present() -> None:
    # The variant/design XOR and positive-quantity guards exist at the DB level (SPEC §3).
    constraint_names = {
        c.name for c in CartItem.__table__.constraints if isinstance(c, sa.CheckConstraint)
    }
    assert "ck_cart_item_variant_xor_design" in constraint_names
    assert "ck_cart_item_quantity_positive" in constraint_names


def test_cart_owner_constraint_present() -> None:
    # A cart must belong to a user or a guest session (§13, Q12).
    constraint_names = {
        c.name for c in Cart.__table__.constraints if isinstance(c, sa.CheckConstraint)
    }
    assert "ck_cart_owner_present" in constraint_names


def test_discount_and_rate_types_are_constrained_non_native_enums() -> None:
    discount_col = Coupon.__table__.c.discount_type
    rate_col = ShippingRate.__table__.c.rate_type
    for column, values in (
        (discount_col, {t.value for t in DiscountType}),
        (rate_col, {t.value for t in ShippingRateType}),
    ):
        assert isinstance(column.type, sa.Enum), column
        assert column.type.native_enum is False, column
        assert column.type.create_constraint is True, column
        assert set(column.type.enums) == values, column


def test_shipping_bilingual_column_pairs_present() -> None:
    # Zone + rate names are user-facing → bilingual at the DB level (SPEC §12).
    assert {"name_ar", "name_en"} <= set(ShippingZone.__table__.c.keys())
    assert {"name_ar", "name_en"} <= set(ShippingRate.__table__.c.keys())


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
