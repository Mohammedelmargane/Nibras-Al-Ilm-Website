"""RQ queue infrastructure + notification dispatch job (SPEC §1/§14, Phase-4 T3).

Sync units against ``fakeredis`` — RQ is synchronous, so these are plain ``def`` tests (no event
loop). ``queue_is_async`` toggles inline execution: false runs the job in-process on enqueue (the
worker-less dev/test path), true leaves it queued for a worker. Covers the enqueue → run → status
round-trip, a missing job, and that the call-site helper ``enqueue_notification`` places a job with
the right dispatch args without executing it.
"""

from __future__ import annotations

import fakeredis
import pytest
from app.core import queue
from app.core.config import settings
from app.services.notifications import enqueue_notification
from app.services.notifications.base import NotificationChannelKind
from app.services.notifications.dispatch import deliver_notification

_CONTEXT = {"order_number": "NB-2026-0001", "customer_name": "Saif"}
_JOB_PATH = "app.services.notifications.dispatch.deliver_notification"


@pytest.fixture
def fake_conn() -> fakeredis.FakeStrictRedis:
    """A fresh in-memory sync Redis, injected in place of the RQ broker connection."""
    return fakeredis.FakeStrictRedis()


def test_enqueue_runs_notification_job_inline_in_sync_mode(fake_conn, monkeypatch) -> None:
    # is_async=False → the job runs in-process on enqueue; the asyncio.run bridge to the async
    # channel works with no running loop, and the WhatsApp stub delivers (logs).
    monkeypatch.setattr(settings, "queue_is_async", False)

    job = queue.enqueue(
        deliver_notification,
        NotificationChannelKind.whatsapp.value,
        "order_confirmation",
        "0910000000",
        _CONTEXT,
        "ar",
        connection=fake_conn,
    )

    assert job.is_finished


def test_get_job_status_reads_status_and_missing_is_none(fake_conn, monkeypatch) -> None:
    monkeypatch.setattr(settings, "queue_is_async", False)

    job = queue.enqueue(
        deliver_notification,
        NotificationChannelKind.whatsapp.value,
        "order_confirmation",
        "0910000000",
        _CONTEXT,
        "ar",
        connection=fake_conn,
    )

    assert queue.get_job_status(job.id, connection=fake_conn) == "finished"
    assert queue.get_job_status("does-not-exist", connection=fake_conn) is None


def test_enqueue_notification_queues_job_without_executing(fake_conn, monkeypatch) -> None:
    # is_async=True → the call-site path (checkout / admin transitions) only enqueues; the worker
    # runs it. Assert the stored job targets deliver_notification with the right dispatch args.
    monkeypatch.setattr(settings, "queue_is_async", True)

    job = enqueue_notification(
        channel=NotificationChannelKind.whatsapp,
        template="order_confirmation",
        recipient="0910000000",
        context=_CONTEXT,
        locale="ar",
        connection=fake_conn,
    )

    assert job.get_status() == "queued"
    assert job.func_name == _JOB_PATH
    assert job.args == ("whatsapp", "order_confirmation", "0910000000", _CONTEXT, "ar")
