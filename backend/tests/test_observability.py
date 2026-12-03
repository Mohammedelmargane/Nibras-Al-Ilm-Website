"""Request correlation and DSN-gated error reporting (SPEC §14, §13.7 — phase-7 T19).

Two things are asserted here, and the second is asserted **against the bytes** rather than against a
reading of the options:

* with no DSN the app starts, serves and logs normally — Sentry is optional, not a dependency;
* with one, a deliberate exception reaches the transport carrying the request id and **no** customer
  phone number, no cookie and no capability token.

The PII assertions serialise the outbound event to JSON and search the string. Checking field by
field would only prove that the fields we thought of are clean; the SDK builds most of an event
itself, and the whole point of D2 is that a customer's phone number must not be *anywhere* in it.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest
import sentry_sdk
from app.core.config import settings
from app.core.logging import REDACTED
from app.core.observability import (
    MAX_REQUEST_ID_LENGTH,
    RequestContextMiddleware,
    current_request_id,
    init_sentry,
    scrub_text,
    scrub_url,
    sentry_before_send,
)
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

if TYPE_CHECKING:
    from collections.abc import Iterator

# A DSN whose host is never contacted: the injected transport captures every envelope, so nothing
# leaves the process. The shape has to parse, which is all `sentry_sdk.init` asks of it.
FAKE_DSN = "https://publickey@o0.ingest.example.invalid/1"

# The customer facts a report must never carry. The phone number is not merely PII here — §13.8
# makes it the *credential* for a guest order lookup.
CUSTOMER_PHONE = "+218911234567"
PROOF_TOKEN = "d4f1a9c7b2e6"


class _CapturingTransport(sentry_sdk.Transport):
    """A Sentry transport that keeps envelopes instead of sending them."""

    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict[str, Any]] = []

    def capture_envelope(self, envelope: Any) -> None:
        for item in envelope.items:
            payload = item.payload.json
            if payload is not None:
                self.events.append(payload)

    def flush(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def kill(self) -> None:
        return None


@pytest.fixture
def sentry_transport(monkeypatch: pytest.MonkeyPatch) -> Iterator[_CapturingTransport]:
    """Start Sentry against a capturing transport, and shut it down again afterwards.

    ``sentry_sdk`` state is process-global, so the teardown re-inits with no DSN — otherwise one
    test's client would stay active and every later test in the session would be reporting.
    """
    transport = _CapturingTransport()
    monkeypatch.setattr(settings, "sentry_dsn", FAKE_DSN)
    monkeypatch.setattr(settings, "sentry_environment", "test")
    assert init_sentry(transport=transport) is True
    try:
        yield transport
    finally:
        sentry_sdk.init(dsn=None)


# --------------------------------------------------------------------------------------
# Sentry is optional
# --------------------------------------------------------------------------------------


def test_no_dsn_starts_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The shipped default (Q20/D31): no DSN, no client, no behaviour change."""
    monkeypatch.setattr(settings, "sentry_dsn", "")

    assert init_sentry() is False
    assert sentry_sdk.get_client().is_active() is False


async def test_app_serves_normally_with_no_dsn(client: AsyncClient) -> None:
    """The whole suite runs with no DSN configured, so this asserts what all of it relies on."""
    assert settings.sentry_dsn == ""
    assert (await client.get("/health")).status_code in (200, 503)


def test_traces_are_off_by_default() -> None:
    """§14 asks for error tracking, not performance tracing — every sampled transaction is
    billed."""
    assert settings.sentry_traces_sample_rate == 0.0


def test_environment_falls_back_to_app_env(
    monkeypatch: pytest.MonkeyPatch, sentry_transport: _CapturingTransport
) -> None:
    """An empty SENTRY_ENVIRONMENT must not mean an unlabelled event stream."""
    del sentry_transport
    monkeypatch.setattr(settings, "sentry_environment", "")
    monkeypatch.setattr(settings, "app_env", "staging")

    init_sentry(transport=_CapturingTransport())

    assert sentry_sdk.get_client().options["environment"] == "staging"


def test_the_two_doors_to_the_request_body_are_both_shut(
    sentry_transport: _CapturingTransport,
) -> None:
    """The options that are load-bearing rather than defensive, pinned because both read as safe.

    ``sentry_sdk`` attaches the request **body** independently of ``send_default_pii``
    (``integrations/_wsgi_common.py``), and ``POST /orders/lookup``'s body is a customer's phone
    number. ``include_local_variables`` is the second door onto the same body and the one that
    actually leaked in testing: with it on, FastAPI's ``routing.py`` frame carries the raw request
    bytes into the traceback, so the phone number arrived *after* being correctly redacted out of
    ``request.data``.
    """
    del sentry_transport
    options = sentry_sdk.get_client().options

    assert options["max_request_body_size"] == "never"
    assert options["send_default_pii"] is False
    assert options["include_local_variables"] is False


def test_stack_frames_keep_their_filenames() -> None:
    """Over-scrubbing a traceback is its own defect.

    ``filename`` is on the sensitive-key list because §9's ``original_filename`` is a customer's own
    file name — but a *stack frame's* ``filename`` is our source path, and running the key rule over
    it replaced every frame's file with the marker, leaving a traceback that named nothing.
    """
    event = {
        "exception": {
            "values": [
                {
                    "stacktrace": {
                        "frames": [
                            {
                                "filename": "app/api/orders.py",
                                "function": "lookup",
                                "vars": {"phone": CUSTOMER_PHONE},
                            }
                        ]
                    }
                }
            ]
        }
    }

    frame = sentry_before_send(event, {})["exception"]["values"][0]["stacktrace"]["frames"][0]

    assert frame["filename"] == "app/api/orders.py"
    assert frame["function"] == "lookup"
    # A frame's captured locals are the opposite: whatever the failing function was holding.
    assert frame["vars"]["phone"] == REDACTED


# --------------------------------------------------------------------------------------
# URL scrubbing — §7/§8 capability tokens and §13.5 signatures
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "must_not_contain"),
    [
        (f"https://nibras.ly/proof/{PROOF_TOKEN}", PROOF_TOKEN),
        (f"https://nibras.ly/proof/{PROOF_TOKEN}/file", PROOF_TOKEN),
        (f"https://nibras.ly/class/{PROOF_TOKEN}/entries", PROOF_TOKEN),
        # The frontend's locale-prefixed twins of the same two links.
        (f"https://nibras.ly/ar/proof/{PROOF_TOKEN}", PROOF_TOKEN),
        (f"https://nibras.ly/en/class/{PROOF_TOKEN}", PROOF_TOKEN),
        # §13.5's signed storage URL: the signature is a capability for its whole TTL.
        ("https://nibras.ly/media/assets/x.png?exp=123&sig=deadbeef", "deadbeef"),
    ],
)
def test_capability_material_is_scrubbed_from_urls(url: str, must_not_contain: str) -> None:
    scrubbed = scrub_url(url)

    assert must_not_contain not in scrubbed
    # The diagnostic half survives: which endpoint failed is the reason the URL is on the event.
    assert scrubbed.startswith("https://nibras.ly/")
    assert REDACTED in scrubbed


def test_scrub_keeps_ordinary_urls_and_paths_readable() -> None:
    """Over-scrubbing costs the operator the one field that says what broke."""
    assert (
        scrub_url("https://nibras.ly/orders/NB-2026-0001")
        == "https://nibras.ly/orders/NB-2026-0001"
    )
    assert scrub_url("/catalogue/categories") == "/catalogue/categories"
    assert scrub_url("") == ""
    assert scrub_url("not-a-url") == "not-a-url"


# --------------------------------------------------------------------------------------
# The event scrubber
# --------------------------------------------------------------------------------------


def test_before_send_strips_pii_from_the_whole_event() -> None:
    event: dict[str, Any] = {
        "request": {
            "url": f"https://nibras.ly/proof/{PROOF_TOKEN}",
            "headers": {"Cookie": "nibras_session=abc", "User-Agent": "curl"},
            "data": {"order_number": "NB-2026-0001", "phone": CUSTOMER_PHONE},
        },
        "extra": {
            "customer_name": "Ahmed Ali",
            "original_filename": "Ahmed Ali CV.pdf",
            # §7: a list of dicts — the shape a dict-only walk steps straight over.
            "rows": [{"full_name": "Fatima Q", "row_index": 3}],
        },
        "breadcrumbs": {
            "values": [{"data": {"url": f"https://nibras.ly/class/{PROOF_TOKEN}"}}],
        },
    }

    scrubbed = sentry_before_send(event, {})
    payload = json.dumps(scrubbed, ensure_ascii=False)

    # D2, asserted against the bytes rather than field by field.
    assert CUSTOMER_PHONE not in payload
    assert PROOF_TOKEN not in payload
    assert "nibras_session=abc" not in payload
    assert "Ahmed Ali" not in payload
    assert "Fatima Q" not in payload
    # What survives is what makes the event worth having.
    assert "NB-2026-0001" in payload
    assert "curl" in payload
    assert scrubbed["extra"]["rows"][0]["row_index"] == 3


def test_before_send_tags_the_request_id_when_there_is_one() -> None:
    """Outside a request there is no id to stamp, and inventing one would be a lie."""
    assert current_request_id() is None
    assert "request_id" not in sentry_before_send({}, {}).get("tags", {})


# --------------------------------------------------------------------------------------
# The request id
# --------------------------------------------------------------------------------------


async def test_response_carries_a_request_id(client: AsyncClient) -> None:
    response = await client.get("/health")

    assert response.headers.get("x-request-id")


async def test_client_supplied_request_id_is_adopted(client: AsyncClient) -> None:
    """A reverse proxy (T21's Caddy) mints the id at the edge; adopting it keeps one id per
    request."""
    response = await client.get("/health", headers={"X-Request-ID": "edge-abc123"})

    assert response.headers["x-request-id"] == "edge-abc123"


@pytest.mark.parametrize(
    "supplied",
    [
        "x" * (MAX_REQUEST_ID_LENGTH + 1),  # unbounded ids are a log-flooding primitive
        "abc\r\nX-Evil: 1",  # header splitting / log forging
        "   ",
    ],
)
async def test_unusable_request_id_is_replaced_not_truncated(
    client: AsyncClient, supplied: str
) -> None:
    """A truncated id is a *wrong* id — two requests would silently share it."""
    response = await client.get("/health", headers={"X-Request-ID": supplied})
    returned = response.headers["x-request-id"]

    assert returned != supplied
    assert len(returned) == 32  # a minted uuid4 hex


def _app_that_raises() -> FastAPI:
    """A minimal app whose one route fails, wrapped in the middleware under test.

    The route is a ``POST`` taking a body, because the body is what the interesting half of the
    verify clause is about — it stands in for ``POST /orders/lookup``, whose body is a customer's
    phone number. The exception message itself deliberately carries **no** PII: scrubbing is by key
    and by URL, never by pattern-matching free text, and a test that planted a phone number in an
    error string would be testing a promise this module does not make.
    """
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.post("/boom")
    async def boom(payload: dict[str, Any]) -> None:
        del payload
        raise RuntimeError("deliberate failure")

    return app


async def test_exception_reaches_sentry_with_the_request_id_and_no_customer_phone(
    sentry_transport: _CapturingTransport,
) -> None:
    """T19's verify clause, end to end, against the envelope bytes.

    *"a deliberate exception reaches it with the request id and no customer phone number in the
    payload"* — both halves, on one request that carries a phone number and a session cookie.
    """
    transport = ASGITransport(app=_app_that_raises(), raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as failing_client:
        response = await failing_client.post(
            "/boom",
            json={"order_number": "NB-2026-0001", "phone": CUSTOMER_PHONE},
            headers={"X-Request-ID": "trace-me-42", "Cookie": "nibras_session=abc"},
        )

    assert response.status_code == 500
    sentry_sdk.flush()

    errors = [event for event in sentry_transport.events if event.get("level") == "error"]
    assert errors, "the deliberate exception did not reach the transport"
    assert errors[0]["tags"]["request_id"] == "trace-me-42"

    payload = json.dumps(errors[0], ensure_ascii=False)
    assert CUSTOMER_PHONE not in payload
    assert "nibras_session=abc" not in payload
    # The exception itself still arrives — scrubbing must not cost the diagnosis.
    assert "deliberate failure" in payload


async def test_the_id_is_cleared_between_requests(client: AsyncClient) -> None:
    """The contextvar must not leak past the response, or the next request inherits a stale id."""
    await client.get("/health", headers={"X-Request-ID": "first"})

    assert current_request_id() is None


# --------------------------------------------------------------------------------------
# The two fields that leaked live, after `request.url` was already clean (T19)
# --------------------------------------------------------------------------------------


def test_a_bare_query_string_is_scrubbed() -> None:
    """`request.query_string` is its own event field and is not a URL.

    Found against a real ingest endpoint: `request.url` came through correctly redacted while the
    signature went out in full one key away, because `urlsplit` never sees a bare query string.
    """
    event = {"request": {"query_string": "sig=DEADBEEF&exp=99&page=2"}}

    scrubbed = sentry_before_send(event, {})["request"]["query_string"]

    assert "DEADBEEF" not in scrubbed
    assert "page=2" in scrubbed  # an ordinary parameter is left alone


def test_the_access_log_breadcrumb_is_scrubbed() -> None:
    """uvicorn's access line arrives as a breadcrumb `message` with the whole request in it.

    The second live leak, and the reason capability tokens are matched by **shape** rather than only
    at known keys: nothing about the key `message` says it carries a URL.
    """
    event = {
        "breadcrumbs": {
            "values": [
                {
                    "message": (
                        '127.0.0.1:51798 - "GET /proof/SECRETTOKEN/file'
                        '?sig=DEADBEEF&exp=99 HTTP/1.1" 500'
                    )
                }
            ]
        }
    }

    message = sentry_before_send(event, {})["breadcrumbs"]["values"][0]["message"]

    assert "SECRETTOKEN" not in message
    assert "DEADBEEF" not in message
    # The line still says what happened, which is the reason to keep the breadcrumb at all.
    assert "GET" in message and "500" in message


def test_scrub_text_fires_on_shape_not_on_content() -> None:
    """The boundary of the free-text rule, stated as a test so it is not widened by accident."""
    # A capability token is structurally recognisable, so it goes.
    assert "tok" not in scrub_text("see /class/tok for the roster")
    # A phone number is not, and is deliberately left alone — guessing at PII inside arbitrary
    # strings is a different discipline with a far worse false-positive cost.
    assert CUSTOMER_PHONE in scrub_text(f"gateway rejected {CUSTOMER_PHONE}")
    # An ordinary path is untouched.
    assert scrub_text("GET /catalogue/categories?page=2") == "GET /catalogue/categories?page=2"
