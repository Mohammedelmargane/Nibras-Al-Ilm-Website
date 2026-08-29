"""DesignTemplate — a pre-built stole design the customer can load and edit (SPEC §5.7, §11).

§5.7 calls templates *"the fastest path to conversion for customers who don't want to design from
scratch"*. This is the row that holds one: shop-authored catalogue content — bilingual, categorised,
sortable — bound to the stole and print method it was drawn for.

**A new table, recorded as a §3 deviation** (phase-5 Q9). §3 lists no template table, and the
alternative — flagging ``Design`` rows — would put shop content in the customer-designs table and
force ``user_id`` nullability and ``share_token`` semantics to mean two different things at once.
Admin-configured inventory → integer primary key, like ``ClipArt``/``StoleBase`` (CONVENTIONS §3);
the customer-facing ``Design`` a template produces keeps its UUID.

**Rule 1: ``canvas_json`` is a re-editing record, never a print file.** It is the same
``canvas.toJSON()`` shape ``Design.canvas_json`` holds, copied from a real saved design at authoring
time; production artefacts are still rendered server-side at physical dimensions (§6).

**Rule 3: the copy is server-side, in both directions.** A template is created from an existing
``Design`` **id** — the admin never posts canvas geometry — and a customer loading one gets a new
``Design`` copied from this row and re-validated through the same
``services/design_validation.validate_design`` as any other save. There is no FK from ``Design``
back to a template: the customer's design is a **copy**, so editing or retiring a template can
never reach back into work already saved.

Rows are retired with ``is_active``, never hard-deleted, like the rest of the configurator
inventory. ``thumbnail_url`` is a stored URL, never base64 (§13.3).
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Enum,
    ForeignKey,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import IntPKMixin, TimestampMixin
from app.models.configurator import PrintMethod, StoleBase


class DesignTemplate(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "design_template"

    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    # The stole this template was drawn for. RESTRICT like Design.stole_base_id: a stole is retired
    # via is_active, never hard-deleted, and a template's coordinates are meaningless without the
    # platen they were placed against. The public read layer hides a template whose stole (or its
    # colour or style) has been deactivated — a design nobody can build is not an offer.
    stole_base_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("stole_base.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # Structural non-native enum (VARCHAR + CHECK), like Design.method — clean downgrade, no orphan
    # PG type. Whether the stole *allows* this method is the data-driven gate on the colour's
    # allowed_methods (Rule 4), re-checked on every load.
    method: Mapped[PrintMethod] = mapped_column(
        Enum(
            PrintMethod,
            native_enum=False,
            create_constraint=True,
            name="design_template_print_method",
            length=32,
        ),
        nullable=False,
    )
    # canvas.toJSON() copied from the source design — a re-editing record, NEVER a print file
    # (Rule 1, §6).
    canvas_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # A stored URL, never base64 (§13.3), like Design.thumbnail_url. Nullable: template artwork is
    # a shop deliverable and the picker falls back to a named tile rather than a fake preview.
    thumbnail_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Free-form grouping the picker filters on (e.g. "graduation") — the same shape as
    # ClipArt.category, and indexed for that query.
    category: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    # Shop-controlled display order within the picker (§11 — catalogue content the shop sorts).
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    stole_base: Mapped[StoleBase] = relationship("StoleBase", lazy="selectin")
