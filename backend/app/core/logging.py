"""Structured JSON logging with PII redaction (SPEC §13.7, §14).

Logs are emitted as JSON via ``structlog``. A redaction processor masks values whose key
looks sensitive (passwords, secrets, tokens, cookies, contact details) so credentials and
customer PII never reach the log sink. Call :func:`configure_logging` once at startup.

:func:`is_sensitive_key` is the **single** definition of "sensitive" — `core.observability`'s
Sentry scrubber asks the same function, so the rule cannot drift between the two sinks.

**These logs are the error tracker.** The shop has no Sentry account (Q20/D31), so what lands here
is what an operator has when something breaks; ``docs/RUNBOOK.md`` says how to read it. That is why
the chain leads with ``merge_contextvars`` — `core.observability.RequestContextMiddleware` binds
``request_id`` there, so every line written while serving a request carries the id the customer was
handed — and why ``format_exc_info`` is in it (see :func:`configure_logging`).
"""

from __future__ import annotations

import logging
from typing import Any

import structlog

REDACTED = "***redacted***"

# Substrings that mark a key as carrying a secret or PII. Matched case-insensitively
# against the event-dict keys before rendering.
_SENSITIVE_KEY_PARTS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "csrf",
    "authorization",
    "auth",
    "cookie",
    "session",
    "api_key",
    "apikey",
    "email",
    "phone",
    # Notification recipients are a phone or email (PII) whatever the channel (§10, §13.7).
    "recipient",
    # --- Added at phase-7 T19's log review, one per PII column that exists on a model today ---
    # §9: `UploadedAsset.original_filename` and the `artwork_filename` carried on a cart line. A
    # customer names their own file, and "Ahmed Ali CV.pdf" is a name in a filename — the case T19
    # calls out by name.
    "filename",
    # `User.full_name`, `Order.customer_name` and `Address.recipient_name` (the last already
    # covered by `recipient`). Matched as whole compounds rather than as a bare `name`, which as a
    # substring would redact `queue_name`, `template_name` and every other structural label —
    # damaging the very logs D31 makes the error tracker.
    "full_name",
    "customer_name",
    # `Address` in any nested shape — `line1`/`city`/`region` only ever appear under a key like
    # `address` or `shipping_address`, and those three are far too generic to match on their own.
    "address",
    # §7: `PersonalizationEntry.field_values` is a JSONB blob of graduates' real names.
    "field_values",
)

# Deliberately **not** on the list: `signature`. `virusscan.infected` logs a ClamAV *signature name*
# (`Eicar-Test-Signature`), which is the single most useful field on that line and is not PII.


def is_sensitive_key(key: str) -> bool:
    """Whether a log/event key looks like it carries a secret or customer PII.

    **The one place that answers this question.** `core.observability`'s Sentry scrubber asks it
    too, so the rule is written down once: a redaction list kept in two places is one that
    eventually disagrees with itself, and the half that drifts is the half nobody reads.
    """
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def redact_pii(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """structlog processor: mask values for sensitive keys, recursing into nested dicts and lists.

    **Lists are walked as well as dicts** (phase-7 T19). A §7 roster reaches a log call as
    ``{"rows": [{"full_name": …}]}`` — a dict-only walk stepped straight over the one shape that
    actually carries a list of real people.
    """
    for key, value in event_dict.items():
        if is_sensitive_key(key):
            event_dict[key] = REDACTED
        else:
            event_dict[key] = _redact_value(value)
    return event_dict


def _redact_value(value: Any) -> Any:
    """Redact inside a nested value, whatever container shape it arrives in."""
    if isinstance(value, dict):
        return {
            k: REDACTED if is_sensitive_key(str(k)) else _redact_value(v) for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact_value(item) for item in value]
    return value


def configure_logging(level: str = "INFO") -> None:
    """Configure stdlib logging + structlog to emit redacted JSON lines."""
    log_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", level=log_level)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            # Turn `exc_info=True` into a rendered `exception` string. **Added at phase-7 T19**:
            # without it `JSONRenderer` wrote the boolean through as `"exc_info": true` and the
            # traceback was simply lost — `services/assets.storage_delete_failed` had been asking
            # for one since Phase 5 and getting `true`. With no Sentry configured (D31) a traceback
            # in the log line is the only traceback anyone gets.
            structlog.processors.format_exc_info,
            # Redaction runs LAST before rendering, so nothing can add a field after it.
            redact_pii,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a bound structlog logger."""
    return structlog.get_logger(name)
