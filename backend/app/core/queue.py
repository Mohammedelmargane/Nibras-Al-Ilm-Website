"""Redis-backed RQ job queue (SPEC §1, §14).

The background worker (`app/worker.py`) runs the work that must not block a request: notification
dispatch (§10, moved here in T3) and, from T10, the production-file renders. §1 names RQ over Redis
for exactly this.

**RQ is synchronous.** ``Queue``/``Worker``/``Job`` take a plain ``redis.Redis`` connection — not
the ``redis.asyncio`` client the request path/session store use (``app/db/redis.py``). So this
module owns its **own sync connection** from the same ``REDIS_URL`` broker. The connection is
injectable (like ``core/ratelimit.RateLimiter``) so tests drive it with ``fakeredis``.

``queue_is_async`` (settings) lets ``enqueue`` run a job **inline** in-process instead of handing it
to a worker — a dev/test escape hatch; production leaves it true and runs ``make dev-worker`` / the
systemd unit.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from redis import Redis
from rq import Queue
from rq.exceptions import NoSuchJobError
from rq.job import Job

from app.core.config import settings

if TYPE_CHECKING:
    from collections.abc import Callable


def get_queue_connection() -> Redis:
    """Return a **sync** Redis client for the RQ broker (``REDIS_URL``).

    Separate from the async request/session client (``app/db/redis.get_redis``): RQ is
    synchronous. Callers own the lifecycle; the worker holds one for its whole run.
    """
    return Redis.from_url(settings.redis_url)


def get_queue(*, connection: Redis | None = None) -> Queue:
    """Return the application RQ queue, honouring ``queue_is_async``.

    ``connection`` may be injected (tests pass a ``fakeredis`` client); otherwise a fresh sync
    connection is opened.
    """
    conn = connection if connection is not None else get_queue_connection()
    return Queue(
        settings.queue_name,
        connection=conn,
        is_async=settings.queue_is_async,
        default_timeout=settings.queue_default_timeout,
    )


def enqueue(
    func: Callable[..., object],
    *args: object,
    connection: Redis | None = None,
    **kwargs: object,
) -> Job:
    """Enqueue ``func(*args, **kwargs)`` on the application queue and return its RQ ``Job``.

    ``func`` must be importable by the worker (a module-level function). With ``queue_is_async``
    false the job runs inline and the returned job is already finished.
    """
    return get_queue(connection=connection).enqueue(func, *args, **kwargs)


def get_job_status(job_id: str, *, connection: Redis | None = None) -> str | None:
    """Return the RQ status of ``job_id`` (``queued``/``started``/``finished``/``failed``/…), or
    ``None`` if no such job exists (expired or never enqueued)."""
    conn = connection if connection is not None else get_queue_connection()
    try:
        return Job.fetch(job_id, connection=conn).get_status()
    except NoSuchJobError:
        return None
