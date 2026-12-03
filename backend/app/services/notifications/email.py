"""Email notification channel — Phase-2 stub (SPEC §10).

Email carries invoices and receipts. Unlike WhatsApp/SMS it uses the rendered ``subject``. The live
send (an SMTP/ESP integration) is deferred; this stub logs/enqueues the message. A real integration
replaces only :meth:`_deliver`. The recipient (an email address, PII) is redacted in the log by the
``recipient`` key convention (§13.7).
"""

from __future__ import annotations

from app.core.logging import get_logger
from app.services.notifications.base import (
    NotificationChannel,
    NotificationChannelKind,
    NotificationMessage,
)

_logger = get_logger(__name__)


class EmailChannel(NotificationChannel):
    kind = NotificationChannelKind.email

    async def _deliver(self, message: NotificationMessage) -> None:
        # Stub: no network call. The body is not logged, to keep customer content out of the sink.
        _logger.info(
            "notification enqueued",
            channel=message.channel.value,
            template=message.template,
            locale=message.locale,
            subject=message.subject,
            recipient=message.recipient,
        )
