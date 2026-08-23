"""add order.proof_reminder_sent_at

§8 asks for a configurable auto-reminder when a proof sits unapproved for 24 hours. The sweep runs
on a schedule, so it needs to know a reminder has already gone out — otherwise it re-sends on every
tick. Stamped when the reminder fires, cleared when a new proof is sent.

Revision ID: f4a5b6c7d8e9
Revises: e2f3a4b5c6d7
Create Date: 2026-08-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "f4a5b6c7d8e9"
down_revision: str | None = "e2f3a4b5c6d7"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "order",
        sa.Column("proof_reminder_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("order", "proof_reminder_sent_at")
