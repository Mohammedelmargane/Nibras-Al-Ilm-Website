"""Design — the customer-facing configurator record (SPEC §3 "Designs and orders").

A ``Design`` is a **first-class row, not a blob inside a cart item** (§3): storing it separately is
what enables save/resume, shareable links, reorder and (Phase 6) class-wide sharing. Customer-facing
→ UUID primary key (CONVENTIONS §3), like ``Cart``/``Order``. A design belongs to a registered
``user_id`` **or** a guest ``session_id`` (the Redis session id, exactly like the guest ``Cart`` —
Phase-3 decision Q6); it is resumable within the session by id and, from anywhere, by the
``share_token`` credential (the column + resume-by-token are cheap now; the self-service name-entry
*form* is Phase 6, §7).

``method`` is a structural non-native enum (``PrintMethod``, Q10) — the two spec'd methods behave
differently in code, so an enum; whether a *stole* allows a method is the data-driven gate on
``StoleBase.allowed_methods`` (Rule 4), re-validated by the T5 design validator, not the DB.

**Rule 1: ``canvas_json`` is a re-editing record, never a print file.** It is ``canvas.toJSON()``
persisted for reloading and re-pricing — no Phase-3 code path renders a manufacturing artefact from
it (production files are rendered server-side at physical dimensions in Phase 4, §6).
``thumbnail_url`` is a **stored URL, never base64** (§13.3), like ``DesignFont.file_path``.
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    BigInteger,
    Enum,
    ForeignKey,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPKMixin
from app.models.configurator import PrintMethod, StoleBase
from app.models.user import User


class Design(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "design"

    # Registered owner (nullable — guests own via session_id below). SET NULL so a deleted account
    # doesn't erase the design, matching Order.user_id.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Guest owner: the opaque Redis session id, exactly like Cart.session_id (Q6).
    session_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # The stole this design is built on. RESTRICT (not CASCADE): stoles are soft-deleted via
    # is_active (T4 admin never hard-deletes), and a design must always resolve its stole.
    stole_base_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("stole_base.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # Structural non-native enum (VARCHAR + CHECK), like Order.status / vinyl_finish — clean
    # downgrade, no orphan PG type. The data-driven gate is the stole's allowed_methods (Rule 4).
    method: Mapped[PrintMethod] = mapped_column(
        Enum(
            PrintMethod,
            native_enum=False,
            create_constraint=True,
            name="print_method",
            length=32,
        ),
        nullable=False,
    )
    # canvas.toJSON() persisted for re-editing + re-pricing — NEVER a print file (Rule 1, §6).
    canvas_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # The customer's own answers, when this design was built from the guided steps rather than drawn
    # (T43): what they asked for on each side, their note, and any reference image. Null for a
    # design made in the editor. Kept beside the canvas — never instead of it — because staff
    # adjust the artwork afterwards, and "what was actually asked for" is a different question
    # from "what does the design say now". Frozen onto the order at checkout.
    brief: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # A stored URL, never base64 (§13.3); nullable until a thumbnail is generated (T6).
    thumbnail_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # The resume/share credential (generated app-side in T6); unique.
    share_token: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)

    stole_base: Mapped[StoleBase] = relationship("StoleBase")
    user: Mapped[User | None] = relationship("User")
