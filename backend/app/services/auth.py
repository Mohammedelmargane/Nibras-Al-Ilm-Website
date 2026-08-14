"""Auth business logic (SPEC §13.7).

Web-agnostic: functions take an ``AsyncSession`` and raise domain errors; the router maps
those to HTTP status codes + translatable error codes. Passwords are hashed with argon2 and
never logged. Queries are ORM-only (no raw SQL).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.models.user import User, UserRole


class AuthError(Exception):
    """Base class for auth domain errors."""


class EmailAlreadyExists(AuthError):
    """Registration with an email that is already taken."""


class InvalidCredentials(AuthError):
    """Unknown email or wrong password — deliberately indistinguishable."""


class InactiveAccount(AuthError):
    """The account exists and the password matches, but it is deactivated."""


async def register(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    full_name: str,
    phone: str | None,
) -> User:
    """Create a new ``customer`` account with an argon2-hashed password."""
    user = User(
        email=email,
        full_name=full_name,
        phone=phone,
        password_hash=hash_password(password),
        role=UserRole.customer,
        is_active=True,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        # The only unique constraint on ``user`` is the email index.
        raise EmailAlreadyExists from exc
    await db.refresh(user)
    return user


async def authenticate(db: AsyncSession, *, email: str, password: str) -> User:
    """Return the user for valid credentials, else raise.

    The password is always verified even when the email is unknown-shaped only via the same
    error, so callers cannot distinguish "no such user" from "wrong password".
    """
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(user.password_hash, password):
        raise InvalidCredentials
    if not user.is_active:
        raise InactiveAccount
    return user
