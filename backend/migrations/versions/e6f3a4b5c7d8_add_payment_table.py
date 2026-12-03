"""add payment table

Revision ID: e6f3a4b5c7d8
Revises: d5e2f3a4b6c7
Create Date: 2026-08-19 12:00:00.000000

Additive migration for Phase-2 T6: the ``payment`` metadata sidecar (SPEC §3 Q5 addition, §10).
Hand-written for determinism, matching the T2 order-table migration style. The ``method`` enum
renders as VARCHAR + CHECK (non-native), consistent with ``payment_method``/``payment_status`` on
``order``; it uses a distinct enum name (``payment_record_method``) so its CHECK never collides
with ``order``'s. ``order_id`` is unique — one payment record per order.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e6f3a4b5c7d8"
down_revision: str | None = "d5e2f3a4b6c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PAYMENT_METHOD_ENUM = sa.Enum(
    "bank_transfer",
    "cash_on_delivery",
    "cash_on_pickup",
    "card",
    name="payment_record_method",
    native_enum=False,
    create_constraint=True,
    length=32,
)


def upgrade() -> None:
    op.create_table(
        "payment",
        sa.Column("order_id", sa.UUID(), nullable=False),
        sa.Column("method", _PAYMENT_METHOD_ENUM, nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("surcharge", sa.BigInteger(), nullable=False),
        sa.Column("provider_reference", sa.String(length=255), nullable=True),
        sa.Column("receipt_url", sa.String(length=1024), nullable=True),
        sa.Column("verified_by", sa.String(length=128), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["order.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_payment_order_id"), "payment", ["order_id"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_payment_order_id"), table_name="payment")
    op.drop_table("payment")
