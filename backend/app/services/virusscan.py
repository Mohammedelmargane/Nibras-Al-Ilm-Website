"""§9 virus scanning — the interface, ClamAV, and the staff-access gate (SPEC §9, §13.5, §13.6).

§9's last line is *"Run a virus scan (ClamAV) before the file is accessible to staff."* Since
Phase 5 the ``uploaded_asset.virus_scan_status`` column has existed and has only ever held
``pending``, because nothing scanned and nothing checked. This module is both halves.

**The interface first, the daemon second** — the shape ``services/payments`` and
``services/notifications`` already set. :class:`VirusScanner` is an ABC with two concrete
implementations selected by config, so the scanner is swappable (a hosted scanning API, a different
engine) without a line of order logic moving. Scanners are **web-agnostic**: they take bytes and
return a :class:`ScanResult`, and they never raise for a scan that simply could not run.

**Scanning runs in the RQ worker, never inline on the request** (phase-7 T4). A 50 MB PDF through a
signature database is not a thing to do while a customer waits, and §9 does not ask for it: the
upload is accepted, the row is recorded ``pending``, and :func:`scan_asset_job` advances it.

**Fail closed** (phase-7 Q7 / D15). ``NullScanner`` — what a box with no ClamAV configured gets —
does **not** mark files clean. It reports an error, the status stays ``pending``, and the gate below
stays shut. A misconfigured production deployment therefore serves *nothing* rather than serving
unscanned bytes, which is the only safe direction for a default to point. The cost is real and is
stated in ``.env.example`` and ``SETUP.md``: with no scanner, no order carrying a customer image
can reach production.

**Only staff access is gated, never checkout** (phase-7 Q6 / D14). §9's words are "accessible to
*staff*". A customer checks out while their file is still ``pending``; what is refused is the
manufacturing render and the ``in_production`` transition — the two places today where those bytes
reach the shop floor. Blocking checkout on an asynchronous scan would turn a slow scanner into a
lost sale. The **customer's proof is deliberately not gated** either: it is rendered from the
customer's own file and sent to the customer, so refusing it would be "block checkout" wearing a
different hat. The one thing the customer path *does* refuse is an asset already found **infected**
(:func:`assert_not_infected`, T5): that is not waiting for an answer, it is the answer, and the
object is quarantined — an order placed against it could never be manufactured.

**Infection quarantines rather than deletes** (phase-7 D16). ``assets/`` is a *public* storage
prefix (``core/storage.PUBLIC_STORAGE_PREFIXES``) — the browser fetches it directly to draw the
bitmap — so leaving an infected object where it landed leaves it fetchable by URL. It is moved to
``quarantine/``, which is not in that list and is not mounted, and the row keeps pointing at it so
an operator can still see what was uploaded.

**No new dependency** (consistent with D11). clamd's INSTREAM protocol is a length-prefixed byte
stream over a unix socket; :class:`ClamdScanner` speaks it with the standard library.
"""

from __future__ import annotations

import asyncio
import enum
import socket
import struct
import uuid
from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from redis import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import queue
from app.core.config import settings
from app.core.fabric import asset_id, is_image
from app.core.logging import get_logger
from app.core.storage import StorageBackend, get_storage
from app.models.asset import UploadedAsset, VirusScanStatus

if TYPE_CHECKING:
    from rq.job import Job

    from app.models.order import Order

_logger = get_logger(__name__)

# --- Error codes (machine keys the client localizes; no user-facing literals, §13.1) ----------

# The asset has not cleared the scan yet — including the "no scanner configured" case, which is
# indistinguishable from "not scanned yet" on purpose (fail closed).
VIRUS_SCAN_PENDING = "virusscan.pending"
# The scan found something. Terminal: the object is in quarantine and the order cannot proceed.
VIRUS_SCAN_INFECTED = "virusscan.infected"

# --- Storage --------------------------------------------------------------------------------

# Where an infected object is moved to. Deliberately **absent** from
# ``core.storage.PUBLIC_STORAGE_PREFIXES``, so ``app.main`` does not mount it and no browser can
# reach it — the same reasoning that keeps ``production`` and ``artwork`` off that list.
QUARANTINE_PREFIX = "quarantine"

# --- Machine reasons recorded on an error outcome (never user-facing copy) ---------------------

REASON_DISABLED = "scanner_disabled"
REASON_UNREACHABLE = "scanner_unreachable"
REASON_TIMEOUT = "scanner_timeout"
REASON_SIZE_LIMIT = "stream_size_limit_exceeded"
REASON_PROTOCOL = "scanner_protocol_error"


class ScanOutcome(enum.StrEnum):
    """What the **scanner** said, which is not the same vocabulary as the column.

    ``UploadedAsset.virus_scan_status`` has three members (``pending``/``clean``/``infected``) and
    is a statement about the *asset*. This is a statement about one *attempt*, so it has a third
    case the column deliberately does not: ``error`` means the attempt did not happen, and the
    asset stays exactly as it was.
    """

    clean = "clean"
    infected = "infected"
    error = "error"


@dataclass(frozen=True, slots=True)
class ScanResult:
    """One scan attempt's answer.

    ``signature`` carries the engine's name for what it found (``Eicar-Test-Signature``), which is
    an operator-facing fact and never customer copy. ``detail`` is a machine reason on an error.

    ``retryable`` separates *"the scanner was busy"* from *"there is no scanner"*. Both leave the
    status ``pending``, but only the first is worth queueing again — a deliberately disabled
    scanner that raised on every upload would fill the failed-job registry with noise that says
    nothing an operator does not already know.
    """

    outcome: ScanOutcome
    signature: str | None = None
    detail: str = ""
    retryable: bool = True


class VirusScanner(ABC):
    """Interface every scanner implements (§9).

    Mirrors ``PaymentProvider`` and ``NotificationChannel``: an ABC, concrete implementations, and a
    selector, so the engine is swappable without a line of order logic moving.

    **Synchronous**, unlike the notification channels: scanning runs inside the RQ job, RQ is
    synchronous, and the work is a socket round-trip rather than anything that wants an event loop.
    """

    #: Identifies the implementation in logs and in the ``/health`` probe.
    name: str

    @abstractmethod
    def scan(self, data: bytes) -> ScanResult:
        """Scan ``data``. **Never raises** for a scan that could not run — that is
        :attr:`ScanOutcome.error`, so the caller has one thing to reason about."""

    @abstractmethod
    def ping(self) -> bool:
        """Whether the scanner is reachable right now. Backs the ``/health`` probe."""


class NullScanner(VirusScanner):
    """The scanner a deployment with no ClamAV configured gets — and it does **not** pass files.

    Every call reports a non-retryable error, so the status stays ``pending`` and the gate stays
    shut. This is the whole of Q7's answer: a production box whose ``VIRUS_SCAN_ENABLED`` was never
    set fails **closed**. A ``NullScanner`` that returned ``clean`` would make the same
    misconfiguration serve unscanned bytes with no signal that anything was wrong.
    """

    name = "null"

    def scan(self, data: bytes) -> ScanResult:
        return ScanResult(outcome=ScanOutcome.error, detail=REASON_DISABLED, retryable=False)

    def ping(self) -> bool:
        return False


class ClamdScanner(VirusScanner):
    """ClamAV over its unix socket, speaking clamd's INSTREAM protocol directly (§9).

    The protocol, in full: send ``zINSTREAM\\0``; then, for each chunk, a 4-byte big-endian length
    followed by that many bytes; then a zero length to end the stream. clamd replies with one
    null-terminated line — ``stream: OK``, ``stream: <signature> FOUND``, or something ending
    ``ERROR``. ``zPING\\0`` answers ``PONG``.

    Implemented on the standard library rather than a pip client (D11's no-new-dependency posture):
    it is a length-prefixed byte stream, the whole of it is below, and a scanner client is not a
    thing to take an install-and-maintain obligation for on a no-container VPS.

    **The size limit is a real operational edge, not a theoretical one.** clamd's default
    ``StreamMaxLength`` is 25 MB and §9's upload cap is 50 MB, so a large-but-legitimate print file
    gets ``INSTREAM size limit exceeded`` unless the deployment raises it. That answer is reported
    as its own non-retryable reason rather than as a generic failure, because retrying it forever
    would never succeed and would hide the one-line fix (``deploy/clamav.md``).
    """

    name = "clamd"

    def __init__(
        self,
        socket_path: str | None = None,
        *,
        timeout: float | None = None,
        chunk_bytes: int | None = None,
    ) -> None:
        self._socket_path = socket_path or settings.virus_scan_socket
        self._timeout = timeout if timeout is not None else settings.virus_scan_timeout_seconds
        self._chunk_bytes = chunk_bytes or settings.virus_scan_chunk_bytes

    def _connect(self) -> socket.socket:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self._timeout)
        sock.connect(self._socket_path)
        return sock

    @staticmethod
    def _read_reply(sock: socket.socket) -> str:
        """Read clamd's null-terminated reply line."""
        buffer = bytearray()
        while b"\0" not in buffer:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buffer.extend(chunk)
        return buffer.split(b"\0", 1)[0].decode("utf-8", "replace").strip()

    def ping(self) -> bool:
        try:
            with self._connect() as sock:
                sock.sendall(b"zPING\0")
                return self._read_reply(sock) == "PONG"
        except OSError:
            return False

    def scan(self, data: bytes) -> ScanResult:
        try:
            with self._connect() as sock:
                sock.sendall(b"zINSTREAM\0")
                for start in range(0, len(data), self._chunk_bytes):
                    chunk = data[start : start + self._chunk_bytes]
                    sock.sendall(struct.pack("!I", len(chunk)) + chunk)
                sock.sendall(struct.pack("!I", 0))
                reply = self._read_reply(sock)
        except TimeoutError:
            return ScanResult(outcome=ScanOutcome.error, detail=REASON_TIMEOUT)
        except OSError as exc:
            _logger.warning("virusscan.unreachable", socket=self._socket_path, error=str(exc))
            return ScanResult(outcome=ScanOutcome.error, detail=REASON_UNREACHABLE)
        return _interpret(reply)


def _interpret(reply: str) -> ScanResult:
    """Turn one clamd reply line into a :class:`ScanResult`.

    Split out from the socket work so every branch of the protocol is testable without a daemon,
    the way ``preflight.run_checks`` is testable without a PDF.
    """
    if reply.endswith("OK"):
        return ScanResult(outcome=ScanOutcome.clean)
    if reply.endswith("FOUND"):
        # `stream: Eicar-Test-Signature FOUND` -> `Eicar-Test-Signature`
        body = reply.rsplit(" ", 1)[0]
        signature = body.split(":", 1)[1].strip() if ":" in body else body.strip()
        return ScanResult(outcome=ScanOutcome.infected, signature=signature or None)
    if "size limit exceeded" in reply.lower():
        # Retrying cannot help: the file is bigger than clamd will accept, forever, until
        # `StreamMaxLength` is raised (deploy/clamav.md).
        return ScanResult(outcome=ScanOutcome.error, detail=REASON_SIZE_LIMIT, retryable=False)
    return ScanResult(outcome=ScanOutcome.error, detail=REASON_PROTOCOL)


def get_virus_scanner() -> VirusScanner:
    """Return the configured scanner (§9, Rule 4 — the choice is config, never a code branch).

    ``NullScanner`` when ``VIRUS_SCAN_ENABLED`` is off, which leaves every asset ``pending``.
    """
    return ClamdScanner() if settings.virus_scan_enabled else NullScanner()


# --- Persistence + quarantine -----------------------------------------------------------------


def _quarantine_key(asset: UploadedAsset) -> str:
    """Where an infected object goes. Keeps the original suffix so an operator opening the
    quarantine directory can still tell a PDF from a TIFF."""
    suffix = PurePosixPath(asset.storage_key).suffix
    return f"{QUARANTINE_PREFIX}/{asset.id.hex}{suffix}"


async def record_scan(
    db: AsyncSession,
    asset: UploadedAsset,
    result: ScanResult,
    *,
    storage: StorageBackend,
) -> UploadedAsset:
    """Apply one scan result to ``asset`` — the only writer of ``virus_scan_status``.

    ``clean`` advances the column. ``infected`` **moves the object out of the public prefix**
    before the column is touched, so the row never says "infected" while the bytes are still
    reachable. ``error`` writes nothing at all: the asset stays ``pending``, which is the state the
    gate refuses on, so a scanner that could not answer is treated exactly like a scan that has not
    happened yet.
    """
    if result.outcome is ScanOutcome.clean:
        asset.virus_scan_status = VirusScanStatus.clean
        _logger.info("virusscan.clean", asset_id=str(asset.id))
        return asset

    if result.outcome is ScanOutcome.infected:
        key = _quarantine_key(asset)
        try:
            storage.save(key, storage.read(asset.storage_key))
            storage.delete(asset.storage_key)
        except OSError as exc:
            # The bytes could not be moved. Mark the asset infected anyway — the gate must close
            # whatever storage did — and shout, because an infected object may still be sitting
            # under a public prefix and that is an operator's problem to finish by hand.
            _logger.error(
                "virusscan.quarantine_failed",
                asset_id=str(asset.id),
                storage_key=asset.storage_key,
                error=str(exc),
            )
        else:
            asset.storage_key = key
            asset.stored_url = storage.url_for(key)
        asset.virus_scan_status = VirusScanStatus.infected
        _logger.error("virusscan.infected", asset_id=str(asset.id), signature=result.signature)
        return asset

    _logger.warning(
        "virusscan.error",
        asset_id=str(asset.id),
        reason=result.detail,
        retryable=result.retryable,
    )
    return asset


class ScanUnavailable(Exception):
    """A scan attempt failed in a way worth queueing again (§9).

    Raised by :func:`scan_asset_job` **after** the outcome is recorded, so RQ's retry policy re-runs
    the job and the failed-job registry shows it. A deliberately disabled scanner does not raise —
    see :attr:`ScanResult.retryable`.
    """


def scan_asset_job(asset_id_str: str) -> dict[str, object]:
    """RQ job: scan one stored asset and record the outcome (§9).

    Sync and importable by the worker, and — like
    :func:`~app.services.production.generate_production_files_job` and unlike the notification
    job — it **touches the database**, so it opens its own session (the worker has no request
    scope) and commits. It is enqueued by the upload routes *after* their commit, so the row it
    loads is always there.
    """
    from app.db.session import SessionLocal

    async def _run() -> dict[str, object]:
        async with SessionLocal() as session:
            asset = await session.get(UploadedAsset, uuid.UUID(asset_id_str))
            if asset is None:
                # The customer deleted it, or the sweep (T11) reclaimed it. Nothing to scan and
                # nothing wrong: report it rather than failing the job.
                return {"asset_id": asset_id_str, "outcome": "missing"}
            storage = get_storage()
            scanner = get_virus_scanner()
            try:
                data = storage.read(asset.storage_key)
            except OSError as exc:
                raise ScanUnavailable(f"asset {asset_id_str} bytes are unreadable: {exc}") from exc
            result = scanner.scan(data)
            await record_scan(session, asset, result, storage=storage)
            await session.commit()
            return {
                "asset_id": asset_id_str,
                "scanner": scanner.name,
                "outcome": result.outcome.value,
                "signature": result.signature,
                "detail": result.detail,
                "retryable": result.retryable,
            }

    outcome = asyncio.run(_run())
    if outcome.get("outcome") == ScanOutcome.error.value and outcome.get("retryable"):
        raise ScanUnavailable(f"asset {asset_id_str}: {outcome.get('detail')}")
    return outcome


def enqueue_scan(asset_ref: uuid.UUID | str, *, connection: Redis | None = None) -> Job:
    """Enqueue the §9 scan for one asset and return its RQ ``Job``.

    Called from the upload routes **after** the request's commit, never from the service: the job
    opens its own session and cannot see an uncommitted row. ``app/api/admin/production.py`` places
    the render job from the router for the same reason.
    """
    return queue.enqueue(scan_asset_job, str(asset_ref), connection=connection)


# --- The gate (§9: "before the file is accessible to staff") -----------------------------------


class VirusScanGateError(Exception):
    """Base class for a refusal by the §9 staff-access gate; ``code`` is the machine key (§13.1)."""

    code = VIRUS_SCAN_PENDING

    def __init__(self, detail: str = "") -> None:
        super().__init__(detail or self.code)


class AssetNotScanned(VirusScanGateError):
    """An asset has not cleared the scan — including "there is no scanner" (fail closed)."""

    code = VIRUS_SCAN_PENDING


class AssetInfected(VirusScanGateError):
    """An asset was found infected. Terminal: the object is quarantined, the order stops here."""

    code = VIRUS_SCAN_INFECTED


def asset_ids_in(canvas_json: object) -> set[uuid.UUID]:
    """The ``UploadedAsset`` ids one Fabric canvas references (§5.7).

    The single parser for that question — ``services/production._images_in`` calls it — read
    through :func:`~app.core.fabric.asset_id`, so the client-supplied ``src`` is ignored here as
    everywhere else.
    """
    objects = canvas_json.get("objects") if isinstance(canvas_json, dict) else None
    if not isinstance(objects, list):
        return set()
    ids = {asset_id(obj) for obj in objects if isinstance(obj, dict) and is_image(obj)}
    return {reference for reference in ids if reference is not None}


def order_asset_ids(order: Order) -> set[uuid.UUID]:
    """Every ``UploadedAsset`` an order's **frozen** items reference — master and §7 units.

    Read tolerantly on purpose: this is a *gate*, and a snapshot too malformed to walk is not a
    thing to pass by raising a virus-scan error. A genuinely broken snapshot still fails, loudly and
    with the right message, in ``services/production`` where that is the actual subject.

    Since T5 an §9 upload line names its artwork on ``OrderItem.uploaded_asset_id``, which is the
    second source read here; nothing else about the gate changed.
    """
    found: set[uuid.UUID] = set()
    for item in order.items:
        if item.uploaded_asset_id is not None:
            found.add(item.uploaded_asset_id)
        design_json = item.design_json
        if not isinstance(design_json, dict):
            continue
        found |= asset_ids_in(design_json.get("canvas_json"))
        block = design_json.get("personalization")
        units = block.get("units") if isinstance(block, dict) else None
        for unit in units if isinstance(units, list) else []:
            if isinstance(unit, dict):
                found |= asset_ids_in(unit.get("canvas_json"))
    return found


def assert_clean(assets: Iterable[UploadedAsset]) -> None:
    """Raise unless every asset has cleared the §9 scan.

    Infection is reported ahead of pending, because it is the answer an operator has to act on.
    This is the seam T7's admin artwork download uses; it is a plain function over rows so any
    surface that is about to hand bytes to staff can call it.
    """
    rows = list(assets)
    infected = [row for row in rows if row.virus_scan_status is VirusScanStatus.infected]
    if infected:
        raise AssetInfected(", ".join(str(row.id) for row in infected))
    unscanned = [row for row in rows if row.virus_scan_status is not VirusScanStatus.clean]
    if unscanned:
        raise AssetNotScanned(", ".join(str(row.id) for row in unscanned))


def assert_not_infected(assets: Iterable[UploadedAsset]) -> None:
    """Raise only if an asset is **known infected** — ``pending`` passes (D14).

    The narrow half of :func:`assert_clean`, and the only one a customer-facing path may use. §9's
    sentence is *"before the file is accessible to staff"*, so a scan that has not finished must not
    stand between a customer and their own order: blocking checkout on an asynchronous scan turns a
    slow scanner into a lost sale. What is refused here is the file a scanner has already answered
    for — its object is quarantined and the order could never be manufactured from it.

    The staff-side gate stays :func:`assert_clean`, which refuses ``pending`` too.
    """
    infected = [row for row in assets if row.virus_scan_status is VirusScanStatus.infected]
    if infected:
        raise AssetInfected(", ".join(str(row.id) for row in infected))


async def assert_order_assets_clean(db: AsyncSession, order: Order) -> None:
    """Raise unless every asset this order references has cleared the §9 scan.

    The gate behind ``in_production`` and behind the production render. An asset id the order
    references but the table no longer has is **not** a virus-scan failure — the render says that
    properly (``production._resolve_images``), and answering "unscanned" for a deleted row would be
    the wrong error at the wrong layer.
    """
    ids = order_asset_ids(order)
    if not ids:
        return
    rows = await db.execute(select(UploadedAsset).where(UploadedAsset.id.in_(ids)))
    assert_clean(rows.scalars().all())
