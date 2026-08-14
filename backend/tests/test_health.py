"""The /health endpoint (SPEC §14).

Runs against the live app. Database and Redis may be unavailable in the test environment;
the endpoint must still return a structured per-dependency body and fail cleanly.
"""

from __future__ import annotations

from httpx import AsyncClient


async def test_health_reports_each_dependency(client: AsyncClient) -> None:
    resp = await client.get("/health")
    body = resp.json()

    assert set(body["dependencies"]) == {"database", "redis", "storage"}
    for dep in body["dependencies"].values():
        assert dep["status"] in {"up", "down"}

    # Local storage is always available in-process.
    assert body["dependencies"]["storage"]["status"] == "up"

    # Status code and summary agree: 200/ok iff every dependency is up, else 503/degraded.
    healthy = all(d["status"] == "up" for d in body["dependencies"].values())
    if healthy:
        assert resp.status_code == 200
        assert body["status"] == "ok"
    else:
        assert resp.status_code == 503
        assert body["status"] == "degraded"
