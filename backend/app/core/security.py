"""Password hashing and token generation (SPEC §13.7).

argon2 is the required password hasher. Session ids and CSRF tokens are unguessable
random strings. This module holds only pure primitives — no DB, no Redis, no request
context — so it is trivially unit-testable and reusable.
"""

from __future__ import annotations

import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

# A single hasher with library defaults (argon2id). Tuning cost parameters is a Phase 7
# hardening concern; the defaults are already strong.
_hasher = PasswordHasher()

# 32 url-safe bytes → ~43 chars of entropy; ample for session ids and CSRF tokens.
_TOKEN_BYTES = 32


def hash_password(password: str) -> str:
    """Return an argon2id hash of ``password`` (encoded, self-describing string)."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Return whether ``password`` matches ``password_hash``.

    Never raises: a mismatch or a malformed stored hash is reported as ``False`` so callers
    can treat every failure the same way (avoids leaking *why* authentication failed).
    """
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def generate_session_id() -> str:
    """Return a fresh, unguessable session identifier."""
    return secrets.token_urlsafe(_TOKEN_BYTES)


def generate_csrf_token() -> str:
    """Return a fresh CSRF token (SPEC §13.7)."""
    return secrets.token_urlsafe(_TOKEN_BYTES)
