"""Unapproved-proof reminder sweep (SPEC §8, §16; phase-4 Q8).

§8: "Configurable auto-reminder if a proof sits unapproved for 24 hours." One pass over the orders
whose proof has gone stale, enqueueing a reminder for each — then it exits. Run it on a schedule:
``deploy/nibras-proof-reminder.timer`` hourly in production, ``make proof-reminders`` by hand in
dev.

**Why a systemd timer rather than a scheduler process (Q8).** The alternative was ``rq-scheduler``,
which means a new dependency and a second long-lived process to supervise for one hourly query. A
timer reuses the deployment pattern the worker unit already established and adds nothing to the
runtime. The sweep is idempotent (``Order.proof_reminder_sent_at``), so a missed or doubled tick
costs nothing — which is exactly what makes the cheaper option safe here.

The reminders themselves are *enqueued*, so delivery still runs on the worker (T3/§10).
"""

from __future__ import annotations

import asyncio

import app.models  # noqa: F401  (register ORM metadata)
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.observability import init_sentry
from app.db.session import SessionLocal
from app.services import proof as proof_service

_logger = get_logger(__name__)


async def _sweep() -> int:
    async with SessionLocal() as session:
        sent = await proof_service.send_due_reminders(session)
        await session.commit()
        return sent


def main() -> None:
    """Run one reminder sweep and exit."""
    configure_logging(settings.log_level)
    # Same DSN gate as the API (Q20/D31): a no-op without `SENTRY_DSN`. Out-of-request work
    # has no client watching it, so an unreported failure here is one nobody learns about at
    # all — a stalled render or an undelivered notification looks identical to a slow one.
    init_sentry()
    sent = asyncio.run(_sweep())
    _logger.info("proof_reminders.swept", sent=sent)


if __name__ == "__main__":
    main()
