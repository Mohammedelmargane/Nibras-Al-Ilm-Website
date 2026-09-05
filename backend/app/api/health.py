"""Health endpoint covering database, Redis and storage (SPEC §14).

Each dependency is probed in isolation; a failure is reported as ``{"status": "down"}``
with a short detail rather than raising, so the endpoint always returns a structured body.

Dependencies are classified by criticality (see docs/CONVENTIONS.md):

* **critical** — the app cannot serve requests without it. Database.
* **non-critical** — a degraded-but-serving concern. Redis, storage, the virus scanner.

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
from sqlalchemy import text

from app.core.config import settings
from app.core.storage import get_storage
from app.db.redis import get_redis
from app.db.session import engine
from app.services.virusscan import get_virus_scanner

router = APIRouter(tags=["health"])

_UP = "up"
_DOWN = "down"

# Which dependencies are critical to serving requests. Database only; Redis and storage
# are non-critical (the app degrades but keeps serving without them).
_CRITICAL: dict[str, bool] = {
    "database": True,
    "redis": False,
    "storage": False,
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
