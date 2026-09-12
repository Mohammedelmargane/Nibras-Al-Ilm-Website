"""Design validator — the Rule-3 server authority (SPEC §13.1, §5.8, §5.1) — web-agnostic.

**Never trust the design payload.** On the quote path (T5), and again at cart-add and checkout
(T6), a customer design is re-validated here against the database before it is priced or accepted:
**every object is a kind the platform can manufacture**, the stole exists and is active, the method
is in that stole's ``allowed_methods``, every vinyl colour used exists and is in stock, every font
is a real ``DesignFont``, every clip-art mark is an active ``ClipArt`` row, every customer image
references an ``UploadedAsset`` this session owns and resolves above the §5.7 DPI floor **at its
placed size**, the distinct-colour count is within the configurable cap, every object lies wholly
within **one** of the stole's print areas (``core/panels`` — a stole hangs as two panels, each
pressed on its own), every §7 personalisation field is a usable key on a uniformly styled text
object, and the §5.8 Arabic text constraints hold. The first failure raises a specific
``DesignValidationError`` code — never a silent correction (§13.1).

**A reference is never an address (Rule 3).** Clip art carries a ``clipArtId`` and an image an
``assetId``; the geometry and the pixels are resolved from the row, and the object's own ``path`` /
``src`` are ignored by both tiers. Nothing here or in the renderer dereferences a client-supplied
URL, so an image ``src`` pointing at a link-local metadata address is not blocked — it is never
read.

**The object-type check is what keeps this validator and the production renderer in agreement.**
Both read :data:`~app.core.fabric.SUPPORTED_OBJECT_TYPES`, so this module cannot accept a design
that :func:`~app.services.render.scene.build_scene` would later refuse — which would mean an order
quoted, paid for and frozen, failing only when the shop tries to render its files (Phase-5 T1).

**Bounds are measured, not estimated (§13.1 / §5.8 item 5).** Client-supplied widths are never used
— Fabric's own bounding box is wrong for Arabic ligatures, so trusting it would let out-of-bounds
designs through. Phase 3 shipped a deliberate *conservative estimate* (a character-count heuristic
with a +30 % Arabic margin) because harfbuzz was not yet available server-side; Phase-5 T2 replaced
it with the real thing. :mod:`app.services.design_metrics` reconstructs the design through the
production renderer and reports the exact inked extent of every object, so the print-area check now
asks the only question that matters: **does the ink that will actually be printed fit the platen?**
This module still renders nothing itself (Rule 1) — it measures through the seam and discards the
geometry.

That is also what makes a **curved** object's bounds path-aware for free (§5.7, Phase-5 T7): the
renderer places its glyphs along the arc, so the extent this checks is the arc's, not the flat
box's. An arc that swings past the platen edge is rejected ``object_out_of_bounds`` even though the
object's own box sits comfortably inside it — precisely because nothing here re-derives a size of
its own.

Every rule value comes from a DB row (Rule 4): the stole's ``allowed_methods``, the vinyl stock, the
font table, and the ``configurator.*`` / ``personalization.*`` Settings (the vinyl-colour cap, the
§5.4 minimum text height / vinyl stroke width, the §5.7 image DPI floor, and the §7 field cap) — no
hardcoded colours, methods, caps or thresholds.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import panels
from app.core.arabic import contains_arabic
from app.core.fabric import (
    SUPPORTED_OBJECT_TYPES,
    asset_id,
    canvas_objects,
    clip_art_id,
    curvature,
    fnum,
    is_clip_art,
    is_field_key,
    is_image,
    is_text,
    normalise_hex_fill,
    normalise_hex_stroke,
    object_type,
    personalization_field,
)
from app.models.asset import UploadedAsset
from app.models.configurator import ClipArt, DesignFont, PrintMethod, StoleBase, VinylColor
from app.models.setting import Setting
from app.services import assets as asset_service
from app.services import design_metrics, stole_layout
from app.services.render import bidi
from app.services.render.fonts import ResolvedFont
from app.services.render.scene import ImageSource

# --- Error codes (machine keys the client localizes; no user-facing literals) ------------------

UNSUPPORTED_OBJECT = "design.unsupported_object"
UNSUPPORTED_PROPERTY = "design.unsupported_property"
STOLE_NOT_FOUND = "design.stole_not_found"
STOLE_INACTIVE = "design.stole_inactive"
METHOD_NOT_ALLOWED = "design.method_not_allowed"
FONT_NOT_FOUND = "design.font_not_found"
FONT_UNAVAILABLE = "design.font_unavailable"
CLIP_ART_NOT_FOUND = "design.clip_art_not_found"
CLIP_ART_INACTIVE = "design.clip_art_inactive"
IMAGE_NOT_ALLOWED_FOR_VINYL = "design.image_not_allowed_for_vinyl"
IMAGE_ASSET_NOT_FOUND = "design.image_asset_not_found"
IMAGE_RESOLUTION_TOO_LOW = "design.image_resolution_too_low"
OBJECT_OUT_OF_BOUNDS = "design.object_out_of_bounds"
STALE_PLACEMENT = "design.stale_placement"
TEXT_TOO_SMALL = "design.text_too_small"
VINYL_STROKE_TOO_THIN = "design.vinyl_stroke_too_thin"
UNRENDERABLE = "design.unrenderable"
ARABIC_PER_CHAR_STYLES = "design.arabic_per_char_styles"
ARABIC_CHAR_SPACING = "design.arabic_char_spacing"
ARABIC_JUSTIFY = "design.arabic_justify"
ARABIC_CURVED = "design.arabic_curved"
# The string carries explicit Unicode bidi formatting codes (RLE/LRO/RLI/…). `render/bidi` resolves
# a mixed Arabic/Latin line without them and refuses rather than guess with them, so a design that
# contains one is rejected by name here instead of falling into `design.unrenderable`'s backstop —
# which that backstop's own docstring asks for.
BIDI_UNSUPPORTED = "design.bidi_unsupported"
VINYL_COLOR_NOT_FOUND = "design.vinyl_color_not_found"
VINYL_COLOR_OUT_OF_STOCK = "design.vinyl_color_out_of_stock"
TOO_MANY_COLORS = "design.too_many_colors"
FIELD_ON_NON_TEXT = "design.field_on_non_text"
FIELD_KEY_INVALID = "design.field_key_invalid"
FIELD_PER_CHAR_STYLES = "design.field_per_char_styles"
TOO_MANY_FIELDS = "design.too_many_fields"

# Phase-7 D4 (Q1). How far an object's measured ink may sit outside a panel before the overshoot
# stops being the editor/renderer disagreement and starts being a customer who dragged it out.
#
# The editor places and clamps by Fabric's **box**; the renderer inks by the **measured extent**,
# and the two disagree — an alef's ascender reaches ~0.1 mm further across the cross axis than the
# box says. A design saved under the old placement is therefore refused for an overshoot no human
# can see, and "move it inside and try again" names an action whose required magnitude is invisible.
#
# One millimetre is the discriminator because it is roughly the smallest overshoot a customer could
# have caused *and noticed*: at 1 mm on a 250 mm panel the object is visibly at the edge. Below it,
# the customer did nothing — the file is stale, and the instruction that helps is "re-open and save
# it again", which re-places the object under the fixed geometry. It is a heuristic and is written
# down as one; it decides only **which message** a refusal carries, never whether it refuses.
STALE_PLACEMENT_TOLERANCE_MM = 1.0

# The Setting that caps distinct vinyl colours per design (Q8, Rule 4). Default when the row is
# absent, matching the seed.
MAX_VINYL_COLORS_SETTING = "configurator.max_vinyl_colors"
_DEFAULT_MAX_VINYL_COLORS = 4

# The §5.4 manufacturing minimums (Phase-4 Q6, built in Phase-5 T2), both `Setting` rows so a shop
# recalibrates for a new press or vinyl without a deploy (Rule 4).
#
# **A missing or malformed row means the check is off, never that a design is refused.** Absent
# configuration is a shop state, not a customer error, and no threshold at all is what Phases 1-4
# already shipped. The seed writes both rows at 0 for the same reason: what counts as too small to
# press, or too thin to weed, is measured on the shop's own equipment — inventing a number here
# would be exactly the hardcoded rule Rule 4 forbids.
MIN_TEXT_HEIGHT_SETTING = "configurator.min_text_height_mm"
MIN_VINYL_STROKE_SETTING = "configurator.min_vinyl_stroke_mm"

# The §7 cap on distinct personalisation fields in one master design (Phase-6 T1, Rule 4). §7 puts
# the realistic range at "typically a name field, sometimes a department or year"; the default
# leaves headroom for a school that wants more. A shop policy number, not structure — so a row,
# read the same way the vinyl-colour cap is, with the default standing in when it is absent.
MAX_PERSONALIZATION_FIELDS_SETTING = "personalization.max_fields"
_DEFAULT_MAX_PERSONALIZATION_FIELDS = 5


class DesignValidationError(Exception):
    """A design failed server-side validation; ``code`` is the machine error key (§13.1)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class ValidatedDesign:
    """The pricing-relevant snapshot a validated design yields (fed straight to the PricingService).

    ``press_pass_prices`` holds one ``VinylColor.price_per_press`` per distinct vinyl colour
    **per panel** it appears on (empty for sublimation) — the §4 ``press_pass_cost`` is their sum.
    Each panel is pressed as its own job, so the same colour on both panels of a stole is two
    passes; the list length is therefore a count of *pressings*, not of distinct colours.

    ``font_licensing_fees`` holds one ``DesignFont.licensing_fee`` per distinct **licensed** family
    the design uses — the §4 ``font_licensing_surcharge`` is their sum. Unlike the press passes it
    is charged once per family however many times the family appears: a licence is bought for the
    design, not for each line of text set in it.
    """

    stole_base_id: int
    base_price: int
    method: str
    press_pass_prices: list[int]
    font_licensing_fees: list[int] = field(default_factory=list)
    # Exact inked area in mm², measured through the renderer — the §4 `printed_area_cost` input.
    # Measured here rather than in the pricing service so a design is shaped once per quote.
    printed_area_mm2: float = 0.0
    # The catalogue product whose `PriceTier` ladder tiers this line's quantity (`StoleStyle
    # .product_id`, Phase-6 Q2/T6). Carried here because it is a pricing fact resolved off a row
    # the validator has already loaded; `None` = this cut has no ladder, so no volume break.
    tier_product_id: int | None = None


async def _max_vinyl_colors(db: AsyncSession) -> int:
    raw = await db.scalar(select(Setting.value).where(Setting.key == MAX_VINYL_COLORS_SETTING))
    if raw is None:
        return _DEFAULT_MAX_VINYL_COLORS
    try:
        return int(raw)
    except ValueError:
        return _DEFAULT_MAX_VINYL_COLORS


async def _max_personalization_fields(db: AsyncSession) -> int:
    raw = await db.scalar(
        select(Setting.value).where(Setting.key == MAX_PERSONALIZATION_FIELDS_SETTING)
    )
    if raw is None:
        return _DEFAULT_MAX_PERSONALIZATION_FIELDS
    try:
        return int(raw)
    except ValueError:
        return _DEFAULT_MAX_PERSONALIZATION_FIELDS


async def threshold_mm(db: AsyncSession, key: str) -> float:
    """A §5.4 minimum in mm from its ``Setting`` row; 0 (check disabled) if absent or malformed."""
    raw = await db.scalar(select(Setting.value).where(Setting.key == key))
    if raw is None:
        return 0.0
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 0.0


def _check_object_types(objects: list[dict]) -> None:
    """Reject any object the platform cannot manufacture (§13.1, Rules 1/3).

    The first object check, because everything after it reads properties whose meaning depends on
    the object being a kind we understand — reporting ``font_not_found`` for an object that can
    never reach a print file at all would point the customer at the wrong thing.

    An object with no ``type`` is rejected as well: ``object_type`` yields ``""``, which is not in
    the registry, and an untyped object is exactly as unmanufacturable as an unknown one.
    """
    for obj in objects:
        if object_type(obj) not in SUPPORTED_OBJECT_TYPES:
            raise DesignValidationError(UNSUPPORTED_OBJECT)


async def _check_personalization_fields(db: AsyncSession, objects: list[dict]) -> None:
    """The §7 rules on a master design's personalised fields (§13.1, Rules 3/4).

    Runs straight after the object-type check, because "is this a field we can fill in" is the same
    kind of structural question as "is this an object we can print" — and both must be answered
    before anything reads a property whose meaning depends on the answer.

    Four rejections, each with its own code:

    * **A field must be a text object.** Substitution writes a string into ``text``; a clip-art path
      or a raster has nowhere for a name to go, so a key on one is a design the shop could never
      personalise. :func:`~app.services.personalization.substitute` guards on the same condition, so
      this is the rule and that is its by-construction backstop.
    * **The key must be usable** (:func:`~app.core.fabric.is_field_key`). A blank, a number, or a
      key carrying characters a folder name or a spreadsheet header would have to escape is
      rejected here rather than being read as ordinary text — a field the server stopped seeing is
      a name that silently never gets substituted.
    * **A field object carries no per-character styles.** Fabric indexes ``styles`` by character
      position, so substituting a different name moves the styling onto arbitrary letters: a design
      that validated, priced and froze, then printed wrong. §5.8 item 1 already requires a text
      object to be uniformly styled; the Arabic branch below enforces it for Arabic content, and a
      field needs it whatever the script, because its content is not what the customer typed.
    * **The distinct-key count is capped** by ``personalization.max_fields`` (Rule 4).

    A design with no fields at all is untouched by every one of these — which is every design the
    platform has taken so far.
    """
    keys: list[str] = []
    for obj in objects:
        key = personalization_field(obj)
        if key is None:
            continue
        if not is_text(obj):
            raise DesignValidationError(FIELD_ON_NON_TEXT)
        if not is_field_key(key):
            raise DesignValidationError(FIELD_KEY_INVALID)
        if obj.get("styles"):  # non-empty dict or list
            raise DesignValidationError(FIELD_PER_CHAR_STYLES)
        if key not in keys:
            keys.append(key)

    if keys and len(keys) > await _max_personalization_fields(db):
        raise DesignValidationError(TOO_MANY_FIELDS)


def _panels_of(stole: StoleBase) -> tuple[panels.Panel, ...]:
    """The stole's print areas in canvas space (§5.4); its style's rows are the authority."""
    try:
        return stole_layout.layout_of_stole(stole)
    except stole_layout.StoleLayoutError as exc:
        # A stole whose geometry cannot be resolved cannot be sold: we do not know where the ink
        # goes, so there is no honest answer to "does this fit". Reported as unrenderable, the
        # existing code for "the pipeline cannot build this", rather than as a bounds failure the
        # customer would try to fix by moving text.
        raise DesignValidationError(UNRENDERABLE) from exc


def _assign_panels(
    metrics: design_metrics.DesignMetrics, layout: tuple[panels.Panel, ...]
) -> dict[int, panels.Panel]:
    """Map each inked object to the panel it prints on, or reject it (§5.4, §13.1).

    The extents come from the production renderer (via :mod:`app.services.design_metrics`), so this
    asks about the geometry that will actually be printed rather than about a box the client
    declared. A tolerance is deliberately not applied: a panel is the platen limit, and the editor
    already clamps by the object box, which is the more generous measure — so anything the editor
    allowed is comfortably inside what this checks.

    **An object belongs to exactly one panel**, because a panel is one pressing: geometry spanning
    two of them could not be laid down in a single pass, and ink in the gap is not on the garment at
    all. Both come back as ``object_out_of_bounds`` — see :func:`panels.panel_of` for why they share
    one code. The mapping is the input to the per-panel press-pass count, so it is built here rather
    than being re-derived from the same boxes further down.
    """
    assigned: dict[int, panels.Panel] = {}
    for box in metrics.bounds:
        panel = panels.panel_of(
            panels.Box(box.min_x_mm, box.min_y_mm, box.max_x_mm, box.max_y_mm), layout
        )
        if panel is None:
            raise DesignValidationError(_out_of_bounds_code(box, layout))
        assigned[box.object_index] = panel
    return assigned


def _out_of_bounds_code(box: design_metrics.ObjectBounds, layout: tuple[panels.Panel, ...]) -> str:
    """Which refusal an off-panel object earns: the customer's, or a stale file's (D4).

    ``panel_of`` has already answered ``None``; this decides only how to say so. An object that
    misses its nearest panel by less than :data:`STALE_PLACEMENT_TOLERANCE_MM` was not put there by
    anybody — it is a design saved before the placement fix, whose ink disagrees with the box the
    editor clamped, and the only action that helps is re-opening it in the editor so it is placed
    again. Telling that customer to "move it inside" names a movement of a tenth of a millimetre
    they cannot see and did not cause.

    Anything further out is an ordinary out-of-bounds design and keeps its original code.
    """
    if not layout:
        return OBJECT_OUT_OF_BOUNDS
    as_box = panels.Box(box.min_x_mm, box.min_y_mm, box.max_x_mm, box.max_y_mm)
    nearest = panels.overshoot_mm(as_box, layout)
    if 0.0 < nearest < STALE_PLACEMENT_TOLERANCE_MM:
        return STALE_PLACEMENT
    return OBJECT_OUT_OF_BOUNDS


async def _check_minimum_sizes(db: AsyncSession, objects: list[dict], method: str) -> None:
    """The §5.4 manufacturing minimums: text too small to press, vinyl too thin to weed.

    *"Enforce a minimum text height and minimum vinyl stroke width — thin vinyl cannot be weeded and
    will tear. Reject designs below the threshold with a specific message."*

    Text height is the object's **effective font size** (``fontSize × |scaleY|``, millimetres in
    this canvas per §5.4's 1-unit-per-mm rule) rather than the measured ink height: it is the number
    the editor's size control shows and the one a shop quotes a limit in, and it does not vary with
    whether the line happens to contain an ascender. The stroke minimum applies to vinyl only —
    sublimation lays down ink, which has no weeding limit.
    """
    min_text_mm = await threshold_mm(db, MIN_TEXT_HEIGHT_SETTING)
    min_stroke_mm = await threshold_mm(db, MIN_VINYL_STROKE_SETTING)
    is_vinyl = method == PrintMethod.vinyl.value

    for obj in objects:
        if min_text_mm > 0 and is_text(obj) and str(obj.get("text", "") or "").strip():
            height_mm = fnum(obj, "fontSize", 0.0) * abs(fnum(obj, "scaleY", 1.0))
            if 0 < height_mm < min_text_mm:
                raise DesignValidationError(TEXT_TOO_SMALL)

        if min_stroke_mm > 0 and is_vinyl and _stroke_width_mm(obj) > 0:
            if _stroke_width_mm(obj) < min_stroke_mm:
                raise DesignValidationError(VINYL_STROKE_TOO_THIN)


def _stroke_width_mm(obj: dict) -> float:
    """An object's effective stroke width in mm; 0 when it carries no stroke.

    Fabric only paints a stroke when both a colour and a width are set, so both are required here —
    a ``strokeWidth`` with no ``stroke`` draws nothing and must not trip a threshold.

    **The scale factor is the smaller axis** (Phase-5 T6 correction to T2, which used the larger).
    Fabric does not set ``strokeUniform`` on design text, so a non-uniformly scaled object draws a
    band that is thin on two edges and thick on the other two — scaleX 1.0 / scaleY 0.15 turns 2 mm
    stroke into a 0.3 mm sliver top and bottom. Weeding fails at the *narrowest* point, so that is
    what the §5.4 threshold has to measure; taking the larger axis let a hairline band through.
    """
    stroke = obj.get("stroke")
    if not isinstance(stroke, str) or not stroke:
        return 0.0
    scale = min(abs(fnum(obj, "scaleX", 1.0)), abs(fnum(obj, "scaleY", 1.0)))
    return fnum(obj, "strokeWidth", 0.0) * scale


def _check_unsupported_properties(objects: list[dict]) -> None:
    """Reject properties the production renderer refuses (§13.1, Rules 1/3).

    T1 closed this gap for object *types*; these are the same bug one level down — a flipped object,
    or one whose colour the pipeline cannot name, is accepted and then refused by ``build_scene``,
    which means an order taken for a design the shop cannot manufacture. Runs **after** the §5.4
    minimums so that a hairline stroke reports ``vinyl_stroke_too_thin`` (the specific, actionable
    message) rather than this generic one.

    **A stroke is no longer refused** (Phase-5 T6): the renderer converts it to a closed silhouette
    (``render/scene._stroke_path``). But a stroke *colour* the pipeline cannot separate is just as
    unmanufacturable as an unnameable fill — `_check_vinyl_colors` skips a non-hex stroke, so
    this a stroked design could dodge the stock and colour-cap checks — so it is rejected here, the
    same rule the fill already gets. The flip branch stays until something needs it.
    """
    for obj in objects:
        if obj.get("flipX") or obj.get("flipY"):
            raise DesignValidationError(UNSUPPORTED_PROPERTY)
        # A raster has no fill and never will (§5.7 — it is sublimation-only, so it is never a cut
        # layer and never enters the colour rules below). Requiring one here would reject every
        # image object before any of the §5.7 rules got to say something useful about it.
        if is_image(obj):
            continue
        # A fill the pipeline cannot name is not just unrenderable, it is a hole in the vinyl rules:
        # `_check_vinyl_colors` skips anything that is not a hex string, so before this check a
        # design could dodge the stock and colour-cap checks entirely by sending `rgb(255,0,0)`.
        if normalise_hex_fill(obj) is None:
            raise DesignValidationError(UNSUPPORTED_PROPERTY)
        # The same guard for a **painted** stroke: a colour the renderer cannot separate into its
        # own cut layer. "Painted" needs both a colour and a width, and reading it as width alone
        # is what broke every template for sixteen days (2026-08-27 → 2026-09-12): Fabric's own
        # defaults are `strokeWidth: 1` with `stroke: null`, so a template — which stores neither
        # key — came back from `loadFromJSON` carrying a width and no colour and was refused
        # `design.unsupported_property` on its first live quote. A width with no colour paints
        # nothing, which is already how every other tier reads it: `_stroke_scale` above returns
        # 0.0, `render/scene` skips on `stroke_hex is None`, `used-colors.ts` counts no colour and
        # the toolbar's `hasStroke` requires both. `normalise_hex_stroke` answers only "is this
        # colour printable" and says so — whether the object *has* a stroke is this caller's
        # question, and this is the answer.
        raw_stroke = obj.get("stroke")
        painted = isinstance(raw_stroke, str) and raw_stroke.strip() != ""
        if painted and fnum(obj, "strokeWidth", 0.0) > 0 and normalise_hex_stroke(obj) is None:
            raise DesignValidationError(UNSUPPORTED_PROPERTY)


def _check_arabic_constraints(objects: list[dict]) -> None:
    """The §5.8 structural rejections for text objects whose content contains Arabic (§13.1)."""
    for obj in objects:
        if not is_text(obj):
            continue
        if not contains_arabic(str(obj.get("text", "") or "")):
            continue
        # Item 1: no per-character styling — Fabric stores it under ``styles`` (empty = uniform).
        styles = obj.get("styles")
        if styles:  # non-empty dict or list
            raise DesignValidationError(ARABIC_PER_CHAR_STYLES)
        # Item 2: charSpacing locked to 0 for Arabic.
        if fnum(obj, "charSpacing", 0.0) != 0:
            raise DesignValidationError(ARABIC_CHAR_SPACING)
        # Item 3: justify disabled for Arabic.
        if str(obj.get("textAlign", "")).lower() == "justify":
            raise DesignValidationError(ARABIC_JUSTIFY)
        # Item 4: curved/arc (text-on-path) disabled for Arabic — the §5.7 curve is Latin-only,
        # settled and not re-opened (ADR-001; phase-5 Q1, product owner 2026-08-24).
        #
        # **Both spellings are refused.** `curvature` is the scalar the platform actually curves by
        # (phase-5 T7, `core.fabric.curvature`); `path` is the geometry Fabric serializes alongside
        # it, which the renderer ignores. A payload carrying either is asking for curved Arabic, and
        # §13.1 names the `path` form explicitly — so neither is quietly dropped.
        if obj.get("path") or curvature(obj) != 0:
            raise DesignValidationError(ARABIC_CURVED)


def _check_bidi(objects: list[dict]) -> None:
    """Every text object must resolve into directional runs the render tier can shape (UAX #9).

    The renderer itemises a mixed Arabic/Latin line and shapes each run in its own direction, which
    is what keeps a year inside an Arabic line reading ``2026`` rather than ``6202``. What it will
    not do is resolve an **explicit** embedding or override code: those change what the line says,
    a subset cannot resolve them faithfully, and the result would be pressed into vinyl. Checked
    here, before anything is measured, so the refusal carries its own code rather than arriving as
    the generic ``design.unrenderable``.
    """
    for obj in objects:
        if not is_text(obj):
            continue
        try:
            bidi.resolve_levels(str(obj.get("text", "") or ""), _text_direction(obj))
        except bidi.BidiUnsupported as exc:
            raise DesignValidationError(BIDI_UNSUPPORTED) from exc


def _text_direction(obj: dict) -> bidi.BaseDirection:
    """A text object's declared direction, defaulting to ``auto`` (the first strong character).

    Fabric writes ``direction`` on an RTL textbox (§5.8/ADR-001); anything else — including a value
    this tier does not know — is resolved from the content itself rather than assumed.
    """
    declared = str(obj.get("direction", "") or "").lower()
    return declared if declared in ("rtl", "ltr") else "auto"  # type: ignore[return-value]


async def _resolve_fonts(db: AsyncSession, objects: list[dict]) -> tuple[dict, list[int]]:
    """Every family used must be an active ``DesignFont`` **whose server binary resolves** (§5.8-6).

    Two distinct failures, two codes. ``font_not_found`` means the catalogue has no such active
    family — a stale or forged payload. ``font_unavailable`` means the row exists but this server
    cannot verify a binary for it, which is a shop configuration problem: the design cannot be
    shaped here, so it cannot be measured, priced or manufactured here either. Refusing at
    validation surfaces that while the customer is still designing rather than after they have paid.

    Returns the shaped fonts **and** §4's ``font_licensing_surcharge`` inputs: one
    ``DesignFont.licensing_fee`` per distinct licensed family the design actually uses, ordered by
    family name so a quote is stable between reads. Fee-free families contribute nothing rather
    than a zero, so an unlicensed design carries an empty list and no breakdown component. It is
    returned from here, beside the resolution, for the reason :func:`_check_vinyl_colors` returns
    ``press_pass_prices``: the rows are loaded here and nowhere else, and re-reading them in the
    pricing service would be a second query that could disagree with this one (Rule 3).
    """
    families: set[str] = set()
    for obj in objects:
        if not is_text(obj):
            continue
        family = str(obj.get("fontFamily") or "").strip()
        if not family:
            # A text object that names no font cannot be shaped, so the renderer refuses it too
            # ("text object has no fontFamily"). Reported as font_not_found rather than left to the
            # measurement backstop, because "no font" is the actionable thing to say about it.
            raise DesignValidationError(FONT_NOT_FOUND)
        families.add(family)

    if not families:
        return {}, []

    rows = (
        (
            await db.execute(
                select(DesignFont).where(
                    DesignFont.family_name.in_(families), DesignFont.is_active.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    if families - {row.family_name for row in rows}:
        raise DesignValidationError(FONT_NOT_FOUND)

    licensing_fees = [
        row.licensing_fee
        for row in sorted(rows, key=lambda r: r.family_name)
        if row.licensing_fee > 0
    ]

    try:
        return design_metrics.resolve_fonts(list(rows)), licensing_fees
    except design_metrics.FontUnavailable as exc:
        raise DesignValidationError(FONT_UNAVAILABLE) from exc


async def _resolve_clip_art(db: AsyncSession, objects: list[dict]) -> dict[int, str]:
    """Every clip-art object must reference an **active** ``ClipArt`` row; return id → geometry.

    The canvas carries only a reference (phase-5 Q3), so this is where a mark becomes real: the
    row's normalised path is read here and handed to the measurement, and later to the renderer, so
    both measure and print *the library's* artwork rather than anything the client sent (Rule 3).

    **Two codes where fonts have one, deliberately.** ``clip_art_not_found`` means no such row —
    tamper-only, since the picker offers active marks and nothing is ever hard-deleted.
    ``clip_art_inactive`` means the shop retired a mark a customer's design still uses, which is an
    ordinary situation rather than an attack: §3 designs are first-class and resumable, so a saved
    design can outlive the mark it was built with, and the customer deserves to be told that rather
    than shown a generic failure.

    **The renderer resolves the same rows without the active filter** (``services/production``): a
    frozen order must still render after the shop retires a mark, which is exactly why clip art is
    deactivated and never deleted. The asymmetry is the point — "may still be sold" and "was already
    sold" are different questions.
    """
    ids: set[int] = set()
    for obj in objects:
        if not is_clip_art(obj):
            continue
        mark_id = clip_art_id(obj)
        if mark_id is None:
            # No reference, or one that is not a usable row id — the object names no artwork at all.
            raise DesignValidationError(CLIP_ART_NOT_FOUND)
        ids.add(mark_id)

    if not ids:
        return {}

    rows = (await db.execute(select(ClipArt).where(ClipArt.id.in_(ids)))).scalars().all()
    by_id = {row.id: row for row in rows}
    if ids - set(by_id):
        raise DesignValidationError(CLIP_ART_NOT_FOUND)
    if any(not by_id[mark_id].is_active for mark_id in ids):
        raise DesignValidationError(CLIP_ART_INACTIVE)
    return {mark_id: by_id[mark_id].svg_path for mark_id in ids}


async def _resolve_images(
    db: AsyncSession,
    owner: asset_service.AssetOwner | None,
    objects: list[dict],
    method: str,
) -> dict[uuid.UUID, UploadedAsset]:
    """Every image object must reference an ``UploadedAsset`` **this owner owns** (§5.7, Rule 3).

    Two rules, in the order a customer can act on them.

    **Sublimation only.** §5.7 is unconditional: *"permitted for sublimation only (vinyl cannot
    reproduce photographs)"*. A vinyl design carrying any image is refused before anything is
    resolved, because "you cannot put a photograph on a vinyl stole" is the useful thing to say —
    not "that asset was not found".

    **The reference is resolved, the ``src`` is not read.** The canvas carries an ``assetId``
    (:func:`~app.core.fabric.asset_id`) and Fabric's own ``src`` beside it; only the id reaches the
    database and the renderer reads the bytes back through the row's ``storage_key``. Nothing in
    either tier ever dereferences a client-supplied URL, so the SSRF case — an ``src`` naming
    ``http://169.254.169.254/…`` — is closed structurally rather than by a blocklist.

    **One code for four failures**, deliberately: no usable ``assetId``, no owner to check against,
    an id that names no row, and an id that names *another customer's* row all raise
    ``image_asset_not_found``. A distinguishable "it exists but is not yours" would turn the quote
    endpoint into an enumeration oracle for other customers' uploads — the same anti-enumeration
    boundary ``services/design`` and ``services/assets`` already hold.

    A design quoted with **no owner at all** therefore cannot carry an image. That is the safe
    direction: an unattributable request must not be able to print a stranger's photograph, and the
    editor always has a session.
    """
    referenced: dict[int, uuid.UUID] = {}
    for index, obj in enumerate(objects):
        if not is_image(obj):
            continue
        if method == PrintMethod.vinyl.value:
            raise DesignValidationError(IMAGE_NOT_ALLOWED_FOR_VINYL)
        reference = asset_id(obj)
        if reference is None:
            raise DesignValidationError(IMAGE_ASSET_NOT_FOUND)
        referenced[index] = reference

    if not referenced:
        return {}
    if owner is None:
        raise DesignValidationError(IMAGE_ASSET_NOT_FOUND)

    ids = set(referenced.values())
    found = await db.execute(select(UploadedAsset).where(UploadedAsset.id.in_(ids)))
    rows = found.scalars().all()
    by_id = {row.id: row for row in rows}
    for reference in ids:
        asset = by_id.get(reference)
        if asset is None or not asset_service.owns(owner, asset):
            raise DesignValidationError(IMAGE_ASSET_NOT_FOUND)
    return by_id


async def _check_image_resolution(
    db: AsyncSession,
    metrics: design_metrics.DesignMetrics,
    assets_by_id: dict[uuid.UUID, UploadedAsset],
) -> None:
    """Re-check §5.7's DPI floor **at the placed size** — the enforcing copy (Rule 3, phase-5 Q7).

    *"Enforce minimum 150 DPI at placed size; warn below 300."* The rule is stated against the
    placement, not the file, and that distinction is the whole point: the same 1200 px image is
    305 DPI across 100 mm and 122 DPI across 250 mm, so **scaling the object up in the editor is
    what makes it unprintable**. T9 built the report and exposed it at
    ``GET /assets/{id}/dpi-report`` for the editor to ask live; this is the copy that decides, on
    every quote, save, cart-add and checkout. A client that never calls that route cannot thereby
    submit an under-resolution design.

    Below the floor is a **block**, not a warning (phase-5 Q7): §9 makes preflight results advisory,
    but §9 governs upload products, and a photograph pressed at 120 DPI onto a stole is a reprint.
    Between the floor and the warn level it prints, so a ``warn`` verdict passes here untouched —
    the editor is where that is surfaced.

    The placed size comes from the measured scene, never from the client's declared box, so a
    rotated placement is judged on what it actually prints (``design_metrics.ImagePlacement``).
    """
    if not metrics.images:
        return
    thresholds = await asset_service.dpi_thresholds(db)
    for placement in metrics.images:
        asset = assets_by_id.get(placement.asset_id)
        if asset is None:  # resolved above; a mismatch here would be a programming error
            raise DesignValidationError(IMAGE_ASSET_NOT_FOUND)
        try:
            report = asset_service.report_for(
                asset,
                placement.placed_width_mm,
                placement.placed_height_mm,
                thresholds=thresholds,
            )
        except asset_service.AssetError as exc:
            # A stored asset whose preflight record carries no pixel dimensions cannot be judged,
            # and an unjudgeable image must not be sold — reported as unrenderable, the existing
            # code for "the pipeline cannot build this".
            raise DesignValidationError(UNRENDERABLE) from exc
        if report.is_blocking:
            raise DesignValidationError(IMAGE_RESOLUTION_TOO_LOW)


async def _check_vinyl_colors(
    db: AsyncSession, objects: list[dict], assigned: dict[int, panels.Panel]
) -> list[int]:
    """Validate distinct vinyl colours against stock + the cap; return each colour's press price.

    A colour is every distinct object **fill** and every distinct **stroke** (§5.7): a stroked
    is two cut layers in two colours (Phase-5 T6, Q6), so its stroke is stock-checked, counts toward
    the cap and adds a press pass exactly like a fill — which is why a stroke raises the quote
    colour.

    **A press pass is per colour *per panel*** (product owner, 2026-08-28). Each panel of a stole
    goes on the platen as its own job, so a two-colour design carried on both panels is four
    passes, not two — the §4 ``press_pass_cost`` tracks work the press actually does. ``assigned``
    maps an inked object to its panel (:func:`_assign_panels`); an object that inks nothing is
    absent from it and buys no pass, which is why the list is built from that mapping rather than
    from the object list.

    **The colour cap stays a whole-design rule** and is still counted over every object. It is
    about how many distinct vinyl colours a design may use — an inventory and complexity limit —
    not about how many times the press closes, so repeating one colour on a second panel must not
    consume cap headroom.
    """
    distinct_hexes: list[str] = []
    seen: set[str] = set()
    # Colours per panel, insertion-ordered, so the press-pass list reads panel by panel in the
    # same stacking order the cut files separate in.
    per_panel: dict[int, list[str]] = {}

    def add(hex_value: str | None, panel: panels.Panel | None) -> None:
        # Normalised through the shared reader, so `#fff` and `#FFFFFF` are one colour here, one
        # press pass, and one lookup against the stocked hex — exactly as the cut files separate.
        if hex_value is None:
            return
        if hex_value not in seen:
            seen.add(hex_value)
            distinct_hexes.append(hex_value)
        if panel is not None:
            colors = per_panel.setdefault(panel.index, [])
            if hex_value not in colors:
                colors.append(hex_value)

    for index, obj in enumerate(objects):
        panel = assigned.get(index)
        # None (non-hex) was rejected by _check_unsupported_properties.
        add(normalise_hex_fill(obj), panel)
        if fnum(obj, "strokeWidth", 0.0) > 0:
            add(normalise_hex_stroke(obj), panel)

    if not distinct_hexes:
        return []

    rows = await db.execute(select(VinylColor).where(VinylColor.is_active.is_(True)))
    by_hex = {color.hex.lower(): color for color in rows.scalars().all()}

    def resolve(hex_value: str) -> VinylColor:
        color = by_hex.get(hex_value.lower())
        if color is None:
            raise DesignValidationError(VINYL_COLOR_NOT_FOUND)
        if color.stock_length_mm <= 0:
            raise DesignValidationError(VINYL_COLOR_OUT_OF_STOCK)
        return color

    # Stock and existence are checked over every distinct colour, including one used only by an
    # object that inks nothing: an unstocked colour in the payload is a stale or forged design
    # either way, and it should not depend on whether that object happened to draw anything.
    for hex_value in distinct_hexes:
        resolve(hex_value)

    cap = await _max_vinyl_colors(db)
    if len(distinct_hexes) > cap:
        raise DesignValidationError(TOO_MANY_COLORS)

    return [
        resolve(hex_value).price_per_press
        for _, colors in sorted(per_panel.items())
        for hex_value in colors
    ]


async def validate_design(
    db: AsyncSession,
    *,
    stole_base_id: int,
    method: PrintMethod,
    canvas_json: dict,
    asset_owner: asset_service.AssetOwner | None = None,
    layout: tuple[panels.Panel, ...] | None = None,
) -> ValidatedDesign:
    """Re-validate a design against the DB (§13.1) and return its pricing snapshot, or raise.

    Raises :class:`DesignValidationError` with a specific ``design.*`` code on the first failure.

    ``asset_owner`` is who is asking, and it matters only for §5.7 customer images: an image object
    may reference an ``UploadedAsset`` only if this owner owns it (Phase-5 T10). Every caller that
    can identify a session passes one; a design carrying an image cannot be validated without it,
    which is the safe direction (see :func:`_resolve_images`).

    **The check order is deliberate**, because the first failure is the one the customer is told
    about and it should be the most actionable one. Configuration first (stole, method), then the
    structural questions that decide whether the design is even a thing we can build **or
    personalise** (object types, §7 fields, fonts, clip art, image assets), then the §5.8 Arabic
    rules and the §5.4 minimums — each with a specific message — and only then the measurement,
    whose bounds check and §5.7 DPI check need everything above to have already passed.

    ``layout`` overrides the panel geometry the design is *measured* against, and exists for one
    caller: T37's staff correction of a design on a **placed** order, which must measure against the
    geometry frozen into ``OrderItem.design_json`` at checkout rather than the stole's current
    style. Object coordinates are absolute canvas millimetres, so a style edited since the sale
    would move the goalposts under an order already paid for — the same reason the renderer reads
    the frozen layout (`stole_layout.layout_from_frozen`). Every other caller passes ``None`` and
    measures against the live rows, which is right for a design still being sold.
    """
    stole = await db.get(StoleBase, stole_base_id)
    if stole is None:
        raise DesignValidationError(STOLE_NOT_FOUND)
    if not stole.is_active:
        raise DesignValidationError(STOLE_INACTIVE)

    method_value = method.value
    if method_value not in stole.allowed_methods:
        raise DesignValidationError(METHOD_NOT_ALLOWED)

    objects = canvas_objects(canvas_json)
    _check_object_types(objects)
    await _check_personalization_fields(db, objects)
    fonts, font_licensing_fees = await _resolve_fonts(db, objects)
    clip_art = await _resolve_clip_art(db, objects)
    image_assets = await _resolve_images(db, asset_owner, objects, method_value)
    _check_arabic_constraints(objects)
    _check_bidi(objects)
    await _check_minimum_sizes(db, objects, method_value)
    _check_unsupported_properties(objects)

    layout = _panels_of(stole) if layout is None else layout
    # Metadata only — measuring a placement needs its geometry, not its pixels, so a quote never
    # pulls an uploaded file out of storage (`render.scene.ImageSource`).
    image_sources = {asset.id: ImageSource(mime=asset.mime) for asset in image_assets.values()}
    metrics = _measure(canvas_json, stole, fonts, clip_art, image_sources)
    assigned = _assign_panels(metrics, layout)
    await _check_image_resolution(db, metrics, image_assets)

    press_pass_prices: list[int] = []
    if method_value == PrintMethod.vinyl.value:
        press_pass_prices = await _check_vinyl_colors(db, objects, assigned)

    return ValidatedDesign(
        stole_base_id=stole.id,
        base_price=stole.base_price,
        method=method_value,
        press_pass_prices=press_pass_prices,
        font_licensing_fees=font_licensing_fees,
        printed_area_mm2=metrics.inked_area_mm2,
        # `style` is a selectin relationship, so this costs nothing beyond the load above.
        tier_product_id=stole.style.product_id,
    )


@dataclass(frozen=True)
class DesignGeometry:
    """Everything a design has to be **measured** with, resolved from the database.

    The four things :func:`validate_design` resolves before it can measure anything: the panel
    layout the objects sit on, the verified font binaries, the clip-art geometry the library owns,
    and the metadata of the images placed on it. A caller that needs to measure a design *without*
    judging it — the §7 row verdicts, which shape one graduate's name against the master's fields
    (:mod:`app.services.personalization_rows`) — needs exactly this and nothing else.
    """

    layout: tuple[panels.Panel, ...]
    fonts: dict[str, ResolvedFont]
    clip_art: dict[int, str]
    images: dict[uuid.UUID, ImageSource]


async def resolve_geometry(
    db: AsyncSession,
    *,
    stole_base_id: int,
    method: PrintMethod,
    canvas_json: dict,
    asset_owner: asset_service.AssetOwner | None = None,
) -> DesignGeometry:
    """Resolve a design's measurement inputs against the DB, or raise (§13.1, Rule 3).

    Raises the same specific ``design.*`` codes :func:`validate_design` does, because these are the
    same four resolutions — a font missing from the catalogue is ``font_not_found`` whether the
    caller was about to price the design or to measure a name against it. Every reference is
    resolved from **its row**, never from what the canvas claimed: the mark's geometry comes from
    ``ClipArt``, the font binary is hash-verified, and an image is looked up by ``assetId`` under
    this owner (Rule 3).

    **Deliberately not what** :func:`validate_design` **calls.** The validator's check *order* is
    load-bearing: the first failure is the one the customer is told about, and it runs from the
    most actionable outward (see its docstring). Routing it through here would hoist
    :func:`_panels_of` above the §5.8 Arabic and §5.4 minimum-size checks, so a design that is
    both drawn on a stole whose geometry cannot be resolved *and* carrying justified Arabic would
    start reporting the stole instead of the text. The four calls below are repeated for that
    reason and no other; nothing here decides anything the validator does not.

    The image sources carry **metadata only** — measuring a placement needs its geometry, not its
    pixels, so nothing is pulled out of storage (:class:`~app.services.render.scene.ImageSource`).
    """
    stole = await db.get(StoleBase, stole_base_id)
    if stole is None:
        raise DesignValidationError(STOLE_NOT_FOUND)

    objects = canvas_objects(canvas_json)
    # Measurement needs the shaped fonts, never their prices: this resolves a design to *measure*
    # it, and the §7 row verdicts that call it are not a pricing path (Rule 2).
    fonts, _ = await _resolve_fonts(db, objects)
    clip_art = await _resolve_clip_art(db, objects)
    image_assets = await _resolve_images(db, asset_owner, objects, method.value)
    return DesignGeometry(
        layout=_panels_of(stole),
        fonts=fonts,
        clip_art=clip_art,
        images={asset.id: ImageSource(mime=asset.mime) for asset in image_assets.values()},
    )


def _measure(
    canvas_json: dict,
    stole: StoleBase,
    fonts: dict,
    clip_art: dict[int, str],
    images: dict[uuid.UUID, ImageSource] | None = None,
) -> design_metrics.DesignMetrics:
    """Measure the design, translating a renderer refusal into a validation code.

    ``UNRENDERABLE`` is the backstop and should be unreachable: the explicit checks above already
    reject everything ``build_scene`` is known to refuse. It exists so that validator/renderer
    parity holds **by construction** — if the renderer ever grows a new refusal, a design carrying
    it is rejected at the quote instead of being sold and failing at proof time (the Phase-5 T1
    failure mode). If this code ever appears in a log, the fix is a new explicit check with its own
    specific message, not a looser backstop.
    """
    try:
        # The **canvas** size, not one panel's: object coordinates are absolute in the space the
        # panels are laid out in, and the scene's page has to span all of them (`core/panels`).
        width_mm, height_mm = panels.canvas_size(_panels_of(stole))
        return design_metrics.measure_design(
            canvas_json,
            width_mm=width_mm,
            height_mm=height_mm,
            fonts=fonts,
            clip_art=clip_art,
            images=images,
        )
    except design_metrics.DesignUnmeasurable as exc:
        raise DesignValidationError(UNRENDERABLE) from exc
