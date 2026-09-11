"""Admin configurator-inventory write/read contract (SPEC §11, §13.3).

The admin surface over the configurator inventory (``StoleStyle`` + ``StolePanel`` /
``StoleColour`` / ``StoleBase`` / ``VinylColor`` / ``DesignFont`` / ``ClipArt``) — deliberately
*not* the public one (``schemas/configurator``): it
is a **bilingual passthrough** (both ``*_ar`` and ``*_en`` carried, never locale-resolved), it
exposes ``is_active`` and the raw stock columns, and it includes inactive rows. Editing needs the
raw rows, not the storefront view (same split as ``schemas/admin_catalogue`` vs
``schemas/catalogue``).

Money fields (``base_price``, ``price_per_press``) are integer minor units — dirham (SPEC §2) —
carried straight through; no pricing math (Rule 2). ``allowed_methods``/``finish`` are the
structural enums from ``models/configurator`` (Rule 4 governs the *data* — colours, methods,
prices — not these structural classifications). Update models make every field optional so a
partial ``PATCH`` (``model_dump(exclude_unset=True)``) never clobbers untouched columns.

Font **create** has no request-body schema here: its fields arrive as multipart ``Form`` parts
alongside the ``UploadFile`` binary — see ``api/admin/configurator`` (same as the products image
upload). Only font metadata is editable via ``FontUpdate``; the binary + its ``file_sha256`` are
set at create time (a replacement binary is effectively a new font — family + hash identity).
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.core.panels import (
    CrossAlign,
    LinePolicy,
    PanelRole,
    TextAlign,
    TextOrientation,
)
from app.models.configurator import PrintMethod, VinylFinish

# Shared field constraints, declared once.
_Name = Field(min_length=1, max_length=255)
# "#RRGGBB" or "#RRGGBBAA" (the model column is String(9)).
_Hex = Field(pattern=r"^#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")


# --- Stole styles and their panels (phase-7 T13) ----------------------------
# A style is how a stole is *cut*: a named, ordered set of print areas. The geometry lives in the
# panels, because panels within one style are not the same size (a side strip is 250 x 1600 against
# the back yoke's 450 x 450). Dimensions are rows (Rule 4 — a new platen must never be a deploy);
# the *behaviours* a panel can have are the ``core/panels`` enums, so an unknown orientation or
# line policy is a 422 here rather than a ``StoleLayoutError`` at render time.


class StolePanelIn(BaseModel):
    """One print area of a style — one pressing on the platen (§5.4).

    Carries no ``position``: order is the array's own, assigned by the service, so duplicate or
    gapped positions cannot be expressed. Dimensions are integer millimetres and at least 1 — a
    zero-width panel is a print area nothing fits in.
    """

    role: PanelRole
    print_area_width_mm: int = Field(ge=1)
    print_area_height_mm: int = Field(ge=1)
    orientation: TextOrientation
    line_policy: LinePolicy
    default_align: TextAlign


class StolePanelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    position: int
    # The same structural enums ``StolePanelIn`` validates on the way in. Declared here too so the
    # closed set reaches the client: the admin styles screen switches on these, and a response typed
    # ``str`` is a schema that does not say the set is closed (phase-7 T20).
    role: PanelRole
    print_area_width_mm: int
    print_area_height_mm: int
    orientation: TextOrientation
    line_policy: LinePolicy
    default_align: TextAlign


class StoleStyleGeometryIn(BaseModel):
    """A style's **whole** geometry, replaced atomically (``PUT``).

    The panel list, the gap between panels and the cross-axis alignment are one thing, not three:
    all three feed ``panel_layout``, and a design's absolute canvas coordinates are meaningless
    without every one of them. Replacing rather than merging is what the seed's ``_upsert_style``
    already does, for the same reason — the list *is* the geometry, so a partial edit would leave
    stale rows behind.
    """

    panels: list[StolePanelIn] = Field(min_length=1)
    panel_gap_mm: int = Field(default=0, ge=0)
    cross_align: CrossAlign = CrossAlign.top


class StoleStyleCreate(StoleStyleGeometryIn):
    """A new cut of stole, with its panels, in one request.

    Panels are required at create: a style with none has no print area, which
    ``stole_layout.specs_of_style`` refuses rather than defaults (we would not know where the
    customer's ink goes).
    """

    # Stable machine identifier (STANDARD / THREE_PLACE / …) — an identifier, so not bilingual.
    code: str = Field(min_length=1, max_length=64)
    name_ar: str = _Name
    name_en: str = _Name
    # The catalogue product whose PriceTier ladder tiers a configured line of this cut (Phase-6
    # Q2). Unset means no volume break — exactly the pre-Phase-6 behaviour.
    product_id: int | None = Field(default=None, ge=1)
    is_active: bool = True


class StoleStyleUpdate(BaseModel):
    """Partial update of everything that is **not** geometry.

    Geometry is deliberately absent (phase-7 D24 / Q14): moving a panel under a saved design
    silently changes where that design's ink lands relative to its print area. It is replaced
    through ``PUT /stole-styles/{id}/panels``, which refuses once a design references the style —
    so the freeze is structural rather than a per-field guard here.
    """

    code: str | None = Field(default=None, min_length=1, max_length=64)
    name_ar: str | None = Field(default=None, min_length=1, max_length=255)
    name_en: str | None = Field(default=None, min_length=1, max_length=255)
    product_id: int | None = Field(default=None, ge=1)
    is_active: bool | None = None


class StoleStyleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name_ar: str
    name_en: str
    product_id: int | None = None
    panel_gap_mm: int
    cross_align: CrossAlign
    is_active: bool
    panels: list[StolePanelOut]


# --- Stoles -----------------------------------------------------------------


class StoleCreate(BaseModel):
    """One cell of the style x colour matrix — a purchasable stole at its own price.

    Creating a row is how a shop *offers* a colour in a cut; there is no availability flag, because
    a pair the shop does not sell simply has no row (product owner, 2026-08-28).
    """

    stole_colour_id: int = Field(ge=1)
    stole_style_id: int = Field(ge=1)
    base_price: int = Field(ge=0)  # minor units (dirham)
    stock_qty: int = Field(default=0, ge=0)
    is_active: bool = True


class StoleUpdate(BaseModel):
    """Partial update — every field optional; only supplied fields are applied."""

    stole_colour_id: int | None = Field(default=None, ge=1)
    stole_style_id: int | None = Field(default=None, ge=1)
    base_price: int | None = Field(default=None, ge=0)
    stock_qty: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class StoleColourCreate(BaseModel):
    name_ar: str = _Name
    name_en: str = _Name
    hex: str = _Hex
    fabric_type: str = Field(min_length=1, max_length=64)
    allowed_methods: list[PrintMethod] = Field(default_factory=list)
    is_active: bool = True


class StoleColourUpdate(BaseModel):
    """Partial update — every field optional; only supplied fields are applied."""

    name_ar: str | None = Field(default=None, min_length=1, max_length=255)
    name_en: str | None = Field(default=None, min_length=1, max_length=255)
    hex: str | None = Field(default=None, pattern=r"^#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")
    fabric_type: str | None = Field(default=None, min_length=1, max_length=64)
    allowed_methods: list[PrintMethod] | None = None
    is_active: bool | None = None


class StoleColourOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name_ar: str
    name_en: str
    hex: str
    fabric_type: str
    allowed_methods: list[PrintMethod]
    is_active: bool


class StoleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    stole_colour_id: int
    stole_style_id: int
    base_price: int
    stock_qty: int
    is_active: bool


# --- Vinyl colours ----------------------------------------------------------


class VinylColorCreate(BaseModel):
    name_ar: str = _Name
    name_en: str = _Name
    hex: str = _Hex
    finish: VinylFinish
    price_per_press: int = Field(ge=0)  # minor units (dirham)
    stock_length_mm: int = Field(default=0, ge=0)
    is_active: bool = True


class VinylColorUpdate(BaseModel):
    name_ar: str | None = Field(default=None, min_length=1, max_length=255)
    name_en: str | None = Field(default=None, min_length=1, max_length=255)
    hex: str | None = Field(default=None, pattern=r"^#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")
    finish: VinylFinish | None = None
    price_per_press: int | None = Field(default=None, ge=0)
    stock_length_mm: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class VinylColorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name_ar: str
    name_en: str
    hex: str
    finish: VinylFinish
    price_per_press: int
    stock_length_mm: int
    is_active: bool


# --- Fonts ------------------------------------------------------------------
# Create arrives as multipart (binary + Form fields) — see ``api/admin/configurator``; no request
# schema here. Only metadata is editable; the binary + ``file_sha256`` are fixed at create.


class FontUpdate(BaseModel):
    family_name: str | None = Field(default=None, min_length=1, max_length=128)
    supports_arabic: bool | None = None
    google_font_name: str | None = Field(default=None, max_length=128)
    # §4's `font_licensing_surcharge` rate for this family, integer dirham. Editable (unlike the
    # binary): a licence is renegotiated without re-uploading the font. `ge=0` — a font that pays
    # the customer is not a thing.
    licensing_fee: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class FontOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    family_name: str
    supports_arabic: bool
    google_font_name: str | None = None
    # What using this family costs one design (dirham, §4). 0 for a font the shop owns outright,
    # which is every seeded one.
    licensing_fee: int = 0
    # A stored URL/key, never base64 (§13.3).
    file_path: str
    # SHA-256 of the uploaded binary (§5.8 item 6 / ADR-001 two-tier identity guard).
    file_sha256: str | None = None
    is_active: bool


# --- Clip art ---------------------------------------------------------------
# Create arrives as multipart (the SVG upload + Form fields) — see ``api/admin/configurator``; no
# request schema here, the same split as fonts. Only metadata is editable: the geometry, its mm
# extents and the content hash are fixed at create, because they are *derived* from the uploaded
# artwork by ``core/svgclipart`` — re-arting a mark is a new upload, not a PATCH.


class ClipArtUpdate(BaseModel):
    name_ar: str | None = Field(default=None, min_length=1, max_length=255)
    name_en: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    is_active: bool | None = None


class ClipArtOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name_ar: str
    name_en: str
    category: str
    # The normalised, closed-contour path data in millimetres (§5.4) — geometry, not a URL.
    svg_path: str
    view_width_mm: int
    view_height_mm: int
    content_sha256: str
    is_active: bool


# --- Templates (§5.7, §11) --------------------------------------------------
# Create names a **source design id**, not a canvas: shop catalogue content must never carry
# client-supplied geometry (Rule 3, decided with the product owner 2026-08-29), and copying a real
# saved design means the artwork was already validated once in the editor it came from. The
# workflow is "design it in /configure, then promote it".
#
# Only metadata is editable afterwards, the same split as clip art and fonts: the stole, the method
# and the canvas are fixed at create because they are *derived* from the source design. Re-arting a
# template is a new template, not a PATCH — a customer who loaded the old one holds a copy either
# way, so there is nothing to keep in step.


class TemplateCreate(BaseModel):
    """Promote an existing ``Design`` to a template (SPEC §5.7, §11)."""

    # The source design. UUID, because a Design is customer-facing (CONVENTIONS §3).
    design_id: uuid.UUID
    name_ar: str = _Name
    name_en: str = _Name
    category: str = Field(min_length=1, max_length=64)
    sort_order: int = Field(default=0, ge=0)


class TemplateUpdate(BaseModel):
    """Partial metadata update — every field optional; only supplied fields are applied."""

    name_ar: str | None = Field(default=None, min_length=1, max_length=255)
    name_en: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    sort_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class TemplateOut(BaseModel):
    """A template as the admin sees it: bilingual passthrough, inactive rows included.

    Carries ``canvas_json`` — the admin surface is the one place the stored design is inspectable
    (it is a re-editing record, never a print file, Rule 1). The public picker contract
    (``schemas/configurator.PublicTemplateOut``) deliberately omits it.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    name_ar: str
    name_en: str
    stole_base_id: int
    method: PrintMethod
    canvas_json: dict
    # A stored URL, never base64 (§13.3); null until the shop supplies template artwork.
    thumbnail_url: str | None = None
    category: str
    sort_order: int
    is_active: bool
