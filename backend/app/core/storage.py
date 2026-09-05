"""Storage abstraction (SPEC §1, §13.3).

All file persistence goes through :class:`StorageBackend`; business logic never writes
upload paths directly. Backends persist bytes under an opaque ``key`` and return the
public URL by which the file is served — never base64, which must not be stored in the DB
or returned in an API response (§13.3).

Only the local-filesystem backend is wired up for development. The S3-compatible
production backend is a later concern; :func:`get_storage` raises for unknown backends
rather than silently falling back.
"""

from __future__ import annotations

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
# The prefixes that *are* listed still owe §13.5's signed, expiring URLs and §13.6's separate
# domain — Phase-7 hardening, recorded in BUILD_STATE. This list narrows the mount to the
# uploaded-content case that deviation actually covers; it does not discharge it.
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
    head, _, rest = key.lstrip("/").partition("/")
    return bool(rest) and head in PUBLIC_STORAGE_PREFIXES


class StorageBackend(ABC):
    """Interface every storage implementation satisfies."""

    @abstractmethod
    def save(self, key: str, data: bytes, content_type: str | None = None) -> str:
        """Persist ``data`` under ``key`` and return its public URL."""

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
    def url_for(self, key: str) -> str:
        """Return the public URL for ``key`` without touching storage."""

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
        return self.url_for(key)

    def read(self, key: str) -> bytes:
        return self._path_for(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path_for(key).unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        return self._path_for(key).is_file()

    def url_for(self, key: str) -> str:
        return f"{self._base_url}/{key.lstrip('/')}"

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
