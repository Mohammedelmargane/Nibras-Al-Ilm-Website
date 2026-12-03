"""Storage abstraction (SPEC §1, §13.3).

All file persistence goes through :class:`StorageBackend`; business logic never writes
upload paths directly. Backends persist bytes under an opaque ``key`` and return the
public URL by which the file is served — never base64, which must not be stored in the DB
or returned in an API response (§13.3).

Only the local-filesystem backend is wired up for development. The S3-compatible
production backend is a later concern; :func:`get_storage` raises for unknown backends
rather than silently falling back.

**Signed, expiring URLs (§13.5, phase-7 T9/T10).** :meth:`StorageBackend.url_for` takes an optional
``expires_in``; for the local backend a signature is an HMAC-SHA256 over the key and the expiry,
keyed off ``settings.secret_key`` and carried as ``?exp=…&sig=…``. The mount in ``app.main``
verifies it. T9 built that mechanism and applied it to nothing; **T10 is the switch**, and
:data:`PUBLIC_STORAGE_POLICY` below is where it is thrown — ``assets`` and ``receipts`` require a
signature, the other three public prefixes do not (D21). Because a signed URL is a bearer credential
with a deadline, a caller holding an object's **key** mints from the key at read time
(:meth:`~StorageBackend.url_for`) and one holding only a persisted URL re-mints through
:func:`reissue_url`. Neither stores what it produced.

**The S3 seam is this same signature and nothing more:** ``url_for(key,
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
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlsplit

from app.core.config import settings

# --- The public serving policy, prefix by prefix (§13.5, §13.6, phase-7 T10) --------------------
#
# One table answers all three questions the media mount has to ask about a key: may a browser fetch
# it at all, must it present a signature, and how is the response to be handled once it arrives.
# They are together because they are one decision per prefix, and holding them apart is how a
# prefix acquires a signature while still being served inline as a document.
#
# **``production`` is deliberately absent.** §13.5: "Production files are never publicly reachable."
# Sublimation transfers, per-colour cut files, weeding guides, job sheets and the customer proof all
# live under ``production/{order_number}/…`` — and an order number is not a secret, it is sequential
# and printed on the customer's own confirmation. Those artefacts reach a browser only through a
# route that checks something: the admin download endpoints (session + role), or the customer's
# tokenised proof link. A prefix that is not a key here simply has no route — not a route that
# checks and refuses, which is one edit away from checking the wrong thing.
#
# **``artwork`` is deliberately absent too** (phase-7 T3, §9/§13.5). §9's preflight preview
# thumbnail lives under ``artwork/{uuid}.png``, and a preview of a customer's print file is that
# customer's artwork at a lower resolution — a poster nobody has bought yet, a logo under embargo,
# a class's names. It reaches a browser through T7's admin route, which checks a session and a
# role, and never as a public object. Same reasoning as ``production`` one paragraph up.
#
# **``quarantine`` is deliberately absent** (phase-7 T4, §9/§13.5/§13.6). An asset the §9 scan
# found infected is moved out of ``assets/`` and under ``quarantine/{id}`` by
# ``services/virusscan.record_scan`` — and the move is only worth making because this table does not
# name the destination, so ``app.main`` never mounts it and no browser can fetch the object. The row
# keeps pointing at it so an operator can still see what was uploaded; nothing serves it.


@dataclass(frozen=True)
class PrefixPolicy:
    """How one public prefix is served: the signature, the disposition, the cache (§13.5/§13.6).

    ``attachment`` is §13.6's *"or ``Content-Disposition: attachment``"* half — the answer taken for
    Q12, because a second domain is a DNS and certificate obligation the shop takes on while the
    header closes the same risk (a served file executing in the app's origin) in one line. It is
    **not** set on content that is meant to render in an ``<img>``: a product image, a design
    thumbnail and a font are decoration and typography, and an attachment header on them would be a
    download prompt where a picture should be.

    ``cache_control`` is stated per prefix rather than left to the default, because the two halves
    of this table want opposite things. Catalogue content is ``public`` and wants a CDN in front of
    it; a customer's own upload is ``private`` and must never sit in a shared cache. Both are
    ``immutable`` where the key is a UUID that is written once and never rewritten — which is every
    prefix but ``receipts``, whose bytes are PII a shared machine should not keep at all.
    """

    signed: bool
    attachment: bool
    cache_control: str


# The prefixes the local backend serves over HTTP, and the only ones ``app.main`` mounts.
#
# **Why ``assets`` and ``receipts`` are the signed pair, and the other three are not** (D21):
# §13.5's noun is *uploaded assets*. ``assets/`` is exactly that — the customer's own photographs —
# and ``receipts/`` is the one unambiguous piece of customer PII in this table, a bank-transfer slip
# that was fetchable forever by anyone holding the URL until this commit. The other three are not
# uploads in §13.5's sense and each has a reason a deadline would hurt:
#
# * ``designs`` is a **generated** preview, not an upload, and it is the one prefix rendered on a
#   page with no session at all — the §7 class link shows the master's thumbnail to a graduate who
#   holds only a share token. A 15-minute deadline on a link the shop mails to sixty people is a
#   support call, not a control.
# * ``fonts`` are shop typefaces every editor session loads. A fresh URL on every configurator fetch
#   is a cache-buster, so signing would re-download every typeface on every page load — §14's
#   mid-range-Android budget, spent on a binary that is not customer content.
# * ``products`` is catalogue content that wants to be cacheable and CDN-friendly (Q12, explicitly).
PUBLIC_STORAGE_POLICY: Mapping[str, PrefixPolicy] = MappingProxyType(
    {
        # Customer image uploads — Fabric fetches these to draw the bitmap (§5.7). Signed, and
        # cached hard: the object at a key never changes, the signature is what expires, and a
        # browser that already holds the bytes must not need a fresh credential to redraw them
        # (which is what keeps undo and a stole-style remount working — see `StoleCanvas`).
        "assets": PrefixPolicy(
            signed=True, attachment=True, cache_control="private, max-age=31536000, immutable"
        ),
        # Design thumbnails, shown in the cart, the resume list and the §7 class link.
        "designs": PrefixPolicy(
            signed=False, attachment=False, cache_control="private, max-age=31536000, immutable"
        ),
        # Admin-uploaded font files the editor loads.
        "fonts": PrefixPolicy(
            signed=False, attachment=False, cache_control="public, max-age=31536000, immutable"
        ),
        # Catalogue images.
        "products": PrefixPolicy(
            signed=False, attachment=False, cache_control="public, max-age=31536000, immutable"
        ),
        # Bank-transfer receipts. `no-store` rather than a long cache: this is the one object here
        # whose bytes are PII, it is downloaded once by a staff member and never re-rendered, and a
        # shop machine is often shared.
        "receipts": PrefixPolicy(signed=True, attachment=True, cache_control="private, no-store"),
    }
)

# The two flat views the rest of the app reads. Derived rather than declared, so the table above
# stays the single place a prefix's answers are written down.
PUBLIC_STORAGE_PREFIXES: tuple[str, ...] = tuple(PUBLIC_STORAGE_POLICY)
SIGNED_STORAGE_PREFIXES: frozenset[str] = frozenset(
    prefix for prefix, policy in PUBLIC_STORAGE_POLICY.items() if policy.signed
)


def is_public_key(key: str) -> bool:
    """Whether ``key`` sits under a prefix the local backend serves over HTTP.

    The one place that answers "could a browser fetch this with no credentials?" — read by the
    mount in ``app.main`` and asserted directly by the tests, so no future prefix becomes reachable
    without this list saying so.
    """
    head, _, rest = _normalise_key(key).partition("/")
    return bool(rest) and head in PUBLIC_STORAGE_PREFIXES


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

    Reads the module global at call time, so a test can change the policy without re-importing the
    mount that enforces it.
    """
    head, _, rest = _normalise_key(key).partition("/")
    return bool(rest) and head in SIGNED_STORAGE_PREFIXES


def policy_for(key: str) -> PrefixPolicy | None:
    """How ``key``'s prefix is served, or ``None`` if no prefix serves it publicly.

    The mount's one question, asked **per request** rather than resolved at mount time, so the
    policy table stays the only thing a change has to touch — and so a test can monkeypatch it
    without re-importing ``app.main``.
    """
    head, _, rest = _normalise_key(key).partition("/")
    return PUBLIC_STORAGE_POLICY.get(head) if rest else None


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


def key_for_url(url: str) -> str | None:
    """Recover the storage key from a persisted URL, or ``None`` if it is not one of ours.

    The local backend serves ``{base_url}/{key}``, so this is that concatenation read backwards.
    **The query string is dropped**, which is what makes it safe to hand an *already signed* URL
    back in: re-minting is idempotent rather than producing ``…?exp=…&sig=…?exp=…``.

    Best-effort by design. A URL produced by a different backend, or by this one before the shop
    moved ``STORAGE_LOCAL_BASE_URL``, will not match the prefix and answers ``None`` — the caller
    then leaves the URL alone rather than guessing at a key. For a signed prefix that means the
    stale URL is served as-is and refused by the mount as ``storage.signature_missing``: loud at the
    first read, which is the failure shape D20 chose over a link that quietly dies overnight.

    The one reverser in the tree. ``api/admin/products`` had its own copy for object deletion and
    now delegates here, so "what key is this URL?" has a single answer.
    """
    base = settings.storage_local_base_url.rstrip("/") + "/"
    if not url.startswith(base):
        return None
    return urlsplit(url[len(base) :]).path or None


def reissue_url(url: str | None) -> str | None:
    """Re-mint a **persisted** URL under the policy in force now (§13.5, phase-7 T10).

    For the read layer of the one thing that stores a URL and no key: ``Payment.receipt_url``.
    Anything holding a real storage key — ``UploadedAsset.storage_key``,
    ``ProductionFile.storage_key`` — calls :meth:`StorageBackend.url_for` on the key instead, which
    is stronger: it cannot be defeated by the base URL changing underneath it.

    ``None`` in → ``None`` out, and a URL under an unsigned prefix comes back byte-identical, so
    this is safe to wrap around any stored URL whether or not its prefix is signed today.
    """
    if url is None:
        return None
    key = key_for_url(url)
    if key is None or not requires_signature(key):
        return url
    return get_storage().url_for(key)
