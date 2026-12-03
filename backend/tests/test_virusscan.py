"""§9 virus scanning: the interface, the clamd protocol, quarantine and the gate (Phase-7 T4).

Three tiers, deliberately separable the way ``services/virusscan`` is:

* **Protocol, no daemon.** There is no ClamAV on the build machine and adding one is not a test
  dependency worth taking, so :class:`_FakeClamd` is a real ``AF_UNIX`` server in a thread speaking
  clamd's actual INSTREAM wire format. That is genuine protocol coverage — the length prefixes, the
  null-terminated reply, the EICAR ``FOUND`` line — with nothing installed.
* **Persistence.** ``record_scan`` is the only writer of ``virus_scan_status``, and the one thing it
  must never do is mark a row infected while the bytes are still under the **public** ``assets/``
  prefix. Asserted by reading the storage backend, not by trusting the row.
* **The gate.** The half that makes the scan mean anything: an order whose artwork has not cleared
  cannot generate production files and cannot reach ``in_production`` — so ``consume_for_order``
  never runs — and the refusal is a specific machine code, not a 500.

The load-bearing property across all of it is **fail closed**: ``NullScanner`` (a deployment with no
ClamAV) leaves every asset ``pending``, and ``pending`` is refused. A regression that made the
disabled path pass files would be silent in production and is exactly what these tests exist to
catch.
"""

from __future__ import annotations

import socket
import struct
import threading
import uuid
from datetime import UTC, datetime
from io import BytesIO

import pytest
from app.core.config import settings
from app.core.storage import LocalStorageBackend, is_public_key
from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.order import (
    Order,
    OrderEvent,
    OrderItem,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
)
from app.services import admin_orders, production, virusscan
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

# The industry-standard harmless test signature. Every engine detects it; it is not malware.
EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


# --- A real clamd, in miniature ----------------------------------------------------------------


class _FakeClamd:
    """A unix-socket server speaking clamd's INSTREAM/PING protocol, for the duration of a test.

    Reads the command, drains the length-prefixed stream (so the client's framing is genuinely
    exercised rather than ignored), and answers with the configured null-terminated line.
    """

    def __init__(self, path: str, reply: str) -> None:
        self.path = path
        self.reply = reply
        self.received = bytearray()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(path)
        self._sock.listen(4)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._stop = False

    def start(self) -> _FakeClamd:
        self._thread.start()
        return self

    def _serve(self) -> None:
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with conn:
                try:
                    self._handle(conn)
                except OSError:  # pragma: no cover - the client hung up
                    pass

    def _handle(self, conn: socket.socket) -> None:
        # A stream socket does not preserve send boundaries, so the command has to be read to its
        # null terminator and any bytes read past it kept — reading a fixed 64 would swallow the
        # first length header whenever the kernel coalesced the writes, which is exactly the kind
        # of intermittent failure a test daemon must not introduce.
        buffer = bytearray()
        while b"\0" not in buffer:
            chunk = conn.recv(4096)
            if not chunk:
                return
            buffer.extend(chunk)
        command, _, rest = bytes(buffer).partition(b"\0")
        if command.startswith(b"zPING"):
            conn.sendall(b"PONG\0")
            return

        pending = bytearray(rest)

        def take(count: int) -> bytes:
            while len(pending) < count:
                chunk = conn.recv(65536)
                if not chunk:
                    raise OSError("client hung up mid-stream")
                pending.extend(chunk)
            taken = bytes(pending[:count])
            del pending[:count]
            return taken

        while True:
            (length,) = struct.unpack("!I", take(4))
            if length == 0:
                break
            self.received.extend(take(length))
        conn.sendall(self.reply.encode() + b"\0")

    def close(self) -> None:
        self._stop = True
        self._sock.close()


@pytest.fixture
def clamd(tmp_path):
    """Factory for a fake clamd answering ``reply``; returns ``(scanner, server)``.

    The server is handed back so a test can assert what the daemon actually *received*, which is
    the only way to prove the framing is right rather than merely accepted.
    """
    servers: list[_FakeClamd] = []

    def _make(reply: str) -> tuple[virusscan.ClamdScanner, _FakeClamd]:
        path = str(tmp_path / f"clamd-{len(servers)}.ctl")
        server = _FakeClamd(path, reply).start()
        servers.append(server)
        return virusscan.ClamdScanner(path, timeout=5, chunk_bytes=1024), server

    yield _make
    for server in servers:
        server.close()


# --- The wire protocol -------------------------------------------------------------------------


def test_a_clean_stream_reads_as_clean(clamd) -> None:
    scanner, _ = clamd("stream: OK")
    assert scanner.scan(b"harmless bytes").outcome is virusscan.ScanOutcome.clean


def test_the_whole_payload_reaches_the_daemon_across_chunk_boundaries(clamd) -> None:
    """The length framing is the part that is easy to get subtly wrong and never notice.

    A payload several chunks long must arrive **byte-identical**, or the scanner would be inspecting
    a prefix of the file and reporting the rest clean by omission — a pass that means nothing.
    """
    scanner, server = clamd("stream: OK")
    payload = bytes(range(256)) * 40  # ten 1 KiB chunks at the fixture's chunk size
    scanner.scan(payload)
    assert bytes(server.received) == payload


def test_eicar_reads_as_infected_and_carries_the_signature(clamd) -> None:
    scanner, server = clamd("stream: Eicar-Test-Signature FOUND")
    result = scanner.scan(EICAR)
    assert bytes(server.received) == EICAR
    assert result.outcome is virusscan.ScanOutcome.infected
    assert result.signature == "Eicar-Test-Signature"


def test_the_stream_size_limit_is_a_named_non_retryable_error(clamd) -> None:
    """clamd's ``StreamMaxLength`` defaults to 25 MB and §9's upload cap is 50 MB.

    So this happens on a real box, not in theory. Retrying cannot help — the fix is one line of
    clamd configuration (``deploy/clamav.md``) — so the result must say so rather than queue itself
    forever behind a generic failure.
    """
    scanner, _ = clamd("INSTREAM size limit exceeded. ERROR")
    result = scanner.scan(b"x" * 32)
    assert result.outcome is virusscan.ScanOutcome.error
    assert result.detail == virusscan.REASON_SIZE_LIMIT
    assert result.retryable is False


def test_an_unexpected_reply_is_an_error_not_a_pass(clamd) -> None:
    """The direction that matters: anything not understood must NOT read as clean."""
    scanner, _ = clamd("something nobody has ever seen")
    result = scanner.scan(b"bytes")
    assert result.outcome is virusscan.ScanOutcome.error
    assert result.detail == virusscan.REASON_PROTOCOL


def test_an_unreachable_socket_is_a_retryable_error_never_an_exception(tmp_path) -> None:
    scanner = virusscan.ClamdScanner(str(tmp_path / "nothing-here.ctl"), timeout=1)
    result = scanner.scan(b"bytes")
    assert result.outcome is virusscan.ScanOutcome.error
    assert result.detail == virusscan.REASON_UNREACHABLE
    assert result.retryable is True


def test_ping_answers_the_health_probe(clamd, tmp_path) -> None:
    scanner, _ = clamd("stream: OK")
    assert scanner.ping() is True
    assert virusscan.ClamdScanner(str(tmp_path / "gone.ctl"), timeout=1).ping() is False


# --- Fail closed -------------------------------------------------------------------------------


def test_the_null_scanner_refuses_to_vouch_for_anything() -> None:
    """A deployment with no ClamAV must fail **closed** (phase-7 Q7 / D15).

    If this ever returns ``clean``, a production box whose ``VIRUS_SCAN_ENABLED`` was never set
    starts serving unscanned bytes with nothing anywhere saying so.
    """
    result = virusscan.NullScanner().scan(EICAR)
    assert result.outcome is virusscan.ScanOutcome.error
    assert result.detail == virusscan.REASON_DISABLED
    assert result.retryable is False


def test_the_scanner_is_selected_by_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "virus_scan_enabled", False)
    assert isinstance(virusscan.get_virus_scanner(), virusscan.NullScanner)
    monkeypatch.setattr(settings, "virus_scan_enabled", True)
    assert isinstance(virusscan.get_virus_scanner(), virusscan.ClamdScanner)


# --- Persistence + quarantine ------------------------------------------------------------------


@pytest.fixture
def storage(tmp_path) -> LocalStorageBackend:
    return LocalStorageBackend(str(tmp_path / "media"), "http://testserver/media")


_IMAGE_PX = (400, 200)
_IMAGE_MM = (100.0, 50.0)


def _png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", _IMAGE_PX, (200, 40, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


async def _seed_asset(
    db: AsyncSession,
    storage: LocalStorageBackend,
    *,
    status: VirusScanStatus = VirusScanStatus.pending,
) -> UploadedAsset:
    data = _png()
    key = f"assets/{uuid.uuid4().hex}.png"
    url = storage.save(key, data, content_type="image/png")
    asset = UploadedAsset(
        user_id=None,
        session_id="a-guest",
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
        virus_scan_status=status,
    )
    db.add(asset)
    await db.flush()
    return asset


@pytest.mark.db
async def test_a_clean_result_advances_the_column(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    asset = await _seed_asset(db_session, storage)
    await virusscan.record_scan(
        db_session, asset, virusscan.ScanResult(virusscan.ScanOutcome.clean), storage=storage
    )
    assert asset.virus_scan_status is VirusScanStatus.clean


@pytest.mark.db
async def test_an_infected_asset_leaves_the_public_prefix(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The point of quarantine: ``assets/`` is served to anyone (``PUBLIC_STORAGE_PREFIXES``).

    Setting the column and leaving the object where it landed would record an infection while the
    file stayed one unauthenticated GET away, so the bytes move **before** the row is marked.
    """
    asset = await _seed_asset(db_session, storage)
    original_key = asset.storage_key
    assert is_public_key(original_key), "precondition: uploads land under a public prefix"

    await virusscan.record_scan(
        db_session,
        asset,
        virusscan.ScanResult(virusscan.ScanOutcome.infected, signature="Eicar-Test-Signature"),
        storage=storage,
    )

    assert asset.virus_scan_status is VirusScanStatus.infected
    assert not storage.exists(original_key), "the infected object is gone from the public prefix"
    assert asset.storage_key.startswith(f"{virusscan.QUARANTINE_PREFIX}/")
    assert storage.exists(asset.storage_key), "kept as evidence, just not where anyone can fetch it"
    assert is_public_key(asset.storage_key) is False
    assert asset.stored_url.endswith(asset.storage_key), "the row points at where the bytes are"


@pytest.mark.db
async def test_an_error_result_writes_nothing_at_all(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """An attempt that did not happen must leave the asset exactly as it was — ``pending``,
    which is the state the gate refuses on."""
    asset = await _seed_asset(db_session, storage)
    key = asset.storage_key
    await virusscan.record_scan(
        db_session,
        asset,
        virusscan.ScanResult(virusscan.ScanOutcome.error, detail=virusscan.REASON_DISABLED),
        storage=storage,
    )
    assert asset.virus_scan_status is VirusScanStatus.pending
    assert asset.storage_key == key


@pytest.mark.db
async def test_eicar_end_to_end_scan_then_quarantine(
    db_session: AsyncSession, storage: LocalStorageBackend, clamd
) -> None:
    """The whole path a worker walks, minus the worker: read → scan → record.

    ``scan_asset_job`` itself opens its own ``SessionLocal`` (the worker has no request scope), so
    it cannot see this test's uncommitted transaction; its composition is the two halves below,
    and that it reaches the queue at all is asserted in ``test_assets.py``.
    """
    scanner, _ = clamd("stream: Eicar-Test-Signature FOUND")
    asset = await _seed_asset(db_session, storage)
    original_key = asset.storage_key

    result = scanner.scan(storage.read(asset.storage_key))
    await virusscan.record_scan(db_session, asset, result, storage=storage)

    assert asset.virus_scan_status is VirusScanStatus.infected
    assert not storage.exists(original_key)
    assert is_public_key(asset.storage_key) is False


# --- Which assets an order references ------------------------------------------------------------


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


def test_order_asset_ids_reads_the_master_canvas_and_every_frozen_unit() -> None:
    """A class order's §7 units each carry their own substituted canvas.

    Reading only the master would let sixty graduates' worth of unscanned artwork through the gate,
    which is the same shape of miss as Phase-6's orphan weeding guides.
    """
    master, unit_one, unit_two = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    order = Order(order_number="NB-2026-9001")
    order.items = [
        OrderItem(
            product_snapshot={},
            price_breakdown={},
            quantity=1,
            unit_price=0,
            line_total=0,
            design_json={
                "canvas_json": _image_canvas(master),
                "personalization": {
                    "fields": ["name"],
                    "units": [
                        {"unit_index": 1, "canvas_json": _image_canvas(unit_one)},
                        {"unit_index": 2, "canvas_json": _image_canvas(unit_two)},
                    ],
                },
            },
        )
    ]
    assert virusscan.order_asset_ids(order) == {master, unit_one, unit_two}


def test_a_malformed_snapshot_is_not_reported_as_a_virus_scan_failure() -> None:
    """The gate reads tolerantly on purpose: a snapshot too broken to walk is the renderer's
    subject, not the scanner's, and answering "unscanned" here would be the wrong error."""
    order = Order(order_number="NB-2026-9002")
    order.items = [
        OrderItem(
            product_snapshot={},
            price_breakdown={},
            quantity=1,
            unit_price=0,
            line_total=0,
            design_json={"canvas_json": "not-a-canvas", "personalization": {"units": "nope"}},
        )
    ]
    assert virusscan.order_asset_ids(order) == set()


def test_assert_clean_reports_infection_ahead_of_pending() -> None:
    """Two bad rows, two different problems: the one an operator must act on is named first."""
    pending = UploadedAsset(id=uuid.uuid4(), virus_scan_status=VirusScanStatus.pending)
    infected = UploadedAsset(id=uuid.uuid4(), virus_scan_status=VirusScanStatus.infected)
    with pytest.raises(virusscan.AssetInfected):
        virusscan.assert_clean([pending, infected])
    with pytest.raises(virusscan.AssetNotScanned):
        virusscan.assert_clean([pending])
    clean = UploadedAsset(id=uuid.uuid4(), virus_scan_status=VirusScanStatus.clean)
    virusscan.assert_clean([clean])


# --- The gate, on a real order --------------------------------------------------------------------


async def _seed_order_with_image(
    db: AsyncSession,
    storage: LocalStorageBackend,
    *,
    status: VirusScanStatus,
) -> Order:
    """A proof-approved order whose single configured line places one uploaded image."""
    asset = await _seed_asset(db, storage, status=status)
    order = Order(
        order_number=f"NB-2026-{uuid.uuid4().int % 9000 + 1000:04d}",
        customer_name="Ahmed Salem",
        customer_phone="0910000000",
        language="ar",
        status=OrderStatus.proof_approved,
        payment_status=PaymentStatus.paid,
        payment_method=PaymentMethod.cash_on_delivery,
        subtotal=120_000,
        discount=0,
        tax=0,
        shipping_total=0,
        grand_total=120_000,
        proof_approved_at=datetime.now(UTC),
    )
    db.add(order)
    await db.flush()
    db.add(
        OrderItem(
            order_id=order.id,
            design_id=uuid.uuid4(),
            product_snapshot={"type": "configured_stole", "method": "sublimation"},
            design_json={"canvas_json": _image_canvas(asset.id), "method": "sublimation"},
            price_breakdown={},
            quantity=1,
            unit_price=120_000,
            line_total=120_000,
        )
    )
    await db.flush()
    loaded = await db.scalar(
        select(Order)
        .where(Order.id == order.id)
        .options(selectinload(Order.items), selectinload(Order.events))
    )
    assert loaded is not None
    return loaded


# --- The order-side flag (§9, phase-7 T7) ---------------------------------------------------------

# §9 asks for two things when a scan comes back positive: quarantine the object, and "flag the
# order for manual handling with its own status event". T4 could only build the first — a scan runs
# seconds after upload, before any order exists to flag. These pin the second.


def _flag_events(order: Order) -> list[OrderEvent]:
    return [
        event
        for event in order.events
        if event.actor == virusscan.SYSTEM_ACTOR and event.note == virusscan.INFECTED_ORDER_NOTE
    ]


async def _infect(db: AsyncSession, storage: LocalStorageBackend, asset: UploadedAsset) -> None:
    await virusscan.record_scan(
        db,
        asset,
        virusscan.ScanResult(virusscan.ScanOutcome.infected, signature="Eicar-Test-Signature"),
        storage=storage,
    )


@pytest.mark.db
async def test_an_infected_file_flags_the_live_order_it_reached(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The proactive half of the §9 rule: the order says so before anyone tries to push it.

    The event moves **no status** — §8 has no "flagged" state, and inventing one would put an order
    somewhere the two transition tables cannot reach — so it is ``status → the same status`` with
    the machine note the admin timeline localizes.
    """
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.pending)
    asset = await db_session.scalar(
        select(UploadedAsset).where(UploadedAsset.id.in_(virusscan.order_asset_ids(order)))
    )
    assert asset is not None
    before = order.status

    await _infect(db_session, storage, asset)
    await db_session.refresh(order, ["events"])

    flags = _flag_events(order)
    assert len(flags) == 1, "the order it reached carries the flag"
    assert flags[0].from_status is before and flags[0].to_status is before
    assert order.status is before, "flagging is not a transition"


@pytest.mark.db
async def test_an_upload_line_is_flagged_through_its_own_column(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The §9 half: an upload line names its artwork outright (T5) rather than inside a canvas."""
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.pending)
    asset = await _seed_asset(db_session, storage)
    item = order.items[0]
    item.design_id = None
    item.design_json = None
    item.uploaded_asset_id = asset.id
    await db_session.flush()

    await _infect(db_session, storage, asset)
    await db_session.refresh(order, ["events"])

    assert len(_flag_events(order)) == 1


@pytest.mark.db
async def test_a_settled_order_is_left_alone(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """A cancelled order is not waiting on a decision. The flag exists to stop work that has not
    happened yet, so what it has become is left as the record it is."""
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.pending)
    order.status = OrderStatus.cancelled
    await db_session.flush()
    asset = await db_session.scalar(
        select(UploadedAsset).where(UploadedAsset.id.in_(virusscan.order_asset_ids(order)))
    )
    assert asset is not None

    await _infect(db_session, storage, asset)
    await db_session.refresh(order, ["events"])

    assert _flag_events(order) == []


@pytest.mark.db
async def test_the_flag_is_written_once_however_often_the_scan_runs(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """A re-enqueued job must not stack a second identical row onto the timeline."""
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.pending)
    asset = await db_session.scalar(
        select(UploadedAsset).where(UploadedAsset.id.in_(virusscan.order_asset_ids(order)))
    )
    assert asset is not None

    await _infect(db_session, storage, asset)
    await _infect(db_session, storage, asset)
    await db_session.refresh(order, ["events"])

    assert len(_flag_events(order)) == 1


@pytest.mark.db
async def test_an_order_that_does_not_reference_the_file_is_not_flagged(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The walk is confirmed against `order_asset_ids`, not left at the SQL text match — a uuid
    that merely appears somewhere in a snapshot is not a reference to an image."""
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.pending)
    stranger = await _seed_asset(db_session, storage)
    order.items[0].design_json = {
        "canvas_json": {"objects": []},
        "method": "sublimation",
        "note": str(stranger.id),
    }
    await db_session.flush()

    await _infect(db_session, storage, stranger)
    await db_session.refresh(order, ["events"])

    assert _flag_events(order) == []


@pytest.mark.db
async def test_production_refuses_an_order_whose_artwork_is_unscanned(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """§9: "before the file is accessible to staff". Manufacturing artefacts *are* that access.

    The refusal carries ``virusscan.pending`` — a specific machine code the admin panel can render
    as a sentence, not a generic render failure and not a 500.
    """
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.pending)
    with pytest.raises(production.ArtworkNotScanned) as caught:
        await production.generate_for_order(db_session, order.id, storage=storage)
    assert caught.value.code == virusscan.VIRUS_SCAN_PENDING


@pytest.mark.db
async def test_production_refuses_an_order_whose_artwork_is_infected(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.infected)
    with pytest.raises(production.ArtworkInfected) as caught:
        await production.generate_for_order(db_session, order.id, storage=storage)
    assert caught.value.code == virusscan.VIRUS_SCAN_INFECTED


@pytest.mark.db
async def test_the_transition_to_production_is_refused_and_consumes_no_material(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The other staff door. Checked before the event is written, so a refused transition leaves
    no audit row claiming production began and no stock decremented (§11)."""
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.pending)
    events_before = len(order.events)

    with pytest.raises(admin_orders.ArtworkNotScanned) as caught:
        await admin_orders.transition_order(
            db_session, order, to_status=OrderStatus.in_production, actor="admin"
        )

    assert caught.value.code == virusscan.VIRUS_SCAN_PENDING
    assert order.status is OrderStatus.proof_approved, "the status did not move"
    assert len(order.events) == events_before, "no audit row claims production began"


@pytest.mark.db
async def test_a_clean_asset_opens_both_doors(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """The gate is a gate, not a wall: once the scan clears, nothing about it is visible.

    Asserted on the gate itself rather than through a full render, so this stays a test of the §9
    check and not a second copy of the production-pipeline suite.
    """
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.clean)
    await production.assert_artwork_scanned(db_session, order)
    await admin_orders.transition_order(
        db_session, order, to_status=OrderStatus.in_production, actor="admin"
    )
    assert order.status is OrderStatus.in_production


@pytest.mark.db
async def test_an_order_with_no_artwork_is_not_gated(
    db_session: AsyncSession, storage: LocalStorageBackend
) -> None:
    """Text-only stoles are most of the catalogue; the §9 gate must be invisible to them."""
    order = await _seed_order_with_image(db_session, storage, status=VirusScanStatus.pending)
    order.items[0].design_json = {"canvas_json": {"objects": []}, "method": "vinyl"}
    await production.assert_artwork_scanned(db_session, order)
