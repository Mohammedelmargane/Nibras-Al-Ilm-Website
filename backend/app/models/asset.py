"""UploadedAsset — a customer-supplied image (SPEC §3, §5.7, §9, §13).

§5.7 lets a customer place their own image on a stole (sublimation only — vinyl cannot reproduce a
photograph). This is the row that holds one: the stored file, what it is, and the **preflight
result** that says whether it is sharp enough to print. The canvas never carries the image bytes; a
design object references an asset by the URL this server issued, which is what will let the T10
validator prove an image ``src`` is ours rather than an arbitrary address the renderer would fetch
(Rule 3).

**Rule 1: an uploaded image is a *source asset*, never an artefact.** Nothing here is a print file.
The sublimation transfer embeds these bytes at true physical size in the server-side render (§6,
T10); this row is only the input.

Customer-facing → UUID primary key (CONVENTIONS §3), like ``Design``/``Order``. Ownership mirrors
``Design`` exactly (Phase-3 Q6): a registered ``user_id`` **or** a guest ``session_id`` — §3 names
only ``user_id``, but the configurator is usable by guests and §13.8 permits guest checkout, so
requiring an account to place an image would put a login wall in the middle of the editor.

``preflight_result`` is §9's structured result shape reused for the one check the configurator
needs today: the intrinsic pixel dimensions and the §5.7 DPI thresholds in force, from which the
largest printable placement follows. The §5.7 rule is stated **at placed size**, which upload time
does not know — so this column records what the file *is*, and the report at a given placed size is
recomputed on demand (``services/assets.report_for``) and again by the T10 validator on every quote.

**Since Phase-7 T3 the column is a discriminated record, and its ``kind`` says which.** No schema
change was needed and none was made — the JSONB was already the right shape:

* ``kind = "image_dpi"`` — the §5.7 record above, written by ``services/assets.build_preflight``
  for a configurator image the customer places on a stole.
* ``kind = "artwork"`` — the §9 record, written by ``services/preflight.preflight_artwork`` for a
  finished print file on an upload order: the file's profile (pages, page size, colour mode, bleed,
  fonts, transparency, embedded raster placements), the stored preview, and the six findings.

The two are read by two different functions and never by each other. ``assets.report_for`` raises
``UnreadableAsset`` on an artwork record, which ``design_validation`` maps to ``UNRENDERABLE``, and
that is the **safe direction**: a §9 print file is not a thing to place on a stole, so an attempt to
reference one as a design image must fail rather than be judged by a rule written for something
else. ``preflight.findings_for`` raises ``CorruptArtwork`` in the mirror case, for the mirror
reason — an asset whose preflight cannot be read must never be reported as clean.

``acknowledged_warnings`` / ``acknowledged_at`` are §9's *"record the customer's acknowledgement of
each warning"* (Phase-7 T5, D10). They hold the **server's** computed warning codes at the moment
the customer added the line to their cart, never the list the client sent: a client-supplied
"acknowledged" flag is a record that the customer clicked, never a reason to skip a check (Rule 3).
They live here as well as in the frozen ``OrderItem.artwork_snapshot`` so that a customer who
acknowledges, leaves and comes back does not lose it — a cart line is rebuilt on every re-price, so
the cart is not a place state can be kept.

``virus_scan_status`` is written by ``services/virusscan`` (Phase-7 T4, §9), which is the **only**
writer. A fresh upload is recorded ``pending`` and an RQ job advances it; ``pending`` therefore
means "not cleared", covering both "not scanned yet" and "no scanner is configured", and the §9
staff-access gate refuses on it either way. An ``infected`` row's object has been moved out of the
public ``assets/`` prefix and under ``quarantine/`` before the column was set.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPKMixin
from app.models.user import User


class VirusScanStatus(enum.StrEnum):
    """Where an asset stands with the §9 virus scan.

    ``pending`` is the **refused** state, not a neutral one: it covers "the job has not run yet"
    *and* "this deployment has no scanner", and the §9 gate treats both the same way (fail closed,
    phase-7 Q7/D15). Only ``clean`` opens it. Written solely by ``services/virusscan.record_scan``.
    """

    pending = "pending"
    clean = "clean"
    infected = "infected"


class UploadedAsset(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "uploaded_asset"

    # Registered owner (nullable — guests own via session_id below). SET NULL so a deleted account
    # doesn't erase the asset, matching Design.user_id / Order.user_id.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Guest owner: the opaque Redis session id, exactly like Design.session_id (Phase-3 Q6).
    session_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # What the customer called the file. Displayed back to them and carried into the §9 preflight
    # report; it decides NOTHING — the type comes from the magic bytes (§13.6).
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # A stored URL, never base64 (§13.3), like Design.thumbnail_url / ProductionFile.file_url.
    stored_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    # The StorageBackend key the bytes live under. `stored_url` is the public address and cannot be
    # reversed into an object, so the handle is stored alongside it — the same reason
    # ProductionFile.storage_key exists. The T10 sublimation render reads the image back through it.
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    # The SNIFFED content type (app/core/imagetype), never the client's declared one (§13.6).
    mime: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    # The §9-shaped preflight record: intrinsic pixels + the §5.7 thresholds in force + the largest
    # placement each allows. See the module docstring for why it is not a pass/fail verdict.
    preflight_result: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # §9's acknowledgement (D10): the warning codes in force when this file was put in a cart, and
    # when that happened. Null = "never acknowledged" — which is every §5.7 configurator image and
    # every artwork file that has not reached a cart yet.
    acknowledged_warnings: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Structural non-native enum (VARCHAR + CHECK), like print_method / production_file_kind —
    # clean downgrade, no orphan PG type. Nothing writes anything but `pending` until Phase 7 (§9).
    virus_scan_status: Mapped[VirusScanStatus] = mapped_column(
        Enum(
            VirusScanStatus,
            native_enum=False,
            create_constraint=True,
            name="virus_scan_status",
            length=32,
        ),
        default=VirusScanStatus.pending,
        nullable=False,
    )

    user: Mapped[User | None] = relationship("User")
