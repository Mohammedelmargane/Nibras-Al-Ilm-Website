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

The second half of §13.5 — *"signed, expiring URLs"* — arrives with phase-7 T9 as
:class:`app.main.SignedStaticFiles`, which gates **every** public mount. The cases below prove the
gate on a policy they set themselves, because the policy that ships is empty: T9 builds the
mechanism and **T10 decides which prefixes it guards**.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from app.core import storage
from app.core.config import settings
from app.core.storage import (
    PUBLIC_STORAGE_PREFIXES,
    SIGNED_STORAGE_PREFIXES,
    get_storage,
    is_public_key,
    signed_query,
)
from app.main import app
from httpx import ASGITransport, AsyncClient, Response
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


# --- The §13.5 signature gate (phase-7 T9) -----------------------------------------------------
#
# The mount checks a signature on every public prefix. What it *requires* one for is
# `SIGNED_STORAGE_PREFIXES`, which T10 fills — so these tests set the policy themselves rather than
# depending on which prefixes happen to be signed on the day.

SIGNED_PREFIX = PUBLIC_STORAGE_PREFIXES[0]


@contextmanager
def _probe(key: str) -> Iterator[None]:
    path = Path(settings.storage_local_root) / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"probe")
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


async def _get(url: str) -> Response:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(url)


def test_the_signed_prefix_policy_is_empty_so_this_commit_changes_no_url() -> None:
    """T9 builds the gate; **T10 decides what it guards** (`docs/phases/phase-7.md`). The day this
    fails is the day someone signed a prefix — and that is a read-layer change, because every URL
    here is persisted (`payment.receipt_url`, `asset.stored_url`) and read by the frontend."""
    assert SIGNED_STORAGE_PREFIXES == frozenset()


async def test_an_unsigned_request_to_a_signed_prefix_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(storage, "SIGNED_STORAGE_PREFIXES", frozenset({SIGNED_PREFIX}))
    key = f"{SIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        resp = await _get(f"/media/{key}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": {"code": storage.SIGNATURE_MISSING}}


async def test_a_valid_signature_serves_the_bytes(monkeypatch) -> None:
    monkeypatch.setattr(storage, "SIGNED_STORAGE_PREFIXES", frozenset({SIGNED_PREFIX}))
    key = f"{SIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        url = get_storage().url_for(key)
        assert "?" in url, "the policy should have signed this"
        resp = await _get(f"/media/{key}?{url.partition('?')[2]}")
    assert resp.status_code == 200
    assert resp.content == b"probe"


async def test_a_signature_past_its_expiry_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(storage, "SIGNED_STORAGE_PREFIXES", frozenset({SIGNED_PREFIX}))
    key = f"{SIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        resp = await _get(f"/media/{key}?{signed_query(key, int(time.time()) - 1)}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": {"code": storage.SIGNATURE_EXPIRED}}


async def test_a_signature_minted_for_another_key_is_refused(monkeypatch) -> None:
    """The key is inside the HMAC, so a link to one object authorises nothing about another."""
    monkeypatch.setattr(storage, "SIGNED_STORAGE_PREFIXES", frozenset({SIGNED_PREFIX}))
    mine = f"{SIGNED_PREFIX}/sig-probe.txt"
    theirs = f"{SIGNED_PREFIX}/sig-other.txt"
    with _probe(mine), _probe(theirs):
        query = signed_query(mine, int(time.time()) + 60)
        resp = await _get(f"/media/{theirs}?{query}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": {"code": storage.SIGNATURE_INVALID}}


async def test_a_tampered_signature_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(storage, "SIGNED_STORAGE_PREFIXES", frozenset({SIGNED_PREFIX}))
    key = f"{SIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        query = signed_query(key, int(time.time()) + 60)
        resp = await _get(f"/media/{key}?{query[:-1]}X")
    assert resp.status_code == 403
    assert resp.json() == {"detail": {"code": storage.SIGNATURE_INVALID}}


async def test_an_unsigned_prefix_still_serves_plainly_but_refuses_a_bad_signature() -> None:
    """Both halves of the no-op guarantee, on the policy as it actually ships: a plain request is
    served exactly as before, and a presented credential is never ignored."""
    key = f"{SIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        served = await _get(f"/media/{key}")
        refused = await _get(f"/media/{key}?exp=99999999999&sig=junk")
    assert served.status_code == 200
    assert served.content == b"probe"
    assert refused.status_code == 403
    assert refused.json() == {"detail": {"code": storage.SIGNATURE_INVALID}}
