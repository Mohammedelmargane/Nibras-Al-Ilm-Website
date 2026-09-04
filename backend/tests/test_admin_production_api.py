"""Admin production-file endpoints (SPEC §6, §8, §11, Phase-4 T10).

The staff surface over the manufacturing artefacts: enqueue generation, list what exists, download
the ZIP. The §8 hard gate is asserted at the boundary here (a specific 409 before any work is
queued); the service-side re-check that actually guarantees it lives in ``test_production.py``.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import AsyncIterator

import pytest
from app.api.admin import production as production_api
from app.api.deps import get_redis_client, get_session_store
from app.core.config import settings
from app.core.security import hash_password
from app.core.session import SessionStore
from app.core.storage import LocalStorageBackend, is_public_key
from app.db.session import get_session
from app.main import app
from app.models.order import Order
from app.models.production import ProductionFileKind
from app.models.user import User, UserRole
from app.services import production as service
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_production import _graduate, _seed_class_order, _seed_fonts, _seed_order

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name
PT_PER_MM = 72.0 / 25.4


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


async def _login(
    db: AsyncSession, client: AsyncClient, *, role: UserRole = UserRole.admin
) -> dict[str, str]:
    db.add(
        User(
            email=f"{role.value}@nibras.test",
            full_name=role.value,
            phone=None,
            password_hash=hash_password("staff-pw-123"),
            role=role,
            is_active=True,
        )
    )
    await db.commit()
    resp = await client.post(
        "/auth/login", json={"email": f"{role.value}@nibras.test", "password": "staff-pw-123"}
    )
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


class _FakeJob:
    """Stands in for the RQ job the endpoint enqueues (the worker is not running in tests)."""

    id = "job-123"

    def get_status(self, refresh: bool = True) -> str:
        return "queued"


@pytest.fixture
def captured_enqueue(monkeypatch) -> list[tuple]:
    """Capture the enqueue instead of reaching Redis, as the T3 notification tests do."""
    calls: list[tuple] = []

    def _fake_enqueue(func, *args, **kwargs):
        calls.append((func, args, kwargs))
        return _FakeJob()

    monkeypatch.setattr("app.api.admin.production.queue.enqueue", _fake_enqueue)
    return calls


@pytest.fixture
def storage(tmp_path, monkeypatch) -> LocalStorageBackend:
    """Point the endpoint's storage at a temp root so the ZIP reads real bytes."""
    backend = LocalStorageBackend(str(tmp_path / "media"), "http://testserver/media")
    monkeypatch.setattr("app.api.admin.production.get_storage", lambda: backend)
    return backend


async def test_generation_requires_staff(client, db_session) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session)

    resp = await client.post(f"/admin/orders/{order.order_number}/production-files")
    assert resp.status_code == 401, resp.text
    assert resp.json()["detail"]["code"] == "auth.not_authenticated"

    headers = await _login(db_session, client, role=UserRole.customer)
    resp = await client.post(
        f"/admin/orders/{order.order_number}/production-files", headers=headers
    )
    assert resp.status_code == 403, resp.text  # §11: an account is not staff by having logged in


async def test_generation_is_refused_until_the_proof_is_approved(
    client, db_session, captured_enqueue
) -> None:
    """§8's gate at the boundary: a specific 409, and nothing queued."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, approved=False)
    headers = await _login(db_session, client)

    resp = await client.post(
        f"/admin/orders/{order.order_number}/production-files", headers=headers
    )

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "production.proof_not_approved"
    assert captured_enqueue == []  # no job may be created for an unapproved order


async def test_generation_enqueues_a_job_for_an_approved_order(
    client, db_session, captured_enqueue
) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session)
    headers = await _login(db_session, client)

    resp = await client.post(
        f"/admin/orders/{order.order_number}/production-files", headers=headers
    )

    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["order_number"] == order.order_number
    assert body["job_id"] == "job-123"

    # §6: the *worker* generates; the request only queues it, against this order's id.
    func, args, _ = captured_enqueue[0]
    assert func is service.generate_production_files_job
    assert args == (str(order.id),)


async def test_an_unknown_order_is_404(client, db_session, captured_enqueue) -> None:
    headers = await _login(db_session, client)
    resp = await client.post("/admin/orders/NB-2026-9999/production-files", headers=headers)

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "production.order_not_found"


async def test_the_file_list_reports_what_was_generated(client, db_session, storage) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl")
    await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(f"/admin/orders/{order.order_number}/production-files", headers=headers)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    kinds = [file["kind"] for file in body["files"]]
    assert ProductionFileKind.vinyl_cut.value in kinds
    assert ProductionFileKind.proof.value in kinds
    assert ProductionFileKind.job_sheet.value in kinds
    # §13.5: the listing describes the artefacts and addresses none of them. Neither the storage
    # key (§13.3, always internal) nor the storage URL leaves the server — the id is the handle.
    assert all("storage_key" not in file for file in body["files"])
    assert all("file_url" not in file for file in body["files"])
    assert all(isinstance(file["id"], int) for file in body["files"])


async def test_one_artefact_downloads_through_the_role_check_and_nowhere_else(
    client, db_session, storage
) -> None:
    """§13.5: production files are never publicly reachable — this route is the staff-side door."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl")
    created = await service.generate_for_order(db_session, order.id, storage=storage)
    row = next(file for file in created if file.kind is ProductionFileKind.proof)

    # Without a session it is a 401, exactly like generation.
    anonymous = await client.get(f"/admin/orders/{order.order_number}/production-files/{row.id}")
    assert anonymous.status_code == 401, anonymous.text

    headers = await _login(db_session, client)
    resp = await client.get(
        f"/admin/orders/{order.order_number}/production-files/{row.id}", headers=headers
    )

    assert resp.status_code == 200, resp.text
    assert resp.content == storage.read(row.storage_key)
    assert resp.headers["content-type"].startswith("application/pdf")
    # §13.6: an attachment, and the browser is pinned to the type we declare — half of these are
    # SVG cut files, which would otherwise render as a document.
    assert resp.headers["content-disposition"].startswith("attachment")
    assert resp.headers["x-content-type-options"] == "nosniff"

    # The storage prefix these live under is not one the app serves (app.main's mount).
    assert not is_public_key(row.storage_key)


async def test_an_artefact_cannot_be_reached_through_another_order(
    client, db_session, storage
) -> None:
    """The id is scoped to the order in the path, so guessing one cannot cross an order boundary."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl")
    created = await service.generate_for_order(db_session, order.id, storage=storage)
    other = await _seed_order(db_session, method="vinyl")
    headers = await _login(db_session, client)

    resp = await client.get(
        f"/admin/orders/{other.order_number}/production-files/{created[0].id}", headers=headers
    )

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "production.file_not_found"

    # An id that belongs to no order at all answers identically.
    missing = await client.get(
        f"/admin/orders/{order.order_number}/production-files/999999", headers=headers
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "production.file_not_found"


async def test_the_zip_carries_every_artefact_and_they_measure_correctly(
    client, db_session, storage
) -> None:
    """§15's Phase-4 acceptance, in miniature: the ZIP's members measure at true size."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl")
    created = await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(
        f"/admin/orders/{order.order_number}/production-files.zip", headers=headers
    )

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    assert order.order_number in resp.headers["content-disposition"]

    archive = zipfile.ZipFile(io.BytesIO(resp.content))
    names = archive.namelist()
    assert len(names) == len(created)
    assert any(name.endswith("proof.pdf") for name in names)
    assert any(name.endswith("job_sheet.pdf") for name in names)
    assert any(name.endswith("weeding_guide.pdf") for name in names)
    assert any("cut_" in name and name.endswith(".svg") for name in names)

    # A member re-parses to a real A4 document — the ZIP carries artefacts, not stubs.
    proof = next(name for name in names if name.endswith("proof.pdf"))
    page = PdfReader(io.BytesIO(archive.read(proof))).pages[0]
    assert float(page.mediabox.width) / PT_PER_MM == pytest.approx(210.0, abs=1e-3)
    assert float(page.mediabox.height) / PT_PER_MM == pytest.approx(297.0, abs=1e-3)


async def test_the_zip_is_404_before_anything_is_generated(client, db_session, storage) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session)
    headers = await _login(db_session, client)

    resp = await client.get(
        f"/admin/orders/{order.order_number}/production-files.zip", headers=headers
    )

    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"]["code"] == "production.no_files"


async def test_production_staff_may_generate(client, db_session, captured_enqueue) -> None:
    """§11: `production_staff` is exactly the role this surface exists for."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session)
    headers = await _login(db_session, client, role=UserRole.production_staff)

    resp = await client.post(
        f"/admin/orders/{order.order_number}/production-files", headers=headers
    )
    assert resp.status_code == 202, resp.text


async def test_a_proof_approved_at_of_none_blocks_even_a_paid_order(client, db_session) -> None:
    """The gate is the customer's approval, not the payment (§8)."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, approved=False)
    assert order.proof_approved_at is None

    with pytest.raises(service.ProofNotApproved):
        await service.generate_for_order(db_session, order.id)


async def test_approval_can_be_revoked_between_enqueue_and_render(
    client, db_session, storage
) -> None:
    """Why the service re-checks: a queued job must not render an order whose approval is gone."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session)

    # The job is queued while approved, then the approval is withdrawn (T11's re-proof path).
    order.proof_approved_at = None
    await db_session.flush()

    with pytest.raises(service.ProofNotApproved):
        await service.generate_for_order(db_session, order.id, storage=storage)


async def test_generated_at_is_recorded(client, db_session, storage) -> None:
    await _seed_fonts(db_session)
    order = await _seed_order(db_session)
    # Sampled from the **database** clock, not `datetime.now()`. `generated_at` is a
    # `server_default=func.now()`, and Postgres `now()` is `transaction_timestamp()` — the moment
    # this test's enclosing transaction opened, which is *before* the seeding above. Comparing it
    # to a Python wall clock read after seeding made the assertion fail whenever seeding took
    # longer than the one second of slack a `replace(microsecond=0)` bought, i.e. intermittently
    # and only under load. Both sides now read the same clock.
    before = await db_session.scalar(select(func.now()))

    created = await service.generate_for_order(db_session, order.id, storage=storage)
    await db_session.refresh(created[0])

    assert created[0].generated_at >= before
    assert isinstance(await db_session.get(Order, order.id), Order)


# --- The nested class-order ZIP (§7 item 6, Phase-6 T8) ------------------------------


async def test_the_zip_of_a_class_order_nests_one_folder_per_graduate(
    client, db_session, storage
) -> None:
    """§7 item 6's acceptance, opened out of the archive rather than read off a storage key."""
    await _seed_fonts(db_session)
    names = [_graduate(index) for index in range(1, 61)]
    order = await _seed_class_order(db_session, names)
    created = await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(
        f"/admin/orders/{order.order_number}/production-files.zip", headers=headers
    )
    assert resp.status_code == 200, resp.text

    archive = zipfile.ZipFile(io.BytesIO(resp.content))
    names_in_zip = archive.namelist()
    assert len(names_in_zip) == len(created)

    # Sixty subfolders, zero-padded to the row count's width and named in Arabic (phase-6 Q14).
    folders = {name.split("/")[2] for name in names_in_zip if name.count("/") == 3}
    assert len(folders) == 60
    assert f"01_{names[0].replace(' ', '_')}" in folders
    assert f"60_{names[59].replace(' ', '_')}" in folders

    # …plus the three order-level documents, at the item level and not inside a graduate's folder.
    top = {name.split("/")[-1] for name in names_in_zip if name.count("/") == 2}
    assert top == {"proof.pdf", "job_sheet.pdf", "master_index.pdf"}


async def test_the_zip_lists_the_graduate_folders_in_order(client, db_session, storage) -> None:
    """The zero-padding is what makes a directory listing sort — 060 after 059, not after 006."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, [_graduate(index) for index in range(1, 61)])
    await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(
        f"/admin/orders/{order.order_number}/production-files.zip", headers=headers
    )
    names_in_zip = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()

    indices = [
        int(name.split("/")[2].split("_")[0]) for name in names_in_zip if name.count("/") == 3
    ]
    assert indices == sorted(indices)


async def test_a_graduate_folder_carries_that_units_artefacts_at_true_size(
    client, db_session, storage
) -> None:
    """The manufacturing files in a folder are that graduate's, measured out of the archive."""
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, ["سارة", "أحمد", "مريم"])
    await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(
        f"/admin/orders/{order.order_number}/production-files.zip", headers=headers
    )
    archive = zipfile.ZipFile(io.BytesIO(resp.content))

    for index, name in enumerate(["سارة", "أحمد", "مريم"], start=1):
        folder = f"{order.order_number}/1/{index}_{name}"
        members = [entry for entry in archive.namelist() if entry.startswith(f"{folder}/")]
        assert any(entry.endswith(".svg") for entry in members), folder
        guide = next(entry for entry in members if entry.endswith("weeding_guide.pdf"))
        page = PdfReader(io.BytesIO(archive.read(guide))).pages[0]
        assert float(page.mediabox.width) > 0

    # The three cut files are three different names, not one design filed three times.
    cuts = {archive.read(entry) for entry in archive.namelist() if entry.endswith(".svg")}
    assert len(cuts) == 3


async def test_a_name_that_sanitised_to_nothing_is_a_folder_of_its_index_alone(
    client, db_session, storage
) -> None:
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, ["سارة", "...", "أحمد"])
    await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(
        f"/admin/orders/{order.order_number}/production-files.zip", headers=headers
    )
    folders = {
        name.split("/")[2]
        for name in zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
        if name.count("/") == 3
    }
    assert folders == {"1_سارة", "2", "3_أحمد"}


async def test_two_graduates_with_the_same_name_get_two_folders_in_the_zip(
    client, db_session, storage
) -> None:
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, ["سارة", "سارة"])
    await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(
        f"/admin/orders/{order.order_number}/production-files.zip", headers=headers
    )
    folders = {
        name.split("/")[2]
        for name in zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
        if name.count("/") == 3
    }
    assert folders == {"1_سارة", "2_سارة"}


async def test_the_zip_is_streamed_rather_than_buffered(client, db_session, storage) -> None:
    """A 60-unit archive is hundreds of artefacts; it must not be assembled in memory first.

    Asserted in two places, because neither alone is the claim: the response carries no
    ``Content-Length``, which is what a buffered body would set, and the generator behind it emits
    a member at a time rather than one block at the end. ASGI transport in-process coalesces the
    chunks, so the second half cannot be observed over HTTP.
    """
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, [_graduate(index) for index in range(1, 13)])
    rows = await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    async with client.stream(
        "GET", f"/admin/orders/{order.order_number}/production-files.zip", headers=headers
    ) as resp:
        assert resp.status_code == 200
        assert "content-length" not in resp.headers
        body = b"".join([chunk async for chunk in resp.aiter_bytes()])

    archive = zipfile.ZipFile(io.BytesIO(body))
    assert archive.testzip() is None
    assert len(archive.namelist()) == len(rows)

    members = sorted(
        (
            production_api._member_name(row, width=production_api._folder_width(rows)),
            row.storage_key,
        )
        for row in rows
    )
    chunks = list(production_api._stream_archive(members, storage))
    assert len(chunks) > len(members) // 2  # a chunk per member, not one at the end
    assert zipfile.ZipFile(io.BytesIO(b"".join(chunks))).testzip() is None


# --- Which graduate an artefact belongs to (§11 per-unit panel, phase-6 T15) ---------------------


async def test_the_file_list_says_which_graduate_each_artefact_belongs_to(
    client, db_session, storage
) -> None:
    """The §11 panel groups artefacts the way the ZIP groups them, so the list must carry the unit.

    Without this the staff panel shows a sixty-name order as "Vinyl cut file" sixty times with
    nothing distinguishing them — the kind is the only thing a row used to say about itself.
    """
    await _seed_fonts(db_session)
    names = [_graduate(index) for index in range(1, 13)]
    order = await _seed_class_order(db_session, names)
    await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(f"/admin/orders/{order.order_number}/production-files", headers=headers)
    assert resp.status_code == 200, resp.text
    files = resp.json()["files"]

    # The three order-level documents are rendered once for the whole set (Q15) and belong to no
    # graduate — null, which is also what every pre-Phase-6 row means.
    order_level = {
        ProductionFileKind.proof.value,
        ProductionFileKind.job_sheet.value,
        ProductionFileKind.master_index.value,
    }
    documents = [file for file in files if file["kind"] in order_level]
    assert len(documents) == 3
    assert all(file["unit_index"] is None and file["unit_folder"] is None for file in documents)

    # Every press-floor artefact names its graduate, and the folders are the whole roster.
    units = [file for file in files if file["unit_index"] is not None]
    assert units
    assert {file["unit_index"] for file in units} == set(range(1, 13))
    assert {file["unit_folder"] for file in units} == {
        f"{index:02d}_{name.replace(' ', '_')}" for index, name in enumerate(names, start=1)
    }
    # Still described, never addressed (§13.5) — a folder is the archive's layout, not a key.
    assert all("storage_key" not in file and "file_url" not in file for file in units)


async def test_the_listed_folder_is_the_folder_the_zip_files_that_artefact_under(
    client, db_session, storage
) -> None:
    """One composition, two surfaces: the panel's group heading and the ZIP's directory agree.

    They are composed by the same ``services.production`` helpers from the same two columns, which
    is what this asserts — the archive is opened and its member paths compared to the listing,
    rather than both being read off the same code path.
    """
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, [_graduate(index) for index in range(1, 61)])
    await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    listing = await client.get(
        f"/admin/orders/{order.order_number}/production-files", headers=headers
    )
    zip_resp = await client.get(
        f"/admin/orders/{order.order_number}/production-files.zip", headers=headers
    )
    members = zipfile.ZipFile(io.BytesIO(zip_resp.content)).namelist()

    listed = {file["unit_folder"] for file in listing.json()["files"] if file["unit_folder"]}
    in_zip = {member.split("/")[2] for member in members if member.count("/") == 3}
    assert listed == in_zip
    # Sixty of them, and the padding is the one that makes 60 sort after 59.
    assert len(listed) == 60
    assert all(len(folder.split("_")[0]) == 2 for folder in listed)


async def test_a_name_that_sanitised_to_nothing_is_listed_as_its_index_alone(
    client, db_session, storage
) -> None:
    """The folder can lose the name; the panel then shows what the ZIP shows — the index.

    The sample is ``...`` rather than a lone right-to-left mark, which is what it used to be: a name
    made only of invisible marks now fails the render outright (phase-7 T1 — a graduate with nothing
    to press is a short delivery, not a naming question), so it can no longer stand in for one that
    merely sanitises away. Three dots ink three glyphs and still leave nothing a folder can carry.
    """
    await _seed_fonts(db_session)
    order = await _seed_class_order(db_session, ["...", "سارة"])
    await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(f"/admin/orders/{order.order_number}/production-files", headers=headers)
    folders = {file["unit_index"]: file["unit_folder"] for file in resp.json()["files"]}

    assert folders[1] == "1"
    assert folders[2] == "2_سارة"


async def test_an_ordinary_configured_order_lists_no_units_at_all(
    client, db_session, storage
) -> None:
    """A single garment is not a set: nothing here grows a unit column because Phase 6 exists."""
    await _seed_fonts(db_session)
    order = await _seed_order(db_session, method="vinyl")
    await service.generate_for_order(db_session, order.id, storage=storage)
    headers = await _login(db_session, client)

    resp = await client.get(f"/admin/orders/{order.order_number}/production-files", headers=headers)
    files = resp.json()["files"]

    assert files
    assert all(file["unit_index"] is None and file["unit_folder"] is None for file in files)
