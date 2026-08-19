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
    Order,
    OrderEvent,
    OrderItem,
    Payment,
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
from app.models.order import OrderStatus, PaymentMethod, PaymentStatus
from sqlalchemy.dialects import postgresql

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

# Phase-2 T2 additive subset (SPEC §3 Order/OrderItem/OrderEvent).
PHASE_2_T2_TABLES = {
    "order",
    "order_item",
    "order_event",
}

# Phase-2 T6 additive subset (SPEC §3 Q5 Payment sidecar).
PHASE_2_T6_TABLES = {
    "payment",
}

# Phase-2 T8 additive subset (Q8 per-year order-number counter).
PHASE_2_T8_TABLES = {
    "order_number_counter",
}


def test_table_set_exact() -> None:
    # Exactly the Phase-1 subset plus the T1/T2/T6/T8 additive tables — no placeholders for later.
    assert set(Base.metadata.tables) == (
        PHASE_1_TABLES
        | PHASE_2_T1_TABLES
        | PHASE_2_T2_TABLES
        | PHASE_2_T6_TABLES
        | PHASE_2_T8_TABLES
    )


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
        Order.__table__.c.subtotal,
        Order.__table__.c.shipping_total,
        Order.__table__.c.tax,
        Order.__table__.c.discount,
        Order.__table__.c.grand_total,
        OrderItem.__table__.c.unit_price,
        OrderItem.__table__.c.line_total,
        Payment.__table__.c.amount,
        Payment.__table__.c.surcharge,
    ]
    for column in money_columns:
        assert isinstance(column.type, sa.Integer), column
        assert not isinstance(column.type, (sa.Float, sa.Numeric)), column


def test_customer_facing_pks_are_uuid() -> None:
    # Cart/CartItem and Order/OrderItem are customer-facing rows → UUID PKs (CONVENTIONS §3).
    for model in (User, Address, Cart, CartItem, Order, OrderItem):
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


def test_order_event_pk_is_integer() -> None:
    # Append-only audit log, always reached via its parent order → integer PK.
    assert isinstance(OrderEvent.__table__.c.id.type, sa.Integer)


def test_order_item_snapshot_columns_are_jsonb() -> None:
    # Orders freeze snapshots and never dereference live catalogue (SPEC §3).
    for column in (
        OrderItem.__table__.c.product_snapshot,
        OrderItem.__table__.c.design_json,
        OrderItem.__table__.c.price_breakdown,
    ):
        assert isinstance(column.type, postgresql.JSONB), column
    assert Order.__table__.c.shipping_address.type.__class__ is postgresql.JSONB


def test_order_number_is_unique() -> None:
    assert Order.__table__.c.order_number.unique


def test_payment_is_one_per_order_with_uuid_pk() -> None:
    # Metadata sidecar (Q5): UUID PK (customer-facing money row) and a unique order_id so an
    # order has at most one payment record.
    assert isinstance(Payment.__table__.c.id.type, sa.Uuid)
    assert Payment.__table__.c.id.primary_key
    assert Payment.__table__.c.order_id.unique


def test_order_item_quantity_constraint_present() -> None:
    constraint_names = {
        c.name for c in OrderItem.__table__.constraints if isinstance(c, sa.CheckConstraint)
    }
    assert "ck_order_item_quantity_positive" in constraint_names


def test_order_status_and_payment_enums_are_constrained_non_native() -> None:
    columns = (
        (Order.__table__.c.status, {s.value for s in OrderStatus}),
        (Order.__table__.c.payment_method, {m.value for m in PaymentMethod}),
        (Order.__table__.c.payment_status, {s.value for s in PaymentStatus}),
        (OrderEvent.__table__.c.to_status, {s.value for s in OrderStatus}),
        (OrderEvent.__table__.c.from_status, {s.value for s in OrderStatus}),
    )
    for column, values in columns:
        assert isinstance(column.type, sa.Enum), column
        assert column.type.native_enum is False, column
        assert column.type.create_constraint is True, column
        assert set(column.type.enums) == values, column


def test_order_status_covers_full_section8_machine() -> None:
    # The whole §8 lifecycle stays in the enum (Q3); standard orders just skip some states.
    assert {s.value for s in OrderStatus} == {
        "draft",
        "awaiting_payment",
        "payment_confirmed",
        "proof_sent",
        "proof_approved",
        "in_production",
        "quality_check",
        "ready_for_pickup",
        "shipped",
        "completed",
        "cancelled",
        "refunded",
    }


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
