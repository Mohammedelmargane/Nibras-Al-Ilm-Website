"""The §14 storefront cache-invalidation webhook (phase-7 T22).

Two halves, because there are two ways this feature can be broken and they fail differently:
the **delivery** (does the right request reach the site, and is a failure findable?) and the
**trigger** (does an admin catalogue write actually queue one, carrying the slugs it retired?).

Neither half is observable from a page — a cache that silently stopped refreshing looks exactly
like one that is working — so both are asserted here rather than in a walkthrough.
"""

from __future__ import annotations

import json

import httpx
import pytest
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.security import hash_password
from app.models.catalogue import Category, ProductType
from app.models.user import User, UserRole
from app.services import revalidation
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture
def enabled(monkeypatch: pytest.MonkeyPatch) -> str:
    """Switch the webhook on for a test. It ships off (empty secret)."""
    monkeypatch.setattr(settings, "web_revalidate_secret", "s3cret")
    return "s3cret"


class _Recorder:
    """Stands in for ``httpx.AsyncClient``, capturing the one call the service makes."""

    def __init__(self, *, status_code: int = 200, raises: Exception | None = None) -> None:
        self.status_code = status_code
        self.raises = raises
        self.calls: list[dict[str, object]] = []

    def __call__(self, **kwargs: object) -> _Recorder:
        self.calls.append({"client": kwargs})
        return self

    async def __aenter__(self) -> _Recorder:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def post(self, url: str, **kwargs: object) -> httpx.Response:
        self.calls[-1].update({"url": url, **kwargs})
        if self.raises is not None:
            raise self.raises
        return httpx.Response(self.status_code, request=httpx.Request("POST", url))

    @property
    def posted(self) -> list[dict[str, object]]:
        """Only the calls that actually reached ``post`` — a client opened and never used is not
        a request."""
        return [call for call in self.calls if "url" in call]


def _install(monkeypatch: pytest.MonkeyPatch, recorder: _Recorder) -> _Recorder:
    monkeypatch.setattr(httpx, "AsyncClient", recorder)
    return recorder


# --- Delivery ------------------------------------------------------------------------------


async def test_an_unconfigured_deployment_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Empty secret is the shipped default and must mean *no network call at all*.

    The same gate shape as ``SENTRY_DSN`` (D31): a shop that has not configured this is not
    broken, it is simply relying on the hour-long backstop.
    """
    monkeypatch.setattr(settings, "web_revalidate_secret", "")
    recorder = _install(monkeypatch, _Recorder())

    await revalidation.deliver_revalidation(["stole-classic"], ["graduation"])

    assert recorder.posted == []
    assert revalidation.revalidation_enabled() is False


async def test_the_request_carries_the_slugs_and_the_secret_header(
    monkeypatch: pytest.MonkeyPatch, enabled: str
) -> None:
    recorder = _install(monkeypatch, _Recorder())

    await revalidation.deliver_revalidation(["stole-classic"], ["graduation"])

    assert len(recorder.posted) == 1
    call = recorder.posted[0]
    assert call["url"] == f"{settings.public_web_base_url.rstrip('/')}/api/revalidate"
    assert call["json"] == {"products": ["stole-classic"], "categories": ["graduation"]}
    # The secret travels in a header, never the query string — `scrub_text` strips `token=` out of
    # logged URLs precisely because query strings reach access logs.
    assert call["headers"] == {revalidation.SECRET_HEADER: enabled}
    # Bounded: this call is awaited inside the admin's request, so an unreachable site must slow a
    # save rather than hang it.
    assert call["client"]["timeout"] == settings.web_revalidate_timeout_seconds


async def test_the_body_names_slugs_and_never_a_cache_tag(
    monkeypatch: pytest.MonkeyPatch, enabled: str
) -> None:
    """The tag vocabulary (`catalogue:product:<slug>`) belongs to `frontend/lib/seo/tags.ts`.

    If a tag string ever appears in this payload, the two tiers have started sharing a literal
    format with nothing checking they agree — the drift `core/arabic.py` and `_TOKEN_PATH_PARENTS`
    are each documented guards against.
    """
    recorder = _install(monkeypatch, _Recorder())

    await revalidation.deliver_revalidation(["stole-classic"], ["graduation"])

    assert "catalogue:" not in json.dumps(recorder.posted[0]["json"])


@pytest.mark.parametrize(
    "recorder",
    [
        _Recorder(status_code=401),
        _Recorder(raises=httpx.ConnectError("connection refused")),
    ],
    ids=["rejected", "unreachable"],
)
async def test_a_failed_delivery_is_logged_and_never_raised(
    monkeypatch: pytest.MonkeyPatch,
    enabled: str,
    capsys: pytest.CaptureFixture[str],
    recorder: _Recorder,
) -> None:
    """A stale storefront must not become a failed admin save — but it must be findable.

    The 401 case is the realistic one: it is what a secret mismatch between the two tiers looks
    like, and without a log line it looks like nothing at all.
    """
    _install(monkeypatch, recorder)
    configure_logging("INFO")
    capsys.readouterr()

    await revalidation.deliver_revalidation(["stole-classic"], [])  # must not raise

    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["event"] == "web.revalidate.failed"
    assert line["level"] == "error"
    assert line["products"] == ["stole-classic"]


async def test_a_successful_delivery_says_what_it_dropped(
    monkeypatch: pytest.MonkeyPatch, enabled: str, capsys: pytest.CaptureFixture[str]
) -> None:
    _install(monkeypatch, _Recorder())
    configure_logging("INFO")
    capsys.readouterr()

    await revalidation.deliver_revalidation(["stole-classic"], ["graduation"])

    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["event"] == "web.revalidate.sent"
    assert line["products"] == ["stole-classic"]
    assert line["categories"] == ["graduation"]


# --- What a request asks for ----------------------------------------------------------------


async def test_nothing_is_sent_when_there_is_nothing_to_drop(
    monkeypatch: pytest.MonkeyPatch, enabled: str
) -> None:
    recorder = _install(monkeypatch, _Recorder())
    await revalidation.request_catalogue_revalidation()
    assert recorder.posted == []


async def test_the_slugs_are_de_duplicated_and_ordered(
    monkeypatch: pytest.MonkeyPatch, enabled: str
) -> None:
    """So the same edit always produces the same request, whatever order the caller collected in."""
    recorder = _install(monkeypatch, _Recorder())

    await revalidation.request_catalogue_revalidation(
        products=["b", "a", "a"], categories=["graduation"]
    )

    assert recorder.posted[0]["json"] == {
        "products": ["a", "b"],
        "categories": ["graduation"],
    }


# --- The trigger: an admin write invalidates what it touched --------------------------------


async def _seed_categories(db: AsyncSession) -> tuple[Category, Category]:
    first = Category(slug="graduation", name_ar="تخرج", name_en="Graduation", sort_order=0)
    second = Category(slug="signage", name_ar="لافتات", name_en="Signage", sort_order=1)
    db.add_all([first, second])
    await db.flush()
    return first, second


async def _login_admin(db: AsyncSession, client: AsyncClient) -> dict[str, str]:
    db.add(
        User(
            email="admin@nibras.test",
            full_name="Admin",
            phone=None,
            password_hash=hash_password("admin-pw-123"),
            role=UserRole.admin,
            is_active=True,
        )
    )
    await db.commit()
    resp = await client.post(
        "/auth/login", json={"email": "admin@nibras.test", "password": "admin-pw-123"}
    )
    assert resp.status_code == 200, resp.text
    return {"X-CSRF-Token": resp.json()["csrf_token"]}


async def _create_product(
    client: AsyncClient, headers: dict[str, str], *, slug: str, category_id: int
) -> int:
    resp = await client.post(
        "/admin/products",
        headers=headers,
        json={
            "category_id": category_id,
            "slug": slug,
            "name_ar": "وشاح",
            "name_en": "Stole",
            "type": ProductType.standard.value,
            "base_price": 45_000,
            "is_active": True,
        },
    )
    assert resp.status_code == 201, resp.text
    return int(resp.json()["id"])


def _dropped(recorder: _Recorder) -> list[object]:
    """The bodies the API actually posted to the site, in order."""
    return [call["json"] for call in recorder.posted]


@pytest.mark.db
async def test_an_admin_edit_invalidates_the_product_and_its_listing(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    enabled: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _install(monkeypatch, _Recorder())
    headers = await _login_admin(db_session, auth_client)
    category, _ = await _seed_categories(db_session)
    await db_session.commit()
    product_id = await _create_product(
        auth_client, headers, slug="stole-classic", category_id=category.id
    )

    resp = await auth_client.patch(
        f"/admin/products/{product_id}", headers=headers, json={"base_price": 50000}
    )
    assert resp.status_code == 200, resp.text

    # The listing as well as the page: a category page shows the price it just changed.
    assert _dropped(recorder)[-1] == {
        "products": ["stole-classic"],
        "categories": ["graduation"],
    }


@pytest.mark.db
async def test_a_renamed_slug_retires_its_old_url_too(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    enabled: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one case the obvious implementation gets wrong.

    Invalidating only the row's *current* slug leaves the page cached under the slug it used to
    have — a URL that is now a 404 on the API still serving the old product for the full backstop.
    """
    recorder = _install(monkeypatch, _Recorder())
    headers = await _login_admin(db_session, auth_client)
    category, _ = await _seed_categories(db_session)
    await db_session.commit()
    product_id = await _create_product(
        auth_client, headers, slug="old-slug", category_id=category.id
    )

    resp = await auth_client.patch(
        f"/admin/products/{product_id}", headers=headers, json={"slug": "new-slug"}
    )
    assert resp.status_code == 200, resp.text

    assert _dropped(recorder)[-1] == {
        "products": ["new-slug", "old-slug"],
        "categories": ["graduation"],
    }


@pytest.mark.db
async def test_moving_a_product_invalidates_the_listing_it_left(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    enabled: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorder = _install(monkeypatch, _Recorder())
    headers = await _login_admin(db_session, auth_client)
    first, second = await _seed_categories(db_session)
    await db_session.commit()
    product_id = await _create_product(
        auth_client, headers, slug="stole-classic", category_id=first.id
    )

    resp = await auth_client.patch(
        f"/admin/products/{product_id}", headers=headers, json={"category_id": second.id}
    )
    assert resp.status_code == 200, resp.text

    assert _dropped(recorder)[-1] == {
        "products": ["stole-classic"],
        "categories": ["graduation", "signage"],
    }


@pytest.mark.db
async def test_an_unconfigured_deployment_queues_nothing_on_an_admin_edit(
    db_session: AsyncSession,
    auth_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Off means off all the way back to the write path — no request leaves the API at all."""
    monkeypatch.setattr(settings, "web_revalidate_secret", "")
    recorder = _install(monkeypatch, _Recorder())
    headers = await _login_admin(db_session, auth_client)
    category, _ = await _seed_categories(db_session)
    await db_session.commit()
    product_id = await _create_product(
        auth_client, headers, slug="stole-classic", category_id=category.id
    )

    resp = await auth_client.patch(
        f"/admin/products/{product_id}", headers=headers, json={"base_price": 50000}
    )
    assert resp.status_code == 200, resp.text

    assert _dropped(recorder) == []
