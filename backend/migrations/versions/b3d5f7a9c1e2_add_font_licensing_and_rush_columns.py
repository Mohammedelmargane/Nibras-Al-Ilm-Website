"""add design_font.licensing_fee, cart.is_rush and order.is_rush

Completes SPEC §4's configured-stole formula, whose last two terms —
``font_licensing_surcharge(fonts)`` and ``rush_fee(if requested)`` — had never been built (audited
2026-09-11; the omission was noted only in ``docs/phases/phase-5.md`` and never reached the gap
register).

``design_font.licensing_fee`` is the per-family charge for using a licensed font, integer dirham,
the column ``vinyl_color.price_per_press`` already is for a press pass: a rate that belongs to the
row it describes, not to a Setting keyed by a name (Rule 4). ``NOT NULL DEFAULT 0`` because §4
calls the term "optional, usually zero" — every existing font is licence-free until the shop says
otherwise, so the backfill is the default and there is nothing to migrate.

``cart.is_rush`` / ``order.is_rush`` are §4's "if requested". The flag lives on the **cart**, beside
``coupon_id``, because that is where this codebase already keeps an order-level pricing modifier and
because the cart is what ``services/cart.price_cart`` re-prices: a rush flag carried only on the
checkout request would be priced by the server and not by the cart the customer was looking at, so
every rush order would trip the §4 409 re-confirm. ``order.is_rush`` is the frozen answer, recorded
for the same reason every other pricing input is frozen on the order (§3) — the shop has to know
which jobs were sold as rush after the Setting behind the fee has moved.

Revision ID: b3d5f7a9c1e2
Revises: a2c4e6b8d0f1
Create Date: 2026-09-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3d5f7a9c1e2"
down_revision: str | None = "a2c4e6b8d0f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "design_font",
        sa.Column("licensing_fee", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.add_column(
        "cart",
        sa.Column("is_rush", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "order",
        sa.Column("is_rush", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("order", "is_rush")
    op.drop_column("cart", "is_rush")
    op.drop_column("design_font", "licensing_fee")
