"""PII redaction in the logging pipeline (SPEC §13.7)."""

from __future__ import annotations

import json

import pytest
from app.core.logging import REDACTED, configure_logging, get_logger, redact_pii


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


def test_lists_of_dicts_are_redacted() -> None:
    """The §7 roster shape — a dict-only walk stepped straight over it (phase-7 T19)."""
    event = {"rows": [{"full_name": "Fatima Q", "row_index": 3}, {"full_name": "Ahmed A"}]}

    out = redact_pii(None, "info", event)

    assert out["rows"][0]["full_name"] == REDACTED
    assert out["rows"][1]["full_name"] == REDACTED
    # Structure survives; only the person's name goes.
    assert out["rows"][0]["row_index"] == 3


def test_the_phase_7_pii_columns_are_covered() -> None:
    """One assertion per PII column that exists on a model today (T19's log review)."""
    event = {
        "original_filename": "Ahmed Ali CV.pdf",  # §9 UploadedAsset
        "artwork_filename": "poster.pdf",  # the cart line's copy of it
        "customer_name": "Ahmed Ali",  # Order
        "full_name": "Ahmed Ali",  # User
        "recipient_name": "Ahmed Ali",  # Address
        "shipping_address": {"line1": "12 Tripoli St", "city": "Benghazi"},
        "field_values": {"name": "Fatima Q"},  # §7 roster entry
    }

    out = redact_pii(None, "info", event)

    assert all(value == REDACTED for value in out.values())


def test_structural_labels_are_not_redacted() -> None:
    """Over-redaction has a cost: with no Sentry configured these logs ARE the error tracker (D31).

    `name` as a bare substring would have caught every one of these.
    """
    event = {
        "queue_name": "nibras",
        "template": "order_confirmed",
        "signature": "Eicar-Test-Signature",  # a ClamAV signature name, not a person
        "order_number": "NB-2026-0001",
        "storage_key": "assets/9f2c….png",
    }

    out = redact_pii(None, "info", dict(event))

    assert out == event


def test_a_traceback_actually_reaches_the_json_line(capsys: pytest.CaptureFixture[str]) -> None:
    """`exc_info=True` must render a traceback, not the boolean `true` (phase-7 T19).

    The chain had no `format_exc_info`, so `JSONRenderer` wrote `"exc_info": true` through and the
    traceback was lost — `services/assets` had been asking for one since Phase 5 and getting a flag.
    With no Sentry configured (D31) this line is the only traceback anyone gets, so it is asserted
    rather than assumed.
    """
    configure_logging("INFO")
    capsys.readouterr()  # discard anything already buffered

    try:
        raise RuntimeError("kaboom")
    except RuntimeError:
        get_logger("test.traceback").error("it.failed", exc_info=True)

    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    assert line["event"] == "it.failed"
    assert "exc_info" not in line
    assert "RuntimeError: kaboom" in line["exception"]
