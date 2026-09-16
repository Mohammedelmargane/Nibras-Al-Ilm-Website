"""Production-file generation (SPEC §6, §8, Phase-4 T10).

The service that turns a placed order into the manufacturing artefact set. Two things are load
bearing here and both are asserted directly: the **§8 hard gate** (no files, no material, before the
customer has approved a proof) and **Rule 3** (every render comes from the frozen snapshot, so a
later catalogue edit cannot change what an existing order prints). Stored bytes are re-parsed rather
than trusted — a row pointing at a corrupt file is worse than no row.
"""

from __future__ import annotations

import itertools
import uuid
from datetime import UTC, datetime
from io import BytesIO
from xml.etree import ElementTree

import pytest
from app.core.storage import LocalStorageBackend
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.configurator import ClipArt, DesignFont, StoleBase, StolePanel, StoleStyle
from app.models.order import Order, OrderItem, OrderStatus, PaymentMethod, PaymentStatus
from app.models.personalization import PersonalizationEntry
from app.models.production import ProductionFile, ProductionFileKind
from app.models.setting import Setting
from app.services import production as service
from app.services import stole_layout
from fontTools.pens.boundsPen import BoundsPen
from fontTools.svgLib import parse_path
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from tests.stole_factory import american_style, colour, three_place_style, uniform_style

pytestmark = pytest.mark.db

WIDTH_MM = 250
HEIGHT_MM = 1600
GOLD = "#c9a227"
WHITE = "#ffffff"
SVG_NS = "{http://www.w3.org/2000/svg}"

# The seeded font hashes (T4) — the binaries the renderer verifies against.
FONT_HASHES = {
    "Cairo": "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5",
    "Amiri": "8f4a9e621ca328439dfe83e25ac9016f7e5b56a497512fd83da14b82f5401747",
}


def _canvas(*, fill: str = GOLD, family: str = "Amiri", second_fill: str | None = None) -> dict:
    objects = [
        {
            "type": "Textbox",
            "text": "مبروك",
            "fontFamily": family,
            "fontSize": 30,
            "fill": fill,
            "left": 20,
            "top": 100,
            "width": 150,
            "direction": "rtl",
            "textAlign": "right",
        }
    ]
    if second_fill:
        objects.append(
            {
                "type": "Textbox",
                "text": "Class of 2026",
                "fontFamily": family,
                "fontSize": 20,
                "fill": second_fill,
                "left": 20,
                "top": 300,
                "width": 200,
                "direction": "ltr",
            }
        )
    return {"objects": objects}


def _bbox(path_d: str) -> tuple[float, float, float, float]:
    """Re-parse an emitted path and return its (min_x, min_y, max_x, max_y) in mm."""
    pen = BoundsPen(None)
    parse_path(path_d, pen)
    assert pen.bounds is not None, "path inked nothing"
    return pen.bounds


async def _seed_fonts(db: AsyncSession) -> None:
    for family, sha in FONT_HASHES.items():
        db.add(
            DesignFont(
                family_name=family,
                supports_arabic=True,
                file_path=f"/media/fonts/{family.lower()}.woff2",
                file_sha256=sha,
                is_active=True,
            )
        )
    db.add(
        Setting(key=service.DOCUMENT_FONT_SETTING, value="Cairo", description="test"),
    )
    await db.flush()


# Order numbers for seeded orders. A **counter**, not `uuid4() % 10000`: the number is unique per
# order and this helper is called more than once inside a single transaction, so a random 4-digit
# suffix collides on the `order_number` unique index often enough to make the suite flaky (observed
# at Phase-5 T15). Starts high so it can never meet the `NB-2026-0001…` a real checkout allocates
# from `OrderNumberCounter` in the same test.
_ORDER_SEQ = itertools.count(5000)


async def _seed_order(
    db: AsyncSession,
    *,
    method: str = "vinyl",
    canvas: dict | None = None,
    approved: bool = True,
    with_variant_line: bool = False,
    print_area: tuple[int, int] = (WIDTH_MM, HEIGHT_MM),
    panels: tuple[int, int] | None = None,
    style: StoleStyle | None = None,
    brief: dict | None = None,
) -> Order:
    """A placed order carrying one configured-design line, frozen exactly as checkout freezes it."""
    if style is None:
        style = uniform_style(
            f"S{uuid.uuid4().hex[:8]}",
            panel_count=panels[0] if panels else 1,
            width=print_area[0],
            height=print_area[1],
            gap_mm=panels[1] if panels else 0,
        )
    db.add(style)
    await db.flush()
    navy = colour("Navy", hex_="#1b2a4a")
    db.add(navy)
    await db.flush()
    stole = StoleBase(
        stole_colour_id=navy.id,
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=10,
        is_active=True,
    )
    db.add(stole)
    await db.flush()

    order = Order(
        order_number=f"NB-2026-{next(_ORDER_SEQ):04d}",
        customer_name="Ahmed Salem",
        customer_phone="0910000000",
        language="ar",
        status=OrderStatus.proof_approved if approved else OrderStatus.payment_confirmed,
        payment_status=PaymentStatus.paid,
        payment_method=PaymentMethod.cash_on_delivery,
        subtotal=120_000,
        discount=0,
        tax=0,
        shipping_total=0,
        grand_total=120_000,
        proof_approved_at=datetime.now(UTC) if approved else None,
    )
    db.add(order)
    await db.flush()

    snapshot = {
        "type": "configured_stole",
        "stole_base_id": stole.id,
        "stole_name_ar": stole.name_ar,
        "stole_name_en": stole.name_en,
        "hex": stole.hex,
        "method": method,
    }
    db.add(
        OrderItem(
            order_id=order.id,
            design_id=uuid.uuid4(),
            product_snapshot=snapshot,
            design_json={
                "canvas_json": canvas if canvas is not None else _canvas(),
                "stole_base_id": stole.id,
                "method": method,
                **stole_layout.freeze_style(style),
                # The customer's own answers, on a line that came from the guided steps (T43).
                # Checkout writes it the same way — only when there is one to write.
                **({"brief": brief} if brief else {}),
            },
            price_breakdown={},
            quantity=3,
            unit_price=120_000,
            line_total=360_000,
        )
    )
    if with_variant_line:
        db.add(
            OrderItem(
                order_id=order.id,
                product_variant_id=1,
                product_snapshot={"slug": "mug", "name_en": "Mug"},
                design_json=None,
                price_breakdown={},
                quantity=1,
                unit_price=20_000,
                line_total=20_000,
            )
        )
    await db.flush()
    # Re-read with items + events eagerly loaded: callers walk both relationships, and a lazy load
    # outside the async context raises MissingGreenlet.
    loaded = await db.scalar(
        select(Order)
        .where(Order.id == order.id)
        .options(
            # `design_revisions` rides along because callers ask whether the shop has corrected this
            # order's artwork yet (T44's `needs_design`), and that is the collection it reads.
            selectinload(Order.items).selectinload(OrderItem.design_revisions),
            selectinload(Order.events),
        )
    )
    assert loaded is not None
    return loaded


@pytest.fixture
def storage(tmp_path) -> LocalStorageBackend:
    return LocalStorageBackend(str(tmp_path / "media"), "http://testserver/media")


async def _files(db: AsyncSession, order: Order) -> list[ProductionFile]:
    rows = await db.execute(
        select(ProductionFile)
        .join(OrderItem, ProductionFile.order_item_id == OrderItem.id)
        .where(OrderItem.order_id == order.id)
    )
    return list(rows.scalars().all())


async def test_generation_is_blocked_until_the_proof_is_approved(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """§8's hard gate: no files and no material before the customer approves a rendered proof."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, approved=False)

    with pytest.raises(service.ProofNotApproved) as exc:
        await service.generate_for_order(db_session, order.id, storage=storage)

    assert exc.value.code == "production.proof_not_approved"
    assert await _files(db_session, order) == []  # nothing written, not even partially


async def test_a_vinyl_order_yields_cut_files_a_guide_a_proof_and_a_job_sheet(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas=_canvas(second_fill=WHITE))

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    kinds = [row.kind for row in created]
    assert kinds.count(ProductionFileKind.vinyl_cut) == 2  # one sheet per colour (§6)
    assert kinds.count(ProductionFileKind.weeding_guide) == 1
    assert kinds.count(ProductionFileKind.proof) == 1
    assert kinds.count(ProductionFileKind.job_sheet) == 1
    # Only the cut files name a colour; the whole-design artefacts do not (§3).
    cut_colors = {row.color_hex for row in created if row.kind == ProductionFileKind.vinyl_cut}
    assert cut_colors == {GOLD, WHITE}
    assert all(row.color_hex is None for row in created if row.kind != ProductionFileKind.vinyl_cut)


async def test_a_sublimation_order_yields_a_transfer_and_no_cut_files(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="sublimation")

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    kinds = [row.kind for row in created]
    assert kinds.count(ProductionFileKind.sublimation_transfer) == 1
    assert ProductionFileKind.vinyl_cut not in kinds
    assert ProductionFileKind.weeding_guide not in kinds
    assert kinds.count(ProductionFileKind.proof) == 1
    assert kinds.count(ProductionFileKind.job_sheet) == 1


async def test_every_stored_artefact_reads_back_and_parses(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """A row pointing at a corrupt or absent file is worse than no row at all."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl")

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    for row in created:
        data = storage.read(row.storage_key)
        assert data, row.storage_key
        if row.storage_key.endswith(".pdf"):
            assert data.startswith(b"%PDF")
        else:
            assert b"<svg" in data
        # §13.3: the public URL is stored, never the bytes.
        assert row.file_url.startswith("http://testserver/media/")
        assert row.storage_key in row.file_url


async def test_a_cut_file_measures_at_the_frozen_print_area(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """§15: the ZIP's members must measure correctly in vector software."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl")

    created = await service.generate_for_order(db_session, order.id, storage=storage)
    cut = next(row for row in created if row.kind == ProductionFileKind.vinyl_cut)

    root = ElementTree.fromstring(storage.read(cut.storage_key).decode("utf-8"))
    assert root.get("width") == "250mm"
    assert root.get("height") == "1600mm"
    assert root.get("viewBox") == "0 0 250 1600"


async def test_the_frozen_print_area_wins_over_a_later_catalogue_edit(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Rule 3: production renders the snapshot, not whatever the stole row says today."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl")

    # The shop re-measures its platen after the order was placed and paid for.
    panel = await db_session.scalar(select(StolePanel))
    assert panel is not None
    panel.print_area_width_mm = 400
    panel.print_area_height_mm = 900
    await db_session.flush()

    created = await service.generate_for_order(db_session, order.id, storage=storage)
    cut = next(row for row in created if row.kind == ProductionFileKind.vinyl_cut)
    root = ElementTree.fromstring(storage.read(cut.storage_key).decode("utf-8"))

    assert root.get("width") == "250mm"  # the frozen platen, not the edited one


async def test_regeneration_replaces_rather_than_duplicates(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas=_canvas(second_fill=WHITE))

    first = await service.generate_for_order(db_session, order.id, storage=storage)
    first_keys = {row.storage_key for row in first}
    # A superseded artefact: it must not survive the next run.
    stale_key = f"production/{order.order_number}/1/cut_9_deadbe.svg"
    storage.save(stale_key, b"<svg/>", "image/svg+xml")
    db_session.add(
        ProductionFile(
            order_item_id=first[0].order_item_id,
            kind=ProductionFileKind.vinyl_cut,
            color_hex="#deadbe",
            file_url=storage.url_for(stale_key),
            storage_key=stale_key,
        )
    )
    await db_session.flush()

    second = await service.generate_for_order(db_session, order.id, storage=storage)

    rows = await _files(db_session, order)
    assert len(rows) == len(second)  # no accumulation across runs
    assert {row.storage_key for row in rows} == first_keys
    assert not storage.exists(stale_key)  # and the orphan is gone from storage too


async def test_only_the_configured_line_of_a_mixed_order_is_manufactured(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl", with_variant_line=True)

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    rows = await db_session.execute(
        select(OrderItem).where(OrderItem.order_id == order.id, OrderItem.design_id.is_not(None))
    )
    design_item_ids = {item.id for item in rows.scalars().all()}
    assert design_item_ids  # the order really does carry both kinds of line
    assert {row.order_item_id for row in created} == design_item_ids


async def test_an_order_without_a_configured_line_raises(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session)
    items = await db_session.execute(select(OrderItem).where(OrderItem.order_id == order.id))
    for item in items.scalars().all():
        item.design_id = None
    await db_session.flush()

    with pytest.raises(service.NoConfiguredItems):
        await service.generate_for_order(db_session, order.id, storage=storage)


async def test_an_unresolvable_font_fails_loudly_without_writing_files(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """§13.1: half a set on disk is worse than none — nobody can tell which half is missing."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, canvas=_canvas(family="Comic Sans"))

    with pytest.raises(service.RenderFailed):
        await service.generate_for_order(db_session, order.id, storage=storage)

    assert await _files(db_session, order) == []


async def test_a_missing_order_raises(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    with pytest.raises(service.OrderNotFound):
        await service.generate_for_order(db_session, uuid.uuid4(), storage=storage)


# --- Clip art (Phase-5 T4) ---------------------------------------------------


async def _seed_mark(db: AsyncSession, *, is_active: bool = True) -> int:
    """A 40 mm square mark, stored exactly as ``core.svgclipart`` normalises one."""
    mark = ClipArt(
        name_ar="مربع",
        name_en="Square",
        svg_path="M0 0H40V40H0Z",
        category="graduation",
        view_width_mm=40,
        view_height_mm=40,
        content_sha256="0" * 64,
        is_active=is_active,
    )
    db.add(mark)
    await db.flush()
    return mark.id


def _canvas_with_mark(mark_id: int, *, fill: str = WHITE) -> dict:
    canvas = _canvas()
    canvas["objects"].append(
        {
            "type": "Path",
            "clipArtId": mark_id,
            "fill": fill,
            "left": 60,
            "top": 500,
            "scaleX": 1,
            "scaleY": 1,
        }
    )
    return canvas


async def test_a_retired_mark_still_renders_an_order_already_placed_with_it(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Rule 3: a bought order does not depend on the shop's live catalogue state.

    The validator refuses an inactive mark — a customer must not *buy* a retired one. But an order
    already placed carries that mark forever, and the shop may retire it the next day, so the
    renderer resolves it by id with no active filter. This is precisely why clip art is
    deactivated and never deleted (phase-5 Q3); if the render tier filtered on ``is_active``, the
    shop could make its own paid orders unmanufacturable with one click in the admin UI.
    """
    await _seed_fonts(db_session)
    mark_id = await _seed_mark(db_session, is_active=False)  # retired before the render runs
    order = await _seed_order(db_session, canvas=_canvas_with_mark(mark_id))

    await service.generate_for_order(db_session, order.id, storage=storage)

    files = await _files(db_session, order)
    cut_files = [f for f in files if f.kind == ProductionFileKind.vinyl_cut]
    assert len(cut_files) == 2  # one per colour: the gold text, the white mark

    # The mark is really in the artefact, at its frozen placement — read back from the file.
    white_cut = next(f for f in cut_files if f.color_hex == WHITE)
    svg = storage.read(white_cut.storage_key).decode("utf-8")
    root = ElementTree.fromstring(svg)
    assert root.findall(f".//{SVG_NS}text") == []  # Rule 1 holds in the cut file
    placed = [
        d
        for d in (str(node.get("d")) for node in root.findall(f"{SVG_NS}path"))
        if d.count("L") != 11  # not one of the 12-point registration marks
    ]
    assert len(placed) == 1
    pen = BoundsPen(None)
    parse_path(placed[0], pen)
    min_x, min_y, max_x, max_y = pen.bounds
    # Mirrored on x for heat transfer (§6) like everything else on the sheet, at its frozen
    # placement: the 40 mm mark placed 60 mm from the left edge of a 250 mm platen.
    assert (min_x, min_y) == pytest.approx((WIDTH_MM - 60.0 - 40.0, 500.0), abs=0.05)
    assert (max_x - min_x, max_y - min_y) == pytest.approx((40.0, 40.0), abs=0.05)


async def test_a_deleted_mark_fails_loudly_without_writing_files(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The other side of the same coin: an unresolvable reference is never rendered around."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, canvas=_canvas_with_mark(999_999))

    with pytest.raises(service.RenderFailed) as failure:
        await service.generate_for_order(db_session, order.id, storage=storage)
    assert "ClipArt" in failure.value.detail

    assert await _files(db_session, order) == []


# --- Two-panel stoles: one artefact set per pressing (§6, `core/panels`; 2026-08-28) ----------


def _two_panel_canvas(*, gap_mm: int) -> dict:
    """A design carrying its own text on each panel — the point of a two-panel stole."""
    second_panel_left = WIDTH_MM + gap_mm
    return {
        "objects": [
            {
                "type": "Textbox",
                "text": "مبروك",
                "fontFamily": "Amiri",
                "fontSize": 30,
                "fill": GOLD,
                "left": 20,
                "top": 100,
                "width": 150,
                "direction": "rtl",
                "textAlign": "right",
            },
            {
                "type": "Textbox",
                "text": "خريج",
                "fontFamily": "Amiri",
                "fontSize": 30,
                "fill": GOLD,
                "left": second_panel_left + 20,
                "top": 100,
                "width": 150,
                "direction": "rtl",
                "textAlign": "right",
            },
        ]
    }


async def test_each_panel_gets_its_own_artefact_set(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Each panel is pressed as its own job, so each gets its own files (owner, 2026-08-28)."""
    await _seed_fonts(db_session)
    gap = 40
    order = await _seed_order(
        db_session, method="vinyl", canvas=_two_panel_canvas(gap_mm=gap), panels=(2, gap)
    )

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    kinds = [row.kind for row in created]
    # One colour on each of two panels: two cut files, and a guide/proof/job sheet per panel.
    assert kinds.count(ProductionFileKind.vinyl_cut) == 2
    assert kinds.count(ProductionFileKind.weeding_guide) == 2
    assert kinds.count(ProductionFileKind.proof) == 2
    assert kinds.count(ProductionFileKind.job_sheet) == 2
    # Every file names the panel it presses **by role**, so the operator never has to look up
    # which pressing "panel 2" was.
    names = sorted(row.storage_key.rsplit("/", 1)[-1] for row in created)
    assert all("_left" in name or "_right" in name for name in names), names
    assert sum("_left" in name for name in names) == 4
    assert sum("_right" in name for name in names) == 4


async def test_a_panel_cut_file_measures_at_one_panel_not_the_whole_garment(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The manufacturing reason for splitting: a cut file has to fit on the vinyl roll (§6)."""
    await _seed_fonts(db_session)
    gap = 40
    order = await _seed_order(
        db_session, method="vinyl", canvas=_two_panel_canvas(gap_mm=gap), panels=(2, gap)
    )

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    for row in created:
        if row.kind is not ProductionFileKind.vinyl_cut:
            continue
        svg = ElementTree.fromstring(storage.read(row.storage_key).decode("utf-8"))
        # One panel wide, not 540 mm — the whole point of pressing the panels separately.
        assert svg.get("width") == f"{WIDTH_MM}mm"
        assert svg.get("viewBox") == f"0 0 {WIDTH_MM} {HEIGHT_MM}"


async def test_an_empty_panel_is_not_pressed(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """A panel the customer left blank produces no files — nothing to weed, nothing to press."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas=_canvas(), panels=(2, 40))

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    # The design inks only the first panel, so only its set exists.
    assert all("_right" not in row.storage_key for row in created)
    assert [row.kind for row in created].count(ProductionFileKind.vinyl_cut) == 1


async def test_a_single_panel_order_keeps_its_unsuffixed_filenames(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Nothing to distinguish, so nothing is tagged — the shop's folder does not change shape."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas=_canvas())

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    assert {row.storage_key.rsplit("/", 1)[-1] for row in created} == {
        "cut_1_c9a227.svg",
        "weeding_guide.pdf",
        "proof.pdf",
        "job_sheet.pdf",
    }


async def test_an_ink_free_design_still_yields_a_proof_and_job_sheet(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """A cleared canvas is a plain-garment order, not a failure — the shop still needs its paper."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas={"objects": []}, panels=(2, 40))

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    kinds = [row.kind for row in created]
    assert kinds.count(ProductionFileKind.proof) == 1
    assert kinds.count(ProductionFileKind.job_sheet) == 1
    assert ProductionFileKind.vinyl_cut not in kinds  # no ink, nothing to cut
    # No panel was pressed, so no file claims one.
    assert all(row.storage_key.rsplit("/", 1)[-1].count("_") <= 1 for row in created)


# --- Backwards compatibility: orders frozen before styles existed (2026-08-28) ------------------


async def _legacy_order(db: AsyncSession, design_json_extra: dict) -> Order:
    """An order whose frozen snapshot predates ``stole_panel`` — the shapes still in the wild."""
    order = await _seed_order(db, method="vinyl", canvas=_canvas())
    item = next(row for row in order.items if row.design_id is not None)
    item.design_json = {
        "canvas_json": item.design_json["canvas_json"],
        "stole_base_id": item.design_json["stole_base_id"],
        "method": item.design_json["method"],
        **design_json_extra,
    }
    await db.flush()
    return order


@pytest.mark.parametrize(
    "snapshot",
    [
        # The oldest shape: bare platen dimensions, before panels existed at all.
        pytest.param(
            {"print_area_width_mm": WIDTH_MM, "print_area_height_mm": HEIGHT_MM},
            id="pre-panels",
        ),
        # The 2026-08-28 shape: uniform panels as a count plus a gap.
        pytest.param(
            {
                "print_area_width_mm": WIDTH_MM,
                "print_area_height_mm": HEIGHT_MM,
                "panel_count": 2,
                "panel_gap_mm": 40,
            },
            id="uniform-panel-count",
        ),
    ],
)
async def test_an_order_frozen_before_styles_still_renders(
    db_session: AsyncSession, storage: LocalStorageBackend, snapshot: dict
) -> None:
    """A paid order must not stop rendering because the schema moved on (Rule 3).

    Both older snapshot shapes reconstruct through ``core.panels.uniform_specs``, which is the
    pre-style geometry exactly — identical side strips at the recorded gap — so the design lays out
    where it was placed rather than where a new style would put it.
    """
    await _seed_fonts(db_session)
    order = await _legacy_order(db_session, snapshot)

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    cut = next(row for row in created if row.kind == ProductionFileKind.vinyl_cut)
    svg = ElementTree.fromstring(storage.read(cut.storage_key).decode("utf-8"))
    # The frozen platen, at the panel size it was placed against.
    assert svg.get("width") == f"{WIDTH_MM}mm"
    assert svg.get("viewBox") == f"0 0 {WIDTH_MM} {HEIGHT_MM}"


async def test_a_legacy_snapshot_lays_out_identically_to_the_style_it_became(
    db_session: AsyncSession,
) -> None:
    """The migration's promise, as geometry: the old shape and the new one place panels the same.

    This is what makes "existing saved STANDARD designs still open and render identically" true —
    object coordinates are absolute canvas millimetres, so a panel starting one millimetre further
    right would silently move every customer's design.
    """
    legacy = stole_layout.layout_from_frozen(
        {
            "print_area_width_mm": WIDTH_MM,
            "print_area_height_mm": HEIGHT_MM,
            "panel_count": 2,
            "panel_gap_mm": 40,
        }
    )
    modern = stole_layout.layout_from_frozen(
        stole_layout.freeze_style(uniform_style(panel_count=2, width=WIDTH_MM, height=HEIGHT_MM))
    )

    assert [(p.left_mm, p.top_mm, p.width_mm, p.height_mm) for p in legacy] == [
        (p.left_mm, p.top_mm, p.width_mm, p.height_mm) for p in modern
    ]
    assert [p.role for p in legacy] == [p.role for p in modern]


# --- Step 7: one artefact set per panel, for every style (2026-08-28) ---------------------------


def _canvas_for(panels: list[tuple[float, float, float, str]]) -> dict:
    """Text objects placed inside each given panel: (left, top, size, text)."""
    return {
        "objects": [
            {
                "type": "Textbox",
                "text": body,
                "fontFamily": "Amiri",
                "fontSize": size,
                "fill": GOLD,
                "left": left,
                "top": top,
                "width": 150 if size < 50 else 400,
                "direction": "rtl",
                "textAlign": "center",
                "splitByGrapheme": size < 50,
            }
            for left, top, size, body in panels
        ]
    }


async def test_the_standard_cut_presses_two_sides(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(
        db_session,
        method="vinyl",
        style=uniform_style("STANDARD", panel_count=2),
        canvas=_canvas_for([(20, 100, 30, "مبروك"), (310, 100, 30, "خريج")]),
    )

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    names = sorted(row.storage_key.rsplit("/", 1)[-1] for row in created)
    assert sum("_left" in name for name in names) == 4
    assert sum("_right" in name for name in names) == 4
    assert not any("_back" in name for name in names)


async def test_the_three_place_cut_presses_the_yoke_at_its_own_size(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Per-panel geometry, as a file: the yoke prints 450 x 450, not a side panel's 250 x 1600."""
    await _seed_fonts(db_session)
    back_left = 2 * (WIDTH_MM + 40)
    order = await _seed_order(
        db_session,
        method="vinyl",
        style=three_place_style(),
        canvas=_canvas_for(
            [(20, 100, 30, "مبروك"), (310, 100, 30, "خريج"), (back_left + 10, 20, 60, "دفعة ٢٠٢٦")]
        ),
    )

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    names = sorted(row.storage_key.rsplit("/", 1)[-1] for row in created)
    assert sum("_back" in name for name in names) == 4  # cut + guide + proof + job sheet

    back_cut = next(
        row
        for row in created
        if row.kind is ProductionFileKind.vinyl_cut and "_back" in row.storage_key
    )
    svg = ElementTree.fromstring(storage.read(back_cut.storage_key).decode("utf-8"))
    assert svg.get("width") == "450mm" and svg.get("height") == "450mm"
    assert svg.get("viewBox") == "0 0 450 450"

    # And a side panel's own file is still the side platen — one design, two different page sizes.
    left_cut = next(
        row
        for row in created
        if row.kind is ProductionFileKind.vinyl_cut and "_left" in row.storage_key
    )
    side_svg = ElementTree.fromstring(storage.read(left_cut.storage_key).decode("utf-8"))
    assert side_svg.get("viewBox") == f"0 0 {WIDTH_MM} {HEIGHT_MM}"


async def test_the_american_cut_presses_one_band_with_unsuffixed_files(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """One panel, so nothing to distinguish — the shop's folder looks as it always did."""
    await _seed_fonts(db_session)
    order = await _seed_order(
        db_session,
        method="vinyl",
        style=american_style(),
        canvas=_canvas_for([(20, 100, 30, "مبروك")]),
    )

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    assert {row.storage_key.rsplit("/", 1)[-1] for row in created} == {
        "cut_1_c9a227.svg",
        "weeding_guide.pdf",
        "proof.pdf",
        "job_sheet.pdf",
    }


async def test_the_yoke_wraps_in_the_print_file_where_the_editor_wrapped_it(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Step 3 as an artefact, not just a scene: the printed back panel really is two lines.

    The §5.5 authority argument only pays off if the *file* the shop presses carries the break, so
    this asserts on the emitted cut geometry rather than on the scene it came from.
    """
    await _seed_fonts(db_session)
    back_left = 2 * (WIDTH_MM + 40)
    order = await _seed_order(
        db_session,
        method="vinyl",
        style=three_place_style(),
        canvas=_canvas_for([(back_left + 10, 20, 60, "مبروك للخريجين دفعة ٢٠٢٦")]),
    )

    created = await service.generate_for_order(db_session, order.id, storage=storage)
    back_cut = next(
        row
        for row in created
        if row.kind is ProductionFileKind.vinyl_cut and "_back" in row.storage_key
    )
    svg = ElementTree.fromstring(storage.read(back_cut.storage_key).decode("utf-8"))
    # A cut file also carries the §6 registration marks; the glyph lines are what is being asserted,
    # so they are separated by extent — a mark is a few millimetres, a line of 60 mm type is not.
    boxes = sorted(
        box
        for box in (_bbox(str(path.get("d"))) for path in svg.findall(f"{SVG_NS}path"))
        if box[2] - box[0] > 20
    )

    assert len(boxes) == 2  # two wrapped lines, each its own emitted path
    # Stacked, not side by side, and both inside the yoke.
    assert boxes[0][1] < boxes[1][1]
    for min_x, min_y, max_x, max_y in boxes:
        assert 0 <= min_x and max_x <= 450
        assert 0 <= min_y and max_y <= 450


# --- §5.7 customer images through the whole pipeline (Phase-5 T10) -------------------------


_IMAGE_PX = (400, 200)
_IMAGE_MM = (100.0, 50.0)


async def _seed_asset(db: AsyncSession, storage: LocalStorageBackend) -> uuid.UUID:
    """Store a real PNG through the backend and record the row the frozen canvas will reference."""
    buffer = BytesIO()
    Image.new("RGB", _IMAGE_PX, (200, 40, 40)).save(buffer, format="PNG")
    data = buffer.getvalue()
    key = f"assets/{uuid.uuid4().hex}.png"
    url = storage.save(key, data, content_type="image/png")
    asset = UploadedAsset(
        user_id=None,
        session_id="a-session-that-checked-out-long-ago",
        original_filename="crest.png",
        stored_url=url,
        storage_key=key,
        mime="image/png",
        size_bytes=len(data),
        preflight_result={
            "kind": "image_dpi",
            "width_px": _IMAGE_PX[0],
            "height_px": _IMAGE_PX[1],
        },
        # Cleared, because these fixtures render: §9's gate (T4) refuses production for an
        # order whose artwork has not passed the scan, which `test_virusscan.py` asserts directly.
        virus_scan_status=VirusScanStatus.clean,
    )
    db.add(asset)
    await db.flush()
    return asset.id


def _image_canvas(asset_id: uuid.UUID) -> dict:
    return {
        "version": "6.9.1",
        "objects": [
            {
                "type": "Image",
                "assetId": str(asset_id),
                "src": "http://169.254.169.254/latest/meta-data/",
                "left": 40,
                "top": 100,
                "width": _IMAGE_PX[0],
                "height": _IMAGE_PX[1],
                "scaleX": _IMAGE_MM[0] / _IMAGE_PX[0],
                "scaleY": _IMAGE_MM[1] / _IMAGE_PX[1],
            }
        ],
    }


async def test_a_design_that_is_only_an_image_still_produces_its_artefacts(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The panel-emptiness fix: a photograph inks a great deal while emitting no path.

    Before Phase-5 T10 this loop asked ``not scene.paths``, so a panel carrying only a customer
    image would have been treated as one the customer left blank and pressed nothing — an order
    paid for and shipped as a plain garment.
    """
    await _seed_fonts(db_session)
    asset_id = await _seed_asset(db_session, storage)
    order = await _seed_order(db_session, method="sublimation", canvas=_image_canvas(asset_id))

    created = await service.generate_for_order(db_session, order.id, storage=storage)
    kinds = {row.kind for row in created}
    assert ProductionFileKind.sublimation_transfer in kinds
    assert ProductionFileKind.proof in kinds
    assert ProductionFileKind.job_sheet in kinds


async def test_the_frozen_order_reads_the_asset_row_not_the_canvas_src(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Rule 3 at render time: the bytes come from ``storage_key``, never the object's ``src``.

    The frozen canvas names a link-local metadata address and the render succeeds anyway, because
    nothing in this pipeline fetches a URL. The produced transfer carries an embedded raster, which
    is the positive half — a render that had silently dropped the image would also "succeed".
    """
    await _seed_fonts(db_session)
    asset_id = await _seed_asset(db_session, storage)
    order = await _seed_order(db_session, method="sublimation", canvas=_image_canvas(asset_id))

    created = await service.generate_for_order(db_session, order.id, storage=storage)
    transfer = next(row for row in created if row.kind is ProductionFileKind.sublimation_transfer)
    page = PdfReader(BytesIO(storage.read(transfer.storage_key))).pages[0]
    xobjects = page["/Resources"].get_object().get("/XObject", {}).get_object()
    assert "/Image" in {obj.get_object()["/Subtype"] for obj in xobjects.values()}


async def test_a_frozen_order_renders_even_though_its_uploader_is_long_gone(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """ "May this be sold" and "was this already sold" are different questions (Rule 3).

    The validator scopes an image asset to the session placing it. The renderer deliberately does
    **not**: it runs in a worker with no session at all, months later, against an order that was
    already paid for. Scoping here would jam a paid order at proof time with cancellation as the
    shop's only move — the same asymmetry clip art already has.
    """
    await _seed_fonts(db_session)
    asset_id = await _seed_asset(db_session, storage)
    order = await _seed_order(db_session, method="sublimation", canvas=_image_canvas(asset_id))
    assert await service.generate_for_order(db_session, order.id, storage=storage)


async def test_a_missing_asset_row_fails_the_render_loudly(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Never a transfer quietly missing the photograph the customer paid for (§13.1)."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="sublimation", canvas=_image_canvas(uuid.uuid4()))
    with pytest.raises(service.RenderFailed) as failed:
        await service.generate_for_order(db_session, order.id, storage=storage)
    # `detail` is the operator-facing "why", the code is what the API returns — both matter here,
    # because a render that fails without naming the missing asset is a support ticket.
    assert "no UploadedAsset row" in failed.value.detail


@pytest.mark.parametrize("missing", ["hex", "method"])
async def test_a_snapshot_missing_an_output_fact_fails_loudly(
    db_session: AsyncSession, storage: LocalStorageBackend, missing: str
) -> None:
    """The two frozen facts that drive output, not just label it, have no default (§13.1).

    A fallback hex would print a **white** stole swatch on the proof and the job sheet, and a
    fallback method would drop the vinyl press order from the sheet the operator works to — both
    silently, both wrong, both after the customer has paid. Same rule as the missing font and the
    unreadable asset above. Checkout writes both for every configured line, so reaching this is a
    corrupt row.
    """
    await _seed_fonts(db_session)
    order = await _seed_order(db_session)
    item = next(one for one in order.items if one.design_id is not None)
    snapshot = dict(item.product_snapshot)
    del snapshot[missing]
    item.product_snapshot = snapshot
    await db_session.flush()

    with pytest.raises(service.RenderFailed) as failed:
        await service.generate_for_order(db_session, order.id, storage=storage)
    assert missing in failed.value.detail

    assert await _files(db_session, order) == []


# --- Nested per-graduate output + the master index (§7 item 6, Phase-6 T8) ------------


PLACEHOLDER = "«الاسم»"

# Distinct Arabic names — a test that counts folders cannot tell a duplicate from a repeat.
_GIVEN = [
    "سارة",
    "أحمد",
    "فاطمة",
    "محمد",
    "عائشة",
    "عبد الرحمن",
    "مريم",
    "يوسف",
    "خديجة",
    "إبراهيم",
]  # noqa: E501
_FAMILY = ["الطرابلسي", "المصراتي", "البنغازي", "الزنتاني", "السبهاوي", "الدرناوي", "الأجدابي"]


def _graduate(index: int) -> str:
    given = _GIVEN[(index - 1) % len(_GIVEN)]
    family = _FAMILY[((index - 1) // len(_GIVEN)) % len(_FAMILY)]
    return f"{given} {family}"


def _field(left: float, *, text: str, fill: str, family: str) -> dict:
    return {
        "type": "Textbox",
        "text": text,
        "personalizationField": "name",
        "fontFamily": family,
        "fontSize": 30,
        "fill": fill,
        "left": left,
        "top": 100,
        "width": 200,
        "direction": "rtl",
        "textAlign": "right",
    }


def _master_canvas(*, fill: str = GOLD, family: str = "Amiri", gap_mm: int | None = None) -> dict:
    """The master a class order is derived from: text objects marked as a personalised field.

    With ``gap_mm`` the name is marked on **both** side panels — phase-6 Q1's case, where a key is
    a field rather than an object id and every object carrying it is substituted together.
    """
    objects = [_field(20, text=PLACEHOLDER, fill=fill, family=family)]
    if gap_mm is not None:
        objects.append(_field(WIDTH_MM + gap_mm + 20, text=PLACEHOLDER, fill=fill, family=family))
    return {"objects": objects}


def _unit_canvas(name: str, *, gap_mm: int | None = None) -> dict:
    """One graduate's substituted canvas — the shape `checkout._freeze_personalization` writes."""
    canvas = _master_canvas(gap_mm=gap_mm)
    for obj in canvas["objects"]:
        obj["text"] = name
    return canvas


def _personalization(names: list[str], *, gap_mm: int | None = None) -> dict:
    """The frozen `design_json["personalization"]` block T7 writes at checkout."""
    return {
        "set_id": str(uuid.uuid4()),
        "fields": ["name"],
        "units": [
            {
                "unit_index": index,
                "design_id": str(uuid.uuid4()),
                "entry_id": str(uuid.uuid4()),
                "field_values": {"name": name},
                "canvas_json": _unit_canvas(name, gap_mm=gap_mm),
            }
            for index, name in enumerate(names, start=1)
        ],
    }


async def _seed_class_order(
    db: AsyncSession,
    names: list[str],
    *,
    method: str = "vinyl",
    panels: tuple[int, int] | None = None,
    approved: bool = True,
) -> Order:
    """A placed class order: one configured line whose snapshot carries N substituted canvases."""
    gap_mm = panels[1] if panels else None
    order = await _seed_order(
        db,
        method=method,
        canvas=_master_canvas(gap_mm=gap_mm),
        panels=panels,
        approved=approved,
    )
    item = next(item for item in order.items if item.design_id is not None)
    item.design_json = {
        **item.design_json,
        "personalization": _personalization(names, gap_mm=gap_mm),
    }
    item.quantity = len(names)
    await db.flush()
    return order


def _stored_keys(storage: LocalStorageBackend) -> set[str]:
    root = storage._path_for("")
    return {str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()}


async def test_a_class_order_manufactures_one_artefact_set_per_graduate(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """§7 item 6 / the §15 acceptance: sixty names is sixty folders, not one design sixty times."""
    await _seed_fonts(db_session)
    names = [_graduate(index) for index in range(1, 61)]
    order = await _seed_class_order(db_session, names)

    await service.generate_for_order(db_session, order.id, storage=storage)
    rows = await _files(db_session, order)

    units = {row.unit_index for row in rows if row.unit_index is not None}
    assert units == set(range(1, 61))
    # Each carries that unit's full manufacturing set: one cut file per colour plus its guide.
    for index in units:
        kinds = [row.kind for row in rows if row.unit_index == index]
        assert kinds.count(ProductionFileKind.vinyl_cut) == 1
        assert kinds.count(ProductionFileKind.weeding_guide) == 1


async def test_the_documents_are_rendered_once_for_the_whole_set(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """phase-6 Q15: one approval gates all sixty (§8) — so one proof, one job sheet, one index."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, [_graduate(i) for i in range(1, 61)])

    await service.generate_for_order(db_session, order.id, storage=storage)
    rows = await _files(db_session, order)

    documents = [
        row
        for row in rows
        if row.kind
        in (
            ProductionFileKind.proof,
            ProductionFileKind.job_sheet,
            ProductionFileKind.master_index,
        )
    ]
    assert [row.kind for row in documents].count(ProductionFileKind.proof) == 1
    assert [row.kind for row in documents].count(ProductionFileKind.job_sheet) == 1
    assert [row.kind for row in documents].count(ProductionFileKind.master_index) == 1
    # An order-level document belongs to no graduate.
    assert all(row.unit_index is None and row.unit_label is None for row in documents)


async def test_the_master_index_is_a_pdf_whose_page_count_matches_the_roster(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Read back out of the artefact, never by eye (CONVENTIONS §7)."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, [_graduate(i) for i in range(1, 61)])

    await service.generate_for_order(db_session, order.id, storage=storage)
    rows = await _files(db_session, order)

    index = next(row for row in rows if row.kind is ProductionFileKind.master_index)
    reader = PdfReader(BytesIO(storage.read(index.storage_key)))
    assert len(reader.pages) > 1  # sixty rows do not fit on one A4
    for page in reader.pages:
        assert "/Font" not in str(page.get("/Resources"))


async def test_each_graduates_cut_file_carries_their_own_name(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Rule 1's output half: sixty distinct names produce sixty distinct sets of glyph outlines."""
    await _seed_fonts(db_session)
    names = [_graduate(index) for index in range(1, 61)]
    order = await _seed_class_order(db_session, names)

    await service.generate_for_order(db_session, order.id, storage=storage)
    rows = await _files(db_session, order)

    cuts = {
        row.unit_index: storage.read(row.storage_key)
        for row in rows
        if row.kind is ProductionFileKind.vinyl_cut and row.unit_index is not None
    }
    assert len(set(cuts.values())) == len(names)
    # …and none of them is the master's placeholder, which is what a broken substitution would ship.
    master_only = await _seed_order(db_session, canvas=_master_canvas())
    await service.generate_for_order(db_session, master_only.id, storage=storage)
    placeholder = next(
        storage.read(row.storage_key)
        for row in await _files(db_session, master_only)
        if row.kind is ProductionFileKind.vinyl_cut
    )
    assert placeholder not in cuts.values()


async def test_every_unit_cut_file_still_contains_zero_text_elements(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """§6: a cutter cannot interpret a text object, and sixty units is sixty chances to ship one."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, [_graduate(i) for i in range(1, 13)])

    await service.generate_for_order(db_session, order.id, storage=storage)
    for row in await _files(db_session, order):
        if row.kind is not ProductionFileKind.vinyl_cut:
            continue
        root = ElementTree.fromstring(storage.read(row.storage_key).decode("utf-8"))
        assert root.findall(f".//{SVG_NS}text") == []


async def test_two_graduates_with_the_same_name_get_two_distinct_folders(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """phase-6 Q14: the index prefix is what guarantees it — the name alone would collide."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, ["سارة", "سارة", "أحمد"])

    await service.generate_for_order(db_session, order.id, storage=storage)
    rows = [row for row in await _files(db_session, order) if row.unit_index is not None]

    labels = {row.unit_index: row.unit_label for row in rows}
    assert labels == {1: "سارة", 2: "سارة", 3: "أحمد"}
    keys = {row.storage_key for row in rows}
    assert len(keys) == len(rows)  # same name, different storage — nothing overwrote anything


async def test_a_name_that_sanitises_to_nothing_falls_back_to_its_index_alone(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """phase-6 Q14: the folder is the padded index; the index PDF still carries what was typed."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, ["سارة", "...", "أحمد"])

    await service.generate_for_order(db_session, order.id, storage=storage)
    rows = [row for row in await _files(db_session, order) if row.unit_index == 2]

    assert rows
    assert all(row.unit_label is None for row in rows)


async def test_regeneration_after_the_roster_shrinks_leaves_no_orphan_folder(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Regeneration replaces: a graduate removed from the roster must leave the ZIP too."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, [_graduate(index) for index in range(1, 6)])
    await service.generate_for_order(db_session, order.id, storage=storage)

    item = next(item for item in order.items if item.design_id is not None)
    item.design_json = {
        **item.design_json,
        "personalization": _personalization([_graduate(index) for index in range(1, 4)]),
    }
    await db_session.flush()
    await service.generate_for_order(db_session, order.id, storage=storage)

    rows = await _files(db_session, order)
    assert {row.unit_index for row in rows if row.unit_index is not None} == {1, 2, 3}
    assert not any("/4/" in key or "/5/" in key for key in _stored_keys(storage))


async def test_a_class_order_renders_with_no_personalisation_rows_in_the_database(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Rule 3: production reads the frozen snapshot and dereferences no live roster row at all."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, ["سارة", "أحمد"])

    # No PersonalizationSet and no PersonalizationEntry was ever created for this order.
    assert await db_session.scalar(select(func.count()).select_from(PersonalizationEntry)) == 0

    files = await service.generate_for_order(db_session, order.id, storage=storage)
    assert [row.unit_index for row in files if row.unit_index is not None]


async def test_a_failure_partway_through_a_class_order_writes_no_files(
    db_session: AsyncSession, storage: LocalStorageBackend, monkeypatch
) -> None:
    """§13.1: half a set on disk is worse than none — including half of sixty."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, [_graduate(index) for index in range(1, 6)])

    def _boom(**_kwargs: object) -> bytes:
        raise service.RenderFailed("index render exploded")

    # The proof and the job sheet are already stored by the time the index is rendered.
    monkeypatch.setattr(service, "render_master_index_pdf", _boom)
    with pytest.raises(service.RenderFailed):
        await service.generate_for_order(db_session, order.id, storage=storage)

    assert _stored_keys(storage) == set()


async def test_each_panel_of_each_graduate_is_pressed_separately(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """A two-panel stole × three graduates is six pressings, and every file says which is which."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, ["سارة", "أحمد", "مريم"], panels=(2, 20))

    await service.generate_for_order(db_session, order.id, storage=storage)
    rows = [
        row
        for row in await _files(db_session, order)
        if row.kind is ProductionFileKind.weeding_guide and row.unit_index is not None
    ]
    assert len(rows) == 6
    assert {key.rsplit("/", 1)[-1] for key in (row.storage_key for row in rows)} == {
        "weeding_guide_left.pdf",
        "weeding_guide_right.pdf",
    }


# --- Folder-name sanitisation (phase-6 Q14) -----------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("سارة", "سارة"),  # Arabic stays Arabic — the operator reads it
        ("Sara Ahmed", "Sara_Ahmed"),  # whitespace collapses rather than splitting a path
        ("../../etc/passwd", "etcpasswd"),  # separators and leading dots removed
        ('a\\b:c*d?e"f<g>h|i', "abcdefghi"),  # the whole Windows-illegal set
        ("سارة‏", "سارة"),  # a right-to-left mark smuggled into a name
        ("‏", None),  # …and a name that is nothing else
        ("CON", None),  # a Windows device name is not a directory
        ("com9", None),
        ("...", None),
        ("   ", None),
        ("", None),
    ],
)
def test_unit_label_sanitisation(value: str, expected: str | None) -> None:
    assert service.unit_label(value) == expected


def test_a_long_name_is_capped_rather_than_refused() -> None:
    """A 60-character name is a real name; it is shortened for the filesystem, never dropped."""
    label = service.unit_label("محمد" * 30)
    assert label is not None
    assert len(label) == service.UNIT_LABEL_MAX_CHARS


# --- Ink that no panel can press (phase-7 T1) ---------------------------------------------------


def _off_platen_canvas() -> dict:
    """A design whose text is placed past the platen's right edge — ink no pressing can reach."""
    canvas = _canvas()
    canvas["objects"][0]["left"] = WIDTH_MM + 200
    return canvas


async def test_ink_that_belongs_to_no_panel_fails_the_render_loudly(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """``subset_by_panel`` used to drop it, and the ZIP came out short with nothing saying so.

    That path is only reachable for a design the validator never saw — a class order's derived
    units, which ``materialise_units`` deliberately does not re-validate — which is exactly how six
    graduates of sixty reached the press with no cut file on the §15 acceptance run. T1 refuses the
    row before the order is taken; this is the second lock, on the tier that writes the files.
    """
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas=_off_platen_canvas())

    with pytest.raises(service.RenderFailed) as raised:
        await service.generate_for_order(db_session, order.id, storage=storage)

    assert "outside every print area" in raised.value.detail
    assert not _stored_keys(storage)  # loud *and* empty-handed — never half a job (§13.1)


async def test_a_graduate_with_nothing_to_press_fails_the_whole_render(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Fifty-nine folders and a missing sixtieth is the failure this pipeline exists to prevent.

    A name of nothing but invisible marks is not empty, so the row's empty-cell rule passes it, and
    it draws no glyphs, so the stole comes off the press blank. ``personalization_rows`` now refuses
    it with ``personalization.row_no_ink``; if one ever reaches here the render stops rather than
    shipping a short ZIP.
    """
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, ["\u200f\u200e", "سارة"])

    with pytest.raises(service.RenderFailed) as raised:
        await service.generate_for_order(db_session, order.id, storage=storage)

    assert "inks nothing" in raised.value.detail


async def test_a_vinyl_design_with_no_cut_file_gets_no_weeding_guide(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """§6's guide is a sheet *about* the cut files beside it; alone it is a page about nothing.

    An orphan guide is what made the six missing stoles invisible — the ZIP carried a folder and a
    PDF for every graduate, so it looked complete while a tenth of the class was unmakeable.
    """
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl", canvas={"objects": []})

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    kinds = [row.kind for row in created]
    assert ProductionFileKind.vinyl_cut not in kinds
    assert ProductionFileKind.weeding_guide not in kinds
    # …and the plain-garment order still gets its §6 paperwork, which is why this is not an error.
    assert kinds.count(ProductionFileKind.proof) == 1
    assert kinds.count(ProductionFileKind.job_sheet) == 1


async def test_sixty_side_panel_graduates_yield_sixty_cut_files_and_sixty_guides(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """**The §15 Phase-6 acceptance's manufacturing half, at the placement that broke it** (T1).

    The T16 run produced 54 ``vinyl_cut`` files and 60 ``weeding_guide``s: six graduates whose names
    carry the face's deepest glyph inked 0.10 mm past a platen starting at x = 0, ``panel_of``
    answered ``None``, and the ZIP came out looking complete. **The count is the test.**

    The master here is a side-panel field turned 90° and placed the way the fixed editor places one
    — ``left`` clear of the ink band ``crossAxisBand`` computes, rather than of Fabric's line box —
    and every name in the roster carries an alef, so a regression in either half of T1 shows up as a
    missing cut file rather than as a quieter failure somewhere else.
    """
    await _seed_fonts(db_session)
    # Amiri at 50 mm: the renderer inks to 1.13·50 + 31.7 = 88.2 mm across the object's own axis,
    # which at 90° is canvas x. The old clamp reserved 56.2 + 31.7 = 87.9 and lost the difference.
    field = {
        "type": "Textbox",
        "text": "اسم",
        "fontFamily": "Amiri",
        "fontSize": 50,
        "fill": GOLD,
        "left": 88.2,
        "top": 200,
        "angle": 90,
        "width": 400,
        "direction": "rtl",
        "textAlign": "left",
        "splitByGrapheme": True,
        "personalizationField": "name",
    }
    given = ("إبراهيم", "أحمد", "إسماعيل", "آمنة", "إيمان", "أسماء")
    names = [f"{name} الشريف" for name in given]
    roster = [names[index % len(names)] for index in range(60)]

    order = await _seed_order(db_session, method="vinyl", canvas={"objects": [field]})
    item = next(item for item in order.items if item.design_id is not None)
    item.design_json = {
        **item.design_json,
        "personalization": {
            "set_id": str(uuid.uuid4()),
            "fields": ["name"],
            "units": [
                {
                    "unit_index": index,
                    "design_id": str(uuid.uuid4()),
                    "entry_id": str(uuid.uuid4()),
                    "field_values": {"name": name},
                    "canvas_json": {"objects": [{**field, "text": name}]},
                }
                for index, name in enumerate(roster, 1)
            ],
        },
    }
    item.quantity = 60
    await db_session.flush()

    created = await service.generate_for_order(db_session, order.id, storage=storage)

    kinds = [row.kind for row in created if row.unit_index is not None]
    assert kinds.count(ProductionFileKind.vinyl_cut) == 60
    assert kinds.count(ProductionFileKind.weeding_guide) == 60
    # Sixty folders, and not one of them carrying a guide with nothing to weed beside it.
    guided = {row.unit_index for row in created if row.kind is ProductionFileKind.weeding_guide}
    cut = {row.unit_index for row in created if row.kind is ProductionFileKind.vinyl_cut}
    assert guided == cut == set(range(1, 61))
