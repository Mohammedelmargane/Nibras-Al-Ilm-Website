"""RQ background-worker entrypoint (SPEC §1, §14, §16).

Run with ``python -m app.worker`` (``make dev-worker`` in dev; the ``deploy/nibras-worker.service``
systemd unit in production). The worker consumes the ``settings.queue_name`` queue: notification
dispatch now (§10, T3) and the production-file renders from T10.

Importing ``app.models`` registers the ORM metadata so render jobs (T10) can query; notification
jobs receive their data as arguments and never touch the DB. Logging goes through the app's
structured logger so worker output matches the API's JSON logs (§14).
"""

from __future__ import annotations

from rq import Worker

import app.models  # noqa: F401  (register ORM metadata for DB-touching jobs)
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.observability import init_sentry
from app.core.queue import get_queue_connection

_logger = get_logger(__name__)


def main() -> None:
    """Start an RQ worker listening on the application queue until interrupted."""
    configure_logging(settings.log_level)
    # Same DSN gate as the API (Q20/D31): a no-op without `SENTRY_DSN`. Out-of-request work
    # has no client watching it, so an unreported failure here is one nobody learns about at
    # all — a stalled render or an undelivered notification looks identical to a slow one.
    init_sentry()
    connection = get_queue_connection()
    _logger.info("worker.starting", queue=settings.queue_name)
    worker = Worker([settings.queue_name], connection=connection)
    worker.work()


if __name__ == "__main__":
    main()
