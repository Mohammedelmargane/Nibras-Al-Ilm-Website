"""PII redaction in the logging pipeline (SPEC §13.7)."""

from __future__ import annotations

from app.core.logging import REDACTED, redact_pii


def test_sensitive_keys_are_masked() -> None:
    event = {
        "event": "login",
        "password": "hunter2",
        "session_token": "abc",
        "email": "user@example.com",
        "user_id": 42,
    }
    out = redact_pii(None, "info", event)
    assert out["password"] == REDACTED
    assert out["session_token"] == REDACTED
    assert out["email"] == REDACTED
    # Non-sensitive fields pass through unchanged.
    assert out["event"] == "login"
    assert out["user_id"] == 42


def test_nested_dicts_are_redacted() -> None:
    event = {"context": {"secret_key": "s3cr3t", "locale": "ar"}}
    out = redact_pii(None, "info", event)
    assert out["context"]["secret_key"] == REDACTED
    assert out["context"]["locale"] == "ar"
