"""User and Address (SPEC §3 "Commerce support").

Customer-facing rows → UUID primary keys (CONVENTIONS §3). A guest is simply a session
without a ``User`` row (Q4); registered accounts carry a ``password_hash`` (argon2, §13.7)
and a ``role`` for RBAC (§11). The auth columns were deferred out of T3 and are added here
(T4) by an additive migration.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import Boolean, Enum, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPKMixin


class UserRole(enum.StrEnum):
    """RBAC roles (SPEC §11). A structural enum, not a data-driven business rule — so it
    lives in code like ``ProductType``, unlike colours/methods/prices which are DB rows
    (Rule 4).

    §11 also names a ``viewer`` role and never scopes it. It was **removed** at the Phase-7
    review (2026-09-04, ``docs/decisions/phase-7-decisions.md`` D1): no route ever accepted it,
    and with no admin user-management router a viewer account could only be created by
    hand-written SQL — a role that cannot be created is not a role. Re-adding it is an enum line
    plus a constraint migration; the user-management router it would need is the actual work.
    """

    admin = "admin"
    production_staff = "production_staff"
    customer = "customer"


class User(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "user"

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # argon2 hash (§13.7); never a plaintext password. Length covers argon2id encoded form.
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # VARCHAR + CHECK (non-native enum), matching the T3 product_type pattern — value is
    # enforced at the DB and downgrade drops cleanly with the column (no orphan PG type).
    role: Mapped[UserRole] = mapped_column(
        Enum(
            UserRole,
            native_enum=False,
            create_constraint=True,
            name="user_role",
            length=32,
        ),
        server_default=UserRole.customer.value,
        nullable=False,
    )

    addresses: Mapped[list[Address]] = relationship(
        "Address",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class Address(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "address"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recipient_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    line1: Mapped[str] = mapped_column(String(512), nullable=False)
    line2: Mapped[str | None] = mapped_column(String(512), nullable=True)
    city: Mapped[str] = mapped_column(String(128), nullable=False)
    region: Mapped[str] = mapped_column(String(128), nullable=False)
    notes: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    user: Mapped[User] = relationship("User", back_populates="addresses")
