"""Configurator inventory read schemas — the public wire contract (SPEC §5.1, §5.7, §12).

The read layer (``services/configurator``) resolves each bilingual ``*_ar``/``*_en`` pair to a
single value for the requested locale, falling back to the other locale when the requested one
is missing (SPEC §12 — the fallback lives here, not in the DB and not on the client). The
stole/vinyl list responses echo the ``locale`` they were resolved for and carry the active
``currency`` (from the ``currency.*`` Settings, Rule 4) so money fields render without the
client hardcoding a scale.

Money fields (``base_price``, ``price_per_press``) are integer minor units — dirham — passed
straight through; no pricing math here (Rule 2 — the configured-stole formula is the T5
service's job). ``allowed_methods`` is the §5.1 rule-engine input, passed straight from the
stole's JSONB array.
"""

from __future__ import annotations

from pydantic import BaseModel

from app.schemas.catalogue import Locale
from app.schemas.pricing import CurrencyOut


class PanelOut(BaseModel):
    """One print area of a style (SPEC §5.4) — dimensions plus how text behaves on it.

    ``role`` / ``orientation`` / ``line_policy`` / ``default_align`` are the `core/panels` enums as
    their string values; the client mirrors the same vocabulary in `lib/canvas/panels.ts`.
    """

    role: str
    print_area_width_mm: int
    print_area_height_mm: int
    orientation: str
    line_policy: str
    default_align: str


class StoleStyleOut(BaseModel):
    """A named set of panels — how a stole is cut, independent of its colour."""

    id: int
    code: str
    name: str
    panel_gap_mm: int
    cross_align: str
    panels: list[PanelOut]


class StoleColourOut(BaseModel):
    """A fabric colour, independent of how the stole is cut (SPEC §5.1)."""

    id: int
    name: str
    # Fabric display colour "#RRGGBB(AA)" — bound to the preview backdrop fill (§5.6 / Q12).
    hex: str
    fabric_type: str
    # The §5.1 rule input: availableMethods = colour.allowed_methods. Kept as raw strings (not the
    # enum) so an unknown future method from the DB never fails the parse (Rule 4).
    allowed_methods: list[str]


class StoleOut(BaseModel):
    """One purchasable stole: a colour cut in a style, at that pair's price (SPEC §5.1, §4).

    This is a cell of the style x colour matrix, and ``id`` is the ``stole_base_id`` a design and a
    quote name. A pair the shop does not sell simply has no entry, which is how the picker knows
    not to offer it — availability is the presence of a row, not a flag on one.
    """

    id: int
    style_id: int
    colour_id: int
    base_price: int


class VinylColorOut(BaseModel):
    """A vinyl (HTV) colour swatch (SPEC §5.1)."""

    id: int
    name: str
    hex: str
    finish: str
    price_per_press: int
    # Remaining roll length in **integer millimetres**, passed straight from the model (§5.4 mm
    # system) — the same minor-unit-on-the-wire convention as money (dirham): the client derives
    # metres for display, exactly as ``formatMoney`` divides dirham. The §5.1 swatch rule only
    # needs ``> 0`` to decide active vs greyed-out.
    stock_length_mm: int


class FontOut(BaseModel):
    """A design font as offered by the text tool (SPEC §5.7).

    ``family_name`` is an identifier, not translated content, so there is no bilingual pair and
    no locale resolution. ``supports_arabic`` is the §5.7 filter applied when the text contains
    Arabic characters.
    """

    id: int
    family_name: str
    supports_arabic: bool
    google_font_name: str | None = None
    # Storage path/key to the pinned binary; the frontend loads it once T7 ships the binaries
    # (§5.8 item 6 / ADR-001 — fonts are pinned and shipped, never CDN-loaded at runtime).
    file_path: str


class ConfiguratorConfigOut(BaseModel):
    """The §5.1 rule-engine config the UI needs but can't derive from a stole row (Rule 4).

    ``max_vinyl_colors`` is the distinct-colour cap the vinyl palette enforces (Q8 — the same
    ``configurator.max_vinyl_colors`` Setting the T5 validator reads). ``method_disabled_reasons``
    maps each print method to its locale-resolved tooltip, shown when the method is absent from a
    stole's ``allowed_methods`` (Q9 — a method is not a stored row, so the copy lives in bilingual
    Setting rows the shop can reword without a deploy).

    ``background_removal`` is the §5.7 capability flag (phase-5 Q8,
    ``configurator.background_removal``): the image tool shows its button only when the shop has
    switched the tool on, rather than offering one that answers 409.
    """

    max_vinyl_colors: int
    method_disabled_reasons: dict[str, str]
    background_removal: bool
    locale: Locale


class PublicClipArtOut(BaseModel):
    """A clip-art mark as the customer picker consumes it (SPEC §5.7, §12).

    Deliberately *not* the admin contract (``schemas/admin_configurator.ClipArtOut``): the bilingual
    ``name_ar``/``name_en`` pair is resolved to one ``name`` for the requested locale (§12 — the
    fallback lives in the read layer), and the admin-only identity/soft-delete columns
    (``content_sha256``/``is_active``) are omitted. ``svg_path`` is the normalised, closed-contour
    path ``d`` string in **millimetres** (T3) — the browser renders it as a ``fabric.Path`` at true
    size, the same geometry the T4 renderer resolves from the row (the canvas carries only a
    ``clipArtId`` reference, phase-5 Q3). ``view_width_mm``/``view_height_mm`` are the mark's mm
    extents (its default placed size).
    """

    id: int
    name: str
    category: str
    svg_path: str
    view_width_mm: int
    view_height_mm: int


class ClipArtListOut(BaseModel):
    """A page of active clip-art marks plus the picker's category chips (SPEC §5.7, §14).

    ``total`` is the count of marks matching the search/category filter (for pagination);
    ``categories`` is the **unfiltered** distinct set of active categories, so the picker's chips
    stay stable as the search narrows the visible marks. ``items`` are already locale-resolved.
    """

    items: list[PublicClipArtOut]
    total: int
    categories: list[str]
    locale: Locale


class StoleListOut(BaseModel):
    """The configurator's stole catalogue as **two dimensions plus the matrix** (SPEC §5.1, §4).

    ``styles`` and ``colours`` are what the two pickers render; ``stoles`` is every pair the shop
    actually sells, so the client shows three style options rather than twelve swatches, greys the
    colours a chosen style is not offered in, and resolves the pair to the ``stole_base_id`` the
    quote and the design need. Prices ride the pair, because a three-place cut is not a band and a
    maroon may not cost what a black does.
    """

    styles: list[StoleStyleOut]
    colours: list[StoleColourOut]
    stoles: list[StoleOut]
    currency: CurrencyOut
    locale: Locale


class VinylColorListOut(BaseModel):
    """Active vinyl colours plus the resolved locale and active currency."""

    colors: list[VinylColorOut]
    currency: CurrencyOut
    locale: Locale


class PublicTemplateOut(BaseModel):
    """A pre-built design as the customer picker consumes it (SPEC §5.7, §12).

    Deliberately *not* the admin contract (``schemas/admin_configurator.TemplateOut``): the
    bilingual pair is resolved to one ``name`` for the requested locale (§12), the soft-delete flag
    is omitted, and **``canvas_json`` is absent**. The picker only ever shows a card; the design
    itself arrives when the customer commits to it, through ``POST /designs/from-template``, which
    copies it server-side and re-validates it (Rule 3). Not putting it on this response also keeps
    the picker's payload small on a phone (§14).

    ``stole_base_id`` and ``method`` are carried because loading a template *switches the customer
    to them* — the client restores both pickers from the pair, exactly as it does when resuming a
    saved design.
    """

    id: int
    name: str
    category: str
    # A stored URL, never base64 (§13.3); null until the shop supplies template artwork, in which
    # case the picker renders a named tile rather than a fake preview.
    thumbnail_url: str | None
    stole_base_id: int
    method: str


class TemplateListOut(BaseModel):
    """The offerable templates plus the picker's category chips (SPEC §5.7, §14).

    Every item is one a customer can actually load: a template whose stole (or its colour, or its
    style) has been deactivated, or whose method the fabric no longer allows, is not listed at all
    — an offer that would answer 422 the moment it was clicked is not an offer. ``categories`` is
    computed over that same offerable set before any category filter, so a chip never leads to an
    empty grid (the clip-art picker's rule).
    """

    items: list[PublicTemplateOut]
    categories: list[str]
    locale: Locale
