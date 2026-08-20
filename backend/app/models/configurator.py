"""Configurator inventory: StoleBase, VinylColor, DesignFont (SPEC §3 "Configurator inventory").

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
    print_area_width_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    print_area_height_mm: Mapped[int] = mapped_column(Integer, nullable=False)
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
