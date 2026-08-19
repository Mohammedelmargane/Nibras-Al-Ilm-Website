"""Structured JSON logging with PII redaction (SPEC §13.7).

Logs are emitted as JSON via ``structlog``. A redaction processor masks values whose key
looks sensitive (passwords, secrets, tokens, cookies, contact details) so credentials and
customer PII never reach the log sink. Call :func:`configure_logging` once at startup.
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
)


def _is_sensitive(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def redact_pii(_logger: Any, _method: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """structlog processor: mask values for sensitive keys, recursing into nested dicts."""
    for key, value in event_dict.items():
        if _is_sensitive(key):
            event_dict[key] = REDACTED
        elif isinstance(value, dict):
            event_dict[key] = redact_pii(_logger, _method, value)
    return event_dict


def configure_logging(level: str = "INFO") -> None:
    """Configure stdlib logging + structlog to emit redacted JSON lines."""
    log_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", level=log_level)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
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
