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
:class:`app.main.SignedStaticFiles`, which gates **every** public mount, and **T10 decides what it
guards**: ``assets`` and ``receipts`` require a signature, the other three do not (D21). §13.6's
half — *"a separate domain or ``Content-Disposition: attachment``"* — lands in the same class and is
asserted here too, because the header is the whole of the protection and a header nothing checks is
a header that quietly stops being sent.

The cases below name their prefixes rather than indexing
:data:`~app.core.storage.PUBLIC_STORAGE_PREFIXES`, so that a prefix changing sides in the policy
table fails a named assertion instead of silently re-pointing an unrelated test.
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

# One of each side of the T10 policy, named rather than indexed. `assets` is §13.5's own noun —
# the customer's uploaded photographs; `products` is the catalogue content Q12 requires stay
# unsigned and cacheable.
SIGNED_PREFIX = "assets"
UNSIGNED_PREFIX = "products"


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
    public = root / UNSIGNED_PREFIX / "mount-probe.txt"
    private = root / PRODUCTION_PREFIX / "NB-2026-0001" / "1" / "mount-probe.txt"
    for path in (public, private):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"probe")

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            served = await client.get(f"/media/{UNSIGNED_PREFIX}/mount-probe.txt")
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
        resp = await client.get(f"/media/{UNSIGNED_PREFIX}/{traversal}")
    assert resp.status_code in (404, 400), resp.text


# --- The §13.5 signature gate + the §13.6 headers (phase-7 T9/T10) -----------------------------
#
# The mount checks a signature on every public prefix and requires one on the prefixes the policy
# table marks. These run against the policy **as it ships** — no monkeypatching — so they are a
# statement about the product rather than about the mechanism.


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


def test_the_shipped_policy_signs_uploads_and_receipts_and_nothing_else() -> None:
    """§13.5's noun is *uploaded assets*, and `receipts` is this table's one piece of customer PII.

    The three that stay open each have a reason a deadline would hurt (D21): a design thumbnail is
    generated rather than uploaded and is rendered on the §7 class link, which has no session at
    all; fonts are shop typefaces whose re-download on every page load is §14's budget; product
    images are catalogue content Q12 requires stay cacheable.
    """
    assert SIGNED_STORAGE_PREFIXES == frozenset({"assets", "receipts"})


async def test_an_unsigned_request_to_a_signed_prefix_is_refused() -> None:
    key = f"{SIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        resp = await _get(f"/media/{key}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": {"code": storage.SIGNATURE_MISSING}}


async def test_a_valid_signature_serves_the_bytes() -> None:
    key = f"{SIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        url = get_storage().url_for(key)
        assert "?" in url, "the policy should have signed this"
        resp = await _get(f"/media/{key}?{url.partition('?')[2]}")
    assert resp.status_code == 200
    assert resp.content == b"probe"


async def test_a_signature_past_its_expiry_is_refused() -> None:
    key = f"{SIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        resp = await _get(f"/media/{key}?{signed_query(key, int(time.time()) - 1)}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": {"code": storage.SIGNATURE_EXPIRED}}


async def test_a_signature_minted_for_another_key_is_refused() -> None:
    """The key is inside the HMAC, so a link to one object authorises nothing about another."""
    mine = f"{SIGNED_PREFIX}/sig-probe.txt"
    theirs = f"{SIGNED_PREFIX}/sig-other.txt"
    with _probe(mine), _probe(theirs):
        query = signed_query(mine, int(time.time()) + 60)
        resp = await _get(f"/media/{theirs}?{query}")
    assert resp.status_code == 403
    assert resp.json() == {"detail": {"code": storage.SIGNATURE_INVALID}}


async def test_a_tampered_signature_is_refused() -> None:
    key = f"{SIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        query = signed_query(key, int(time.time()) + 60)
        resp = await _get(f"/media/{key}?{query[:-1]}X")
    assert resp.status_code == 403
    assert resp.json() == {"detail": {"code": storage.SIGNATURE_INVALID}}


async def test_an_unsigned_prefix_still_serves_plainly_but_refuses_a_bad_signature() -> None:
    """The unsigned half of the table: a plain request is served, and a presented credential is
    still never *ignored* — a stale `?sig=` on a product image is a 403, not a spare parameter."""
    key = f"{UNSIGNED_PREFIX}/sig-probe.txt"
    with _probe(key):
        served = await _get(f"/media/{key}")
        refused = await _get(f"/media/{key}?exp=99999999999&sig=junk")
    assert served.status_code == 200
    assert served.content == b"probe"
    assert refused.status_code == 403
    assert refused.json() == {"detail": {"code": storage.SIGNATURE_INVALID}}


# --- §13.6: how the browser is told to treat what it fetched (phase-7 T10) ----------------------


@pytest.mark.parametrize("prefix", sorted(PUBLIC_STORAGE_PREFIXES))
async def test_every_public_prefix_is_served_nosniff(prefix: str) -> None:
    """`nosniff` on all five, matching what the staff download routes already send.

    Signing decides *who* may fetch an object; this decides that the browser treats it as the type
    the server declared rather than one it guessed from the leading bytes — which is the other half
    of "a served file must not execute in the app's origin".
    """
    key = f"{prefix}/disposition-probe.txt"
    with _probe(key):
        resp = await _get(f"/media/{get_storage().url_for(key).partition('/media/')[2]}")
    assert resp.status_code == 200, resp.text
    assert resp.headers["x-content-type-options"] == "nosniff"


async def test_customer_artwork_is_served_as_an_attachment() -> None:
    """§13.6's *"or `Content-Disposition: attachment`"*, on the prefix that holds user content.

    This is the half of §13.6 the platform ships (Q12/D21); the separate `media.` host is prepared
    in the Caddyfile at T21. The header is bare — no filename — because the key's basename is a
    UUID and the original name lives on the row.
    """
    key = f"{SIGNED_PREFIX}/disposition-probe.txt"
    with _probe(key):
        resp = await _get(f"/media/{get_storage().url_for(key).partition('/media/')[2]}")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-disposition"] == "attachment"


async def test_a_receipt_is_an_attachment_that_is_never_stored() -> None:
    """The one object here whose bytes are PII: an attachment, and `no-store` — a shop machine is
    often shared, and a receipt is downloaded once and never re-rendered."""
    key = "receipts/00000000-0000-0000-0000-000000000000/disposition-probe.txt"
    with _probe(key):
        resp = await _get(f"/media/{get_storage().url_for(key).partition('/media/')[2]}")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-disposition"] == "attachment"
    assert resp.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("prefix", ["designs", "fonts", "products"])
async def test_content_meant_to_render_inline_gets_no_attachment_header(prefix: str) -> None:
    """Q12's exception, held as a test: a product image, a design thumbnail and a font are drawn in
    an `<img>` or an `@font-face`, and a download prompt where a picture should be is a bug."""
    key = f"{prefix}/disposition-probe.txt"
    with _probe(key):
        resp = await _get(f"/media/{key}")
    assert resp.status_code == 200, resp.text
    assert "content-disposition" not in resp.headers


async def test_catalogue_content_is_publicly_cacheable_and_customer_content_is_not() -> None:
    """The two halves of the table want opposite caches, and §14 depends on getting it right.

    A product image wants a CDN in front of it. A customer's own upload must never sit in a shared
    cache — but *does* want a long private one, because the object at a key never changes and the
    browser holding those bytes is what keeps undo working after the signature has expired.
    """
    catalogue = "products/cache-probe.txt"
    upload = f"{SIGNED_PREFIX}/cache-probe.txt"
    with _probe(catalogue), _probe(upload):
        public = await _get(f"/media/{catalogue}")
        private = await _get(f"/media/{get_storage().url_for(upload).partition('/media/')[2]}")
    assert public.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert private.headers["cache-control"] == "private, max-age=31536000, immutable"
