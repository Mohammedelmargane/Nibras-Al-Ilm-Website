"""add order_item_design_revision

The audit half of T37's staff design correction (SPEC §8, §11).

A customer who rejects a proof leaves the shop with nothing to do: the proof renders from the
**frozen** ``order_item.design_json`` and nothing in the system could write that column after
checkout, so re-sending produced a byte-identical proof of the design just rejected. T37 lets staff
correct the artwork on a placed order. This table is what makes that safe to allow.

§8's proof gate exists so the document the customer approved is the document that gets pressed.
Editing ``design_json`` moves the render source, so without a record of what it said before, the
complaint "this is not what I approved" would be unanswerable. ``order_event`` already records that
a correction happened, by whom and why; this records **what it was before**, which is the half that
settles the dispute.

``canvas_json`` alone, not the whole snapshot: a correction may change the artwork and nothing else
— the stole, the print method, the frozen panel geometry and the personalisation units are not
editable — so the rest of ``design_json`` is invariant across revisions, and storing it again would
imply it could have differed.

Revision ID: c4e6a8b0d2f3
Revises: b3d5f7a9c1e2
Create Date: 2026-09-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c4e6a8b0d2f3"
down_revision: str | None = "b3d5f7a9c1e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "order_item_design_revision",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("order_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("canvas_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["order_item_id"], ["order_item.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_order_item_design_revision_order_item_id"),
        "order_item_design_revision",
        ["order_item_id"],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_order_item_design_revision_order_item_id"),
        table_name="order_item_design_revision",
    )
    op.drop_table("order_item_design_revision")
