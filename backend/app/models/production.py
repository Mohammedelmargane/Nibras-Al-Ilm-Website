"""ProductionFile — the rendered manufacturing artefacts of a configured order (SPEC §3, §8).

Phase 4 renders the print artefacts **server-side at true physical dimensions** from the frozen
``OrderItem.design_json`` snapshot (Rule 1's output half); each rendered file — a sublimation
transfer PDF, a per-colour vinyl cut SVG, a weeding guide, the proof PDF, the job sheet — is
recorded as a ``ProductionFile`` row hanging off the ``OrderItem`` it was rendered from. The FK
targets the frozen snapshot, **never a live ``Design``** (Rule 3): the snapshot is the render
source, so if the item is gone the files are meaningless (CASCADE).

``kind`` covers the six artefact families the render pipeline emits. SPEC §3's example list names
only three (``sublimation_transfer``/``vinyl_cut``/``proof``); the phase-4 breakdown expands it
because the weeding guide (T8) and job sheet (T9) are also stored as ``ProductionFile`` rows, and
phase-6 T8 adds the §7 master index. It is a structural non-native enum (VARCHAR + CHECK), like
``order_status``/``print_method``/``vinyl_finish`` — a clean downgrade, no orphan PG type.

**Phase 6 makes one item many garments.** A class order manufactures one artefact set *per
graduate*, so a row says which unit it belongs to: ``unit_index`` (1-based, the §7 item 6 folder
index) and ``unit_label`` (that graduate's sanitised name). Both are null on the order-level
documents — the proof, the job sheet and the master index, which are rendered once for the whole
set (phase-6 Q15). They are columns rather than something parsed back out of ``storage_key``
because the ZIP layout is built from them: the download composes ``{index}_{name}`` from these two
fields, and §11's per-unit admin view queries by them.

Internal, staff-facing rows always reached through the parent ``order_item`` → integer PK, like
``OrderEvent`` (CONVENTIONS §3; the customer reaches the proof via ``Order.proof_token``, never a
``ProductionFile.id``). ``file_url`` is a **stored URL, never base64** (§13.3), like
``Design.thumbnail_url`` — but unlike that one it never leaves the server, because §13.5 keeps
production files off any public address. A production file is immutable once written (regeneration
creates new rows, cleared by the T10 job), so it carries the single ``generated_at`` timestamp
SPEC §3 names rather than the created/updated pair.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import IntPKMixin

if TYPE_CHECKING:
    from app.models.order import OrderItem


class ProductionFileKind(enum.StrEnum):
    """The six rendered artefact families (§6, §7). Extends §3's three-value example with the
    weeding guide (T8) and job sheet (T9), and with the §7 item 6 master index (phase-6 T8) —
    all stored as ProductionFile rows."""

    sublimation_transfer = "sublimation_transfer"
    vinyl_cut = "vinyl_cut"
    weeding_guide = "weeding_guide"
    proof = "proof"
    job_sheet = "job_sheet"
    master_index = "master_index"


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
    # The graduate this artefact was rendered for — §7 item 6's 1-based folder index. Null on the
    # order-level documents, which are rendered once for the whole set (phase-6 Q15).
    unit_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # That graduate's name, already sanitised into a folder-name component (phase-6 Q14) — Arabic
    # kept as Arabic, because the press operator matches the folder against the garment. Null both
    # on an order-level document and on a unit whose name sanitised to nothing, where the folder is
    # the zero-padded index alone.
    unit_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The backend's own address for the object, never base64 (§13.3). **Server-side only.** §13.5
    # forbids production files from being publicly reachable, so this is never returned by an API
    # and, under the local backend, is not a URL anything serves — `app.main` mounts only the
    # public prefixes. It is the record of where the object went; access goes through
    # `/admin/orders/{order_number}/production-files/{id}` or `/proof/{token}/file`.
    file_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    # The StorageBackend key the artefact lives under — the internal handle the §6 ZIP download and
    # both single-file routes read back, and regeneration deletes. `file_url` cannot be reversed
    # into an object once storage is S3 (signed URLs), so the key is recorded alongside it.
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    # The one timestamp §3 names; a rendered artefact is immutable once written.
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    order_item: Mapped[OrderItem] = relationship("OrderItem", back_populates="production_files")
