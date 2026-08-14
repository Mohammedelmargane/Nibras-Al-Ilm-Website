"""Auth wire schemas (SPEC §13).

Email is a plain ``str`` (normalised lower-case, lightly validated) rather than Pydantic's
``EmailStr`` to avoid pulling in the ``email-validator`` runtime dependency for Phase 1; a
stricter type can be swapped in later without changing the API shape.

Responses carry a machine ``role`` value and the CSRF token, never a user-facing sentence —
human strings are resolved from message files on the client (Rule: no literals in code).
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

_MIN_PASSWORD_LEN = 8


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=_MIN_PASSWORD_LEN, max_length=1024)
    full_name: str = Field(min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=32)

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        value = value.strip().lower()
        # Light structural check only — full RFC validation is deferred (see module docstring).
        if "@" not in value or value.startswith("@") or value.endswith("@"):
            raise ValueError("invalid email")
        return value


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        return value.strip().lower()


class AuthResponse(BaseModel):
    """Returned on register/login for an authenticated account."""

    user_id: str
    email: str
    full_name: str
    role: str
    csrf_token: str
    is_guest: bool = False


class GuestResponse(BaseModel):
    """Returned when a guest session is established (no account)."""

    csrf_token: str
    is_guest: bool = True


class MeResponse(BaseModel):
    """The current session, for ``GET /auth/me``. Guests report ``user_id=None``."""

    user_id: str | None = None
    email: str | None = None
    full_name: str | None = None
    role: str | None = None
    is_guest: bool
    csrf_token: str
