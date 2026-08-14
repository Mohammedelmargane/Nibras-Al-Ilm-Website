"""Health endpoint covering database, Redis and storage (SPEC §14).

Each dependency is probed in isolation; a failure is reported as ``{"status": "down"}``
with a short detail rather than raising, so the endpoint always returns a structured body.
The HTTP status is 200 when every dependency is up and 503 when any is down.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.core.storage import get_storage
from app.db.redis import get_redis
from app.db.session import engine

router = APIRouter(tags=["health"])

_UP = "up"
_DOWN = "down"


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


@router.get("/health")
async def health(response: Response) -> dict[str, Any]:
    dependencies = {
        "database": await _check_database(),
        "redis": await _check_redis(),
        "storage": _check_storage(),
    }
    healthy = all(dep["status"] == _UP for dep in dependencies.values())
    response.status_code = status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if healthy else "degraded", "dependencies": dependencies}
