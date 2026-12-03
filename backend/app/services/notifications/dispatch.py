"""Notification dispatch behind the RQ worker (SPEC §1/§10, Phase-4 T3, Q8).

Phase 2 dispatched notifications **inline in the request** (``await get_notification_channel(...)
.send(...)`` in checkout / admin transitions). §1 lists the worker for notification dispatch, so
T3 moves it off the request path: the call sites now :func:`enqueue_notification`, and the worker
runs :func:`deliver_notification`.

The §10 channel abstraction is untouched — the registry selection just happens **in the worker**
(Rule 5: no copy moves out of the bilingual template registry; only *where* delivery runs changes).
The channel's ``send`` is async but its work (render + a logging ``_deliver`` stub) has no live
network, so the sync RQ job bridges with ``asyncio.run``. The job receives everything it needs as
plain arguments (context is a dict of the order's frozen fields), so it **never touches the DB** —
safe to run before the enqueuing request's transaction commits.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping

from redis import Redis
from rq.job import Job

from app.core import queue
from app.services.notifications.base import NotificationChannelKind


def deliver_notification(
    channel: str,
    template: str,
    recipient: str,
    context: dict[str, object],
    locale: str,
) -> None:
    """RQ job: render ``template`` in ``locale`` and deliver it via ``channel`` (§10).

    Sync (RQ jobs are sync) and importable by the worker. Bridges to the async channel via
    ``asyncio.run`` — correct in the worker process (no running loop). ``channel`` is the
    :class:`NotificationChannelKind` value (a plain string, so the job args stay pickleable).
    """
    # Imported here (not at module top) so this module can be re-exported from the package
    # ``__init__`` without a circular import.
    from app.services.notifications import get_notification_channel

    ch = get_notification_channel(NotificationChannelKind(channel))
    asyncio.run(ch.send(template, recipient, context, locale=locale))


def enqueue_notification(
    *,
    channel: NotificationChannelKind,
    template: str,
    recipient: str,
    context: Mapping[str, object],
    locale: str,
    connection: Redis | None = None,
) -> Job:
    """Enqueue a notification for the worker and return its RQ ``Job``.

    The call sites (checkout, admin transitions) use this instead of awaiting the channel
    directly. Args are passed positionally so none collide with RQ's reserved ``enqueue`` kwargs.
    """
    return queue.enqueue(
        deliver_notification,
        channel.value,
        template,
        recipient,
        dict(context),
        locale,
        connection=connection,
    )
