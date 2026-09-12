"""The §8 tokenised proof gate over HTTP (SPEC §8, §13, Phase-4 T11).

"Proof approval happens via a tokenised link requiring no login." These tests hold that literally:
the approval calls carry **no session cookie and no CSRF header**, and the token is the whole
credential. They also hold the other half — that a token which was never valid, or has been
superseded or cleared, is indistinguishable from any other miss (a 404 that leaks nothing).
"""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core.session import SessionStore
from app.core.storage import LocalStorageBackend, is_public_key
from app.db.session import get_session
from app.main import app
from app.models.order import OrderItem, OrderStatus
from app.models.production import ProductionFile, ProductionFileKind
from app.models.setting import Setting
from app.services import production
from app.services import proof as service
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_production import (
    _graduate,
    _seed_class_order,
    _seed_fonts,
    _seed_order,
    _two_panel_canvas,
)

pytestmark = pytest.mark.db


@pytest.fixture
def storage(tmp_path, monkeypatch) -> LocalStorageBackend:
    """The temp root the proof is rendered into — and the one ``/proof/{token}/file`` reads back.

    The route resolves its own backend rather than taking one as an argument (nothing in a
    no-login request could supply it), so the endpoint is pointed at the same root the fixture
    writes to.
    """
    backend = LocalStorageBackend(str(tmp_path / "media"), "http://testserver/media")
    monkeypatch.setattr("app.api.proof.get_storage", lambda: backend)
    return backend


@pytest.fixture(autouse=True)
def notifications(monkeypatch) -> list[dict]:
    """Capture the enqueued notifications instead of reaching Redis (the T3 pattern)."""
    sent: list[dict] = []
    monkeypatch.setattr(
        "app.services.proof.enqueue_notification", lambda **kwargs: sent.append(kwargs)
    )
    return sent


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    fake_redis = fake_aioredis.FakeRedis(decode_responses=True)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    async def _override_store() -> AsyncIterator[SessionStore]:
        yield SessionStore(fake_redis)

    async def _override_redis() -> AsyncIterator[object]:
        yield fake_redis

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_session_store] = _override_store
    app.dependency_overrides[get_redis_client] = _override_redis
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()


async def _sent_order(db: AsyncSession, storage: LocalStorageBackend, **kwargs):
    """A configured order with a proof sent — the state the token exists in."""
    await _seed_fonts(db)
    order = await _seed_order(db, method="vinyl", approved=False, **kwargs)
    order.status = OrderStatus.payment_confirmed
    await db.flush()
    await service.send_proof(db, order, actor="admin", storage=storage)
    await db.flush()
    return order


async def test_sending_a_proof_mints_a_token_renders_the_proof_and_sends_the_link(
    db_session: AsyncSession, storage, notifications
) -> None:
    order = await _sent_order(db_session, storage)

    assert order.status == OrderStatus.proof_sent
    assert order.proof_token and len(order.proof_token) > 20  # opaque capability, not an id
    assert order.proof_sent_at is not None
    assert order.proof_approved_at is None

    # The proof itself was rendered and stored — it is the gate's input, not its output.
    row = await db_session.scalar(
        select(ProductionFile).where(ProductionFile.kind == ProductionFileKind.proof)
    )
    assert row is not None
    assert storage.read(row.storage_key).startswith(b"%PDF")

    # §8: the notification carries the tokenised, no-login link.
    assert notifications[-1]["template"] == "proof_sent"
    assert order.proof_token in notifications[-1]["context"]["proof_url"]
    assert notifications[-1]["context"]["proof_url"].startswith("http")


async def test_the_customer_approves_with_no_session_and_no_csrf(
    client, db_session: AsyncSession, storage, notifications
) -> None:
    """The whole point of §8's tokenised link: no login, no account, no CSRF token."""
    order = await _sent_order(db_session, storage)
    token = order.proof_token

    read = await client.get(f"/proof/{token}")
    assert read.status_code == 200, read.text
    assert read.json()["order_number"] == order.order_number
    assert read.json()["is_pending"] is True
    # §13.5: the address is the tokenised route, never the `production/` storage key behind it.
    proof_url = read.json()["proof_url"]
    assert proof_url.endswith(f"/proof/{token}/file")
    assert "/media/" not in proof_url

    resp = await client.post(f"/proof/{token}/approve")

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "proof_approved"
    assert resp.json()["is_pending"] is False
    await db_session.refresh(order)
    assert order.proof_approved_at is not None  # the gate T10 checks is now open
    assert notifications[-1]["template"] == "proof_approved"


async def test_the_proof_pdf_is_served_by_the_token_and_by_nothing_else(
    client, db_session: AsyncSession, storage
) -> None:
    """§13.5: a proof lives under ``production/``, so the token is the only way to read it."""
    order = await _sent_order(db_session, storage)
    token = order.proof_token

    resp = await client.get(f"/proof/{token}/file")

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert order.order_number in resp.headers["content-disposition"]
    assert resp.content.startswith(b"%PDF")

    # The bytes are the stored artefact, read back through the key that never leaves the server.
    row = await db_session.scalar(
        select(ProductionFile).where(ProductionFile.kind == ProductionFileKind.proof)
    )
    assert row is not None
    assert row.storage_key.startswith("production/")
    assert resp.content == storage.read(row.storage_key)

    # And the mount does not serve that prefix, so the storage address is not a second door.
    assert not is_public_key(row.storage_key)


async def test_the_proof_file_is_the_same_flat_404_without_a_valid_token(
    client, db_session: AsyncSession, storage
) -> None:
    """The file route is an oracle risk like the others: one answer for every failure."""
    order = await _sent_order(db_session, storage)

    for token in ("not-a-real-token", "x" * 43):
        resp = await client.get(f"/proof/{token}/file")
        assert resp.status_code == 404, (token, resp.text)
        assert resp.json()["detail"]["code"] == "proof.not_found"

    # A superseded token stops serving the file the moment a re-proof mints a new one.
    stale = order.proof_token
    await service.send_proof(db_session, order, actor="admin", storage=storage)
    await db_session.flush()
    resp = await client.get(f"/proof/{stale}/file")
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "proof.not_found"


async def test_an_unknown_or_cleared_token_is_a_flat_404(
    client, db_session: AsyncSession, storage
) -> None:
    """Wrong, absent and superseded must be indistinguishable, or the 404 becomes an oracle."""
    order = await _sent_order(db_session, storage)

    for token in ("not-a-real-token", "x" * 43):
        resp = await client.get(f"/proof/{token}")
        assert resp.status_code == 404, (token, resp.text)
        assert resp.json()["detail"]["code"] == "proof.not_found"

    # An empty token is not even a route match — still a 404, still nothing learned.
    assert (await client.get("/proof/")).status_code == 404

    # A superseded token (a re-proof mints a new one) answers exactly the same way.
    stale = order.proof_token
    await service.send_proof(db_session, order, actor="admin", storage=storage)
    await db_session.flush()
    resp = await client.post(f"/proof/{stale}/approve")
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "proof.not_found"


async def test_rejecting_returns_the_order_to_pre_proof_and_kills_the_link(
    client, db_session: AsyncSession, storage, notifications
) -> None:
    order = await _sent_order(db_session, storage)
    token = order.proof_token

    resp = await client.post(f"/proof/{token}/reject", json={"note": "الاسم مكتوب خطأ"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "payment_confirmed"  # back to a pre-proof state (Q9)
    await db_session.refresh(order)
    assert order.proof_token is None  # the rejected proof's link stops working
    assert order.proof_approved_at is None
    assert notifications[-1]["template"] == "proof_rejected"
    assert notifications[-1]["context"]["note"] == "الاسم مكتوب خطأ"

    # And the link really is dead.
    assert (await client.post(f"/proof/{token}/approve")).status_code == 404


async def test_a_proof_cannot_be_approved_twice(client, db_session: AsyncSession, storage) -> None:
    order = await _sent_order(db_session, storage)
    token = order.proof_token

    assert (await client.post(f"/proof/{token}/approve")).status_code == 200
    second = await client.post(f"/proof/{token}/approve")

    assert second.status_code == 409, second.text
    assert second.json()["detail"]["code"] == "proof.not_pending"


async def test_production_generation_is_blocked_until_the_token_is_used(
    client, db_session: AsyncSession, storage
) -> None:
    """The end-to-end shape of §8: the customer's click is what unlocks manufacturing."""
    from app.services import production

    order = await _sent_order(db_session, storage)

    with pytest.raises(production.ProofNotApproved):
        await production.generate_for_order(db_session, order.id, storage=storage)

    assert (await client.post(f"/proof/{order.proof_token}/approve")).status_code == 200
    await db_session.refresh(order)

    created = await production.generate_for_order(db_session, order.id, storage=storage)
    assert created  # now it renders


async def test_a_re_proof_clears_the_previous_approval(db_session: AsyncSession, storage) -> None:
    """Approval belongs to the proof the customer saw, not to the order forever."""
    order = await _sent_order(db_session, storage)
    await service.approve(db_session, order.proof_token)
    assert order.proof_approved_at is not None

    await service.send_proof(db_session, order, actor="admin", storage=storage)

    assert order.status == OrderStatus.proof_sent
    assert order.proof_approved_at is None  # the gate closes again until the new proof is approved


async def test_the_24h_reminder_fires_once_for_a_stale_proof(
    db_session: AsyncSession, storage, notifications
) -> None:
    """§8's auto-reminder: a nudge, not a drip."""
    order = await _sent_order(db_session, storage)
    order.proof_sent_at = datetime.now(UTC) - timedelta(hours=30)
    await db_session.flush()
    notifications.clear()

    assert await service.send_due_reminders(db_session) == 1
    assert notifications[-1]["template"] == "proof_reminder"
    assert order.proof_token in notifications[-1]["context"]["proof_url"]
    assert order.proof_reminder_sent_at is not None

    # A second sweep must not chase the same customer again.
    assert await service.send_due_reminders(db_session) == 0


async def test_the_reminder_window_is_a_setting_and_fresh_proofs_are_left_alone(
    db_session: AsyncSession, storage
) -> None:
    order = await _sent_order(db_session, storage)
    order.proof_sent_at = datetime.now(UTC) - timedelta(hours=3)
    await db_session.flush()

    assert await service.due_reminders(db_session) == []  # 3h < the seeded 24h window

    # Rule 4: the shop shortens the window without a deploy.
    db_session.add(Setting(key=service.REMINDER_HOURS_SETTING, value="2", description="test"))
    await db_session.flush()
    assert [o.id for o in await service.due_reminders(db_session)] == [order.id]


async def test_an_approved_proof_is_never_chased(db_session: AsyncSession, storage) -> None:
    order = await _sent_order(db_session, storage)
    order.proof_sent_at = datetime.now(UTC) - timedelta(hours=48)
    await service.approve(db_session, order.proof_token)
    await db_session.flush()

    assert await service.send_due_reminders(db_session) == 0


async def test_a_class_orders_proof_is_rendered_without_rendering_sixty_stoles(
    db_session: AsyncSession, storage, notifications
) -> None:
    """§8's gate is one page for the customer, not the whole job — the units come after approval.

    The proof is the gate's *input*, so it is rendered before any material is committed. On a class
    order that must not mean building sixty graduates' cut files: ``_item_artefacts`` yields the
    documents first and this consumer abandons the generator at the proof, so nothing per-unit is
    rendered or stored until §6 generation actually runs.
    """
    await _seed_fonts(db_session)
    order = await _seed_class_order(
        db_session, [_graduate(index) for index in range(1, 61)], approved=False
    )
    order.status = OrderStatus.payment_confirmed
    await db_session.flush()
    await service.send_proof(db_session, order, actor="admin", storage=storage)

    rows = (
        (
            await db_session.execute(
                select(ProductionFile)
                .join(OrderItem, ProductionFile.order_item_id == OrderItem.id)
                .where(OrderItem.order_id == order.id)
            )
        )
        .scalars()
        .all()
    )
    assert [row.kind for row in rows] == [ProductionFileKind.proof]
    assert all(row.unit_index is None for row in rows)

    # …and the one page that was rendered carries every graduate the customer is approving (§6).
    reader = PdfReader(BytesIO(storage.read(rows[0].storage_key)))
    assert len(reader.pages) > 1


# --- The proof must show every side of the stole (T34) -------------------------------------------


def _page_count(data: bytes) -> int:
    return len(PdfReader(io.BytesIO(data)).pages)


async def test_the_proof_shows_every_pressed_panel_not_just_the_first(
    db_session: AsyncSession, storage, notifications
) -> None:
    """The §8 gate has to turn on a document that describes the goods.

    `_document_artefacts` renders **one proof per pressed panel**, and `_render_and_store_proof`
    used to take the first and `break`. So a customer approving a three-panel stole was shown one
    side of it, while T10 went on to manufacture all three — found by the product owner on the
    fourth manual pass, who saw the proof render one side and the production files render three.
    """
    gap = 40
    order = await _sent_order(
        db_session,
        storage,
        canvas=_two_panel_canvas(gap_mm=gap),
        panels=(2, gap),
    )

    row = await db_session.scalar(
        select(ProductionFile).where(
            ProductionFile.kind == ProductionFileKind.proof,
            ProductionFile.order_item_id.in_(
                [item.id for item in order.items if item.design_id is not None]
            ),
        )
    )
    assert row is not None
    # One row and one document, whatever the panel count — the customer reads one PDF, and it has
    # a page for each side that will actually be pressed.
    assert _page_count(storage.read(row.storage_key)) == 2


async def test_a_design_that_inks_one_panel_still_gets_a_one_page_proof(
    db_session: AsyncSession, storage, notifications
) -> None:
    """The control, and the reason the count is *inked* panels rather than existing ones.

    A proof page per panel the customer left empty would be a document mostly about nothing. A
    one-element merge also returns its input untouched, so this proof is byte-identical to the
    unmerged render.
    """
    order = await _sent_order(db_session, storage)
    row = await db_session.scalar(
        select(ProductionFile).where(
            ProductionFile.kind == ProductionFileKind.proof,
            ProductionFile.order_item_id.in_(
                [item.id for item in order.items if item.design_id is not None]
            ),
        )
    )
    assert _page_count(storage.read(row.storage_key)) == 1


async def test_the_proof_has_a_page_for_every_panel_the_shop_will_press(
    db_session: AsyncSession, storage, notifications
) -> None:
    """The invariant behind the fix: the customer's document and the press's work agree.

    Asserted as a relationship rather than a number, so it holds for any cut and any design — the
    proof has exactly as many pages as there are panels the pipeline will produce artefacts for.
    """
    gap = 40
    order = await _sent_order(
        db_session, storage, canvas=_two_panel_canvas(gap_mm=gap), panels=(2, gap)
    )
    item = next(item for item in order.items if item.design_id is not None)
    row = await db_session.scalar(
        select(ProductionFile).where(
            ProductionFile.kind == ProductionFileKind.proof,
            ProductionFile.order_item_id == item.id,
        )
    )
    # Counted *before* generating: T10 replaces the pre-approval proof with its own, so the file
    # this row points at is gone by the time the job sheets exist.
    proof_pages = _page_count(storage.read(row.storage_key))

    # The gate is the customer's to open; opened here so the comparison can be made at all.
    order.proof_approved_at = datetime.now(UTC)
    order.status = OrderStatus.proof_approved
    await db_session.flush()
    await production.generate_for_order(db_session, order.id, storage=storage)
    job_sheets = (
        await db_session.scalars(
            select(ProductionFile).where(
                ProductionFile.kind == ProductionFileKind.job_sheet,
                ProductionFile.order_item_id == item.id,
            )
        )
    ).all()
    # One job sheet per pressed panel, so it is the count of what the shop will actually make.
    assert proof_pages == len(job_sheets) == 2
