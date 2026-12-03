"""Guest-asset retention sweep (SPEC §13.5, §16; phase-7 Q13/D22).

§13.5's retention half: a guest's uploaded image is owned by a session, and when that session lapses
without producing a design, a cart line or an order, nothing was ever going to reclaim the row or
its bytes. One pass over the assets past the window that nothing references, deleting each along
with its stored objects — then it exits. Run it on a schedule:
``deploy/nibras-asset-sweep.timer`` daily in production, ``make asset-sweep`` by hand in dev.

**Why a systemd timer and not RQ.** The phase plan proposed "an RQ scheduled job (beside
``app/reminders.py``, which is the existing pattern)", but those are two different things: the
existing pattern *is* a ``python -m`` one-shot behind a timer, chosen over ``rq-scheduler`` at
phase-4 Q8 precisely to avoid a new dependency and a second supervised process for one periodic
query. Nothing about this sweep argues for reopening that; it is the same shape of work as the §8
reminder sweep, and idempotent for the same reason — deleting a storage key that is already gone is
a no-op, so a missed or doubled tick costs nothing.

The window itself is data, not schedule: ``assets.guest_retention_days`` (a ``Setting`` row,
default 30, ``0`` = off). This module only decides how often we look.
"""

from __future__ import annotations

import asyncio

import app.models  # noqa: F401  (register ORM metadata)
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.observability import init_sentry
from app.core.storage import get_storage
from app.db.session import SessionLocal
from app.services import assets as asset_service

_logger = get_logger(__name__)


async def _sweep() -> asset_service.AssetSweepResult:
    async with SessionLocal() as session:
        result = await asset_service.sweep_expired_guest_assets(session, storage=get_storage())
        await session.commit()
        return result


def main() -> None:
    """Run one retention sweep and exit."""
    configure_logging(settings.log_level)
    # Same DSN gate as the API (Q20/D31): a no-op without `SENTRY_DSN`. Out-of-request work
    # has no client watching it, so an unreported failure here is one nobody learns about at
    # all — a stalled render or an undelivered notification looks identical to a slow one.
    init_sentry()
    result = asyncio.run(_sweep())
    _logger.info(
        "asset_sweep.swept",
        considered=result.considered,
        deleted=result.deleted,
        retained=result.retained,
        objects_deleted=result.objects_deleted,
    )


if __name__ == "__main__":
    main()
