"""add order number counter

Revision ID: a7b8c9d0e1f2
Revises: e6f3a4b5c7d8
Create Date: 2026-08-19 16:00:00.000000

Additive migration for Phase-2 T8: the ``order_number_counter`` support table backing the
per-year ``NB-YYYY-NNNN`` order number (Q8). One row per year; checkout allocates the next value
with an atomic ``INSERT … ON CONFLICT (year) DO UPDATE`` so concurrent checkouts can't collide.
Hand-written for determinism, matching the T2/T6 migration style.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7b8c9d0e1f2"
down_revision: str | None = "e6f3a4b5c7d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "order_number_counter",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("next_value", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("year"),
    )


def downgrade() -> None:
    op.drop_table("order_number_counter")
