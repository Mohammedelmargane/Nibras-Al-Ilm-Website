"""remove the cash-on-delivery surcharge

SPEC §10 gives cash on delivery "a configurable per-zone surcharge". The product owner decided on
2026-09-15 that paying on delivery costs the customer nothing extra, and chose removing the feature
over setting the fee to zero. So the three places the fee lived go:

* ``shipping_zone.cod_surcharge`` — the per-zone value;
* the ``shipping.cod_surcharge`` ``Setting`` row — the shop-wide fallback;
* ``payment.surcharge`` — what a placed order was charged on top of its total.

The COD **order cap** (``shipping_zone.cod_max_total``, ``shipping.cod_max_total``) is untouched.

A placed order loses nothing it is owed: ``payment.amount`` already had the surcharge folded in, and
it is kept. Only the itemisation of that amount is dropped.

``downgrade`` restores the columns (a zone's value as NULL, a payment's as 0) but not the Setting
row or the historical values — those were data, and the upgrade removed them.

Revision ID: d6f8a0b2c4e7
Revises: c4e6a8b0d2f3
Create Date: 2026-09-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d6f8a0b2c4e7"
down_revision: str | None = "c4e6a8b0d2f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("shipping_zone", "cod_surcharge")
    op.drop_column("payment", "surcharge")
    op.execute("DELETE FROM setting WHERE key = 'shipping.cod_surcharge'")


def downgrade() -> None:
    op.add_column(
        "payment",
        sa.Column("surcharge", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.alter_column("payment", "surcharge", server_default=None)
    op.add_column("shipping_zone", sa.Column("cod_surcharge", sa.BigInteger(), nullable=True))
