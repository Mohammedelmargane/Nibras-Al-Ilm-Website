"""Configurator inventory: StoleBase, VinylColor, DesignFont, ClipArt (SPEC §3).

These are admin-configured inventory/lookup tables → integer primary keys (CONVENTIONS §3, like the
catalogue and commerce tables). The customer-facing ``Design`` row (UUID PK) is a separate concern
(T2). These rows are the **data** behind the §5.1 rule engine (Rule 4): the methods a stole allows,
the vinyl colours in stock, the fonts on offer — all live here, never hardcoded. This module only
*stores* values; every rule (method ∈ ``allowed_methods``, colour in stock, distinct-colour cap)
and all pricing is the T5 validator/PricingService's job (Rule 3 / Rule 2 / §4).

``finish`` is a non-native enum (VARCHAR + CHECK), matching ``ProductType`` / ``DiscountType`` —
a structural classification, not the colour/method/price business data Rule 4 governs. Print
methods (``PrintMethod``) are likewise structural (Q10): the two spec'd methods behave differently
in code (sublimation → hex picker + area cost; vinyl → swatch grid + press passes), so they are an
enum, while a stole's ``allowed_methods`` array is the data-driven gate (adding a new stole *colour*
is a row; a genuinely new *method* is a future structural addition). Money columns are integer minor
units (dirham) — never floats (§2). Physical dimensions are integer millimetres (§5.4 mm system).
"""

from __future__ import annotations

import enum

from sqlalchemy import (
    BigInteger,
    Boolean,
    Enum,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.base import IntPKMixin, TimestampMixin


class PrintMethod(enum.StrEnum):
    """The print technologies (§2 / §5.1). Structural (Q10) — the two spec'd methods; a new method
    is a future structural addition, whereas a new stole colour is only a DB row. Documents the
    valid string values a ``StoleBase.allowed_methods`` array may contain; the JSONB column stores
    plain strings validated by the service layer (Rule 4), not a DB enum."""

    sublimation = "sublimation"
    vinyl = "vinyl"


class VinylFinish(enum.StrEnum):
    """Vinyl (HTV) finishes (SPEC §3 ``VinylColor.finish``)."""

    standard = "standard"
    metallic = "metallic"
    glitter = "glitter"
    flock = "flock"


class StoleBase(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "stole_base"

    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    # Display colour of the fabric, "#RRGGBB" (bound to the preview fill, §5.6).
    hex: Mapped[str] = mapped_column(String(9), nullable=False)
    # Free-form fabric label (e.g. "polyester"); sublimation needs light polyester (§2), but the
    # rule is data-driven via allowed_methods, not this string.
    fabric_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # The §5.1 rule engine input: availableMethods = stoleBase.allowed_methods. A JSONB array of
    # PrintMethod values (following the ShippingZone.regions list precedent); membership/validity
    # is enforced by the T5 validator (Rule 4), not the DB.
    allowed_methods: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    # Platen limits of the heat press, integer millimetres (§5.4 — the print-area dashed rect).
    # **Per panel, not per garment**: a stole hangs as two panels and each is pressed on its own.
    print_area_width_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    print_area_height_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    # How many print areas this stole offers and how far apart they sit in canvas space
    # (`core/panels`). A graduation stole is two panels, one down each side, designed independently
    # and pressed as two jobs; the default of one panel with no gap is exactly the pre-panel
    # geometry, so a single-surface product is unaffected. The gap is canvas layout, not a physical
    # dimension — nothing is ever printed in it.
    panel_count: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    panel_gap_mm: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # Integer minor units (dirham); a pricing input for the T5 configured-stole formula (§4).
    base_price: Mapped[int] = mapped_column(BigInteger, nullable=False)
    stock_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class VinylColor(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "vinyl_color"

    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    hex: Mapped[str] = mapped_column(String(9), nullable=False)
    finish: Mapped[VinylFinish] = mapped_column(
        Enum(
            VinylFinish,
            native_enum=False,
            create_constraint=True,
            name="vinyl_finish",
            length=32,
        ),
        nullable=False,
    )
    # Cost of one press pass in this colour, integer dirham (§2 / §4 press_pass_cost).
    price_per_press: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Remaining roll length in **integer millimetres** (SPEC §3 names this stock_length_m; stored
    # as mm to stay float-free and consistent with the §5.4 mm system — metres are derived at the
    # read layer, T3). The §5.1 rule only needs > 0 (in stock vs greyed-out swatch).
    stock_length_mm: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class DesignFont(IntPKMixin, TimestampMixin, Base):
    __tablename__ = "design_font"

    # A font family name is an identifier, not translated content → no bilingual pair (§12).
    family_name: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    # The text tool filters fonts by this when the string contains Arabic (§5.7).
    supports_arabic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Path/key to the shipped binary (StorageBackend); the same binary rides the frontend bundle
    # and, in Phase 4, the server (§5.8 item 6 / ADR-001).
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    google_font_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # SHA-256 of the font binary — the §5.8-item-6 / ADR-001 guard that the two tiers use identical
    # binaries. Nullable until the binaries + hashes are shipped (T4/T7).
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ClipArt(IntPKMixin, TimestampMixin, Base):
    """A vector mark the customer can place on a stole (SPEC §3, §5.7).

    ``svg_path`` holds the **normalised path ``d`` string itself**, not a file path: §3's column
    name reads either way, and the deciding argument is that the design validator resolves clip-art
    geometry on *every quote* (phase-5 Q3) — a storage fetch and an SVG re-parse per quote is the
    wrong shape, a column read is not. Nothing unsanitised is ever stored: the uploaded document is
    reduced by :func:`app.core.svgclipart.sanitise_clip_art` and discarded.

    The stored geometry is in **millimetres** (1 unit = 1 mm, §5.4) with its bounding box's
    top-left at ``(0, 0)``, so the renderer places it exactly as it places a text object;
    ``view_width_mm``/``view_height_mm`` are that bounding box rounded up to whole millimetres —
    integers keep the schema float-free, and rounding up means the declared box never under-reports
    the ink. ``content_sha256`` is the artwork's identity, the role ``DesignFont.file_sha256``
    plays for a font binary.
    """

    __tablename__ = "clip_art"

    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    # The normalised, closed-contour path data in mm (see the class docstring) — never a URL and
    # never base64 (§13.3): it is geometry, not a file.
    svg_path: Mapped[str] = mapped_column(Text, nullable=False)
    # Free-form grouping the T5 picker filters on (e.g. "graduation"); indexed for that query.
    category: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    # The mark's own extent in integer millimetres (§5.4), i.e. its default placed size.
    view_width_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    view_height_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
