"""Auth routes: register / login / guest / logout / me (SPEC §13, §11).

Session cookies are httpOnly + SameSite and hold only an opaque id; the session (incl. its
CSRF token) lives server-side in Redis (decision Q1, no JWT). Register/login/guest mint the
CSRF token, so they are themselves CSRF-exempt; logout — a state change on an existing
session — is CSRF-protected and is the demonstrable guarded route this phase.

All error responses carry a machine ``{"code": …}``; the client localizes it.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_current_session_required,
    get_session_store,
    require_csrf,
)
from app.core.config import settings
from app.core.session import SessionData, SessionStore
from app.db.session import get_session
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    GuestResponse,
    LoginRequest,
    MeResponse,
    RegisterRequest,
)
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookie(response: Response, session_id: str) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_id,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=settings.session_cookie_name, path="/")


def _auth_response(user: User, csrf_token: str) -> AuthResponse:
    return AuthResponse(
        user_id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        role=user.role.value,
        csrf_token=csrf_token,
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    response: Response,
    db: AsyncSession = Depends(get_session),
    store: SessionStore = Depends(get_session_store),
) -> AuthResponse:
    try:
        user = await auth_service.register(
            db,
            email=payload.email,
            password=payload.password,
            full_name=payload.full_name,
            phone=payload.phone,
        )
    except auth_service.EmailAlreadyExists as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "auth.email_taken"},
        ) from exc

    session_id, data = await store.create(
        user_id=str(user.id), role=user.role.value, is_guest=False
    )
    _set_session_cookie(response, session_id)
    return _auth_response(user, data.csrf_token)


@router.post("/login")
async def login(
    payload: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_session),
    store: SessionStore = Depends(get_session_store),
) -> AuthResponse:
    try:
        user = await auth_service.authenticate(db, email=payload.email, password=payload.password)
    except auth_service.InvalidCredentials as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "auth.invalid_credentials"},
        ) from exc
    except auth_service.InactiveAccount as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "auth.inactive_account"},
        ) from exc

    session_id, data = await store.create(
        user_id=str(user.id), role=user.role.value, is_guest=False
    )
    _set_session_cookie(response, session_id)
    return _auth_response(user, data.csrf_token)


@router.post("/guest")
async def guest(
    response: Response,
    store: SessionStore = Depends(get_session_store),
) -> GuestResponse:
    """Establish a guest session — a session without an account (decision Q4)."""
    session_id, data = await store.create(user_id=None, role=None, is_guest=True)
    _set_session_cookie(response, session_id)
    return GuestResponse(csrf_token=data.csrf_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    store: SessionStore = Depends(get_session_store),
    _session: SessionData = Depends(require_csrf),
) -> Response:
    """Destroy the current session (CSRF-protected). Idempotent from the client's view.

    ``require_csrf`` has already proven a valid session + CSRF token; delete it server-side
    by its cookie id and clear the cookie.
    """
    session_id = request.cookies.get(settings.session_cookie_name)
    if session_id:
        await store.delete(session_id)
    _clear_session_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me")
async def me(
    session: SessionData = Depends(get_current_session_required),
    db: AsyncSession = Depends(get_session),
) -> MeResponse:
    if session.is_guest or session.user_id is None:
        return MeResponse(is_guest=True, csrf_token=session.csrf_token)

    result = await db.execute(select(User).where(User.id == uuid.UUID(session.user_id)))
    user = result.scalar_one_or_none()
    if user is None:
        # Session references a user that no longer exists — treat as unauthenticated.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "auth.not_authenticated"},
        )
    return MeResponse(
        user_id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        role=user.role.value,
        is_guest=False,
        csrf_token=session.csrf_token,
    )
