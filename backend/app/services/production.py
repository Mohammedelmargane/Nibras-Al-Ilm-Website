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

**Regeneration replaces.** Re-running for an item deletes its previous artefacts from storage and
its rows from the database first, so a second run after a design fix leaves no orphaned objects and
no stale duplicates in the ZIP.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.fabric import asset_id, clip_art_id, is_clip_art, is_image
from app.core.panels import Panel, canvas_size
from app.core.storage import StorageBackend, get_storage
from app.models.asset import UploadedAsset
from app.models.configurator import ClipArt, DesignFont, PrintMethod
from app.models.order import Order, OrderItem
from app.models.production import ProductionFile, ProductionFileKind
from app.services import stole_layout
from app.services.render.document import OrderFacts
from app.services.render.fonts import ResolvedFont, resolve_design_font
from app.services.render.jobsheet import render_job_sheet_pdf
from app.services.render.proof import render_proof_pdf
from app.services.render.scene import ImageSource, Scene, build_scene
from app.services.render.settings import load_setting_values
from app.services.render.sublimation import load_sublimation_profile, render_sublimation_pdf
from app.services.render.vinyl import (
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


@dataclass(frozen=True)
class _Artefact:
    """One rendered file on its way to storage."""

    kind: ProductionFileKind
    filename: str
    data: bytes
    content_type: str
    color_hex: str | None = None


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
    """The ``UploadedAsset`` ids a frozen canvas references (§5.7, Phase-5 T10)."""
    objects = canvas_json.get("objects") if isinstance(canvas_json, dict) else None
    if not isinstance(objects, list):
        return set()
    ids = {asset_id(obj) for obj in objects if isinstance(obj, dict) and is_image(obj)}
    return {reference for reference in ids if reference is not None}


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
    """The document fields, from the **frozen** snapshot — never a live catalogue row (Rule 3)."""
    snapshot = item.product_snapshot or {}
    return OrderFacts(
        order_number=order.order_number,
        customer_name=order.customer_name,
        stole_name_ar=str(snapshot.get("stole_name_ar", "")),
        stole_name_en=str(snapshot.get("stole_name_en", "")),
        stole_hex=str(snapshot.get("hex", "#ffffff")),
        method=str(snapshot.get("method", "")),
        quantity=item.quantity,
    )


async def _render_item(
    db: AsyncSession,
    order: Order,
    item: OrderItem,
    *,
    storage: StorageBackend,
    fonts_dir: str | Path | None,
) -> list[_Artefact]:
    """Render one configured item's full artefact set from its frozen snapshot (§6)."""
    design_json = item.design_json or {}
    canvas_json = _frozen(design_json, "canvas_json")
    if not isinstance(canvas_json, dict):
        raise RenderFailed("frozen canvas_json is not an object")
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

    fonts = await _resolve_fonts(db, _families_in(canvas_json), fonts_dir=fonts_dir)
    clip_art = await _resolve_clip_art(db, _clip_art_in(canvas_json))
    images = await _resolve_images(db, _images_in(canvas_json), storage)
    label_font = await _document_font(db, fonts_dir=fonts_dir)
    # Built once over the whole canvas — the space the design's coordinates are absolute in — then
    # split per panel below, because each panel is pressed as its own job (§6, product owner
    # 2026-08-28).
    canvas_scene: Scene = build_scene(
        canvas_json,
        width_mm=canvas_width_mm,
        height_mm=canvas_height_mm,
        fonts=fonts,
        clip_art=clip_art,
        images=images,
    )
    facts = _order_facts(order, item)

    artefacts: list[_Artefact] = []
    for panel in layout:
        scene = canvas_scene.subset_by_panel(panel)
        # A panel the customer left empty is not pressed, so it gets no files. Emitting an empty
        # cut file would put a blank sheet in the operator's hands with nothing to weed. Asked as
        # `is_empty` rather than "no paths", because a panel carrying only a customer photograph
        # inks a great deal while emitting no path at all (§5.7, Phase-5 T10).
        if scene.is_empty:
            continue
        artefacts.extend(
            await _panel_artefacts(
                db,
                scene,
                facts=facts,
                method=method,
                label_font=label_font,
                suffix=_panel_suffix(panel, len(layout)),
            )
        )
    if not artefacts:
        # A design that inks nothing anywhere is not an error: a customer may have cleared the
        # canvas and bought the plain garment, and the shop still needs a proof and a job sheet for
        # it. Emitting one unsuffixed set is exactly what this produced before panels existed —
        # there is no panel to name when no panel is pressed.
        artefacts = await _panel_artefacts(
            db,
            canvas_scene.subset_by_panel(layout[0]),
            facts=facts,
            method=method,
            label_font=label_font,
            suffix="",
        )
    return artefacts


def _panel_suffix(panel: Panel, panel_count: int) -> str:
    """The filename tag distinguishing one panel's artefacts, empty for a single-panel stole.

    Named by **role** (`_left`, `_right`, `_back`) rather than by position: the operator presses a
    back yoke differently from a side strip, and `_panel3` would make them look up which one that
    was. A one-panel stole produces byte-identical filenames to before panels existed — there is
    nothing to distinguish, and a tag on every file would be noise in the shop's folder.
    """
    return "" if panel_count <= 1 else f"_{panel.role.value.lower()}"


async def _panel_artefacts(
    db: AsyncSession,
    scene: Scene,
    *,
    facts: OrderFacts,
    method: str,
    label_font: ResolvedFont,
    suffix: str,
) -> list[_Artefact]:
    """One panel's full artefact set (§6) — the scene is already panel-local, at true panel size.

    Every renderer below is panel-agnostic by construction: ``subset_by_panel`` re-origins the
    geometry and shrinks the page, so what arrives here is indistinguishable from a single-panel
    design's scene. That is the whole reason the sublimation, vinyl, proof and job-sheet renderers
    needed no change for two-panel stoles.
    """
    artefacts: list[_Artefact] = []
    if method == PrintMethod.sublimation.value:
        profile = await load_sublimation_profile(db)
        artefacts.append(
            _Artefact(
                kind=ProductionFileKind.sublimation_transfer,
                filename=f"sublimation_transfer{suffix}.pdf",
                data=render_sublimation_pdf(scene, profile=profile),
                content_type="application/pdf",
            )
        )
    elif method == PrintMethod.vinyl.value:
        profile = await load_vinyl_profile(db)
        for cut in render_vinyl_cut_files(scene, profile=profile):
            artefacts.append(
                _Artefact(
                    kind=ProductionFileKind.vinyl_cut,
                    filename=f"cut_{cut.layer_index}_{cut.color.lstrip('#')}{suffix}.svg",
                    data=cut.svg.encode("utf-8"),
                    content_type="image/svg+xml",
                    color_hex=cut.color,
                )
            )
        artefacts.append(
            _Artefact(
                kind=ProductionFileKind.weeding_guide,
                filename=f"weeding_guide{suffix}.pdf",
                data=render_weeding_guide_pdf(
                    scene,
                    profile=profile,
                    label_font=label_font,
                    background_hex=facts.stole_hex,
                ),
                content_type="application/pdf",
            )
        )
    else:
        raise RenderFailed(f"unsupported print method {method!r}")

    # Both methods get the customer proof and the operator's job sheet (§6 "Both").
    artefacts.append(
        _Artefact(
            kind=ProductionFileKind.proof,
            filename=f"proof{suffix}.pdf",
            data=render_proof_pdf(scene, facts=facts, label_font=label_font),
            content_type="application/pdf",
        )
    )
    artefacts.append(
        _Artefact(
            kind=ProductionFileKind.job_sheet,
            filename=f"job_sheet{suffix}.pdf",
            data=render_job_sheet_pdf(scene, facts=facts, label_font=label_font),
            content_type="application/pdf",
        )
    )
    return artefacts


async def _clear_previous(db: AsyncSession, item: OrderItem, storage: StorageBackend) -> None:
    """Delete an item's previous artefacts from storage *and* the database (regeneration)."""
    rows = await db.execute(select(ProductionFile).where(ProductionFile.order_item_id == item.id))
    for row in rows.scalars().all():
        storage.delete(row.storage_key)
        await db.delete(row)
    await db.flush()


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

    backend = storage if storage is not None else get_storage()
    created: list[ProductionFile] = []
    for index, item in enumerate(items, start=1):
        # Render everything first: a failure must not leave a half-written set behind.
        artefacts = await _render_item(db, order, item, storage=backend, fonts_dir=fonts_dir)
        await _clear_previous(db, item, backend)
        for artefact in artefacts:
            key = f"production/{order.order_number}/{index}/{artefact.filename}"
            url = backend.save(key, artefact.data, artefact.content_type)
            row = ProductionFile(
                order_item_id=item.id,
                kind=artefact.kind,
                color_hex=artefact.color_hex,
                file_url=url,
                storage_key=key,
            )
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
