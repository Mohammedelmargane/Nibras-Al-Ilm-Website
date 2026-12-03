"""Shared mapping mixins for ORM models (SPEC §3).

Three small, composable mixins keep the model classes free of repeated column
boilerplate: timestamps for every row, and the two primary-key conventions this
project uses — UUID PKs for customer-facing rows and integer identity PKs for the
internal catalogue lookup tables (CONVENTIONS §3).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column


class TimestampMixin:
    """``created_at`` / ``updated_at`` maintained by the database."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class UUIDPKMixin:
    """UUID primary key for customer-facing rows (SPEC §3: ``User``, ``Address``, …)."""

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )


class IntPKMixin:
    """Integer identity primary key for internal catalogue lookup tables."""

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
