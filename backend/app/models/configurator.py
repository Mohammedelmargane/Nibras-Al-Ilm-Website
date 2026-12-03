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
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.panels import CrossAlign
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


class StoleStyle(IntPKMixin, TimestampMixin, Base):
    """A named set of print areas — how a stole is cut, independent of what colour it is.

    The shop sells three (SPEC §5.4 as amended 2026-08-28): ``STANDARD`` (two side panels),
    ``THREE_PLACE`` (the sides plus a back panel across the yoke) and ``AMERICAN`` (a single band).
    ``code`` is the stable identifier the client and the tests name a style by; ``name_ar``/
    ``name_en`` are what the customer reads (§12 — every displayed string is bilingual).

    Geometry lives in the child :class:`StolePanel` rows rather than here, because panels within one
    style are **not** the same size.
    """

    __tablename__ = "stole_style"

    # The catalogue product whose ``PriceTier`` ladder tiers a configured line of this cut
    # (Phase-6 Q2). §4 says quantity tiers come from ``PriceTier`` rows; ``PriceTier`` hangs off
    # ``Product``; a design references a ``StoleBase``, which had no product — this edge is what
    # makes §4 literally true for a configured stole, lets the shop edit the ladder in the
    # catalogue CRUD it already has, and lets two cuts tier differently. **Nullable, and unset
    # means no tiers** — exactly the pre-Phase-6 behaviour. SET NULL rather than RESTRICT: a style
    # whose product is gone still cuts stoles, it just stops having a volume break.
    #
    # A pricing edge only. The style's *geometry* is its panels, which is why
    # ``stole_layout.freeze_style`` does not carry this into a frozen order.
    product_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("product.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Stable machine identifier (STANDARD / THREE_PLACE / AMERICAN). Not an enum column: adding a
    # fourth cut of stole must be a row, not a migration (Rule 4). The *behaviours* a panel can
    # have are enums in `core/panels`; which sets of panels the shop sells is data.
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    # Canvas-space separation between panels — layout, not a physical dimension: the panels are
    # pressed separately and nothing is ever printed in the gap. It is still a row because both
    # tiers derive panel positions from it and a design's coordinates are meaningless without it.
    panel_gap_mm: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    # How panels of differing heights line up (`core/panels.CrossAlign`). TOP for THREE_PLACE: the
    # back yoke sits high on the garment, so top-aligning it shows where the text really lands.
    # A column, so flipping it to CENTER is a row edit rather than a hunt through layout code.
    cross_align: Mapped[str] = mapped_column(
        String(16),
        default=CrossAlign.top.value,
        server_default=CrossAlign.top.value,
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    panels: Mapped[list[StolePanel]] = relationship(
        "StolePanel",
        back_populates="style",
        cascade="all, delete-orphan",
        order_by="StolePanel.position",
        lazy="selectin",
    )


class StolePanel(IntPKMixin, TimestampMixin, Base):
    """One print area of a style — one pressing on the platen (§5.4, `core/panels.PanelSpec`).

    Carries its own dimensions *and its own text behaviour*, because those differ within a style: a
    side panel is a tall strip whose text runs along its length and must never wrap, while the back
    panel is wide and short, its text horizontal, centred, and wrapping on purpose. A consumer that
    re-decided those per panel would be the hardcoded rule Rule 4 forbids.

    ``role`` is the identity that survives a style change: switching STANDARD → THREE_PLACE carries
    a design's LEFT and RIGHT content across by matching roles (step 6).
    """

    __tablename__ = "stole_panel"

    stole_style_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stole_style.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Left-to-right order on the canvas; also the order artefacts are emitted in.
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # `core/panels.PanelRole` — structural (the physical places a stole can be printed), stored as
    # its string value. Non-native VARCHAR like every other enum here, for a clean downgrade.
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    # Platen limits of this panel, integer millimetres (§5.4 — the print-area dashed rect).
    print_area_width_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    print_area_height_mm: Mapped[int] = mapped_column(Integer, nullable=False)
    # `core/panels.TextOrientation` / `.LinePolicy` / `.TextAlign` — how text behaves here.
    orientation: Mapped[str] = mapped_column(String(16), nullable=False)
    line_policy: Mapped[str] = mapped_column(String(24), nullable=False)
    default_align: Mapped[str] = mapped_column(String(8), nullable=False)

    style: Mapped[StoleStyle] = relationship("StoleStyle", back_populates="panels")


class StoleColour(IntPKMixin, TimestampMixin, Base):
    """A fabric colour a stole can be cut from — independent of *how* it is cut.

    Split out of ``StoleBase`` (2026-08-28) because style and colour are two dimensions of the same
    product: offering three cuts in four colours as twelve stole rows made the picker twelve
    swatches and duplicated every colour fact three times. What lives here is everything true of
    the *fabric* regardless of the cut — including ``allowed_methods``, since "sublimation does not
    work on dark fabrics" (§5.1) is a property of the cloth, not of where it is printed.
    """

    __tablename__ = "stole_colour"

    name_ar: Mapped[str] = mapped_column(String(255), nullable=False)
    name_en: Mapped[str] = mapped_column(String(255), nullable=False)
    # Display colour of the fabric, "#RRGGBB" (bound to the preview fill, §5.6).
    hex: Mapped[str] = mapped_column(String(9), nullable=False)
    # Free-form fabric label (e.g. "polyester"); sublimation needs light polyester (§2), but the
    # rule is data-driven via allowed_methods, not this string.
    fabric_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # The §5.1 rule engine input: availableMethods = colour.allowed_methods. A JSONB array of
    # PrintMethod values (following the ShippingZone.regions list precedent); membership/validity
    # is enforced by the T5 validator (Rule 4), not the DB.
    allowed_methods: Mapped[list] = mapped_column(JSONB, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class StoleBase(IntPKMixin, TimestampMixin, Base):
    """One purchasable stole: a **colour cut in a style**, at its own price.

    This row *is* the style x colour availability matrix (product owner, 2026-08-28). A pair that
    does not exist is a pair the shop does not sell, so the picker cannot offer it and no design can
    reference it — availability needs no separate flag or rule, only the presence of a row.

    Price hangs here rather than on the style, because the two dimensions interact: a three-place
    cut costs more than a single band, and a maroon may not cost what a black does. The §4 formula
    is untouched by that — it already reads ``base_price`` off the resolved row, which is now the
    pair rather than the colour.

    It keeps the name and the primary key it always had, so ``Design.stole_base_id``, the quote
    request, and every frozen order snapshot still name exactly what they always named: the thing
    the customer bought.
    """

    __tablename__ = "stole_base"
    __table_args__ = (
        # One row per pair: two prices for the same cut in the same colour is not a catalogue, it
        # is an ambiguity the quote path would have to break arbitrarily.
        UniqueConstraint("stole_colour_id", "stole_style_id", name="uq_stole_base_colour_style"),
    )

    # RESTRICT on both edges, like the Design -> StoleBase edge: colours and styles are retired via
    # `is_active`, never hard-deleted, because a placed design must always resolve both.
    stole_colour_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stole_colour.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # The style this stole is cut in — which print areas it offers and how they are laid out
    # (`core/panels`).
    #
    # **The platen dimensions moved off this table** (2026-08-28): they were one width and one
    # height multiplied across `panel_count` identical panels, which cannot describe a stole whose
    # back panel is 450 x 450 while its sides are 250 x 1600. Each panel is now a `StolePanel` row.
    stole_style_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stole_style.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Integer minor units (dirham); a pricing input for the T5 configured-stole formula (§4).
    base_price: Mapped[int] = mapped_column(BigInteger, nullable=False)
    stock_qty: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    colour: Mapped[StoleColour] = relationship("StoleColour", lazy="selectin")
    style: Mapped[StoleStyle] = relationship("StoleStyle", lazy="selectin")

    # Colour facts read through the pair, so callers that only have a stole keep working unchanged.
    @property
    def name_ar(self) -> str:
        return self.colour.name_ar

    @property
    def name_en(self) -> str:
        return self.colour.name_en

    @property
    def hex(self) -> str:
        return self.colour.hex

    @property
    def fabric_type(self) -> str:
        return self.colour.fabric_type

    @property
    def allowed_methods(self) -> list:
        return self.colour.allowed_methods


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
    # The storage **key** the binary lives at, beside the public URL above (phase-7 T12, Q18).
    # `file_path` is the address a browser fetches (§13.3) and cannot be reversed into an object
    # once storage is S3, while the render/measure tier has to read the bytes *back* through the
    # `StorageBackend` to shape with them — the same column, for the same reason, as
    # `production_file.storage_key` and `uploaded_asset.storage_key`. Never in an API response.
    # Nullable: a row written before the T12 migration may not be derivable, and a row with no key
    # simply falls back to the shipped bundle (`render_fonts_dir`) as it did before.
    storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    google_font_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # SHA-256 of the font binary — the §5.8-item-6 / ADR-001 guard that the two tiers use identical
    # binaries. Nullable until the binaries + hashes are shipped (T4/T7).
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # §4's `font_licensing_surcharge`: what this family costs to use on one design, integer dirham.
    # The rate hangs on the row it describes, exactly as `VinylColor.price_per_press` does, rather
    # than on a Setting keyed by family name (Rule 4 — a newly licensed font is a row edit, never a
    # deploy). Defaults to 0 because §4 calls the term "optional, usually zero": a font the shop
    # owns outright charges nothing and contributes no breakdown component.
    licensing_fee: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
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
