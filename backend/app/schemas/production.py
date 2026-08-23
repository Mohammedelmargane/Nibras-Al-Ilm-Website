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
    """One stored artefact. ``storage_key`` stays server-side; the client gets the URL (§13.3)."""

    id: int
    kind: str
    color_hex: str | None = None
    file_url: str
    generated_at: datetime


class ProductionFileListOut(BaseModel):
    """An order's artefacts, plus the status of the most recent generation job."""

    order_number: str
    files: list[ProductionFileOut] = Field(default_factory=list)
    job_id: str | None = None
    job_status: str | None = None
