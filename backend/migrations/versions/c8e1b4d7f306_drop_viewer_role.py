"""drop the unused `viewer` user role

Revision ID: c8e1b4d7f306
Revises: b7d3f1a9c2e6
Create Date: 2026-09-04 15:10:00.000000

Phase-7 review decision D1 (``docs/decisions/phase-7-decisions.md``, Q10). SPEC §11 names a
``viewer`` role and never scopes it; no route ever accepted it, and with no admin
user-management router such an account could only be created by hand-written SQL.

``role`` is VARCHAR + CHECK (non-native enum, the ``product_type`` pattern), so removing a
member means replacing the constraint rather than altering a PG enum type.

**No data is converted, and that is deliberate.** Every database was counted read-only before
this migration was written (2026-09-04): ``nibras_dev`` one user, ``admin``; ``nibras_test``
none; ``nibras_scratch`` one user, ``admin`` — **zero** ``viewer`` rows anywhere. Rather than
carry a silent ``UPDATE … SET role = 'customer'`` that would demote a real account without
telling anyone, the upgrade **refuses to run** if it finds one, naming the count. On the data
that actually exists this is a no-op; on data that does not, failing loudly is the safe
direction, because turning a staff account into a customer is not a decision a migration should
take on its own.

The downgrade restores the four-member constraint and needs no data step: nothing this
migration ran can have created a ``viewer`` row.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8e1b4d7f306"
down_revision: str | None = "b7d3f1a9c2e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONSTRAINT = "user_role"
_WITHOUT_VIEWER = ("admin", "production_staff", "customer")
_WITH_VIEWER = ("admin", "production_staff", "viewer", "customer")


def _check(roles: tuple[str, ...]) -> str:
    """The CHECK body SQLAlchemy's non-native Enum renders, spelled out for the raw op."""
    allowed = ", ".join(f"'{role}'" for role in roles)
    return f"role IN ({allowed})"


def upgrade() -> None:
    stranded = op.get_bind().scalar(sa.text("SELECT count(*) FROM \"user\" WHERE role = 'viewer'"))
    if stranded:
        raise RuntimeError(
            f"{stranded} user row(s) still hold role 'viewer'. This migration deliberately "
            "refuses to guess what those accounts become — demoting a staff account to "
            "'customer' silently is not a migration's decision. Reassign them explicitly "
            "(admin, production_staff or customer), then re-run. See "
            "docs/decisions/phase-7-decisions.md D1."
        )
    op.drop_constraint(_CONSTRAINT, "user", type_="check")
    op.create_check_constraint(_CONSTRAINT, "user", _check(_WITHOUT_VIEWER))


def downgrade() -> None:
    op.drop_constraint(_CONSTRAINT, "user", type_="check")
    op.create_check_constraint(_CONSTRAINT, "user", _check(_WITH_VIEWER))
