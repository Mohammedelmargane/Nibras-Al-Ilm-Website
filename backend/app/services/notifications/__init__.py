"""Notification channels package + registry (SPEC §10).

A single :func:`get_notification_channel` maps a :class:`NotificationChannelKind` to the channel
that handles it, so the checkout (T8) and admin transitions (T10) select a channel without knowing
the concrete classes. Adding a live integration later swaps the concrete channel's delivery — order
logic is untouched (§10). Mirrors the ``services/payments`` registry.
"""

from __future__ import annotations

from app.services.notifications.base import (
    NotificationChannel,
    NotificationChannelKind,
    NotificationError,
    NotificationMessage,
    UnknownTemplate,
)
from app.services.notifications.email import EmailChannel
from app.services.notifications.sms import SmsChannel
from app.services.notifications.whatsapp import WhatsAppChannel

# One singleton per kind — channels are stateless (they act on the passed-in message).
_REGISTRY: dict[NotificationChannelKind, NotificationChannel] = {
    channel.kind: channel for channel in (WhatsAppChannel(), SmsChannel(), EmailChannel())
}


def get_notification_channel(kind: NotificationChannelKind) -> NotificationChannel:
    """Return the channel handling ``kind`` (§10). Raises ``KeyError`` for an unknown kind."""
    return _REGISTRY[kind]


# Imported after `get_notification_channel` is defined — `dispatch` looks it up lazily, so this
# re-export does not create an import cycle (T3: dispatch behind the RQ worker).
from app.services.notifications.dispatch import (  # noqa: E402
    deliver_notification,
    enqueue_notification,
)

__all__ = [
    "EmailChannel",
    "NotificationChannel",
    "NotificationChannelKind",
    "NotificationError",
    "NotificationMessage",
    "SmsChannel",
    "UnknownTemplate",
    "WhatsAppChannel",
    "deliver_notification",
    "enqueue_notification",
    "get_notification_channel",
]
