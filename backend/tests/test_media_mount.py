"""What the local storage mount serves, and what it must not (SPEC §13.5).

§13.5 is categorical: "Production files are never publicly reachable." The API serves the local
storage backend at ``/media`` so the configurator can fetch an uploaded bitmap (§5.7, the Phase-5
T10 deviation recorded in BUILD_STATE), and for a while that mount was the storage *root* — which
served ``production/{order_number}/…`` to anyone who could guess an order number. Order numbers are
sequential and printed on the customer's own confirmation, so that was not a guess.

The fix is structural rather than a check: only the prefixes on
:data:`app.core.storage.PUBLIC_STORAGE_PREFIXES` get a mount, so an unlisted prefix has no route at
all. These tests hold that shape — a rule that lives in one list is only worth as much as the test
that notices when something is added to it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.config import settings
from app.core.storage import PUBLIC_STORAGE_PREFIXES, is_public_key
from app.main import app
from httpx import ASGITransport, AsyncClient
from starlette.routing import Mount

# The prefixes every production artefact is written under (`services/production.generate_for_order`
# and `services/proof._render_and_store_proof` both key on `production/`).
PRODUCTION_PREFIX = "production"


def _mounted_paths() -> set[str]:
    return {route.path for route in app.routes if isinstance(route, Mount)}


def test_production_is_not_a_public_prefix() -> None:
    assert PRODUCTION_PREFIX not in PUBLIC_STORAGE_PREFIXES
    assert not is_public_key("production/NB-2026-0001/1/transfer.pdf")
    assert not is_public_key("production/NB-2026-0001/proof/proof.pdf")
    # A leading slash must not slip a key past the check.
    assert not is_public_key("/production/NB-2026-0001/1/transfer.pdf")


def test_every_public_prefix_is_mounted_and_the_root_is_not() -> None:
    """One mount per allowed prefix — never ``/media`` itself, which would serve everything."""
    mounted = _mounted_paths()
    assert "/media" not in mounted
    for prefix in PUBLIC_STORAGE_PREFIXES:
        assert f"/media/{prefix}" in mounted
    assert f"/media/{PRODUCTION_PREFIX}" not in mounted


async def test_a_production_artefact_is_not_reachable_under_media(tmp_path) -> None:
    """The end-to-end shape: the same file is served under a public prefix and not under
    ``production/``, with no credentials in either request."""
    root = Path(settings.storage_local_root)
    public = root / PUBLIC_STORAGE_PREFIXES[0] / "mount-probe.txt"
    private = root / PRODUCTION_PREFIX / "NB-2026-0001" / "1" / "mount-probe.txt"
    for path in (public, private):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"probe")

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            served = await client.get(f"/media/{PUBLIC_STORAGE_PREFIXES[0]}/mount-probe.txt")
            refused = await client.get(f"/media/{PRODUCTION_PREFIX}/NB-2026-0001/1/mount-probe.txt")

        assert served.status_code == 200
        assert served.content == b"probe"
        # Not 403 — there is no route, which is the point: nothing to get wrong later.
        assert refused.status_code == 404
    finally:
        public.unlink(missing_ok=True)
        private.unlink(missing_ok=True)


@pytest.mark.parametrize(
    "traversal",
    [
        "../production/NB-2026-0001/1/transfer.pdf",
        "..%2fproduction%2fNB-2026-0001%2f1%2ftransfer.pdf",
    ],
)
async def test_a_public_prefix_cannot_be_walked_up_into_production(traversal: str) -> None:
    """A per-prefix mount is only as good as its floor — StaticFiles must refuse to climb out."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(f"/media/{PUBLIC_STORAGE_PREFIXES[0]}/{traversal}")
    assert resp.status_code in (404, 400), resp.text
