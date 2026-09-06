"""Local storage backend behaviour (SPEC §13.3) and its signed, expiring URLs (§13.5)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from pathlib import Path
from urllib.parse import parse_qs

import pytest
from app.core import storage
from app.core.config import settings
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


# --- Signed, expiring URLs (§13.5, phase-7 T9) -------------------------------------------------


def test_the_signed_prefix_policy_is_empty_and_t10_owns_filling_it() -> None:
    """T9 builds the mechanism; T10 applies it. If this fails, read `docs/phases/phase-7.md` T10.

    The pairing matters: every prefix in ``PUBLIC_STORAGE_PREFIXES`` has its URL persisted in the
    database and read by the frontend, so signing one is a read-layer change, not a line in a set.
    """
    assert storage.SIGNED_STORAGE_PREFIXES == frozenset()
    for prefix in storage.PUBLIC_STORAGE_PREFIXES:
        assert storage.requires_signature(f"{prefix}/x.png") is False


def test_a_signature_round_trips(tmp_path: Path) -> None:
    expires_at = int(time.time()) + 60
    assert (
        storage.check_signature(
            "receipts/ab.png",
            expires=str(expires_at),
            signature=storage.sign_key("receipts/ab.png", expires_at),
        )
        is None
    )


def test_a_leading_slash_signs_the_same_key() -> None:
    """The mount rebuilds the key from its prefix and the request path; the signer is handed the
    key as stored. Both spellings must hash alike or the refusal is unexplainable."""
    expires_at = int(time.time()) + 60
    assert storage.sign_key("/designs/a.png", expires_at) == storage.sign_key(
        "designs/a.png", expires_at
    )


def test_a_signature_does_not_travel_to_another_key() -> None:
    expires_at = int(time.time()) + 60
    signature = storage.sign_key("receipts/mine.png", expires_at)
    assert (
        storage.check_signature("receipts/yours.png", expires=str(expires_at), signature=signature)
        == storage.SIGNATURE_INVALID
    )


def test_a_signature_does_not_survive_moving_the_expiry() -> None:
    """The expiry is inside the HMAC, so extending it by hand invalidates the whole thing."""
    expires_at = int(time.time()) + 60
    signature = storage.sign_key("receipts/ab.png", expires_at)
    assert (
        storage.check_signature(
            "receipts/ab.png", expires=str(expires_at + 3600), signature=signature
        )
        == storage.SIGNATURE_INVALID
    )


def test_an_expired_signature_is_refused_as_expired_not_invalid() -> None:
    """A genuine link past its deadline gets its own code — the HMAC is checked first, so only a
    link this server issued can ever be told it has expired."""
    expires_at = int(time.time()) - 1
    assert (
        storage.check_signature(
            "receipts/ab.png",
            expires=str(expires_at),
            signature=storage.sign_key("receipts/ab.png", expires_at),
        )
        == storage.SIGNATURE_EXPIRED
    )


def test_a_signature_from_a_different_secret_is_refused() -> None:
    expires_at = int(time.time()) + 60
    message = f"receipts/ab.png\n{expires_at}".encode()
    digest = hmac.new(b"not-the-secret", message, hashlib.sha256).digest()
    forged = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert (
        storage.check_signature("receipts/ab.png", expires=str(expires_at), signature=forged)
        == storage.SIGNATURE_INVALID
    )


@pytest.mark.parametrize(
    ("expires", "signature"),
    [
        ("not-a-number", "whatever"),  # unparseable expiry
        ("123", ""),  # empty signature
        (None, "abc"),  # half a credential
        ("123", None),  # the other half
    ],
)
def test_a_malformed_credential_is_refused(expires: str | None, signature: str | None) -> None:
    assert (
        storage.check_signature("receipts/ab.png", expires=expires, signature=signature)
        == storage.SIGNATURE_INVALID
    )


def test_a_signed_prefix_refuses_a_request_carrying_nothing(monkeypatch) -> None:
    monkeypatch.setattr(storage, "SIGNED_STORAGE_PREFIXES", frozenset({"receipts"}))
    assert storage.requires_signature("receipts/ab.png") is True
    assert (
        storage.check_signature("receipts/ab.png", expires=None, signature=None)
        == storage.SIGNATURE_MISSING
    )
    # A sibling prefix is unaffected — the policy is per prefix, not per mount.
    assert storage.check_signature("products/ab.png", expires=None, signature=None) is None


def test_a_bad_signature_is_refused_even_on_an_unsigned_prefix() -> None:
    """Ignoring a presented credential is how a prefix quietly stops being protected."""
    assert storage.requires_signature("products/ab.png") is False
    assert (
        storage.check_signature("products/ab.png", expires="99999999999", signature="junk")
        == storage.SIGNATURE_INVALID
    )


def test_url_for_is_plain_by_default_today(tmp_path: Path) -> None:
    """The T9 no-op guarantee: with an empty policy, no URL this app produces has changed."""
    assert _backend(tmp_path).url_for("products/img.png") == (
        "http://localhost:8000/media/products/img.png"
    )


def test_url_for_signs_when_the_policy_requires_it(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(storage, "SIGNED_STORAGE_PREFIXES", frozenset({"receipts"}))
    url = _backend(tmp_path).url_for("receipts/ab.png")
    base, _, query = url.partition("?")
    assert base == "http://localhost:8000/media/receipts/ab.png"
    params = parse_qs(query)
    assert (
        storage.check_signature(
            "receipts/ab.png",
            expires=params["exp"][0],
            signature=params["sig"][0],
        )
        is None
    )
    # The TTL is the configured one, not a literal in the backend (Rule 4).
    assert int(params["exp"][0]) - int(time.time()) == pytest.approx(
        settings.signed_url_ttl_seconds, abs=2
    )


def test_an_explicit_expires_in_signs_an_otherwise_unsigned_prefix(tmp_path: Path) -> None:
    """How a caller hands out a one-off link to an object that is not routinely signed."""
    url = _backend(tmp_path).url_for("products/img.png", expires_in=60)
    params = parse_qs(url.partition("?")[2])
    assert int(params["exp"][0]) - int(time.time()) == pytest.approx(60, abs=2)
    assert (
        storage.check_signature(
            "products/img.png", expires=params["exp"][0], signature=params["sig"][0]
        )
        is None
    )


@pytest.mark.parametrize("expires_in", [0, -1])
def test_a_non_positive_ttl_is_refused(tmp_path: Path, expires_in: int) -> None:
    """Issuing an already-expired link is never what the caller meant."""
    with pytest.raises(ValueError, match="expires_in"):
        _backend(tmp_path).url_for("products/img.png", expires_in=expires_in)


def test_save_returns_an_unsigned_url_even_under_a_signed_policy(
    tmp_path: Path, monkeypatch
) -> None:
    """Callers persist what ``save`` returns; a stored credential that expires overnight is the
    worst failure shape available. For a signed prefix the stored URL 403s instead — loud at the
    first read, which is the signal T10 needs."""
    monkeypatch.setattr(storage, "SIGNED_STORAGE_PREFIXES", frozenset({"receipts"}))
    url = _backend(tmp_path).save("receipts/ab.png", b"x")
    assert url == "http://localhost:8000/media/receipts/ab.png"
    assert "?" not in url
