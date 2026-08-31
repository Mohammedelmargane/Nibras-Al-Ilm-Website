"""Production-file routes — generate + download the manufacturing artefacts (SPEC §6, §8, §11).

The §6 endpoint ("enqueues generation, returns a job id"; files "downloadable from the admin order
view as a ZIP"), guarded at the router level by ``require_role(admin | production_staff)`` +
``require_csrf`` like every other admin surface.

**The §8 hard gate is enforced twice, deliberately.** Here, so staff get an immediate, specific
409 instead of a job that fails silently in the worker; and again inside
:func:`app.services.production.generate_for_order`, because approval can be revoked while the job
sits on the queue. The boundary check is a courtesy; the service check is the guarantee.

Orders are addressed by ``order_number`` — the human identifier the rest of the admin surface uses
(``/admin/orders/{order_number}``) and the one staff actually have in hand. §6 writes
``{order_id}``; this is the same resource under the admin router's established key.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_csrf, require_role
from app.core import queue
from app.core.storage import StorageBackend, get_storage
from app.db.session import get_session
from app.models.order import Order, OrderItem
from app.models.production import ProductionFile
from app.models.user import UserRole
from app.schemas.production import (
    ProductionFileListOut,
    ProductionFileOut,
    ProductionJobOut,
)
from app.services import production as service

router = APIRouter(
    prefix="/admin/orders",
    tags=["admin"],
    dependencies=[
        Depends(require_role(UserRole.admin, UserRole.production_staff)),
        Depends(require_csrf),
    ],
)

NO_FILES = "production.no_files"

_ERROR_STATUS: dict[type[service.ProductionError], int] = {
    service.OrderNotFound: status.HTTP_404_NOT_FOUND,
    service.ProofNotApproved: status.HTTP_409_CONFLICT,
    service.NoConfiguredItems: status.HTTP_422_UNPROCESSABLE_CONTENT,
    service.RenderFailed: status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def _http_error(exc: service.ProductionError) -> HTTPException:
    code = _ERROR_STATUS.get(type(exc), status.HTTP_400_BAD_REQUEST)
    return HTTPException(status_code=code, detail={"code": exc.code})


async def _load_or_404(db: AsyncSession, order_number: str) -> Order:
    order = await db.scalar(
        select(Order)
        .where(Order.order_number == order_number)
        .options(selectinload(Order.items).selectinload(OrderItem.production_files))
    )
    if order is None:
        raise _http_error(service.OrderNotFound())
    return order


def _member_name(row: ProductionFile, *, width: int) -> str:
    """The ZIP member path for one artefact (§7 item 6).

    The storage key keeps its flat ``production/{order}/{item}/{unit}/…`` namespace; §7's
    ``{index}_{name}`` shape is the **member path**, which is what the shop actually opens
    (phase-6 Q14). The human half of it is composed from ``unit_index``/``unit_label``, not parsed
    back out of the key: the index is zero-padded to the set's width so a directory listing sorts,
    and it is what keeps two graduates with the same name in two different folders.
    """
    base = row.storage_key.removeprefix("production/")
    if row.unit_index is None:
        return base
    head, _, filename = base.rpartition("/")
    item_head, _, _unit_segment = head.rpartition("/")
    folder = f"{row.unit_index:0{width}d}" + (f"_{row.unit_label}" if row.unit_label else "")
    return f"{item_head}/{folder}/{filename}"


def _folder_width(rows: list[ProductionFile]) -> int:
    """The zero-padding width: the widest ``unit_index`` in the order, or 1 when there are none."""
    highest = max((row.unit_index or 0 for row in rows), default=0)
    return len(str(max(highest, 1)))


class _ArchiveSink(io.RawIOBase):
    """A write-only sink the ZIP is built into, drained after every member.

    ``zipfile`` writes to any file-like object; a non-seekable one simply makes it emit data
    descriptors, which every extractor reads. Draining after each member is what keeps a 60-unit
    order's archive out of memory — the alternative is a ``BytesIO`` holding several hundred
    rendered PDFs at once.
    """

    def __init__(self) -> None:
        self._chunks: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:  # type: ignore[override]
        chunk = bytes(data)
        self._chunks.append(chunk)
        return len(chunk)

    def drain(self) -> bytes:
        data = b"".join(self._chunks)
        self._chunks.clear()
        return data


def _stream_archive(
    members: list[tuple[str, str]],
    storage: StorageBackend,
) -> Iterator[bytes]:
    """Yield the ZIP as it is built, one member at a time (``(member path, storage key)``)."""
    sink = _ArchiveSink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as archive:
        for member, storage_key in members:
            archive.writestr(member, storage.read(storage_key))
            if chunk := sink.drain():
                yield chunk
    if chunk := sink.drain():
        yield chunk


@router.post("/{order_number}/production-files", status_code=status.HTTP_202_ACCEPTED)
async def enqueue_generation(
    order_number: str,
    db: AsyncSession = Depends(get_session),
) -> ProductionJobOut:
    """Enqueue generation for an order (§6). **409 unless the proof is approved** (§8)."""
    order = await _load_or_404(db, order_number)
    if order.proof_approved_at is None:
        raise _http_error(service.ProofNotApproved())
    if not any(item.design_id is not None for item in order.items):
        raise _http_error(service.NoConfiguredItems())

    job = queue.enqueue(service.generate_production_files_job, str(order.id))
    return ProductionJobOut(
        order_number=order.order_number,
        job_id=job.id,
        status=job.get_status(refresh=False),
    )


@router.get("/{order_number}/production-files")
async def list_files(
    order_number: str,
    job_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_session),
) -> ProductionFileListOut:
    """List an order's stored artefacts, optionally with the status of a generation job.

    The client passes back the ``job_id`` it received from the POST; the server keeps no job
    bookkeeping of its own, so an id it has never seen simply reports ``None``.
    """
    order = await _load_or_404(db, order_number)
    rows = [file for item in order.items for file in item.production_files]
    rows.sort(key=lambda row: (row.order_item_id.hex, row.id))
    return ProductionFileListOut(
        order_number=order.order_number,
        files=[
            ProductionFileOut(
                id=row.id,
                kind=row.kind.value,
                color_hex=row.color_hex,
                file_url=row.file_url,
                generated_at=row.generated_at,
            )
            for row in rows
        ],
        job_id=job_id,
        job_status=queue.get_job_status(job_id) if job_id else None,
    )


@router.get("/{order_number}/production-files.zip")
async def download_zip(
    order_number: str,
    db: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    """Download every stored artefact for an order as one ZIP (§6, §11 one-click).

    **Streamed**, not assembled: a class order is one folder per graduate (§7 item 6), so this can
    be several hundred artefacts, and building the whole archive in memory before answering is
    where a 60-unit order stops fitting.
    """
    order = await _load_or_404(db, order_number)
    rows: list[ProductionFile] = [file for item in order.items for file in item.production_files]
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"code": NO_FILES})

    width = _folder_width(rows)
    # Sorted by **member** path, so the zero-padded unit folders list in graduate order.
    members = sorted((_member_name(row, width=width), row.storage_key) for row in rows)

    return StreamingResponse(
        _stream_archive(members, get_storage()),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{order.order_number}-production.zip"'
        },
    )
