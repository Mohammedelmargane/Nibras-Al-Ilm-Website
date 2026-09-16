"""add design.brief

The guided order flow (T43, product owner 2026-09-16): a customer answers steps — the cut, the
colour, the print method, what goes on each side — and the server lays that out as an ordinary
design. This column keeps the answers themselves beside the canvas they produced, so the shop reads
the request rather than inferring it from artwork staff have since adjusted.

Null for every design drawn in the configurator, which is every design that exists today.

Revision ID: f1b3d5c7e9a2
Revises: e7a9c1d3f5b8
Create Date: 2026-09-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f1b3d5c7e9a2"
down_revision: str | None = "e7a9c1d3f5b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "design",
        sa.Column("brief", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("design", "brief")
