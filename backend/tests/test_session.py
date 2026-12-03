"""Redis-backed session store (SPEC §13.7). Uses fakeredis — no live Redis, no DB."""

from __future__ import annotations

import pytest
from app.core.session import SessionStore
from fakeredis import aioredis as fake_aioredis


@pytest.fixture
def store() -> SessionStore:
    return SessionStore(fake_aioredis.FakeRedis(decode_responses=True))


async def test_create_then_get_roundtrip(store: SessionStore) -> None:
    session_id, data = await store.create(user_id="u1", role="customer", is_guest=False)
    assert session_id
    assert data.csrf_token

    fetched = await store.get(session_id)
    assert fetched is not None
    assert fetched.user_id == "u1"
    assert fetched.role == "customer"
    assert fetched.is_guest is False
    assert fetched.csrf_token == data.csrf_token


async def test_guest_session_has_no_user_or_role(store: SessionStore) -> None:
    session_id, _ = await store.create(user_id=None, role=None, is_guest=True)
    fetched = await store.get(session_id)
    assert fetched is not None
    assert fetched.is_guest is True
    assert fetched.user_id is None
    assert fetched.role is None


async def test_get_unknown_returns_none(store: SessionStore) -> None:
    assert await store.get("no-such-session") is None


async def test_delete_removes_session(store: SessionStore) -> None:
    session_id, _ = await store.create(user_id="u1", role="customer", is_guest=False)
    await store.delete(session_id)
    assert await store.get(session_id) is None
