"""add order.customer_phone_alt

An optional second phone number, collected at checkout beside the main one (product owner,
2026-09-16). It is a backup contact for staff and the courier only: order tracking (§13.8) and the
WhatsApp messages keep using ``customer_phone``, so this column changes nothing about who can open
an order. Nullable because most customers give one number, and every order placed before today has
none.

Revision ID: e7a9c1d3f5b8
Revises: d6f8a0b2c4e7
Create Date: 2026-09-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7a9c1d3f5b8"
down_revision: str | None = "d6f8a0b2c4e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("order", sa.Column("customer_phone_alt", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("order", "customer_phone_alt")
