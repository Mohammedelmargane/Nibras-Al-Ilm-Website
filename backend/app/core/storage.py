"""Storage abstraction (SPEC §1, §13.3).

All file persistence goes through :class:`StorageBackend`; business logic never writes
upload paths directly. Backends persist bytes under an opaque ``key`` and return the
public URL by which the file is served — never base64, which must not be stored in the DB
or returned in an API response (§13.3).

Only the local-filesystem backend is wired up for development. The S3-compatible
production backend is a later concern; :func:`get_storage` raises for unknown backends
rather than silently falling back.

**Signed, expiring URLs (§13.5, phase-7 T9).** :meth:`StorageBackend.url_for` takes an optional
``expires_in``; for the local backend a signature is an HMAC-SHA256 over the key and the expiry,
keyed off ``settings.secret_key`` and carried as ``?exp=…&sig=…``. The mount in ``app.main``
verifies it. **The S3 seam is this same signature and nothing more:** ``url_for(key,
expires_in=n)`` is ``client.generate_presigned_url("get_object", Params={...}, ExpiresIn=n)``, and
:meth:`~StorageBackend.save`'s unsigned return is the object's canonical URL. That mapping is
recorded rather than implemented — there is no S3 backend in this tree, and inventing one to prove
a seam is out of scope.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from abc import ABC, abstractmethod
from pathlib import Path

from app.core.config import settings

# The key prefixes the local backend serves over HTTP, and the only ones ``app.main`` mounts.
#
# **``production`` is deliberately absent.** §13.5: "Production files are never publicly reachable."
# Sublimation transfers, per-colour cut files, weeding guides, job sheets and the customer proof all
# live under ``production/{order_number}/…`` — and an order number is not a secret, it is sequential
# and printed on the customer's own confirmation. Those artefacts reach a browser only through a
# route that checks something: the admin download endpoints (session + role), or the customer's
# tokenised proof link.
#
# **``artwork`` is deliberately absent too** (phase-7 T3, §9/§13.5). §9's preflight preview
# thumbnail
# lives under ``artwork/{uuid}.png``, and a preview of a customer's print file is that customer's
# artwork at a lower resolution — a poster nobody has bought yet, a logo under embargo, a class's
# names. It reaches a browser through T7's admin route, which checks a session and a role, and never
# as a public object. Same reasoning as ``production`` one paragraph up.
#
# **``quarantine`` is deliberately absent** (phase-7 T4, §9/§13.5/§13.6). An asset the §9 scan
# found infected is moved out of ``assets/`` and under ``quarantine/{id}`` by
# ``services/virusscan.record_scan`` — and the move is only worth making because this list does not
# name the destination, so ``app.main`` never mounts it and no browser can fetch the object. The row
# keeps pointing at it so an operator can still see what was uploaded; nothing serves it.
#
# The prefixes that *are* listed are still served unsigned. §13.5's signing **mechanism** now
# exists (phase-7 T9, :data:`SIGNED_STORAGE_PREFIXES` below and the gate in ``app.main``); deciding
# which of these five it applies to, and §13.6's attachment header, is **T10**. This list narrows
# the mount to the uploaded-content case the BUILD_STATE deviation covers; it does not discharge
# it.
PUBLIC_STORAGE_PREFIXES: tuple[str, ...] = (
    "assets",  # customer image uploads — Fabric fetches these to draw the bitmap (§5.7)
    "designs",  # design thumbnails, shown in the cart and the resume list
    "fonts",  # admin-uploaded font files the editor loads
    "products",  # catalogue images
    "receipts",  # bank-transfer receipts
)


def is_public_key(key: str) -> bool:
    """Whether ``key`` sits under a prefix the local backend serves over HTTP.

    The one place that answers "could a browser fetch this with no credentials?" — read by the
    mount in ``app.main`` and asserted directly by the tests, so no future prefix becomes reachable
    without this list saying so.
    """
    head, _, rest = _normalise_key(key).partition("/")
    return bool(rest) and head in PUBLIC_STORAGE_PREFIXES


# --- Signed, expiring URLs (§13.5, phase-7 T9) -------------------------------------------------
#
# The prefixes whose objects may only be fetched with a valid, unexpired signature. **Empty on
# purpose.** T9 builds the mechanism; **phase-7 T10 applies it** ("apply signing to every prefix" —
# `docs/phases/phase-7.md`), and the two are separate tasks because every prefix in
# `PUBLIC_STORAGE_PREFIXES` has its URL *persisted in the database* (`payment.receipt_url`,
# `asset.stored_url`) and read by the frontend. Signing one is therefore a read-layer and UI change,
# not a line in this tuple. `receipts` is T10's first, being the only unambiguous customer PII here;
# `products` is the one that must stay unsigned, being cacheable catalogue content.
#
# Adding a prefix here is the whole switch: `app.main` already gates every public mount on
# `check_signature`, and `url_for` already signs whatever this set names.
SIGNED_STORAGE_PREFIXES: frozenset[str] = frozenset()

# The query parameters a signature travels in. Short because they ride on every image URL.
SIGNED_URL_EXPIRES_PARAM = "exp"
SIGNED_URL_SIGNATURE_PARAM = "sig"

# Why a signature was refused. Machine codes in the app's usual envelope
# (`{"detail": {"code": …}}`), so a 403 from the media mount reads like a 403 from anywhere else.
SIGNATURE_MISSING = "storage.signature_missing"
SIGNATURE_EXPIRED = "storage.signature_expired"
SIGNATURE_INVALID = "storage.signature_invalid"


def _normalise_key(key: str) -> str:
    """The one spelling of a key that is signed and compared — no leading slash.

    The signer is handed ``designs/ab.png`` and the mount reconstructs ``designs/ab.png`` from its
    prefix and the request path; a leading slash on either side would silently produce a different
    HMAC and a refusal nobody could explain.
    """
    return key.lstrip("/")


def requires_signature(key: str) -> bool:
    """Whether ``key`` may only be served with a valid signature (:data:`SIGNED_STORAGE_PREFIXES`).

    Reads the module global at call time, so a test — and T10 — can change the policy without
    re-importing the mount that enforces it.
    """
    head, _, rest = _normalise_key(key).partition("/")
    return bool(rest) and head in SIGNED_STORAGE_PREFIXES


def sign_key(key: str, expires_at: int) -> str:
    """Return the URL-safe HMAC binding ``key`` to the unix timestamp ``expires_at``.

    Both halves are in the message, which is what makes the signature non-transferable: a signature
    minted for one key proves nothing about another, and moving the expiry forward invalidates it.
    ``\\n`` separates them because a storage key cannot contain one, so ``("a/b", 12)`` and
    ``("a", "b\\n12")`` cannot hash alike.

    Keyed off ``settings.secret_key``, read at call time — rotating the secret invalidates every
    outstanding link, which is the intended blast radius.
    """
    message = f"{_normalise_key(key)}\n{expires_at}".encode()
    digest = hmac.new(settings.secret_key.encode(), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def signed_query(key: str, expires_at: int) -> str:
    """Return the ``exp=…&sig=…`` query string that authorises ``key`` until ``expires_at``."""
    signature = sign_key(key, expires_at)
    return f"{SIGNED_URL_EXPIRES_PARAM}={expires_at}&{SIGNED_URL_SIGNATURE_PARAM}={signature}"


def check_signature(
    key: str,
    *,
    expires: str | None,
    signature: str | None,
    now: int | None = None,
) -> str | None:
    """Return ``None`` if ``key`` may be served, else the code saying why not.

    Two rules, and the second is the less obvious one:

    1. A key under a signed prefix **must** present a signature — no signature is
       :data:`SIGNATURE_MISSING`, not a silent pass.
    2. A signature that *is* presented is **always** verified, even for a prefix that does not
       require one. A stale ``?sig=`` on a product image is refused rather than ignored, because
       ignoring a credential is how a prefix quietly stops being protected when someone edits
       :data:`SIGNED_STORAGE_PREFIXES` the wrong way. Nothing mints signatures for unsigned
       prefixes, so this costs nothing today and keeps the gate honest.

    The HMAC is checked **before** the expiry, so :data:`SIGNATURE_EXPIRED` is only ever the answer
    for a link this server genuinely issued; a forged one is :data:`SIGNATURE_INVALID` whatever
    timestamp it carries.
    """
    if expires is None and signature is None:
        return SIGNATURE_MISSING if requires_signature(key) else None
    if expires is None or signature is None:
        # Half a credential is a broken one, whichever half arrived.
        return SIGNATURE_INVALID
    try:
        expires_at = int(expires)
    except ValueError:
        return SIGNATURE_INVALID
    if not hmac.compare_digest(sign_key(key, expires_at), signature):
        return SIGNATURE_INVALID
    if expires_at <= (time.time() if now is None else now):
        return SIGNATURE_EXPIRED
    return None


class StorageBackend(ABC):
    """Interface every storage implementation satisfies."""

    @abstractmethod
    def save(self, key: str, data: bytes, content_type: str | None = None) -> str:
        """Persist ``data`` under ``key`` and return its **unsigned** URL.

        Never a signed URL, even for a prefix that requires one — callers persist what this
        returns (``UploadedAsset.stored_url``, ``Payment.receipt_url``), and a stored credential
        that expires overnight is the worst failure shape available here. For a signed prefix the
        stored URL is therefore a 403 rather than a 200: loud at the first read, which is the signal
        T10 needs to stop persisting URLs and mint them from the key at read time instead.
        """

    @abstractmethod
    def read(self, key: str) -> bytes:
        """Return the bytes stored under ``key``; raise ``FileNotFoundError`` if absent.

        The pipeline that writes an artefact is not the one that serves it: the Phase-4 ZIP
        download (§6) assembles previously stored production files, and it must do so through this
        interface rather than reconstructing a filesystem path — an S3 URL cannot be reversed into
        an object.
        """

    @abstractmethod
    def delete(self, key: str) -> None:
        """Remove the object stored under ``key`` (no error if absent)."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Return whether an object is stored under ``key``."""

    @abstractmethod
    def url_for(self, key: str, *, expires_in: int | None = None) -> str:
        """Return the URL for ``key`` without touching storage (§13.5).

        ``expires_in=None`` follows policy: signed for ``settings.signed_url_ttl_seconds`` if
        :func:`requires_signature` says the prefix demands it, plain otherwise. An explicit
        ``expires_in`` signs for that many seconds whatever the policy says, which is how a caller
        hands out a one-off link to an object that is not routinely signed.

        A signed URL is a bearer credential with a deadline. Mint it at read time and hand it
        straight to the client; do not store one.
        """

    @abstractmethod
    def health_check(self) -> bool:
        """Return whether the backend is reachable and writable."""


class LocalStorageBackend(StorageBackend):
    """Filesystem-backed storage for development.

    Files live under ``root`` and are served from ``base_url``. Keys may contain ``/`` to
    namespace files; traversal outside ``root`` is rejected.
    """

    def __init__(self, root: str, base_url: str) -> None:
        self._root = Path(root).resolve()
        self._base_url = base_url.rstrip("/")
        self._root.mkdir(parents=True, exist_ok=True)

    def _path_for(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if self._root != path and self._root not in path.parents:
            raise ValueError(f"key escapes storage root: {key!r}")
        return path

    def save(self, key: str, data: bytes, content_type: str | None = None) -> str:
        path = self._path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return self._unsigned_url(key)

    def read(self, key: str) -> bytes:
        return self._path_for(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path_for(key).unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        return self._path_for(key).is_file()

    def _unsigned_url(self, key: str) -> str:
        return f"{self._base_url}/{_normalise_key(key)}"

    def url_for(self, key: str, *, expires_in: int | None = None) -> str:
        if expires_in is None and not requires_signature(key):
            return self._unsigned_url(key)
        ttl = settings.signed_url_ttl_seconds if expires_in is None else expires_in
        if ttl <= 0:
            # A URL that is already expired is never what the caller meant; refusing beats issuing
            # a link that 403s on first use.
            raise ValueError(f"expires_in must be positive: {expires_in!r}")
        expires_at = int(time.time()) + ttl
        return f"{self._unsigned_url(key)}?{signed_query(key, expires_at)}"

    def health_check(self) -> bool:
        try:
            self._root.mkdir(parents=True, exist_ok=True)
            probe = self._root / ".healthcheck"
            probe.write_text("ok")
            probe.unlink(missing_ok=True)
            return True
        except OSError:
            return False


def get_storage() -> StorageBackend:
    """Return the configured storage backend."""
    backend = settings.storage_backend.lower()
    if backend == "local":
        return LocalStorageBackend(settings.storage_local_root, settings.storage_local_base_url)
    raise ValueError(f"unsupported STORAGE_BACKEND: {settings.storage_backend!r}")
