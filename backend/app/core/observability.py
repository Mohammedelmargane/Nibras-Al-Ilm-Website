"""Request correlation and error reporting (SPEC §14, §13.7 — Phase-7 T19).

§14 asks for *"structured JSON logging, Sentry, and a /health endpoint"* as one thing. Two of the
three already existed; this module is the third, plus the correlation id that makes any of them
answer the question a shop actually asks — *"it broke when I clicked pay"*.

Three pieces, in dependency order:

* :class:`RequestContextMiddleware` — gives every request an id, binds it so every log line in that
  request carries it, returns it on the response, and writes **one structured line when a request
  fails**. Before this, an unhandled exception printed uvicorn's traceback to stderr with nothing
  tying it to a request.
* :func:`sentry_before_send` — the scrubber every outbound event passes through.
* :func:`init_sentry` — DSN-gated setup. **No DSN, no Sentry** (Q20/D31): the shop has no account,
  so the structured logs are the error tracker and this stays inert until a DSN appears.

**The sensitivity rule is written down once.** The scrubber asks
:func:`app.core.logging.is_sensitive_key`, the same predicate the log redactor uses — a redaction
list kept in two places is one that eventually disagrees with itself, and the half that drifts is
the half nobody reads.

**Sentry's defaults are not sufficient here, and none of the three reasons is in its docs.**
Each was found by pointing the finished code at a real ingest endpoint and reading the
**decompressed** envelope — a check that proves nothing against the compressed bytes, which is how
the first attempt at it passed while leaking:

1. ``sentry_sdk`` attaches the request **body** independently of ``send_default_pii``
   (``integrations/_wsgi_common.py``: ``attach_request_body = True`` unless
   ``max_request_body_size`` is ``"never"``). ``POST /orders/lookup``'s body is a customer's phone
   number, which §13.8 makes the *credential* for a guest order — not merely PII.
2. That same body then arrives **through the traceback**: with ``include_local_variables`` at its
   default ``True``, FastAPI's own ``routing.py`` frame holds the raw request bytes. The phone
   number reached the event *after* being correctly redacted out of ``request.data``.
3. Capability tokens ride out in fields that are **not URL-shaped**: ``request.query_string`` is a
   bare query string, and a breadcrumb's ``message`` is uvicorn's access line with the whole request
   in the middle of it. Hence :func:`scrub_text`, which matches the shape anywhere in any string.

So (1) and (2) are refused at the option and (3) is scrubbed on the way out. The layers protect
against different mistakes: the options against the SDK's defaults, the scrubber against our own
future log calls.
"""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import sentry_sdk
import structlog

from app.core.config import settings
from app.core.logging import REDACTED, get_logger, is_sensitive_key

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

_logger = get_logger(__name__)

#: The response/request header carrying the correlation id. ``X-Request-ID`` is the de-facto
#: spelling every reverse proxy already understands, so Caddy (T21) can mint one at the edge and
#: this middleware will adopt it rather than inventing a second id for the same request.
REQUEST_ID_HEADER = "x-request-id"

#: Longest client-supplied id we will adopt. A header is attacker-controlled and ends up in every
#: log line for the request, so an unbounded one is a log-flooding primitive. Anything longer is
#: replaced by a minted id rather than truncated — a truncated id is a *wrong* id, and two different
#: requests would silently share it.
MAX_REQUEST_ID_LENGTH = 64

#: Query parameters that are capability material rather than data: §13.5's storage signature and its
#: expiry (`core.storage.SIGNED_URL_*_PARAM`). Named here rather than imported so this module stays
#: importable without the storage backend — and because scrubbing is a superset by design: it should
#: err towards redacting a parameter that turned out to be harmless.
_SENSITIVE_QUERY_PARAMS = frozenset({"sig", "exp", "token", "share_token"})

#: URL path segments whose **next** segment is a capability token: §8's proof link and §7's class
#: link. Both hand their bearer a customer's order or a class roster with no session at all, so a
#: stack trace carrying one is a stack trace carrying the credential.
_TOKEN_PATH_PARENTS = frozenset({"proof", "class"})

#: Event keys whose values are URLs. Sentry puts the request URL on ``request.url`` and a fetch
#: breadcrumb's on ``breadcrumb.data.url``; ``from``/``to`` are a navigation breadcrumb's pair.
_URL_KEYS = frozenset({"url", "from", "to", "http.url", "referer", "referrer"})

_request_id: ContextVar[str | None] = ContextVar("nibras_request_id", default=None)


def current_request_id() -> str | None:
    """The id of the request being served on this task, or ``None`` outside one.

    Read by :func:`sentry_before_send` so an event picks the id up without the middleware needing to
    know Sentry exists — the dependency runs one way only, which is what lets the middleware work
    unchanged when no DSN is configured (the shipped case).
    """
    return _request_id.get()


def _resolve_request_id(scope: Scope) -> str:
    """Adopt the client's ``X-Request-ID`` when it is sane, otherwise mint one."""
    for raw_name, raw_value in scope.get("headers", []):
        if raw_name.decode("latin-1").lower() != REQUEST_ID_HEADER:
            continue
        candidate = raw_value.decode("latin-1").strip()
        # Printable ASCII only: the id is echoed into a response header and into every log line, so
        # a control character would be a header-splitting and log-forging primitive at once.
        if candidate and len(candidate) <= MAX_REQUEST_ID_LENGTH and candidate.isprintable():
            return candidate
        break
    return uuid.uuid4().hex


class RequestContextMiddleware:
    """Give each request an id, bind it to the logs, echo it back, and log a failure once.

    **Pure ASGI, deliberately not** ``BaseHTTPMiddleware``. That class runs the downstream app in a
    *separate task*, and ``contextvars`` are per-task — so the id bound here would not be visible to
    a log line written by the endpoint, which is the entire point. Written at this level it shares
    the endpoint's task and ``structlog.contextvars`` works as documented.

    Mounted **outermost** (added after CORS in ``app.main``), so the id exists before anything else
    can fail and every response that reaches the client carries it.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        request_id = _resolve_request_id(scope)
        token = _request_id.set(request_id)
        structlog.contextvars.bind_contextvars(request_id=request_id)
        # **Sentry needs telling separately, and the reason is ordering.** Its integration wraps the
        # *whole* app from outside this middleware, so it captures the exception after `finally` has
        # already reset the contextvar — `sentry_before_send` reading `current_request_id()` finds
        # nothing. Writing the tag onto the per-request isolation scope (which that same outer
        # wrapper forked) makes the id part of the event before it is ever built.
        #
        # Guarded on an active client because with no DSN there is no per-request scope to fork:
        # the write would land on the process-wide default scope and grow a tag per request forever.
        if sentry_sdk.get_client().is_active():
            sentry_sdk.set_tag("request_id", request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                headers.append((REQUEST_ID_HEADER.encode("latin-1"), request_id.encode("latin-1")))
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            # The one structured record that a request failed. With no Sentry configured — which is
            # what the shop runs (D31) — this line *is* the error tracker, so it carries enough to
            # find the request again and nothing that would put a customer in the log sink: the
            # method and path, never the query string or the body.
            _logger.error(
                "request.failed",
                method=scope.get("method"),
                path=scope.get("path"),
                exc_info=True,
            )
            raise
        finally:
            structlog.contextvars.unbind_contextvars("request_id")
            _request_id.reset(token)

        return None


def scrub_url(url: str) -> str:
    """Replace capability material in ``url`` — the §7/§8 token segment and the §13.5 signature.

    ``/proof/abc123/file`` → ``/proof/***redacted***/file``; ``?sig=…&exp=…`` → both redacted. The
    path and the shape survive, because *which endpoint failed* is the whole diagnostic value of the
    URL, and the token is the only part that is a secret.

    A non-URL string is returned untouched: this runs over event values that are only *probably*
    URLs, and mangling an ordinary string would be worse than leaving it.
    """
    if not url or "/" not in url:
        return url
    try:
        parts = urlsplit(url)
    except ValueError:
        # An unparseable URL cannot be scrubbed safely, and a value we cannot reason about is not
        # one to hand to an error tracker.
        return REDACTED

    segments = parts.path.split("/")
    for index, segment in enumerate(segments[:-1]):
        # The token is the segment *after* `proof`/`class`. Locale-prefixed frontend paths
        # (`/ar/proof/<token>`) match on the same rule, since only the parent segment is checked.
        if segment.lower() in _TOKEN_PATH_PARENTS and segments[index + 1]:
            segments[index + 1] = REDACTED

    query = parts.query
    if query:
        query = urlencode(
            [
                (key, REDACTED if key.lower() in _SENSITIVE_QUERY_PARAMS else value)
                for key, value in parse_qsl(query, keep_blank_values=True)
            ],
            # `safe="*"` so the marker stays legible as `***redacted***` rather than arriving as
            # `%2A%2A%2Aredacted%2A%2A%2A`, which reads like a mangled value instead of a removed
            # one.
            safe="*",
        )

    return urlunsplit((parts.scheme, parts.netloc, "/".join(segments), query, parts.fragment))


#: The same two rules as :func:`scrub_url`, written to match a URL **embedded in a longer string**.
#: Needed because two event fields carry request material that is not a URL value:
#: ``request.query_string`` (a bare query string, which `urlsplit` never sees), and a breadcrumb's
#: ``message`` — uvicorn's access-log line, which the logging integration captures verbatim and
#: which contains the whole request line, token, signature and all. Both were found live at T19,
#: after `request.url` had been correctly scrubbed.
#
# **Both are derived from the frozensets above, never written out a second time.** A new
# capability-in-the-URL route adds one segment to ``_TOKEN_PATH_PARENTS`` and both the parser form
# and the regex form learn it together — two hand-maintained copies of the same list would be one
# edit away from a token that is scrubbed on `request.url` and sent in the clear on a breadcrumb.
_TOKEN_PATH_RE = re.compile(
    rf"/({'|'.join(sorted(_TOKEN_PATH_PARENTS))})/[^/?#\s\"']+", re.IGNORECASE
)
_SENSITIVE_PARAM_RE = re.compile(
    rf"\b({'|'.join(sorted(_SENSITIVE_QUERY_PARAMS))})=[^&\s\"'#]*", re.IGNORECASE
)


def scrub_text(text: str) -> str:
    """Redact capability material wherever it appears inside ``text``.

    **This is the one place free text is pattern-matched, and only for capability tokens** — never
    for PII values. The distinction is that a `/proof/<token>` path and a `sig=` parameter are
    *structurally* recognisable, so the rule fires on a shape rather than on a guess about content;
    a phone number in an exception message is not, and is deliberately left alone (see
    :func:`_scrub`).
    """
    text = _TOKEN_PATH_RE.sub(lambda m: f"/{m.group(1)}/{REDACTED}", text)
    return _SENSITIVE_PARAM_RE.sub(lambda m: f"{m.group(1)}={REDACTED}", text)


def _scrub_frame(frame: Any) -> Any:
    """Scrub one stack frame's captured locals, and **only** its locals.

    A frame's own fields are the SDK's structure, not our data: ``filename``, ``abs_path``,
    ``function``, ``lineno`` and the source-context lines. Running the key rule over them was a real
    regression the T19 tests caught — ``filename`` is on the sensitive list because §9's
    ``original_filename`` is a customer's own file name, and applying it here replaced
    **every frame's source file** with the marker, leaving a traceback that named nothing.

    ``vars`` is the opposite: whatever the failing function happened to be holding, which is exactly
    where a customer's data sits. :func:`init_sentry` turns local capture off, so this is
    normally an empty branch — it stays because a frame with locals must be scrubbed if anyone
    ever turns them back on, and a silent hole is worse than a redundant guard.
    """
    if not isinstance(frame, dict):
        return _scrub(frame)
    return {k: _scrub(v, key=str(k)) if k == "vars" else v for k, v in frame.items()}


def _scrub(value: Any, *, key: str | None = None) -> Any:
    """Recursively redact sensitive keys and scrub URLs anywhere in an event.

    Recurses through **lists as well as dicts**: Sentry's ``breadcrumbs.values`` and
    ``exception.values`` are lists of dicts, so a dict-only walk would leave the richest part of an
    event unscrubbed.

    **PII is scrubbed by key; capability tokens are scrubbed by shape.** The two are treated
    differently on purpose. A phone number formatted into an exception message survives this —
    guessing at PII inside arbitrary strings is a different discipline with a far worse
    false-positive cost, and this codebase does not put customer data in error strings. A
    `/proof/<token>` path or a `sig=` parameter is *structurally* recognisable, so
    :func:`scrub_text` fires on the shape rather than on a guess, wherever it appears. What keeps
    customer data out wholesale is neither of these: it is :func:`init_sentry` refusing the request
    body and frame locals at the option.
    """
    if key == "frames" and isinstance(value, (list, tuple)):
        return [_scrub_frame(frame) for frame in value]
    if key is not None and is_sensitive_key(key):
        return REDACTED
    if isinstance(value, dict):
        return {k: _scrub(v, key=str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(item, key=key) for item in value]
    if isinstance(value, str):
        # A URL-keyed value goes through the parser, which handles relative paths and re-encoding
        # correctly. Every *other* string goes through the regex form — because the fields that
        # leaked at T19 were not URL-keyed at all: `request.query_string` is a bare query string,
        # and a breadcrumb's `message` is uvicorn's access-log line with the request in the middle
        # of it. Applying it everywhere costs a regex pass over a small payload and removes the
        # whole class of "we forgot to list that key".
        if key is not None and key.lower() in _URL_KEYS:
            return scrub_url(value)
        return scrub_text(value)
    return value


def sentry_before_send(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any]:
    """Scrub one outbound event and stamp it with this request's id.

    Runs on **every** event, including ones Sentry's own integrations built, which is why it walks
    the whole payload rather than a list of fields we happen to set ourselves.
    """
    scrubbed: dict[str, Any] = _scrub(event)

    # A fallback, not the main path: `RequestContextMiddleware` puts the id on the request's Sentry
    # scope, which is what covers an exception captured by the integration from outside it. This
    # covers the other direction — an explicit `capture_exception`/`capture_message` from inside a
    # service, where the contextvar is still set and the scope tag may not have been reached yet.
    # It never overwrites a tag already there.
    #
    # The request URL needs nothing here: its key is safe and its *value* is the capability, and
    # `_scrub` already handles that via `_URL_KEYS`. `transaction` is the route template
    # (`/proof/{token}`) and carries no token value at all, so it stays readable.
    request_id = current_request_id()
    if request_id is not None:
        tags = scrubbed.setdefault("tags", {})
        if isinstance(tags, dict):
            tags.setdefault("request_id", request_id)

    return scrubbed


def init_sentry(*, transport: Any = None) -> bool:
    """Start Sentry when a DSN is configured. Returns whether it was started.

    **With no DSN this does nothing at all** — no ``sentry_sdk.init``, no client, no network, no
    behaviour change (§14's verify clause, Q20/D31). That is the shipped default and what the shop
    runs today.

    ``transport`` is a test seam, the same shape as ``core.queue.get_queue(connection=…)`` and the
    injectable ``core.ratelimit.RateLimiter``: it lets a test capture the envelopes that would
    go out and assert on the bytes, rather than trusting that the options mean what they say.
    """
    if not settings.sentry_dsn:
        return False

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment or settings.app_env,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        release=None,
        # No customer IP, no cookies, no user identity (§13.7, D2).
        send_default_pii=False,
        # The two options that are load-bearing rather than defensive — see the module docstring.
        # Without the first, the SDK attaches the request body, and `POST /orders/lookup`'s body
        # is a customer's phone number.
        max_request_body_size="never",
        # The second closes the *other* door to the same body, found only by asserting against the
        # envelope bytes: with local capture on (the SDK default) every stack frame's variables
        # ride along, and FastAPI's own `routing.py` frame holds the raw request bytes — so the
        # phone number arrived through the traceback after being correctly redacted out of
        # `request.data`. Frame locals are, structurally, "whatever the failing function was
        # holding", which for this application is customer orders, addresses and designs (D2). The
        # traceback itself — file, line, function, source context — is untouched, and is the bulk
        # of the diagnostic value.
        include_local_variables=False,
        before_send=sentry_before_send,
        transport=transport,
    )
    return True
