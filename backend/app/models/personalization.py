"""Bulk personalisation — the class roster behind one master design (SPEC §3, §7).

§7 sells one **master design** N times, once per graduate. This module holds the two rows that
makes that possible: a :class:`PersonalizationSet` (one class order — the master it derives from,
who owns it, and the class link) and its :class:`PersonalizationEntry` rows (one graduate: the field
values, where they came from, and — after checkout — the derived design).

Customer-facing rows → UUID primary keys (CONVENTIONS §3), like ``Design``/``Cart``/``Order``. A set
belongs to a registered ``user_id`` **or** a guest ``session_id``, the same owner pair ``Design``
and ``Cart`` use; unlike ``Cart`` there is deliberately **no owner-present CHECK**, because
``user_id`` is ``SET NULL`` (as on ``Design``) and such a constraint would make deleting a
registered account fail on every set they own. Ownership is a service-layer boundary (Phase-6 T5,
where a foreign set 404s exactly as a foreign design does), not a database one.

**The set carries its own ``share_token``, never the master's** (phase-6 Q11). A design token opens
the *editor* on a whole design; a class link opens a *name form* only. They are different
capabilities with different audiences, and revoking one must not revoke the other.

**Rule 2: no ``quantity`` column.** A personalised cart line's quantity *is* its row count, derived
server-side at pricing time (phase-6 Q5) — a stored copy could disagree with the table, and sixty
names at quantity 2 is a state with no correct reading. **Rule 3: no substituted text is stored
here.** An entry holds the row's *values*; the canvas that reaches a print file is built server-side
by :func:`app.services.personalization.substitute` from the master plus these values, and only at
checkout (Q6) does ``design_id`` point at the frozen derived row. **Rule 4:** the row cap, the
per-cell length cap and the personalisation fee are ``Setting`` rows read by later tasks — none of
them is a column here.
"""

from __future__ import annotations

import enum
import uuid

from sqlalchemy import (
    Boolean,
    Enum,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPKMixin
from app.models.design import Design
from app.models.user import User


class EntrySource(enum.StrEnum):
    """How a row reached the table: an uploaded file, the inline editor, or the class link (§7).

    The stored value of the first member is ``import``, which is a Python keyword and so cannot be
    a member *name*; the member is therefore ``import_``. This is the only enum in the codebase
    where name and value differ, which is why its column below is built with ``values_callable`` —
    SQLAlchemy persists ``.name`` by default, and the database must carry ``import``.
    """

    import_ = "import"
    inline = "inline"
    self_service = "self_service"


class PersonalizationSet(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "personalization_set"

    # The master this set derives its N designs from. RESTRICT (not CASCADE), the same edge
    # Design.stole_base_id has: a set is meaningless without its master, and the master outlives it.
    master_design_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("design.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # Registered owner (nullable — guests own via session_id below). SET NULL so a deleted account
    # doesn't erase the set, matching Design.user_id.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Guest owner: the opaque Redis session id, exactly like Design.session_id / Cart.session_id.
    session_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # The class link credential — the set's own, never the master design's (Q11). Minted app-side
    # in T5 with secrets.token_urlsafe(32), like Design.share_token.
    share_token: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # Whether the class link still accepts submissions. Open from creation (product owner,
    # 2026-08-30): the token is unguessable and only reaches classmates when the representative
    # shares it, so "open" and "closed-until-shared" behave identically; the representative closes
    # entries once the roster is complete.
    entries_open: Mapped[bool] = mapped_column(
        Boolean, server_default="true", default=True, nullable=False
    )

    entries: Mapped[list[PersonalizationEntry]] = relationship(
        "PersonalizationEntry",
        back_populates="set",
        cascade="all, delete-orphan",
        order_by="PersonalizationEntry.row_index",
    )
    master_design: Mapped[Design] = relationship("Design", foreign_keys=[master_design_id])
    user: Mapped[User | None] = relationship("User")


class PersonalizationEntry(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "personalization_entry"
    __table_args__ = (
        # A row's identity inside its table. Also what §7 item 6's zero-padded production folder
        # index is derived from (Q14), so two rows must never claim the same place.
        UniqueConstraint("set_id", "row_index", name="uq_personalization_entry_set_row"),
    )

    set_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("personalization_set.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    row_index: Mapped[int] = mapped_column(Integer, nullable=False)
    # Field key -> the graduate's value for it (§7 item 2). The keys are the master's marked fields,
    # read by services.personalization.fields_in; the values are re-validated (fit, font coverage,
    # empties) by the T3 verdicts before anything is priced or ordered (Rule 3).
    #
    # Named `field_values`, not the phase plan's `values`: SQLAlchemy's ColumnCollection already
    # has a `.values()` method, so a column called `values` is unreachable as `table.c.values` —
    # that expression silently yields the *method*. The prefix also says what the keys are.
    field_values: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # Structural non-native enum (VARCHAR + CHECK), like design.method / production_file.kind —
    # clean downgrade, no orphan PG type. values_callable: see EntrySource's docstring.
    source: Mapped[EntrySource] = mapped_column(
        Enum(
            EntrySource,
            native_enum=False,
            create_constraint=True,
            name="personalization_entry_source",
            length=32,
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
    )
    # The derived design, materialised at checkout inside the freezing transaction (Q6) — null
    # until then. SET NULL, not CASCADE: losing a derived design must never delete the graduate's
    # row out of the roster.
    design_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("design.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    set: Mapped[PersonalizationSet] = relationship("PersonalizationSet", back_populates="entries")
    design: Mapped[Design | None] = relationship("Design", foreign_keys=[design_id])
