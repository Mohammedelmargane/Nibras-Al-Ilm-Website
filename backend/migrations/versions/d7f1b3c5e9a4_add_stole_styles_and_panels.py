"""add stole styles and per-panel geometry

Revision ID: d7f1b3c5e9a4
Revises: c5e7a9b1d3f2
Create Date: 2026-08-28 16:00:00.000000

Stole geometry becomes a **style**: a named set of panels, each with its own dimensions and its own
text behaviour. ``c5e7a9b1d3f2`` could only describe ``panel_count`` copies of one platen, which
cannot express a three-place stole whose sides are 250 x 1600 and whose back is 450 x 450.

``stole_base`` loses ``print_area_width_mm``, ``print_area_height_mm``, ``panel_count`` and
``panel_gap_mm``, and gains ``stole_style_id``.

**The backfill preserves every existing stole's exact layout**, which is what keeps saved designs
opening and rendering identically: object coordinates are absolute canvas millimetres, so any shift
in where a panel starts would silently move a customer's design. One style is therefore created per
*distinct* ``(width, height, panel_count, gap)`` tuple actually present in the table, and each row
is pointed at the style matching the geometry it already had — rather than assuming every stole
shares one platen. The roles follow ``core.panels.uniform_specs``: a single panel is a BAND, two or
more are LEFT, RIGHT, BACK.

Downgrade restores the four columns from the style's *first* panel and its panel count, which is
lossless for any style this migration created and for any uniform style added since. A style with
differing panel sizes cannot be represented by the old shape at all, so the downgrade refuses
rather than silently truncating a customer's back panel to a side panel's dimensions.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d7f1b3c5e9a4"
down_revision: str | None = "c5e7a9b1d3f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Mirrors `core.panels`: the pre-style geometry was always tall side strips, text along the length,
# one line, aligned to the start. Spelled out rather than imported so the migration keeps describing
# the schema as it was at this revision even if the enum grows later.
_ALONG_LENGTH = "ALONG_LENGTH"
_SINGLE_LINE = "SINGLE_LINE_AUTOFIT"
_ALIGN_START = "start"
_UNIFORM_ROLES = ("LEFT", "RIGHT", "BACK")


def upgrade() -> None:
    op.create_table(
        "stole_style",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name_ar", sa.String(length=255), nullable=False),
        sa.Column("name_en", sa.String(length=255), nullable=False),
        sa.Column("panel_gap_mm", sa.Integer(), server_default="0", nullable=False),
        sa.Column("cross_align", sa.String(length=16), server_default="TOP", nullable=False),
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
    op.create_index(op.f("ix_stole_style_code"), "stole_style", ["code"], unique=True)

    op.create_table(
        "stole_panel",
        sa.Column("stole_style_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("print_area_width_mm", sa.Integer(), nullable=False),
        sa.Column("print_area_height_mm", sa.Integer(), nullable=False),
        sa.Column("orientation", sa.String(length=16), nullable=False),
        sa.Column("line_policy", sa.String(length=24), nullable=False),
        sa.Column("default_align", sa.String(length=8), nullable=False),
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
        sa.ForeignKeyConstraint(["stole_style_id"], ["stole_style.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_stole_panel_stole_style_id"), "stole_panel", ["stole_style_id"], unique=False
    )

    op.add_column("stole_base", sa.Column("stole_style_id", sa.Integer(), nullable=True))
    _backfill_styles()
    op.alter_column("stole_base", "stole_style_id", nullable=False)
    op.create_index(
        op.f("ix_stole_base_stole_style_id"), "stole_base", ["stole_style_id"], unique=False
    )
    op.create_foreign_key(
        "fk_stole_base_stole_style_id",
        "stole_base",
        "stole_style",
        ["stole_style_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_column("stole_base", "panel_gap_mm")
    op.drop_column("stole_base", "panel_count")
    op.drop_column("stole_base", "print_area_height_mm")
    op.drop_column("stole_base", "print_area_width_mm")


def _backfill_styles() -> None:
    """One style per distinct geometry already in ``stole_base``; point each row at its own."""
    bind = op.get_bind()
    geometries = bind.execute(
        sa.text(
            "SELECT DISTINCT print_area_width_mm, print_area_height_mm, panel_count, panel_gap_mm "
            "FROM stole_base ORDER BY print_area_width_mm, print_area_height_mm, panel_count, "
            "panel_gap_mm"
        )
    ).all()

    for index, (width, height, count, gap) in enumerate(geometries):
        # The first (and, in practice, only) geometry keeps the plain name; any further one is
        # suffixed so a shop can see there was more than one platen in use and rename them.
        suffix = "" if index == 0 else f"_{index + 1}"
        code = ("AMERICAN" if count == 1 else "STANDARD") + suffix
        style_id = bind.execute(
            sa.text(
                "INSERT INTO stole_style (code, name_ar, name_en, panel_gap_mm, cross_align, "
                "is_active) VALUES (:code, :name_ar, :name_en, :gap, 'TOP', true) RETURNING id"
            ),
            {
                "code": code,
                "name_ar": "أمريكي" if count == 1 else "قياسي",
                "name_en": "American" if count == 1 else "Standard",
                "gap": gap,
            },
        ).scalar_one()

        roles = (
            ["BAND"]
            if count == 1
            else [
                _UNIFORM_ROLES[position] if position < len(_UNIFORM_ROLES) else "BACK"
                for position in range(count)
            ]
        )
        for position, role in enumerate(roles):
            bind.execute(
                sa.text(
                    "INSERT INTO stole_panel (stole_style_id, position, role, "
                    "print_area_width_mm, print_area_height_mm, orientation, line_policy, "
                    "default_align) VALUES (:style_id, :position, :role, :width, :height, "
                    ":orientation, :line_policy, :align)"
                ),
                {
                    "style_id": style_id,
                    "position": position,
                    "role": role,
                    "width": width,
                    "height": height,
                    "orientation": _ALONG_LENGTH,
                    "line_policy": _SINGLE_LINE,
                    "align": _ALIGN_START,
                },
            )

        bind.execute(
            sa.text(
                "UPDATE stole_base SET stole_style_id = :style_id WHERE print_area_width_mm = "
                ":width AND print_area_height_mm = :height AND panel_count = :count AND "
                "panel_gap_mm = :gap"
            ),
            {"style_id": style_id, "width": width, "height": height, "count": count, "gap": gap},
        )


def downgrade() -> None:
    op.add_column("stole_base", sa.Column("print_area_width_mm", sa.Integer(), nullable=True))
    op.add_column("stole_base", sa.Column("print_area_height_mm", sa.Integer(), nullable=True))
    op.add_column(
        "stole_base", sa.Column("panel_count", sa.Integer(), server_default="1", nullable=False)
    )
    op.add_column(
        "stole_base", sa.Column("panel_gap_mm", sa.Integer(), server_default="0", nullable=False)
    )

    bind = op.get_bind()
    # A style whose panels differ in size has no representation in the old shape. Truncating it to
    # the first panel's dimensions would move a customer's back-panel ink onto a side panel's
    # geometry, so this refuses instead (§13.1 — never silently correct).
    mixed = (
        bind.execute(
            sa.text(
                "SELECT s.code FROM stole_style s JOIN stole_panel p ON p.stole_style_id = s.id "
                "GROUP BY s.id, s.code HAVING COUNT(DISTINCT (p.print_area_width_mm, "
                "p.print_area_height_mm)) > 1"
            )
        )
        .scalars()
        .all()
    )
    if mixed:
        raise RuntimeError(
            "cannot downgrade: styles with differing panel sizes have no pre-style representation: "
            + ", ".join(mixed)
        )

    bind.execute(
        sa.text(
            "UPDATE stole_base b SET print_area_width_mm = g.width, print_area_height_mm = "
            "g.height, panel_count = g.count, panel_gap_mm = g.gap FROM (SELECT s.id AS style_id, "
            "MIN(p.print_area_width_mm) AS width, MIN(p.print_area_height_mm) AS height, "
            "COUNT(p.id) AS count, MIN(s.panel_gap_mm) AS gap FROM stole_style s JOIN stole_panel p "
            "ON p.stole_style_id = s.id GROUP BY s.id) g WHERE b.stole_style_id = g.style_id"
        )
    )
    op.alter_column("stole_base", "print_area_width_mm", nullable=False)
    op.alter_column("stole_base", "print_area_height_mm", nullable=False)

    op.drop_constraint("fk_stole_base_stole_style_id", "stole_base", type_="foreignkey")
    op.drop_index(op.f("ix_stole_base_stole_style_id"), table_name="stole_base")
    op.drop_column("stole_base", "stole_style_id")
    op.drop_index(op.f("ix_stole_panel_stole_style_id"), table_name="stole_panel")
    op.drop_table("stole_panel")
    op.drop_index(op.f("ix_stole_style_code"), table_name="stole_style")
    op.drop_table("stole_style")
