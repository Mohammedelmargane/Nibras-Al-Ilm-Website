"""ProductionFile — the rendered manufacturing artefacts of a configured order (SPEC §3, §8).

Phase 4 renders the print artefacts **server-side at true physical dimensions** from the frozen
``OrderItem.design_json`` snapshot (Rule 1's output half); each rendered file — a sublimation
transfer PDF, a per-colour vinyl cut SVG, a weeding guide, the proof PDF, the job sheet — is
recorded as a ``ProductionFile`` row hanging off the ``OrderItem`` it was rendered from. The FK
targets the frozen snapshot, **never a live ``Design``** (Rule 3): the snapshot is the render
source, so if the item is gone the files are meaningless (CASCADE).

``kind`` covers the five artefact families the render pipeline emits. SPEC §3's example list names
only three (``sublimation_transfer``/``vinyl_cut``/``proof``); the phase-4 breakdown expands it
because the weeding guide (T8) and job sheet (T9) are also stored as ``ProductionFile`` rows. It
is a structural non-native enum (VARCHAR + CHECK), like ``order_status``/``print_method``/
``vinyl_finish`` — a clean downgrade, no orphan PG type.

Internal, staff-facing rows always reached through the parent ``order_item`` → integer PK, like
``OrderEvent`` (CONVENTIONS §3; the customer reaches the proof via ``Order.proof_token``, never a
``ProductionFile.id``). ``file_url`` is a **stored URL, never base64** (§13.3), like
``Design.thumbnail_url``. A production file is immutable once written (regeneration creates new
rows, cleared by the T10 job), so it carries the single ``generated_at`` timestamp SPEC §3 names
rather than the created/updated pair.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import IntPKMixin

if TYPE_CHECKING:
    from app.models.order import OrderItem


class ProductionFileKind(enum.StrEnum):
    """The five rendered artefact families (§6). Extends §3's three-value example with the
    weeding guide (T8) and job sheet (T9), which are also stored as ProductionFile rows."""

    sublimation_transfer = "sublimation_transfer"
    vinyl_cut = "vinyl_cut"
    weeding_guide = "weeding_guide"
    proof = "proof"
    job_sheet = "job_sheet"


class ProductionFile(IntPKMixin, Base):
    __tablename__ = "production_file"

    # The frozen snapshot this artefact was rendered from (Rule 3). CASCADE: the files are
    # meaningless without the item they describe.
    order_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order_item.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Structural non-native enum (VARCHAR + CHECK), like order_status — clean downgrade.
    kind: Mapped[ProductionFileKind] = mapped_column(
        Enum(
            ProductionFileKind,
            native_enum=False,
            create_constraint=True,
            name="production_file_kind",
            length=32,
        ),
        nullable=False,
    )
    # Set only on a per-colour vinyl cut file; null for the whole-design artefacts (§3).
    color_hex: Mapped[str | None] = mapped_column(String(9), nullable=True)
    # A stored URL, never base64 (§13.3), like Design.thumbnail_url.
    file_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    # The StorageBackend key the artefact lives under — the internal handle the §6 ZIP download
    # reads back and regeneration deletes. `file_url` is the public address and cannot be reversed
    # into an object once storage is S3 (signed URLs), so the key is recorded alongside it.
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    # The one timestamp §3 names; a rendered artefact is immutable once written.
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    order_item: Mapped[OrderItem] = relationship("OrderItem", back_populates="production_files")
