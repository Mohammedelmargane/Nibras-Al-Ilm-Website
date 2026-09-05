"""Production-file generation — the §6 pipeline's only entry point (SPEC §6, §8, Rules 1/3).

T7-T9 can each render an artefact; this is what calls them. For one order it rebuilds every
configured item's design from the **frozen** ``OrderItem.design_json``, renders the method's full
artefact set, stores each through the :class:`~app.core.storage.StorageBackend`, and records a
``ProductionFile`` row (§6: "Files are stored as ``ProductionFile`` rows and downloadable from the
admin order view as a ZIP").

**The §8 hard gate lives here.** "No production files are generated and no material is consumed
until the customer has explicitly approved a rendered proof." The check is made **in this service**,
not only at the HTTP boundary — a job sits on a queue between enqueue and execution, and approval
can be revoked in that window, so the worker re-checks against the row it is about to render.

**Rule 3 all the way down.** The scene comes from the frozen ``canvas_json`` and the **frozen print
area** (the platen the design was validated against at checkout — never the live ``StoleBase``,
which the shop may have edited since); the order facts on the documents come from the frozen
``product_snapshot``. The only live rows read are the ``DesignFont`` entries — read to **verify**
the shipped binaries against their recorded hashes (§5.8-6), not to alter the design — and the
``ClipArt`` rows a mark references, whose geometry is immutable once uploaded (a re-art is a new
row) and which are resolved **without** the active filter, so retiring a mark cannot break an order
already placed with it.

**Regeneration replaces.** Re-running for an item renders the new set, then deletes whatever the
previous run left that this one did not produce — so a second run after a design fix leaves no
orphaned objects and no stale duplicates in the ZIP.

**A class order manufactures one artefact set per graduate (§7 item 6, phase-6 T8).** The N
substituted canvases T7 froze into ``design_json["personalization"]["units"]`` are each rendered at
true size into their own folder; the *documents* are not multiplied — one proof, one job sheet and
one master index cover the whole set (phase-6 Q15), because a class order is one approval (§8) and
one press briefing, not sixty. Sixty units across two panels is the largest job this pipeline
faces, so artefacts are yielded, stored and recorded **one at a time** rather than assembled into a
list: the bytes of a rendered PDF are never held past the moment they reach storage.
"""

from __future__ import annotations

import asyncio
import unicodedata
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.fabric import clip_art_id, is_clip_art
from app.core.panels import Box, Panel, canvas_size
from app.core.storage import StorageBackend, get_storage
from app.models.asset import UploadedAsset
from app.models.configurator import ClipArt, DesignFont, PrintMethod
from app.models.order import Order, OrderItem
from app.models.production import ProductionFile, ProductionFileKind
from app.services import stole_layout, virusscan
from app.services.render.document import OrderFacts
from app.services.render.fonts import ResolvedFont, resolve_design_font
from app.services.render.index_sheet import IndexUnit, render_master_index_pdf
from app.services.render.jobsheet import render_job_sheet_pdf
from app.services.render.proof import render_proof_pdf
from app.services.render.scene import ImageSource, Scene, build_scene, path_bounds
from app.services.render.settings import load_setting_values
from app.services.render.sublimation import (
    SublimationProfile,
    load_sublimation_profile,
    render_sublimation_pdf,
)
from app.services.render.vinyl import (
    VinylProfile,
    load_vinyl_profile,
    render_vinyl_cut_files,
    render_weeding_guide_pdf,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# The family the §6 documents are labelled in (Rule 4 — a shop can change the document face without
# a deploy). Must cover Arabic *and* Latin; the seeded Cairo/Amiri/Tajawal do.
DOCUMENT_FONT_SETTING = "production.document_font"
DEFAULT_DOCUMENT_FONT = "Cairo"

# Machine error codes the API maps to responses; no user-facing literals here (Rule 5).
PROOF_NOT_APPROVED = "production.proof_not_approved"
ORDER_NOT_FOUND = "production.order_not_found"
NO_CONFIGURED_ITEMS = "production.no_configured_items"
RENDER_FAILED = "production.render_failed"


class ProductionError(RuntimeError):
    """A production-file generation failed; ``code`` is the machine error key."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class OrderNotFound(ProductionError):
    def __init__(self) -> None:
        super().__init__(ORDER_NOT_FOUND)


class ProofNotApproved(ProductionError):
    """The §8 hard gate: the customer has not approved a rendered proof for this order."""

    def __init__(self) -> None:
        super().__init__(PROOF_NOT_APPROVED)


class NoConfiguredItems(ProductionError):
    """The order carries no configured-design line, so there is nothing to manufacture."""

    def __init__(self) -> None:
        super().__init__(NO_CONFIGURED_ITEMS)


class RenderFailed(ProductionError):
    """An artefact could not be rendered — a missing font, an unreconstructable design (§13.1).

    Raised loudly rather than storing a partial set: half a job's files on disk is worse than none,
    because the operator cannot tell which half is missing.
    """

    def __init__(self, detail: str) -> None:
        super().__init__(RENDER_FAILED)
        self.detail = detail


class ArtworkNotScanned(ProductionError):
    """§9's staff-access gate: an asset on this order has not cleared the virus scan (T4).

    Carries ``virusscan``'s own code rather than a production-flavoured one, so the *same* two keys
    answer here and on the ``in_production`` transition — staff read one message, not two for the
    same condition.
    """

    def __init__(self, detail: str = "") -> None:
        super().__init__(virusscan.VIRUS_SCAN_PENDING)
        self.detail = detail


class ArtworkInfected(ProductionError):
    """§9's staff-access gate: an asset on this order was found infected and is quarantined (T4)."""

    def __init__(self, detail: str = "") -> None:
        super().__init__(virusscan.VIRUS_SCAN_INFECTED)
        self.detail = detail


@dataclass(frozen=True)
class _Artefact:
    """One rendered file on its way to storage.

    ``unit_index``/``unit_label`` are set only on a per-graduate artefact (§7 item 6); the proof,
    the job sheet and the master index are rendered once for the whole set and carry neither.
    """

    kind: ProductionFileKind
    filename: str
    data: bytes
    content_type: str
    color_hex: str | None = None
    unit_index: int | None = None
    unit_label: str | None = None

    @property
    def storage_segment(self) -> str:
        """The key segment this artefact lives under, below its order item's."""
        return "" if self.unit_index is None else f"{self.unit_index}/"


# Phase-6 Q14's folder-name budget: long enough for a full Libyan name, short enough that the
# nested path survives a Windows extraction. Layout chrome, not a business rule (Rule 4).
UNIT_LABEL_MAX_CHARS = 40

# Characters a folder name may never carry, whatever the filesystem: the POSIX separator, the
# Windows separator, and the rest of the Windows-illegal set.
_UNSAFE_LABEL_CHARS = frozenset('/\\:*?"<>|')

# Names Windows resolves to devices rather than directories, at any case.
_RESERVED_LABELS = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{digit}" for digit in range(1, 10)}
    | {f"lpt{digit}" for digit in range(1, 10)}
)


def unit_label(value: str) -> str | None:
    """Sanitise one graduate's name into a folder-name component (phase-6 Q14).

    **Arabic stays Arabic.** The press operator reads the folder against the garment in hand, and
    transliterating would make that match harder, not easier — so this strips what a filesystem
    cannot carry and nothing else.

    Removed: path separators and the Windows-illegal set; Unicode ``Cc``/``Cf`` — control *and*
    format characters, which is what takes out a right-to-left mark smuggled into a name and a name
    that is nothing but one; leading dots and spaces, which produce a hidden or unopenable
    directory. Whitespace collapses to ``_``, the result is capped at
    :data:`UNIT_LABEL_MAX_CHARS`, and a Windows reserved device name is refused outright.

    Returns ``None`` when nothing survives, and the caller falls back to the zero-padded index
    alone — which is also why two graduates with the same name can never collide: the index is the
    part of the folder that is always there and always unique.
    """
    kept: list[str] = []
    for char in unicodedata.normalize("NFC", value):
        if char in _UNSAFE_LABEL_CHARS:
            continue
        if unicodedata.category(char) in ("Cc", "Cf"):
            continue
        kept.append("_" if char.isspace() else char)
    label = "".join(kept).strip("._ ")[:UNIT_LABEL_MAX_CHARS].strip("._ ")
    if not label or label.lower() in _RESERVED_LABELS:
        return None
    return label


def folder_label(fields: Sequence[str], field_values: Mapping[str, str]) -> str | None:
    """The human half of a graduate's folder: their **primary** field, sanitised (phase-6 Q14).

    The primary field is the first one the master declares, in canvas order — a stole carrying a
    name and a department is filed by name. Kept here, beside :func:`unit_label`, because the
    renderer and the §11 admin table must name the same folder for the same graduate, and the
    admin table has to name it **before** any artefact exists to read the name off.
    """
    primary = fields[0] if fields else None
    return unit_label(field_values.get(primary, "")) if primary else None


def folder_width(highest_index: int) -> int:
    """The zero-padding width for a set whose largest ``unit_index`` is ``highest_index``.

    One width for the whole order, so a directory listing sorts and the §11 table and the ZIP agree
    character for character. Never narrower than one digit, so an order with no units still asks a
    sensible question of :func:`unit_folder`.
    """
    return len(str(max(highest_index, 1)))


def unit_folder(unit_index: int, label: str | None, *, width: int) -> str:
    """Compose §7 item 6's ``{index}_{name}`` folder for one graduate.

    The index is always present and always unique, which is what keeps two graduates with the same
    name in two different folders; the label is dropped when nothing survived sanitising, leaving
    the padded index alone.
    """
    return f"{unit_index:0{width}d}" + (f"_{label}" if label else "")


def _frozen(design_json: dict, key: str) -> object:
    value = design_json.get(key)
    if value is None:
        raise RenderFailed(f"frozen design_json is missing {key!r}")
    return value


async def _resolve_fonts(
    db: AsyncSession,
    families: set[str],
    *,
    fonts_dir: str | Path | None,
) -> dict[str, ResolvedFont]:
    """Resolve each family to its **verified** server binary (§5.8-6, hash-checked)."""
    if not families:
        return {}
    rows = await db.execute(select(DesignFont).where(DesignFont.family_name.in_(families)))
    by_family = {font.family_name: font for font in rows.scalars().all()}
    missing = families - set(by_family)
    if missing:
        raise RenderFailed(f"no DesignFont row for {sorted(missing)!r}")
    return {
        family: resolve_design_font(font, fonts_dir=fonts_dir) for family, font in by_family.items()
    }


def _families_in(canvas_json: dict) -> set[str]:
    objects = canvas_json.get("objects") if isinstance(canvas_json, dict) else None
    if not isinstance(objects, list):
        return set()
    return {
        str(obj.get("fontFamily")).strip()
        for obj in objects
        if isinstance(obj, dict) and obj.get("fontFamily")
    }


def _clip_art_in(canvas_json: dict) -> set[int]:
    """The ``ClipArt`` row ids a frozen canvas references (Phase-5 T4)."""
    objects = canvas_json.get("objects") if isinstance(canvas_json, dict) else None
    if not isinstance(objects, list):
        return set()
    ids = {clip_art_id(obj) for obj in objects if isinstance(obj, dict) and is_clip_art(obj)}
    return {mark_id for mark_id in ids if mark_id is not None}


async def _resolve_clip_art(db: AsyncSession, ids: set[int]) -> dict[int, str]:
    """Resolve each referenced mark to its normalised geometry — **not filtered by ``is_active``**.

    A frozen order references a mark by id, and the shop may retire that mark the day after the
    order is placed; the order must still render, which is exactly why clip art is deactivated and
    never hard-deleted (phase-5 Q3). The *validator* refuses an inactive mark, because "may still be
    sold" is a different question from "was already sold" — a design cannot depend on the shop's
    live catalogue state once it is bought (Rule 3).
    """
    if not ids:
        return {}
    rows = await db.execute(select(ClipArt).where(ClipArt.id.in_(ids)))
    by_id = {row.id: row.svg_path for row in rows.scalars().all()}
    missing = ids - set(by_id)
    if missing:
        raise RenderFailed(f"no ClipArt row for {sorted(missing)!r}")
    return by_id


def _images_in(canvas_json: dict) -> set[uuid.UUID]:
    """The ``UploadedAsset`` ids a frozen canvas references (§5.7, Phase-5 T10).

    Delegates to ``services/virusscan.asset_ids_in``, which the §9 gate also reads (T4). One parser
    rather than two: the render and the gate must agree exactly on which assets an order references,
    or the gate would be checking a different set from the one about to be embedded.
    """
    return virusscan.asset_ids_in(canvas_json)


async def _resolve_images(
    db: AsyncSession, ids: set[uuid.UUID], storage: StorageBackend
) -> dict[uuid.UUID, ImageSource]:
    """Read each referenced asset's bytes back through storage — **not scoped to an owner**.

    The same asymmetry :func:`_resolve_clip_art` documents, for the same reason: the *validator*
    checks that the session placing an image owns it, because "may this be sold" is a live question
    about a live session. This is "was already sold" — a frozen order that must still render, from a
    worker with no session at all. Refusing here on ownership would jam a paid order at proof time.

    The bytes come from the row's ``storage_key``, never from the canvas object's ``src`` — nothing
    in this pipeline dereferences a client-supplied URL (:func:`~app.core.fabric.asset_id`).
    """
    if not ids:
        return {}
    found = await db.execute(select(UploadedAsset).where(UploadedAsset.id.in_(ids)))
    rows = found.scalars().all()
    by_id = {row.id: row for row in rows}
    missing = ids - set(by_id)
    if missing:
        raise RenderFailed(f"no UploadedAsset row for {sorted(str(one) for one in missing)!r}")
    resolved: dict[uuid.UUID, ImageSource] = {}
    for reference, asset in by_id.items():
        try:
            data = storage.read(asset.storage_key)
        except OSError as exc:
            # Loud, like a missing font binary: a transfer silently missing the customer's
            # photograph is the failure this pipeline exists to prevent (§13.1).
            raise RenderFailed(f"asset {reference} bytes are unreadable: {exc}") from exc
        resolved[reference] = ImageSource(mime=asset.mime, data=data)
    return resolved


async def _document_font(db: AsyncSession, *, fonts_dir: str | Path | None) -> ResolvedFont:
    values = await load_setting_values(db, (DOCUMENT_FONT_SETTING,))
    family = (values.get(DOCUMENT_FONT_SETTING) or DEFAULT_DOCUMENT_FONT).strip()
    fonts = await _resolve_fonts(db, {family}, fonts_dir=fonts_dir)
    return fonts[family]


def _order_facts(order: Order, item: OrderItem) -> OrderFacts:
    """The document fields, from the **frozen** snapshot — never a live catalogue row (Rule 3).

    The two facts that drive *output* rather than label it — the stole colour and the print
    method — have no default. Checkout writes both for every configured line
    (:func:`~app.services.checkout.place_order`), so a snapshot missing one is a corrupt row, and
    the loud failure is the point (§13.1): a fallback hex would print a white swatch on the proof
    and the job sheet, and a fallback method would silently drop the vinyl press order from the
    sheet the operator works to. Same rule as the missing font and unreadable asset above. The two
    *names* keep their empty-string fallback — a blank caption is a blemish, not a wrong
    instruction.
    """
    snapshot = item.product_snapshot or {}

    def required(key: str) -> str:
        value = str(snapshot.get(key) or "")
        if not value:
            raise RenderFailed(f"frozen product_snapshot of item {item.id} is missing {key!r}")
        return value

    return OrderFacts(
        order_number=order.order_number,
        customer_name=order.customer_name,
        stole_name_ar=str(snapshot.get("stole_name_ar", "")),
        stole_name_en=str(snapshot.get("stole_name_en", "")),
        stole_hex=required("hex"),
        method=required("method"),
        quantity=item.quantity,
    )


@dataclass(frozen=True)
class _FrozenUnit:
    """One graduate as the frozen snapshot holds them (§7 item 4, written by checkout at T7)."""

    unit_index: int
    field_values: dict[str, str]
    canvas_json: dict
    label: str | None

    @property
    def index_row(self) -> IndexUnit:
        """This unit as the master index and the proof print it — full values, sanitised folder."""
        return IndexUnit(
            unit_index=self.unit_index, label=self.label, values=dict(self.field_values)
        )


def _frozen_units(design_json: dict) -> tuple[list[str], list[_FrozenUnit]]:
    """The roster the order was placed with — ``([], [])`` on an ordinary configured line.

    Read **only** from ``design_json``, never from the ``PersonalizationSet`` rows it was derived
    from (Rule 3): the roster can be edited, a graduate's name corrected and the master redrawn, and
    none of it may move ink on an order already placed. The snapshot is self-contained by
    construction — ``checkout._freeze_personalization`` writes each unit's own substituted canvas
    rather than a pointer to the ``Design`` row it was written to.
    """
    block = design_json.get("personalization")
    if not isinstance(block, dict):
        return [], []
    fields = [str(field) for field in block.get("fields") or []]
    raw_units = block.get("units")
    if not isinstance(raw_units, list) or not raw_units:
        raise RenderFailed("frozen personalization block carries no units")

    units: list[_FrozenUnit] = []
    for raw in raw_units:
        if not isinstance(raw, dict):
            raise RenderFailed("a frozen personalization unit is not an object")
        canvas_json = raw.get("canvas_json")
        if not isinstance(canvas_json, dict):
            raise RenderFailed("a frozen personalization unit has no canvas_json")
        values = {str(key): str(value) for key, value in (raw.get("field_values") or {}).items()}
        try:
            index = int(raw["unit_index"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RenderFailed("a frozen personalization unit has no unit_index") from exc
        units.append(
            _FrozenUnit(
                unit_index=index,
                field_values=values,
                canvas_json=canvas_json,
                label=folder_label(fields, values),
            )
        )
    units.sort(key=lambda unit: unit.unit_index)
    return fields, units


@dataclass(frozen=True)
class _RenderContext:
    """Everything an item's artefacts are rendered from, resolved once before any byte is written.

    Resolution is the failure mode that must not leave files behind — a missing font binary, a
    deleted clip-art row, an unreadable asset. Doing it all up front is what keeps "fails loudly
    without writing files" (§13.1) true even though the artefacts themselves now stream out one at
    a time.
    """

    layout: list[Panel]
    canvas_width_mm: float
    canvas_height_mm: float
    fonts: dict[str, ResolvedFont]
    clip_art: dict[int, str]
    images: dict[uuid.UUID, ImageSource]
    label_font: ResolvedFont
    facts: OrderFacts
    method: str
    profile: SublimationProfile | VinylProfile

    def scene(self, canvas_json: dict) -> Scene:
        """One canvas at true size — the space its object coordinates are absolute in."""
        return build_scene(
            canvas_json,
            width_mm=self.canvas_width_mm,
            height_mm=self.canvas_height_mm,
            fonts=self.fonts,
            clip_art=self.clip_art,
            images=self.images,
        )


async def _render_context(
    db: AsyncSession,
    order: Order,
    item: OrderItem,
    design_json: dict,
    canvases: Sequence[dict],
    *,
    storage: StorageBackend,
    fonts_dir: str | Path | None,
) -> _RenderContext:
    """Resolve every live dependency of an item's render, before the first artefact is built."""
    method = str(design_json.get("method") or "")

    # The panel geometry comes from the **frozen snapshot**, never a live style row (Rule 3): a
    # design's coordinates are absolute canvas millimetres, so re-reading a style the shop has since
    # edited would move ink on an order already paid for. `layout_from_frozen` also reads the two
    # older snapshot shapes, because orders exist in all three.
    try:
        layout = stole_layout.layout_from_frozen(design_json)
    except stole_layout.StoleLayoutError as exc:
        raise RenderFailed(str(exc)) from exc
    canvas_width_mm, canvas_height_mm = canvas_size(layout)

    # Unioned across the master **and** every derived canvas. `derive_canvas` rewrites only `text`,
    # `fontSize` and `width`, so in practice the sets are identical — the union is one cheap pass
    # that makes the render independent of that invariant instead of quietly assuming it.
    families: set[str] = set()
    clip_art_ids: set[int] = set()
    image_ids: set[uuid.UUID] = set()
    for canvas_json in canvases:
        families |= _families_in(canvas_json)
        clip_art_ids |= _clip_art_in(canvas_json)
        image_ids |= _images_in(canvas_json)

    profile: SublimationProfile | VinylProfile
    if method == PrintMethod.sublimation.value:
        profile = await load_sublimation_profile(db)
    elif method == PrintMethod.vinyl.value:
        profile = await load_vinyl_profile(db)
    else:
        raise RenderFailed(f"unsupported print method {method!r}")

    return _RenderContext(
        layout=layout,
        canvas_width_mm=canvas_width_mm,
        canvas_height_mm=canvas_height_mm,
        fonts=await _resolve_fonts(db, families, fonts_dir=fonts_dir),
        clip_art=await _resolve_clip_art(db, clip_art_ids),
        images=await _resolve_images(db, image_ids, storage),
        label_font=await _document_font(db, fonts_dir=fonts_dir),
        facts=_order_facts(order, item),
        method=method,
        profile=profile,
    )


async def _item_artefacts(
    db: AsyncSession,
    order: Order,
    item: OrderItem,
    *,
    storage: StorageBackend,
    fonts_dir: str | Path | None,
) -> AsyncIterator[_Artefact]:
    """Yield one configured item's artefacts, one at a time, from its frozen snapshot (§6, §7).

    A generator rather than a list because a class order is sixty garments: holding every rendered
    PDF until the last one is built is where a 60-unit order stops fitting in memory (phase-6 Q15).
    The caller stores each artefact as it arrives and never keeps its bytes.

    Order of emission — the documents first, then the manufacturing files — is what keeps a
    **non-personalised** item's filename list byte-identical to what it produced before this task:
    per panel, the method's files followed by that panel's proof and job sheet.
    """
    design_json = item.design_json or {}
    master_canvas = _frozen(design_json, "canvas_json")
    if not isinstance(master_canvas, dict):
        raise RenderFailed("frozen canvas_json is not an object")
    fields, units = _frozen_units(design_json)

    context = await _render_context(
        db,
        order,
        item,
        design_json,
        [master_canvas, *(unit.canvas_json for unit in units)],
        storage=storage,
        fonts_dir=fonts_dir,
    )
    master_scene = context.scene(master_canvas)

    if not units:
        for artefact in _single_unit_artefacts(master_scene, context):
            yield artefact
        return

    # A class order (§7 item 6). The documents are rendered **once** for the whole set (phase-6
    # Q15): one proof — which is what the §8 approval gate turns on, and which now carries every
    # graduate's name — one job sheet, and the master index that maps a name to its folder.
    index_rows = [unit.index_row for unit in units]
    for panel_scene, suffix in _pressed_panels(master_scene, context):
        for artefact in _document_artefacts(panel_scene, context, suffix=suffix, units=index_rows):
            yield artefact
    yield _Artefact(
        kind=ProductionFileKind.master_index,
        filename="master_index.pdf",
        data=render_master_index_pdf(
            facts=context.facts,
            fields=fields,
            units=index_rows,
            label_font=context.label_font,
        ),
        content_type="application/pdf",
    )

    for unit in units:
        unit_scene = context.scene(unit.canvas_json)
        pressed = _pressed_panels(unit_scene, context)
        made = 0
        for panel_scene, suffix in pressed:
            for artefact in _manufacturing_artefacts(panel_scene, context, suffix=suffix):
                made += 1
                yield replace(artefact, unit_index=unit.unit_index, unit_label=unit.label)
        if made == 0:
            # **A graduate with nothing to press is the failure this pipeline exists to prevent**
            # (phase-7 T1). A single-unit order that inks nothing is a plain garment somebody chose
            # to buy; a *unit* that inks nothing is a stole in a class of sixty that will come off
            # the line blank, and the ZIP would carry fifty-nine folders with nothing anywhere
            # saying which graduate lost theirs — the same silent short delivery as the six units
            # whose ink fell off the platen, reached from the other side. The usual cause is a value
            # that is not empty but draws no glyphs (an invisible mark, a lone RLM), which
            # `personalization_rows` now refuses at the table with `personalization.row_no_ink`; if
            # one reaches here anyway, the render fails rather than shipping short.
            raise RenderFailed(
                f"unit {unit.unit_index} ({unit.label or 'unnamed'}) inks nothing, so there is "
                "nothing to press for that graduate"
            )


def _pressed_panels(scene: Scene, context: _RenderContext) -> list[tuple[Scene, str]]:
    """The panels this design actually inks, each re-origined at its own true size (§6, §5.4).

    A panel the customer left empty is not pressed, so it gets no files. Emitting an empty cut file
    would put a blank sheet in the operator's hands with nothing to weed. Asked as ``is_empty``
    rather than "no paths", because a panel carrying only a customer photograph inks a great deal
    while emitting no path at all (§5.7, Phase-5 T10).

    A design that inks nothing anywhere is not an error: a customer may have cleared the canvas and
    bought the plain garment, and the shop still needs a proof and a job sheet for it. That case
    falls back to one **unsuffixed** panel — exactly what this produced before panels existed, since
    there is no panel to name when no panel is pressed.

    **Ink that belongs to no panel is an error, and this is where it stops** (phase-7 T1).
    ``Scene.subset_by_panel`` keeps only what a panel contains, and its docstring asserts *"a design
    that was sold cannot lose geometry here"* — which held for every design that passed
    ``validate_design`` and not for a class order's derived units, which
    ``personalization.materialise_units`` deliberately does not put through it. So on the §15
    acceptance run six graduates' names fell 0.10 mm off the platen, every panel found them empty,
    this fell through to the ``layout[0]`` branch above, and the ZIP came out with 54 cut files, 60
    weeding guides and nothing anywhere saying which six stoles could not be made. T1 closes that
    from both ends: the row verdict now refuses such a name before the order is taken, and this
    refuses to render one if it ever gets past. Raised rather than logged, for the reason
    :class:`RenderFailed` already gives — half a job's files is worse than none, because the
    operator cannot tell which half is missing.
    """
    pressed = [
        (subset, _panel_suffix(panel, len(context.layout)))
        for panel in context.layout
        if not (subset := scene.subset_by_panel(panel)).is_empty
    ]
    _refuse_orphan_geometry(scene, context)
    if pressed:
        return pressed
    return [(scene.subset_by_panel(context.layout[0]), "")]


def _refuse_orphan_geometry(scene: Scene, context: _RenderContext) -> None:
    """Raise if any of ``scene``'s ink lands on no panel at all (phase-7 T1).

    Measured with the **same** containment the validator gates on (``Panel.contains``, via
    ``core/panels``), so this can only fire on a design the validator never saw or has since stopped
    accepting — never on one it passed.

    A path that draws nothing has no bounds and belongs nowhere by definition; it reaches no
    artefact either way, so it is not orphaned, it is absent. Rasters are checked alongside paths
    because a sublimation transfer can carry one and a dropped photograph is the same silent loss.
    """
    orphans = sorted(
        {
            path.object_index
            for path in scene.paths
            if (bounds := path_bounds(path.path_d)) is not None
            and not any(panel.contains(Box(*bounds)) for panel in context.layout)
        }
        | {
            image.object_index
            for image in scene.images
            if not any(panel.contains(Box(*image.bounds())) for panel in context.layout)
        }
    )
    if orphans:
        raise RenderFailed(
            f"objects {orphans} ink outside every print area, so no panel can press them; "
            "the design cannot be manufactured as drawn"
        )


def _single_unit_artefacts(scene: Scene, context: _RenderContext) -> list[_Artefact]:
    """An ordinary configured line: per panel, the method's files then its proof and job sheet."""
    artefacts: list[_Artefact] = []
    for panel_scene, suffix in _pressed_panels(scene, context):
        artefacts.extend(_manufacturing_artefacts(panel_scene, context, suffix=suffix))
        artefacts.extend(_document_artefacts(panel_scene, context, suffix=suffix, units=None))
    return artefacts


def _panel_suffix(panel: Panel, panel_count: int) -> str:
    """The filename tag distinguishing one panel's artefacts, empty for a single-panel stole.

    Named by **role** (`_left`, `_right`, `_back`) rather than by position: the operator presses a
    back yoke differently from a side strip, and `_panel3` would make them look up which one that
    was. A one-panel stole produces byte-identical filenames to before panels existed — there is
    nothing to distinguish, and a tag on every file would be noise in the shop's folder.
    """
    return "" if panel_count <= 1 else f"_{panel.role.value.lower()}"


def _manufacturing_artefacts(
    scene: Scene,
    context: _RenderContext,
    *,
    suffix: str,
) -> list[_Artefact]:
    """One panel's machine input (§6) — the scene is already panel-local, at true panel size.

    Every renderer below is panel-agnostic by construction: ``subset_by_panel`` re-origines the
    geometry and shrinks the page, so what arrives here is indistinguishable from a single-panel
    design's scene. That is the whole reason the sublimation and vinyl renderers needed no change
    for two-panel stoles, and none for sixty graduates either — a unit's canvas is just another
    canvas at true size.
    """
    artefacts: list[_Artefact] = []
    if context.method == PrintMethod.sublimation.value:
        assert isinstance(context.profile, SublimationProfile)  # noqa: S101 — set by `_render_context`
        artefacts.append(
            _Artefact(
                kind=ProductionFileKind.sublimation_transfer,
                filename=f"sublimation_transfer{suffix}.pdf",
                data=render_sublimation_pdf(scene, profile=context.profile),
                content_type="application/pdf",
            )
        )
        return artefacts

    assert isinstance(context.profile, VinylProfile)  # noqa: S101 — set by `_render_context`
    for cut in render_vinyl_cut_files(scene, profile=context.profile):
        artefacts.append(
            _Artefact(
                kind=ProductionFileKind.vinyl_cut,
                filename=f"cut_{cut.layer_index}_{cut.color.lstrip('#')}{suffix}.svg",
                data=cut.svg.encode("utf-8"),
                content_type="image/svg+xml",
                color_hex=cut.color,
            )
        )
    # **No cuts, no guide** (phase-7 T1). §6's weeding guide is *"a single visual sheet showing all
    # colours composited, with a layering order for the press operator"* — a sheet about the cut
    # files beside it. Emitted with none, it is a page telling an operator how to weed nothing, and
    # it is the artefact that made the six missing stoles invisible: the ZIP had a folder and a PDF
    # for every graduate, so it looked complete while a tenth of the class was unmakeable. The
    # remaining way to reach this is a genuinely ink-free vinyl order — a cleared canvas, bought as
    # a plain garment — which still gets its §6 proof and job sheet from `_document_artefacts`.
    if not artefacts:
        return artefacts
    artefacts.append(
        _Artefact(
            kind=ProductionFileKind.weeding_guide,
            filename=f"weeding_guide{suffix}.pdf",
            data=render_weeding_guide_pdf(
                scene,
                profile=context.profile,
                label_font=context.label_font,
                background_hex=context.facts.stole_hex,
            ),
            content_type="application/pdf",
        )
    )
    return artefacts


def _document_artefacts(
    scene: Scene,
    context: _RenderContext,
    *,
    suffix: str,
    units: Sequence[IndexUnit] | None,
) -> list[_Artefact]:
    """One panel's customer proof and operator job sheet (§6 "Both").

    On a class order these are rendered from the **master** scene and once for the whole set
    (phase-6 Q15) — one approval gates all sixty (§8) — with ``units`` supplying §6's per-unit
    personalisation list on the proof.
    """
    return [
        _Artefact(
            kind=ProductionFileKind.proof,
            filename=f"proof{suffix}.pdf",
            data=render_proof_pdf(
                scene, facts=context.facts, label_font=context.label_font, units=units
            ),
            content_type="application/pdf",
        ),
        _Artefact(
            kind=ProductionFileKind.job_sheet,
            filename=f"job_sheet{suffix}.pdf",
            data=render_job_sheet_pdf(scene, facts=context.facts, label_font=context.label_font),
            content_type="application/pdf",
        ),
    ]


async def _previous_files(db: AsyncSession, item: OrderItem) -> list[ProductionFile]:
    """The rows a previous run left for this item.

    Read **before** the new rows are added: ``db.execute`` autoflushes, so a SELECT issued after
    ``db.add`` would return the artefacts this run just created and regeneration would delete its
    own output.
    """
    rows = await db.execute(select(ProductionFile).where(ProductionFile.order_item_id == item.id))
    return list(rows.scalars().all())


async def _replace_previous(
    db: AsyncSession,
    previous: Sequence[ProductionFile],
    written: set[str],
    storage: StorageBackend,
) -> None:
    """Retire the previous run's artefacts, keeping the objects this run has just overwritten.

    Keys are deterministic, so a regeneration that produces the same file writes it to the same
    place: those objects are the *new* bytes and must survive. What is deleted is what this run did
    not produce — a colour dropped from the design, or a graduate removed from the roster, whose
    folder would otherwise stay in the ZIP as an order nobody placed.
    """
    for row in previous:
        if row.storage_key not in written:
            storage.delete(row.storage_key)
        await db.delete(row)
    await db.flush()


async def assert_artwork_scanned(db: AsyncSession, order: Order) -> None:
    """Translate the §9 gate's refusal into this module's error family (T4).

    ``services/virusscan`` owns the rule and the two machine codes; ``ProductionError`` is what this
    module's callers catch and what ``api/admin/production`` maps. Same codes, local exception type.
    """
    try:
        await virusscan.assert_order_assets_clean(db, order)
    except virusscan.AssetInfected as exc:
        raise ArtworkInfected(str(exc)) from exc
    except virusscan.AssetNotScanned as exc:
        raise ArtworkNotScanned(str(exc)) from exc


async def generate_for_order(
    db: AsyncSession,
    order_id: uuid.UUID | str,
    *,
    storage: StorageBackend | None = None,
    fonts_dir: str | Path | None = None,
) -> list[ProductionFile]:
    """Render, store and record every production file for ``order_id`` (§6).

    Raises :class:`ProofNotApproved` unless the customer has approved a proof — the §8 hard gate,
    re-checked here because the queue puts time between the request and the render.

    Artefacts stream: each is stored and recorded as it is rendered, because a class order is sixty
    garments and holding the whole set in memory is where that stops working (phase-6 Q15). The
    §13.1 guarantee is kept in two places instead of one — every live dependency is resolved before
    the first byte is written (:func:`_render_context`), and anything already written is deleted if
    a later artefact fails, so a failed run leaves no half-set behind.
    """
    order = await db.scalar(
        select(Order).where(Order.id == _as_uuid(order_id)).options(selectinload(Order.items))
    )
    if order is None:
        raise OrderNotFound()
    # §8: no files, no material, before the customer has approved a rendered proof.
    if order.proof_approved_at is None:
        raise ProofNotApproved()

    items = [item for item in order.items if item.design_id is not None]
    if not items:
        raise NoConfiguredItems()
    # §9's staff-access gate (T4). Manufacturing artefacts are what the shop floor downloads, and
    # they embed the customer's uploaded bytes — so this is where "before the file is accessible to
    # staff" actually bites. Checked here, after the §8 gate and before a single byte is rendered.
    # The **customer's proof is deliberately outside this**: `services/proof` renders it through
    # `_item_artefacts` directly, and refusing to show a customer their own file would be Q6's
    # rejected "block checkout" in another costume.
    await assert_artwork_scanned(db, order)

    backend = storage if storage is not None else get_storage()
    created: list[ProductionFile] = []
    for index, item in enumerate(items, start=1):
        previous = await _previous_files(db, item)
        written: list[str] = []
        rows: list[ProductionFile] = []
        try:
            async for artefact in _item_artefacts(
                db, order, item, storage=backend, fonts_dir=fonts_dir
            ):
                key = (
                    f"production/{order.order_number}/{index}/"
                    f"{artefact.storage_segment}{artefact.filename}"
                )
                url = backend.save(key, artefact.data, artefact.content_type)
                written.append(key)
                rows.append(
                    ProductionFile(
                        order_item_id=item.id,
                        kind=artefact.kind,
                        color_hex=artefact.color_hex,
                        unit_index=artefact.unit_index,
                        unit_label=artefact.unit_label,
                        file_url=url,
                        storage_key=key,
                    )
                )
        except Exception:
            for key in written:
                backend.delete(key)
            raise
        await _replace_previous(db, previous, set(written), backend)
        for row in rows:
            db.add(row)
            created.append(row)
    await db.flush()
    return created


def _as_uuid(value: uuid.UUID | str) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def generate_production_files_job(order_id: str) -> dict[str, object]:
    """RQ job: generate an order's production files in the worker (§1, §6).

    Sync and importable, like :func:`~app.services.notifications.dispatch.deliver_notification`.
    Unlike that job this one *does* touch the database, so it opens its **own** session — the worker
    has no request scope — and commits on success. The §8 gate is re-checked inside
    :func:`generate_for_order` against the row as it stands when the job actually runs.
    """
    from app.db.session import SessionLocal

    async def _run() -> dict[str, object]:
        async with SessionLocal() as session:
            files = await generate_for_order(session, order_id)
            count = len(files)
            await session.commit()
            return {"order_id": order_id, "files": count}

    return asyncio.run(_run())
