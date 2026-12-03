"""Password hashing + token primitives (SPEC §13.7). Pure units — no DB, no Redis."""

from __future__ import annotations

from app.core.security import (
    generate_csrf_token,
    generate_session_id,
    hash_password,
    verify_password,
)


def test_hash_is_argon2_and_not_plaintext() -> None:
    hashed = hash_password("correct horse battery staple")
    assert hashed != "correct horse battery staple"
    assert hashed.startswith("$argon2")


def test_verify_accepts_correct_and_rejects_wrong() -> None:
    hashed = hash_password("s3cret-password")
    assert verify_password(hashed, "s3cret-password") is True
    assert verify_password(hashed, "not-the-password") is False


def test_verify_handles_malformed_hash_without_raising() -> None:
    # A corrupt/foreign stored hash must be a clean False, not an exception.
    assert verify_password("not-a-real-hash", "whatever") is False


def test_hashes_of_same_password_differ_by_salt() -> None:
    assert hash_password("same-input") != hash_password("same-input")


def test_tokens_are_unique_and_nonempty() -> None:
    assert generate_session_id() != generate_session_id()
    assert generate_csrf_token() != generate_csrf_token()
    assert generate_session_id()
