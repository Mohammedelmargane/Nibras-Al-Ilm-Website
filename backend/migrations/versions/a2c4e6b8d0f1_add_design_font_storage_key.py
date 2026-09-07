"""add design_font.storage_key

Phase-7 T12 (Q18): storage is the source of truth for a design font, and the render/measure tier
reads the binary **back** through the ``StorageBackend`` to shape with it. ``file_path`` is the
public URL (§13.3) and cannot be reversed into an object once storage is S3, so the key is recorded
alongside it — the same column, added for the same reason, as ``production_file.storage_key``
(``e2f3a4b5c6d7``) and ``uploaded_asset.storage_key`` (``b4d6f8a1c3e5``).

Nullable, and backfilled rather than left empty: every font object this codebase has ever written
lives under the ``fonts/`` prefix — the admin route composes ``fonts/<uuid>.<ext>`` and the seed
``fonts/<family>.woff2`` — so the key of an existing row is ``fonts/`` plus the last path segment of
its URL. Deriving it that way rather than stripping a configured base URL keeps the migration
independent of ``STORAGE_LOCAL_BASE_URL``, which a deployment may since have moved. A row the
pattern does not match keeps a NULL key and resolves from the shipped bundle exactly as before —
the pre-T12 behaviour, not a new failure.

Revision ID: a2c4e6b8d0f1
Revises: d4f6a8c1b3e5
Create Date: 2026-09-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a2c4e6b8d0f1"
down_revision: str | None = "d4f6a8c1b3e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("design_font", sa.Column("storage_key", sa.String(length=1024), nullable=True))
    op.execute(
        sa.text(
            "UPDATE design_font "
            "SET storage_key = 'fonts/' || substring(file_path from '[^/]+$') "
            "WHERE storage_key IS NULL AND file_path LIKE '%/fonts/%'"
        )
    )


def downgrade() -> None:
    op.drop_column("design_font", "storage_key")
