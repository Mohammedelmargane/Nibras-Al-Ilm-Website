"""Local storage backend behaviour (SPEC §13.3)."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.storage import LocalStorageBackend


def _backend(tmp_path: Path) -> LocalStorageBackend:
    return LocalStorageBackend(str(tmp_path), "http://localhost:8000/media")


def test_save_writes_file_and_returns_url(tmp_path: Path) -> None:
    backend = _backend(tmp_path)
    url = backend.save("products/img.png", b"\x89PNG\r\n", content_type="image/png")
    # A URL is returned and persisted — never base64 (§13.3).
    assert url == "http://localhost:8000/media/products/img.png"
    assert not url.startswith("data:")
    assert (tmp_path / "products" / "img.png").read_bytes() == b"\x89PNG\r\n"


def test_exists_and_delete(tmp_path: Path) -> None:
    backend = _backend(tmp_path)
    backend.save("a.txt", b"hi")
    assert backend.exists("a.txt") is True
    backend.delete("a.txt")
    assert backend.exists("a.txt") is False
    # Deleting a missing key is a no-op.
    backend.delete("a.txt")


def test_health_check_true(tmp_path: Path) -> None:
    assert _backend(tmp_path).health_check() is True


def test_key_traversal_rejected(tmp_path: Path) -> None:
    backend = _backend(tmp_path)
    with pytest.raises(ValueError):
        backend.save("../escape.txt", b"nope")


def test_read_returns_the_stored_bytes(tmp_path) -> None:
    """The §6 ZIP download reads artefacts back through the interface, never off a rebuilt path."""
    backend = LocalStorageBackend(str(tmp_path), "http://testserver/media")
    backend.save("production/NB-2026-0001/1/cut_1.svg", b"<svg/>", "image/svg+xml")

    assert backend.read("production/NB-2026-0001/1/cut_1.svg") == b"<svg/>"

    with pytest.raises(FileNotFoundError):
        backend.read("production/NB-2026-0001/1/absent.svg")
