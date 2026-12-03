"""Health endpoint covering database, Redis, storage and the job queue (SPEC §14).

Each dependency is probed in isolation; a failure is reported as ``{"status": "down"}``
with a short detail rather than raising, so the endpoint always returns a structured body.

Dependencies are classified by criticality (see docs/CONVENTIONS.md):

* **critical** — the app cannot serve requests without it. Database.
* **non-critical** — a degraded-but-serving concern. Redis, storage, the job queue, the virus
  scanner.

Two probes are **conditional**, reported only when the deployment actually has that dependency —
listing a dependency that does not exist as "up" would say the opposite of what is true, and listing
it as "down" would make every dev machine permanently degraded.

The ``queue`` probe is reported **only when jobs are handed to a worker** (``QUEUE_IS_ASYNC``).
It exists because §14 names database, Redis and storage while the platform grew a fourth dependency
that fails *silently*: with the RQ worker dead, §10 notifications and §6 production renders are
accepted, queued, and never run — the customer is told nothing and the shop sees orders that simply
stop advancing. Redis being up says the broker is reachable, not that anything is listening, so the
probe counts **live workers** — see :func:`_check_queue` for why "registered" is the wrong measure
and what it cost. With ``QUEUE_IS_ASYNC`` false, `core.queue.enqueue` runs the job inline
in-process and there is no worker to be down, so the key is absent (phase-7 D32). It is
non-critical because requests are still served: work defers, it does not fail.

The ``virus_scan`` probe is reported **only when a scanner is configured** (``VIRUS_SCAN_ENABLED``).
A deployment that deliberately runs without ClamAV has no such dependency, and listing it as "up"
would say the opposite of what is true; listing it as "down" would make every dev machine
permanently degraded. It is non-critical because uploads still succeed when clamd is unreachable —
they stay ``pending``, and the §9 gate refuses them downstream (fail closed, phase-7 D15).

The overall status and HTTP code follow from that:

* any critical dependency down  → ``"unhealthy"``, HTTP 503
* only non-critical down         → ``"degraded"``,  HTTP 200
* all up                         → ``"healthy"``,   HTTP 200
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response, status
from rq import Worker
from sqlalchemy import text

from app.core import queue as queue_module
from app.core.config import settings
from app.core.storage import get_storage
from app.db.redis import get_redis
from app.db.session import engine
from app.services.virusscan import get_virus_scanner

router = APIRouter(tags=["health"])

_UP = "up"
_DOWN = "down"

# Which dependencies are critical to serving requests. Database only; the rest are non-critical
# (the app degrades but keeps serving without them). A new dependency is classified HERE and in
# CONVENTIONS §3 — non-critical by default, unless the app genuinely cannot serve requests
# without it.
_CRITICAL: dict[str, bool] = {
    "database": True,
    "redis": False,
    "storage": False,
    "queue": False,
    "virus_scan": False,
}


async def _check_database() -> dict[str, Any]:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": _UP}
    except Exception as exc:  # noqa: BLE001 — a probe must report, not propagate
        return {"status": _DOWN, "detail": str(exc)}


async def _check_redis() -> dict[str, Any]:
    client = get_redis()
    try:
        await client.ping()
        return {"status": _UP}
    except Exception as exc:  # noqa: BLE001 — a probe must report, not propagate
        return {"status": _DOWN, "detail": str(exc)}
    finally:
        await client.aclose()


def _check_storage() -> dict[str, Any]:
    try:
        return {"status": _UP if get_storage().health_check() else _DOWN}
    except Exception as exc:  # noqa: BLE001 — a probe must report, not propagate
        return {"status": _DOWN, "detail": str(exc)}


def _check_queue() -> dict[str, Any]:
    """Probe the RQ queue: is anything *listening*, and how much is waiting?

    Synchronous, like ``_check_storage`` — RQ takes a plain ``redis.Redis`` connection, and the two
    round-trips are to the same broker ``_check_redis`` has already pinged.

    ``workers`` is the answer to the question that matters; ``queued`` is context for it. A depth of
    zero with no workers is a quiet Sunday, and a depth of forty with no workers is the shop's press
    day stalled — reporting both is what lets an operator tell those apart at a glance.

    **Counted with ``Worker.all``, deliberately not ``Worker.count``.** RQ registers a worker by
    adding its key to ``rq:workers:<queue>`` and writing a hash that expires on a heartbeat TTL. A
    worker killed without a clean shutdown leaves the **set member behind** while its hash expires,
    and ``Worker.count`` counts set members — so it reports a dead worker as a live one, which is
    precisely the failure this probe exists to catch, reported as healthy. Found live at T19 against
    a dev Redis holding two such corpses: ``Worker.count`` said 2, ``Worker.all`` said 0, and
    nothing was listening. ``Worker.all`` can only build a worker from a hash that still exists, so
    it answers the question actually being asked. The cost is one HGETALL per registered worker.
    """
    connection = None
    try:
        # Called through the module, not a `from ... import` binding: the RQ broker is swapped for
        # an in-memory fake by patching `core.queue.get_queue_connection` (tests/conftest.py), and a
        # name bound at import time would step around that and reach for a live Redis.
        connection = queue_module.get_queue_connection()
        queue = queue_module.get_queue(connection=connection)
        workers = len(Worker.all(connection=connection, queue=queue))
        return {
            "status": _UP if workers > 0 else _DOWN,
            "workers": workers,
            "queued": queue.count,
        }
    except Exception as exc:  # noqa: BLE001 — a probe must report, not propagate
        return {"status": _DOWN, "detail": str(exc)}
    finally:
        if connection is not None:
            connection.close()


def _check_virus_scan() -> dict[str, Any]:
    try:
        return {"status": _UP if get_virus_scanner().ping() else _DOWN}
    except Exception as exc:  # noqa: BLE001 — a probe must report, not propagate
        return {"status": _DOWN, "detail": str(exc)}


@router.get("/health")
async def health(response: Response) -> dict[str, Any]:
    checks = {
        "database": await _check_database(),
        "redis": await _check_redis(),
        "storage": _check_storage(),
    }
    if settings.queue_is_async:
        checks["queue"] = _check_queue()
    if settings.virus_scan_enabled:
        checks["virus_scan"] = _check_virus_scan()
    dependencies = {
        name: {**result, "critical": _CRITICAL[name]} for name, result in checks.items()
    }

    critical_down = any(dep["status"] == _DOWN and dep["critical"] for dep in dependencies.values())
    any_down = any(dep["status"] == _DOWN for dep in dependencies.values())

    if critical_down:
        overall, code = "unhealthy", status.HTTP_503_SERVICE_UNAVAILABLE
    elif any_down:
        overall, code = "degraded", status.HTTP_200_OK
    else:
        overall, code = "healthy", status.HTTP_200_OK

    response.status_code = code
    return {"status": overall, "dependencies": dependencies}
