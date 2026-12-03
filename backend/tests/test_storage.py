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


# --- The serving policy (§13.5, §13.6, phase-7 T9/T10) -----------------------------------------


def test_the_policy_table_is_the_single_source_of_both_flat_views() -> None:
    """``PUBLIC_STORAGE_PREFIXES`` and ``SIGNED_STORAGE_PREFIXES`` are derived, not declared.

    They are what the rest of the app reads, and the mount is built from the first of them — so if
    they could disagree with the table, a prefix could be mounted under one policy and signed under
    another.
    """
    assert set(storage.PUBLIC_STORAGE_PREFIXES) == set(storage.PUBLIC_STORAGE_POLICY)
    assert storage.SIGNED_STORAGE_PREFIXES == {
        prefix for prefix, policy in storage.PUBLIC_STORAGE_POLICY.items() if policy.signed
    }
    for prefix, policy in storage.PUBLIC_STORAGE_POLICY.items():
        assert storage.requires_signature(f"{prefix}/x.png") is policy.signed
        assert storage.policy_for(f"{prefix}/x.png") is policy


def test_the_signed_pair_is_uploads_and_receipts() -> None:
    """§13.5's noun is *uploaded assets*; `receipts` is the table's one piece of customer PII (D21).

    Read together with ``policy_for`` below, this is the whole of what T10 decided. Changing it is
    a read-layer change — every URL here is persisted (``asset.stored_url``,
    ``payment.receipt_url``) and read back by the frontend — so it should fail a test rather than
    pass a review.
    """
    assert storage.SIGNED_STORAGE_PREFIXES == frozenset({"assets", "receipts"})


def test_catalogue_content_is_inline_and_publicly_cacheable() -> None:
    """Q12's exception, at the source: what renders in an ``<img>`` never gets an attachment header,
    and what the whole shop shares is cacheable by whatever sits in front of it."""
    for prefix in ("designs", "fonts", "products"):
        policy = storage.PUBLIC_STORAGE_POLICY[prefix]
        assert policy.signed is False
        assert policy.attachment is False
    assert storage.PUBLIC_STORAGE_POLICY["products"].cache_control.startswith("public,")
    assert storage.PUBLIC_STORAGE_POLICY["fonts"].cache_control.startswith("public,")
    # A design thumbnail is the customer's own artwork: unsigned, but never in a shared cache.
    assert storage.PUBLIC_STORAGE_POLICY["designs"].cache_control.startswith("private,")


def test_customer_content_is_an_attachment_and_never_publicly_cached() -> None:
    """§13.6's half of the answer: the header goes on customer-supplied bytes and only on those."""
    for prefix in ("assets", "receipts"):
        policy = storage.PUBLIC_STORAGE_POLICY[prefix]
        assert policy.signed is True
        assert policy.attachment is True
        assert policy.cache_control.startswith("private,")


def test_a_key_under_no_public_prefix_has_no_policy() -> None:
    """The prefixes with no mount at all — production artefacts, §9 artwork, quarantined files."""
    for key in ("production/NB-2026-0001/1/transfer.pdf", "artwork/a.png", "quarantine/a.png"):
        assert storage.policy_for(key) is None
    # A bare prefix with nothing under it is not a key.
    assert storage.policy_for("assets") is None
    assert storage.policy_for("assets/") is None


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


def test_url_for_is_plain_on_an_unsigned_prefix(tmp_path: Path) -> None:
    """Catalogue content keeps the address it has always had — no query string, so no cache-buster
    and nothing for a CDN to key on differently on every request."""
    assert _backend(tmp_path).url_for("products/img.png") == (
        "http://localhost:8000/media/products/img.png"
    )


def test_url_for_signs_when_the_policy_requires_it(tmp_path: Path) -> None:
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


def test_save_returns_an_unsigned_url_even_under_a_signed_policy(tmp_path: Path) -> None:
    """Callers persist what ``save`` returns; a stored credential that expires overnight is the
    worst failure shape available. For a signed prefix the stored URL 403s instead — loud at the
    first read, which is what tells a read path it has to mint rather than echo (D20)."""
    url = _backend(tmp_path).save("receipts/ab.png", b"x")
    assert url == "http://localhost:8000/media/receipts/ab.png"
    assert "?" not in url


# --- Reversing a persisted URL back into a key (phase-7 T10) ------------------------------------


def test_key_for_url_reverses_what_save_returned(tmp_path: Path) -> None:
    """The single reverser: `api/admin/products` deletes an object with it, and `reissue_url`
    re-mints one with it. Two answers to "what key is this URL?" would drift."""
    url = _backend(tmp_path).save("products/img.png", b"x")
    assert storage.key_for_url(url) == "products/img.png"


def test_key_for_url_drops_a_signature_so_reissuing_is_idempotent() -> None:
    """A read path may be handed a URL that was already signed — by a caller re-reading its own
    response, or by a row written before the policy changed. Re-minting must not compound."""
    signed = f"{settings.storage_local_base_url.rstrip('/')}/assets/a.png?exp=99&sig=abc"
    assert storage.key_for_url(signed) == "assets/a.png"


def test_key_for_url_declines_a_url_this_backend_did_not_produce() -> None:
    """Best-effort by design: an unrecognised base URL answers ``None`` and the caller leaves the
    URL alone rather than guessing at a key it would then sign wrongly."""
    assert storage.key_for_url("https://cdn.example.com/media/assets/a.png") is None
    assert storage.key_for_url("not-a-url") is None


def test_reissue_url_signs_a_stored_receipt_and_leaves_catalogue_content_alone() -> None:
    """The read-layer helper for the one thing that stores a URL and no key: `Payment.receipt_url`.

    A prefix that is not signed comes back byte-identical, which is what makes it safe to wrap
    around any stored URL without asking first.
    """
    base = settings.storage_local_base_url.rstrip("/")
    receipt = f"{base}/receipts/order-1/ab.png"
    reissued = storage.reissue_url(receipt)
    assert reissued is not None and reissued.startswith(receipt + "?")
    params = parse_qs(reissued.partition("?")[2])
    assert (
        storage.check_signature(
            "receipts/order-1/ab.png", expires=params["exp"][0], signature=params["sig"][0]
        )
        is None
    )

    product = f"{base}/products/img.png"
    assert storage.reissue_url(product) == product
    assert storage.reissue_url(None) is None


def test_reissue_url_hands_back_a_foreign_url_unchanged() -> None:
    """A URL whose key cannot be recovered is served as-is and refused by the mount as
    ``signature_missing`` — loud at the first read, which is D20's chosen failure shape."""
    foreign = "https://cdn.example.com/media/receipts/order-1/ab.png"
    assert storage.reissue_url(foreign) == foreign
