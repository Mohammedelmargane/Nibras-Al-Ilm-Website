"""Shared test fixtures.

Two tiers of tests share this file:

* **DB-free units** use the plain ``client`` fixture (ASGI transport, no database) — e.g.
  the ``/health`` tests, which patch their probes.
* **DB tests** (``@pytest.mark.db``) run against a real, throwaway ``nibras_test`` database.
  A session-scoped fixture migrates it to head (exercising the migration chain); each test
  runs inside a transaction that is rolled back afterwards, so no data leaks and no
  truncation is needed. Redis is faked in-process (``fakeredis``), so the suite needs
  Postgres but not a running Redis.

This supersedes T3's "DB round-trips are manual" assumption: Postgres is now a confirmed
local prerequisite (SETUP.md). Missing/unreachable ``TEST_DATABASE_URL`` fails loudly rather
than skipping — a green suite that silently ran nothing is worse than a red one.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import fakeredis
import pytest
from alembic import command
from alembic.config import Config
from app.core import queue as queue_module
from app.core.config import settings
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

_BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def rq_broker(monkeypatch: pytest.MonkeyPatch) -> fakeredis.FakeStrictRedis:
    """Point the RQ broker at a fresh in-memory Redis for every test.

    The request path enqueues real jobs — notification dispatch (Phase-4 T3) and the §9 virus scan
    (Phase-7 T4) — so without this a plain route test reaches for a live Redis. ``queue_is_async``
    stays true, so jobs are **stored and not executed**: the assertion a test wants is that the work
    was handed off, and running a DB-touching job inline would use a second session that cannot see
    this test's uncommitted transaction anyway.
    """
    connection = fakeredis.FakeStrictRedis()
    monkeypatch.setattr(queue_module, "get_queue_connection", lambda: connection)
    return connection


def _database_name(url: str) -> str:
    """The database name from a SQLAlchemy URL (empty string if none)."""
    return make_url(url).database or ""


def _require_test_database(url: str) -> str:
    """Fail loudly unless ``url`` names a throwaway ``*_test`` database.

    A hard stop against the whole class of "tests wrote to nibras_dev" mistakes: if
    ``TEST_DATABASE_URL`` is ever mis-set to the dev (or prod) database, we abort instead of
    migrating and mutating real data. Returns the url unchanged when it is safe.
    """
    name = _database_name(url)
    if not name.endswith("_test"):
        pytest.fail(
            f"Refusing to run DB tests: the test database is {name!r}, which does not end in "
            f"'_test'. TEST_DATABASE_URL must point at a throwaway '*_test' database, never the "
            f"dev/prod database.",
            pytrace=False,
        )
    return url


@pytest.fixture(scope="session", autouse=True)
def _guard_test_database() -> None:
    """At session start, refuse to proceed if a configured test DB is not a ``*_test`` database.

    Runs for every session (autouse). When ``TEST_DATABASE_URL`` is unset the DB-free run
    (``make test-fast``) is fine — the DB fixtures themselves fail loudly if a DB test then needs
    one. When it *is* set, it must be a ``*_test`` database or the whole session aborts here.
    """
    url = settings.test_database_url
    if url:
        _require_test_database(url)


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """An httpx client that drives the FastAPI app in-process (no network, no DB)."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture(scope="session")
def _migrated_test_db() -> Iterator[str]:
    """Migrate ``nibras_test`` to head once per session; yield its URL.

    ``migrations/env.py`` reads ``settings.database_url``, so we point it at the test URL for
    the duration of the upgrade and restore it afterwards.
    """
    test_url = settings.test_database_url
    if not test_url:
        pytest.fail(
            "TEST_DATABASE_URL is not set. DB tests need a separate database, e.g.\n"
            "  createdb nibras_test\n"
            "  TEST_DATABASE_URL=postgresql+asyncpg://nibras:...@localhost:5432/nibras_test",
            pytrace=False,
        )
    # Never migrate/connect a database that is not a throwaway *_test (independent of the
    # autouse guard, so this holds even if that fixture is ever removed).
    _require_test_database(test_url)

    cfg = Config(str(_BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_DIR / "migrations"))

    original_url = settings.database_url
    settings.database_url = test_url
    try:
        command.upgrade(cfg, "head")
    except Exception as exc:  # noqa: BLE001 — turn any driver/connection error into a clear failure
        pytest.fail(
            f"Could not migrate the test database at TEST_DATABASE_URL.\n"
            f"Is Postgres running and is `nibras_test` created?\n  {type(exc).__name__}: {exc}",
            pytrace=False,
        )
    finally:
        settings.database_url = original_url

    yield test_url


@pytest.fixture
async def db_session(_migrated_test_db: str) -> AsyncIterator[AsyncSession]:
    """A session wrapped in a transaction that is rolled back after the test.

    ``join_transaction_mode="create_savepoint"`` makes the code-under-test's ``commit()``
    land on a savepoint inside our outer transaction, so the final rollback discards
    everything the test wrote.
    """
    engine = create_async_engine(_migrated_test_db)
    conn = await engine.connect()
    trans = await conn.begin()
    session = AsyncSession(
        bind=conn,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        await session.close()
        if trans.is_active:
            await trans.rollback()
        await conn.close()
        await engine.dispose()


@pytest.fixture
async def auth_client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """ASGI client with the DB session and session store overridden.

    ``get_session`` yields the rolled-back transaction session; ``get_session_store`` is
    backed by a single in-memory ``fakeredis`` instance so cookies resolve across requests
    within one test.
    """
    from app.api.deps import get_session_store

    fake_redis = fake_aioredis.FakeRedis(decode_responses=True)

    async def _override_get_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _override_get_session_store() -> AsyncIterator[SessionStore]:
        yield SessionStore(fake_redis)

    app.dependency_overrides[get_session] = _override_get_session
    app.dependency_overrides[get_session_store] = _override_get_session_store
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()
