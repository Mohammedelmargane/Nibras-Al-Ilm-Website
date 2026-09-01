"""Production-file wire contract (SPEC §6, §11).

The staff surface over the rendered manufacturing artefacts: what generation returns (a queued job
id, per §6's "enqueues generation, returns a job id"), and what the admin order view lists before
downloading the ZIP. Every string here is a machine value the client localizes (Rule 5) — the file
kinds are the ``ProductionFileKind`` enum, not prose.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ProductionJobOut(BaseModel):
    """The queued generation job (§6 — the endpoint returns a job id, the worker does the work)."""

    order_number: str
    job_id: str | None = None
    # None when the queue has forgotten the job (RQ expires finished jobs) — not an error.
    status: str | None = None


class ProductionFileOut(BaseModel):
    """One stored artefact — described, never addressed.

    Carries no URL at all. §13.5 puts production files out of public reach, so the bytes come from
    ``GET /admin/orders/{order_number}/production-files/{id}`` behind the admin role check, and the
    ``id`` is the whole handle. ``storage_key`` and ``file_url`` both stay server-side: the first
    was always internal (§13.3), and the second is the storage address, which is exactly what must
    not be handed to a browser.
    """

    id: int
    kind: str
    color_hex: str | None = None
    generated_at: datetime


class ProductionFileListOut(BaseModel):
    """An order's artefacts, plus the status of the most recent generation job."""

    order_number: str
    files: list[ProductionFileOut] = Field(default_factory=list)
    job_id: str | None = None
    job_status: str | None = None
