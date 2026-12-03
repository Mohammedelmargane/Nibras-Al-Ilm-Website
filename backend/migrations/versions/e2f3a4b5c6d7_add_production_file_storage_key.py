"""add production_file.storage_key

The §6 ZIP download reads previously stored artefacts back through the ``StorageBackend``, which
addresses objects by key. ``file_url`` is the public URL (§13.3) and cannot be reversed into a key
once storage is S3, so the key is recorded alongside it.

Revision ID: e2f3a4b5c6d7
Revises: d1a2b3c4e5f6
Create Date: 2026-08-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "e2f3a4b5c6d7"
down_revision: str | None = "d1a2b3c4e5f6"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # No production files exist yet in any environment (T10 is the first writer), so the column
    # lands NOT NULL directly rather than through a backfill.
    op.add_column(
        "production_file",
        sa.Column("storage_key", sa.String(length=1024), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("production_file", "storage_key")
