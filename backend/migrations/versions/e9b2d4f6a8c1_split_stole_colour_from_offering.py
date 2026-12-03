"""split stole colour from the purchasable offering

Revision ID: e9b2d4f6a8c1
Revises: d7f1b3c5e9a4
Create Date: 2026-08-28 20:00:00.000000

Style and colour become two dimensions of the same product (product owner, 2026-08-28). The colour
facts move to ``stole_colour``; ``stole_base`` keeps its name and primary key and becomes the
**style x colour availability matrix**, one row per pair the shop actually sells, carrying that
pair's price.

**Every existing ``stole_base`` row keeps its id**, which is what makes this safe: ``Design``,
``OrderItem.design_json`` and the quote request all name a stole by that id, so a saved design opens
onto the same colour, the same cut and the same price it was created with. The backfill inserts one
``stole_colour`` per distinct ``(name_en, hex, fabric_type, allowed_methods)`` already present and
repoints each row at it — colours that were duplicated across rows collapse to one, which is the
whole point of the split.

Downgrade folds the colour columns back onto ``stole_base``. That is lossless for the rows this
migration produced. It cannot be lossless in general — two offerings of one colour in different
styles become two rows carrying the same colour again — but no data is lost, only the normalisation.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e9b2d4f6a8c1"
down_revision: str | None = "d7f1b3c5e9a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "stole_colour",
        sa.Column("name_ar", sa.String(length=255), nullable=False),
        sa.Column("name_en", sa.String(length=255), nullable=False),
        sa.Column("hex", sa.String(length=9), nullable=False),
        sa.Column("fabric_type", sa.String(length=64), nullable=False),
        sa.Column("allowed_methods", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", sa.BigInteger(), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
    )

    op.add_column("stole_base", sa.Column("stole_colour_id", sa.Integer(), nullable=True))
    _backfill_colours()
    op.alter_column("stole_base", "stole_colour_id", nullable=False)
    op.create_index(
        op.f("ix_stole_base_stole_colour_id"), "stole_base", ["stole_colour_id"], unique=False
    )
    op.create_foreign_key(
        "fk_stole_base_stole_colour_id",
        "stole_base",
        "stole_colour",
        ["stole_colour_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_stole_base_colour_style", "stole_base", ["stole_colour_id", "stole_style_id"]
    )

    op.drop_column("stole_base", "allowed_methods")
    op.drop_column("stole_base", "fabric_type")
    op.drop_column("stole_base", "hex")
    op.drop_column("stole_base", "name_en")
    op.drop_column("stole_base", "name_ar")


def _backfill_colours() -> None:
    """One colour per distinct fabric already in ``stole_base``; repoint each row at it."""
    bind = op.get_bind()
    colours = bind.execute(
        sa.text(
            "SELECT DISTINCT name_ar, name_en, hex, fabric_type, allowed_methods "
            "FROM stole_base ORDER BY name_en"
        )
    ).all()

    for name_ar, name_en, hex_, fabric_type, allowed_methods in colours:
        colour_id = bind.execute(
            sa.text(
                "INSERT INTO stole_colour (name_ar, name_en, hex, fabric_type, allowed_methods, "
                "is_active) VALUES (:name_ar, :name_en, :hex, :fabric, CAST(:methods AS jsonb), "
                "true) RETURNING id"
            ),
            {
                "name_ar": name_ar,
                "name_en": name_en,
                "hex": hex_,
                "fabric": fabric_type,
                # JSONB round-trips as a Python list, so it goes back in as JSON text and is cast.
                "methods": json.dumps(allowed_methods),
            },
        ).scalar_one()
        bind.execute(
            sa.text(
                "UPDATE stole_base SET stole_colour_id = :colour_id WHERE name_en = :name_en "
                "AND hex = :hex AND fabric_type = :fabric"
            ),
            {"colour_id": colour_id, "name_en": name_en, "hex": hex_, "fabric": fabric_type},
        )


def downgrade() -> None:
    op.add_column("stole_base", sa.Column("name_ar", sa.String(length=255), nullable=True))
    op.add_column("stole_base", sa.Column("name_en", sa.String(length=255), nullable=True))
    op.add_column("stole_base", sa.Column("hex", sa.String(length=9), nullable=True))
    op.add_column("stole_base", sa.Column("fabric_type", sa.String(length=64), nullable=True))
    op.add_column(
        "stole_base",
        sa.Column("allowed_methods", sa.dialects.postgresql.JSONB(), nullable=True),
    )

    op.execute(
        "UPDATE stole_base b SET name_ar = c.name_ar, name_en = c.name_en, hex = c.hex, "
        "fabric_type = c.fabric_type, allowed_methods = c.allowed_methods "
        "FROM stole_colour c WHERE b.stole_colour_id = c.id"
    )
    for column in ("name_ar", "name_en", "hex", "fabric_type", "allowed_methods"):
        op.alter_column("stole_base", column, nullable=False)

    op.drop_constraint("uq_stole_base_colour_style", "stole_base", type_="unique")
    op.drop_constraint("fk_stole_base_stole_colour_id", "stole_base", type_="foreignkey")
    op.drop_index(op.f("ix_stole_base_stole_colour_id"), table_name="stole_base")
    op.drop_column("stole_base", "stole_colour_id")
    op.drop_table("stole_colour")
