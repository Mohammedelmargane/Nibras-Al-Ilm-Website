"""The /health endpoint and its criticality model (SPEC §14).

Runs against the live app over the ASGI transport, with the per-dependency checks patched
so each overall state (healthy / degraded / unhealthy) is exercised deterministically,
independent of whether a real Postgres or Redis is reachable.

Criticality: database is critical; Redis, storage and the job queue are non-critical.

The default here is ``QUEUE_IS_ASYNC`` **false**, which is what the test settings run — so the
queue key is absent unless a test asks for it. That is the point of the gate, and the two tests at
the bottom exercise both sides of it (phase-7 T19/D32).
"""

from __future__ import annotations

import fakeredis
import pytest
from app.core.config import settings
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
    monkeypatch.setattr(settings, "queue_is_async", False)


def _patch_queue(monkeypatch: pytest.MonkeyPatch, *, workers: int) -> None:
    """Turn the queue probe on and fix how many workers it finds."""
    monkeypatch.setattr(settings, "queue_is_async", True)
    monkeypatch.setattr(
        "app.api.health._check_queue",
        lambda: {"status": "up" if workers else "down", "workers": workers, "queued": 0},
    )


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


# --------------------------------------------------------------------------------------
# The queue probe (phase-7 T19 / D32)
# --------------------------------------------------------------------------------------


async def test_queue_absent_when_jobs_run_inline(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With QUEUE_IS_ASYNC false there is no worker to be down, so there is no key.

    Reporting one would make every dev machine permanently degraded — the same reasoning that keeps
    `virus_scan` conditional.
    """
    _patch_checks(monkeypatch, db_up=True, redis_up=True, storage_up=True)

    body = (await client.get("/health")).json()

    assert "queue" not in body["dependencies"]
    assert body["status"] == "healthy"


async def test_dead_worker_degrades_but_keeps_serving(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The failure this probe exists for: the broker is up and nothing is listening.

    Notifications and production renders are accepted, queued and never run. Non-critical, because
    requests are still served — work defers, it does not fail.
    """
    _patch_checks(monkeypatch, db_up=True, redis_up=True, storage_up=True)
    _patch_queue(monkeypatch, workers=0)

    response = await client.get("/health")
    body = response.json()

    assert response.status_code == 200
    assert body["status"] == "degraded"
    assert body["dependencies"]["queue"]["status"] == "down"
    assert body["dependencies"]["queue"]["critical"] is False
    # Redis up while the queue is down is the whole distinction: a reachable broker is not a
    # listening worker.
    assert body["dependencies"]["redis"]["status"] == "up"


async def test_live_worker_is_healthy(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_checks(monkeypatch, db_up=True, redis_up=True, storage_up=True)
    _patch_queue(monkeypatch, workers=2)

    body = (await client.get("/health")).json()

    assert body["status"] == "healthy"
    assert body["dependencies"]["queue"]["workers"] == 2


async def test_a_dead_worker_left_in_the_registry_still_reads_as_down(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    rq_broker: fakeredis.FakeStrictRedis,
) -> None:
    """The probe must not count a corpse (phase-7 T19, found live).

    RQ registers a worker by adding its key to `rq:workers:<queue>` and writing a hash that expires
    on a heartbeat TTL. A worker killed without a clean shutdown leaves the **set member** behind
    while the hash expires — so `Worker.count`, which counts set members, reports a dead worker as
    a live one. That is the failure this probe exists to catch, reported as healthy.

    Reproduced exactly: a set member with no hash behind it.
    """
    _patch_checks(monkeypatch, db_up=True, redis_up=True, storage_up=True)
    monkeypatch.setattr(settings, "queue_is_async", True)
    rq_broker.sadd(f"rq:workers:{settings.queue_name}", "rq:worker:ghost")

    response = await client.get("/health")
    body = response.json()

    assert body["dependencies"]["queue"]["workers"] == 0
    assert body["dependencies"]["queue"]["status"] == "down"
    assert body["status"] == "degraded"
    assert response.status_code == 200
