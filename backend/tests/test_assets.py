"""Customer image upload + the §5.7 DPI report (SPEC §5.7, §3, §13.3/§13.4/§13.6, Rule 4).

The T9 acceptance, exercised against the throwaway ``nibras_test`` database (rolled back per test):
a file's type is decided by its **magic bytes** in both directions — a PNG renamed ``.pdf`` is
accepted, a text file renamed ``.png`` is rejected; the byte cap is a ``Setting`` row, so changing
the row changes the answer (Rule 4 asserted, not assumed); the DPI report says *fail* below 150 and
*warn* between 150 and 300 **at the placed size**; an asset is readable only by its owner, with the
same ``404`` for foreign as for missing; and ``virus_scan_status`` is recorded ``pending`` because
ClamAV is Phase 7 (§9).

A guest session is established over HTTP so the cookie + CSRF token round-trip like a browser's;
``get_redis_client`` and ``get_session_store`` share one ``fakeredis``. Storage is redirected at a
``tmp_path`` so uploads never touch the working tree.
"""

from __future__ import annotations

import base64
import struct
import zlib
from collections.abc import AsyncIterator

import pytest
from app.api.deps import get_redis_client, get_session_store
from app.core.config import settings
from app.core.session import SessionStore
from app.db.session import get_session
from app.main import app
from app.models.setting import Setting
from app.services import assets as asset_service
from fakeredis import aioredis as fake_aioredis
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db

_CSRF = settings.csrf_header_name


def png_bytes(width: int, height: int) -> bytes:
    """A minimal, genuinely parseable greyscale PNG of the given pixel size.

    Built by hand rather than with Pillow so the fixture cannot drift with the library under test:
    these are the bytes ``sniff_image`` sniffs and ``Image.open`` reads its header from.
    """

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    # One filter byte + `width` grey samples per row.
    raw = b"".join(b"\x00" + b"\x80" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _make_client(db_session: AsyncSession) -> AsyncClient:
    """A fresh ASGI client sharing the test DB session + one fakeredis (distinct guest session)."""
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
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def asset_client(
    db_session: AsyncSession,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[AsyncClient]:
    # Uploads land in a temp dir, never the working tree.
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    async with _make_client(db_session) as ac:
        try:
            yield ac
        finally:
            app.dependency_overrides.clear()


async def _guest(client: AsyncClient) -> dict[str, str]:
    resp = await client.post("/auth/guest")
    assert resp.status_code == 200, resp.text
    return {_CSRF: resp.json()["csrf_token"]}


async def _upload(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    filename: str,
    data: bytes,
    content_type: str = "image/png",
):
    return await client.post(
        "/assets",
        headers=headers,
        files={"file": (filename, data, content_type)},
    )


# --- §13.6: the magic bytes decide, in both directions -----------------------------------------


async def test_a_png_renamed_pdf_is_accepted_on_its_magic_bytes(asset_client: AsyncClient) -> None:
    headers = await _guest(asset_client)
    resp = await _upload(
        asset_client,
        headers,
        filename="certificate.pdf",
        data=png_bytes(1200, 800),
        content_type="application/pdf",
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    # Neither the extension nor the declared Content-Type survives; the sniff does (§13.6).
    assert body["mime"] == "image/png"
    assert body["original_filename"] == "certificate.pdf"
    assert body["stored_url"].endswith(".png")


async def test_a_text_file_renamed_png_is_rejected(asset_client: AsyncClient) -> None:
    headers = await _guest(asset_client)
    resp = await _upload(asset_client, headers, filename="logo.png", data=b"not an image at all")
    assert resp.status_code == 415
    assert resp.json()["detail"]["code"] == "asset.unsupported_type"


async def test_valid_magic_bytes_with_a_corrupt_body_is_a_422_not_a_500(
    asset_client: AsyncClient,
) -> None:
    """The sniff only reads the first bytes; a truncated file gets past it and must not crash."""
    headers = await _guest(asset_client)
    truncated = png_bytes(64, 64)[:20]
    resp = await _upload(asset_client, headers, filename="broken.png", data=truncated)
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "asset.unreadable"


# --- Rule 4: the cap is a Setting row -----------------------------------------------------------


async def test_the_byte_cap_comes_from_its_setting_row(
    asset_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    headers = await _guest(asset_client)
    data = png_bytes(200, 200)

    # Accepted under the seeded 10 MiB default (no row present in the test DB → the fallback).
    assert (await _upload(asset_client, headers, filename="a.png", data=data)).status_code == 201

    # Lower the cap below this file and the same upload is refused — the threshold is data (Rule 4).
    db_session.add(Setting(key=asset_service.MAX_IMAGE_BYTES_SETTING, value=str(len(data) - 1)))
    await db_session.flush()
    resp = await _upload(asset_client, headers, filename="a.png", data=data)
    assert resp.status_code == 413
    assert resp.json()["detail"]["code"] == "asset.too_large"


# --- §5.7: the DPI report, at the placed size ---------------------------------------------------


def test_dpi_report_blocks_below_the_floor_and_warns_below_the_warn_level() -> None:
    thresholds = asset_service.DpiThresholds(minimum=150.0, warn=300.0)
    # 1200 px wide: 305 DPI across 100 mm, 218 across 140 mm, 122 across 250 mm.
    ok = asset_service.dpi_report(1200, 800, 100.0, 66.7, thresholds=thresholds)
    warn = asset_service.dpi_report(1200, 800, 140.0, 93.3, thresholds=thresholds)
    fail = asset_service.dpi_report(1200, 800, 250.0, 166.7, thresholds=thresholds)

    assert (ok.status, warn.status, fail.status) == ("ok", "warn", "fail")
    assert ok.effective_dpi == pytest.approx(304.8, abs=0.5)
    assert warn.effective_dpi == pytest.approx(217.7, abs=0.5)
    assert fail.effective_dpi == pytest.approx(121.9, abs=0.5)
    assert fail.is_blocking and not warn.is_blocking


def test_effective_dpi_is_the_worse_axis() -> None:
    """A placement stretched more in one direction is only as sharp as that direction."""
    thresholds = asset_service.DpiThresholds(minimum=150.0, warn=300.0)
    # Sharp across the width (610 DPI), starved down the height (61 DPI).
    report = asset_service.dpi_report(1200, 240, 50.0, 100.0, thresholds=thresholds)
    assert report.dpi_x == pytest.approx(609.6, abs=0.5)
    assert report.dpi_y == pytest.approx(61.0, abs=0.5)
    assert report.effective_dpi == report.dpi_y
    assert report.status == "fail"


def test_a_degenerate_placement_fails_rather_than_dividing_by_zero() -> None:
    thresholds = asset_service.DpiThresholds(minimum=150.0, warn=300.0)
    report = asset_service.dpi_report(1200, 800, 0.0, 10.0, thresholds=thresholds)
    assert report.status == "fail"
    assert report.effective_dpi == 0.0


async def test_the_dpi_report_route_answers_at_the_placed_size(
    asset_client: AsyncClient,
) -> None:
    headers = await _guest(asset_client)
    created = await _upload(asset_client, headers, filename="photo.png", data=png_bytes(1200, 800))
    asset_id = created.json()["id"]

    async def status_at(width_mm: float, height_mm: float) -> str:
        resp = await asset_client.get(
            f"/assets/{asset_id}/dpi-report",
            headers=headers,
            params={"width_mm": width_mm, "height_mm": height_mm},
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["status"]

    # The same asset, three placements — scaling up is what makes it unprintable (§5.7, Q7).
    assert await status_at(100, 66.7) == "ok"
    assert await status_at(140, 93.3) == "warn"
    assert await status_at(250, 166.7) == "fail"


async def test_the_thresholds_come_from_their_setting_rows(
    asset_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Recalibrating the rows changes the verdict for an already-stored asset (Rule 4)."""
    headers = await _guest(asset_client)
    created = await _upload(asset_client, headers, filename="photo.png", data=png_bytes(1200, 800))
    asset_id = created.json()["id"]
    params = {"width_mm": 100, "height_mm": 66.7}

    first = await asset_client.get(f"/assets/{asset_id}/dpi-report", headers=headers, params=params)
    assert first.json()["status"] == "ok"

    # A shop that presses at a higher resolution raises the floor above this placement.
    db_session.add(Setting(key=asset_service.MIN_IMAGE_DPI_SETTING, value="400"))
    await db_session.flush()

    second = await asset_client.get(
        f"/assets/{asset_id}/dpi-report", headers=headers, params=params
    )
    assert second.json()["status"] == "fail"
    assert second.json()["min_dpi"] == 400.0


async def test_the_preflight_record_carries_the_pixels_and_the_placement_limits(
    asset_client: AsyncClient,
) -> None:
    headers = await _guest(asset_client)
    resp = await _upload(asset_client, headers, filename="photo.png", data=png_bytes(1200, 800))
    preflight = resp.json()["preflight_result"]

    assert (preflight["width_px"], preflight["height_px"]) == (1200, 800)
    assert (preflight["min_dpi"], preflight["warn_dpi"]) == (150.0, 300.0)
    # The floor's limit is the widest printable placement; the warn level's is half of it.
    assert preflight["max_placed_width_mm"] == pytest.approx(203.2, abs=0.1)
    assert preflight["ideal_placed_width_mm"] == pytest.approx(101.6, abs=0.1)
    # Placing it exactly at the recorded maximum still clears the floor.
    report = asset_service.dpi_report(
        1200,
        800,
        preflight["max_placed_width_mm"],
        preflight["max_placed_height_mm"],
        thresholds=asset_service.DpiThresholds(minimum=150.0, warn=300.0),
    )
    assert report.status != "fail"


# --- §3 / §9 / §13.3: what the row records ------------------------------------------------------


async def test_a_fresh_upload_is_recorded_as_pending_a_virus_scan(
    asset_client: AsyncClient,
) -> None:
    """ClamAV is Phase 7 (§9); the column exists now so the scanner has somewhere to write."""
    headers = await _guest(asset_client)
    resp = await _upload(asset_client, headers, filename="photo.png", data=png_bytes(64, 64))
    assert resp.json()["virus_scan_status"] == "pending"


async def test_the_response_carries_a_url_and_no_bytes(asset_client: AsyncClient) -> None:
    headers = await _guest(asset_client)
    data = png_bytes(64, 64)
    resp = await _upload(asset_client, headers, filename="photo.png", data=data)
    body = resp.json()

    assert body["stored_url"].startswith("http")
    assert body["size_bytes"] == len(data)
    # Never base64, and never the internal storage handle (§13.3).
    assert "storage_key" not in body
    assert "data:image" not in resp.text
    assert base64.b64encode(data[:32]).decode() not in resp.text


# --- Ownership: the anti-enumeration boundary ---------------------------------------------------


async def test_an_asset_is_readable_only_by_its_owner(
    asset_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = await _guest(asset_client)
    asset_id = (
        await _upload(asset_client, headers, filename="photo.png", data=png_bytes(64, 64))
    ).json()["id"]
    assert (await asset_client.get(f"/assets/{asset_id}", headers=headers)).status_code == 200

    # A second, unrelated guest session sees the same 404 as for a missing asset.
    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    async with _make_client(db_session) as other:
        other_headers = await _guest(other)
        foreign = await other.get(f"/assets/{asset_id}", headers=other_headers)
        missing = await other.get(
            "/assets/00000000-0000-0000-0000-000000000000", headers=other_headers
        )
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()


async def test_the_dpi_report_is_owner_scoped_too(
    asset_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = await _guest(asset_client)
    asset_id = (
        await _upload(asset_client, headers, filename="photo.png", data=png_bytes(1200, 800))
    ).json()["id"]

    monkeypatch.setattr(settings, "storage_local_root", str(tmp_path))
    async with _make_client(db_session) as other:
        other_headers = await _guest(other)
        resp = await other.get(
            f"/assets/{asset_id}/dpi-report",
            headers=other_headers,
            params={"width_mm": 100, "height_mm": 66.7},
        )
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "asset.not_found"


# --- §13.4: uploads are rate-limited ------------------------------------------------------------


async def test_uploads_are_rate_limited(
    asset_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "asset_upload_rate_limit_max", 2)
    headers = await _guest(asset_client)
    data = png_bytes(32, 32)

    for _ in range(2):
        assert (
            await _upload(asset_client, headers, filename="a.png", data=data)
        ).status_code == 201
    limited = await _upload(asset_client, headers, filename="a.png", data=data)
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "asset.rate_limited"
