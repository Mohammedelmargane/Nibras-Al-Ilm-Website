"""WhatsApp notification channel — Phase-2 stub (SPEC §10).

WhatsApp is the primary channel customers actually read in this market. The live send (Business API
or a click-to-send admin helper) is deferred; this stub logs/enqueues the message. A real
integration replaces only :meth:`_deliver` — order logic is untouched. The recipient (a phone
number, PII) is redacted in the log by the ``recipient`` key convention (§13.7).
"""

from __future__ import annotations

from app.core.logging import get_logger
from app.services.notifications.base import (
    NotificationChannel,
    NotificationChannelKind,
    NotificationMessage,
)

_logger = get_logger(__name__)


class WhatsAppChannel(NotificationChannel):
    kind = NotificationChannelKind.whatsapp

    async def _deliver(self, message: NotificationMessage) -> None:
        # Stub: no network call. The body is not logged, to keep customer content out of the sink.
        _logger.info(
            "notification enqueued",
            channel=message.channel.value,
            template=message.template,
            locale=message.locale,
            recipient=message.recipient,
        )
