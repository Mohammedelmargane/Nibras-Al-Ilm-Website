"""The /health endpoint and its criticality model (SPEC §14).

Runs against the live app over the ASGI transport, with the per-dependency checks patched
so each overall state (healthy / degraded / unhealthy) is exercised deterministically,
independent of whether a real Postgres or Redis is reachable.

Criticality: database is critical; Redis and storage are non-critical.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient


def _patch_checks(
    monkeypatch: pytest.MonkeyPatch,
    *,
    db_up: bool,
    redis_up: bool,
    storage_up: bool,
) -> None:
    """Replace the three dependency probes with deterministic stubs."""

    async def _database() -> dict[str, object]:
        return {"status": "up"} if db_up else {"status": "down", "detail": "db unreachable"}

    async def _redis() -> dict[str, object]:
        return {"status": "up"} if redis_up else {"status": "down", "detail": "redis unreachable"}

    def _storage() -> dict[str, object]:
        return {"status": "up"} if storage_up else {"status": "down", "detail": "storage error"}

    monkeypatch.setattr("app.api.health._check_database", _database)
    monkeypatch.setattr("app.api.health._check_redis", _redis)
    monkeypatch.setattr("app.api.health._check_storage", _storage)


async def test_all_up_is_healthy_200(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_checks(monkeypatch, db_up=True, redis_up=True, storage_up=True)

    resp = await client.get("/health")
    body = resp.json()

    assert resp.status_code == 200
    assert body["status"] == "healthy"
    # Criticality is reported per dependency: database critical, the rest not.
    assert body["dependencies"]["database"]["critical"] is True
    assert body["dependencies"]["redis"]["critical"] is False
    assert body["dependencies"]["storage"]["critical"] is False


async def test_critical_down_is_unhealthy_503(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Database (critical) down, everything else up.
    _patch_checks(monkeypatch, db_up=False, redis_up=True, storage_up=True)

    resp = await client.get("/health")
    body = resp.json()

    assert resp.status_code == 503
    assert body["status"] == "unhealthy"
    assert body["dependencies"]["database"]["status"] == "down"


async def test_noncritical_down_is_degraded_200(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Redis (non-critical) down, database and storage up.
    _patch_checks(monkeypatch, db_up=True, redis_up=False, storage_up=True)

    resp = await client.get("/health")
    body = resp.json()

    assert resp.status_code == 200
    assert body["status"] == "degraded"
    assert body["dependencies"]["redis"]["status"] == "down"


async def test_noncritical_storage_down_is_degraded_200(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Storage (non-critical) down alone also degrades rather than failing.
    _patch_checks(monkeypatch, db_up=True, redis_up=True, storage_up=False)

    resp = await client.get("/health")
    body = resp.json()

    assert resp.status_code == 200
    assert body["status"] == "degraded"


async def test_critical_wins_over_noncritical(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A critical outage dominates: unhealthy even when non-criticals are also down.
    _patch_checks(monkeypatch, db_up=False, redis_up=False, storage_up=False)

    resp = await client.get("/health")
    body = resp.json()

    assert resp.status_code == 503
    assert body["status"] == "unhealthy"
