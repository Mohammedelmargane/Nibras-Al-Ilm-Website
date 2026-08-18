"""add order, order_item and order_event tables

Revision ID: d5e2f3a4b6c7
Revises: c4d1e2f3a5b6
Create Date: 2026-08-18 16:00:00.000000

Additive migration for Phase-2 T2: the order-domain tables (SPEC §3, §8). Hand-written for
determinism. Created parents-before-children (order → order_item, order_event) and dropped in
reverse. The status/payment enums render as VARCHAR + CHECK (non-native), consistent with
``product_type``/``user_role``. ``order_event`` uses two *distinct* enum names
(``order_event_from_status``/``order_event_to_status``) so the two OrderStatus CHECK constraints
don't collide within one table. The table name ``order`` is a SQL reserved word — SQLAlchemy/
Alembic quote it automatically (as they already do for ``user``).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d5e2f3a4b6c7"
down_revision: str | None = "c4d1e2f3a5b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ORDER_STATUS_VALUES = (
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
)


def _order_status_enum(name: str) -> sa.Enum:
    return sa.Enum(
        *_ORDER_STATUS_VALUES,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
    )


_PAYMENT_METHOD_ENUM = sa.Enum(
    "bank_transfer",
    "cash_on_delivery",
    "cash_on_pickup",
    "card",
    name="payment_method",
    native_enum=False,
    create_constraint=True,
    length=32,
)

_PAYMENT_STATUS_ENUM = sa.Enum(
    "awaiting_verification",
    "pending",
    "paid",
    "failed",
    "refunded",
    name="payment_status",
    native_enum=False,
    create_constraint=True,
    length=32,
)


def upgrade() -> None:
    op.create_table(
        "order",
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("order_number", sa.String(length=32), nullable=False),
        sa.Column("customer_name", sa.String(length=255), nullable=False),
        sa.Column("customer_email", sa.String(length=320), nullable=True),
        sa.Column("customer_phone", sa.String(length=32), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("shipping_address", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("shipping_method", sa.String(length=64), nullable=True),
        sa.Column("waybill_number", sa.String(length=64), nullable=True),
        sa.Column("status", _order_status_enum("order_status"), server_default="draft", nullable=False),
        sa.Column("payment_method", _PAYMENT_METHOD_ENUM, nullable=False),
        sa.Column("payment_status", _PAYMENT_STATUS_ENUM, server_default="pending", nullable=False),
        sa.Column("subtotal", sa.BigInteger(), nullable=False),
        sa.Column("shipping_total", sa.BigInteger(), nullable=False),
        sa.Column("tax", sa.BigInteger(), nullable=False),
        sa.Column("discount", sa.BigInteger(), nullable=False),
        sa.Column("grand_total", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_order_user_id"), "order", ["user_id"], unique=False)
    op.create_index(op.f("ix_order_order_number"), "order", ["order_number"], unique=True)

    op.create_table(
        "order_item",
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("product_variant_id", sa.BigInteger(), nullable=True),
        sa.Column("design_id", sa.UUID(), nullable=True),
        sa.Column("product_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("design_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("price_breakdown", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.BigInteger(), nullable=False),
        sa.Column("line_total", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_order_item_quantity_positive"),
        sa.ForeignKeyConstraint(["order_id"], ["order.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_order_item_order_id"), "order_item", ["order_id"], unique=False)

    op.create_table(
        "order_event",
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("from_status", _order_status_enum("order_event_from_status"), nullable=True),
        sa.Column("to_status", _order_status_enum("order_event_to_status"), nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["order.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_order_event_order_id"), "order_event", ["order_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_order_event_order_id"), table_name="order_event")
    op.drop_table("order_event")
    op.drop_index(op.f("ix_order_item_order_id"), table_name="order_item")
    op.drop_table("order_item")
    op.drop_index(op.f("ix_order_order_number"), table_name="order")
    op.drop_index(op.f("ix_order_user_id"), table_name="order")
    op.drop_table("order")
