"""Notification channel interface (SPEC §10).

§10 mandates a ``NotificationChannel`` with ``send(template, recipient, context)`` and three
implementations — **WhatsApp** (the primary channel customers read in this market), **SMS**
(fallback), **Email** (invoices/receipts). Phase 2 ships them as **stubs**: they log/enqueue, never
call the network. A real integration later touches only the concrete channel's ``_deliver`` — order
logic is untouched.

Like every other service here the channels are **web-agnostic** (no ``Request``/``HTTPException``);
the caller (T8 checkout / T10 admin transitions) picks a channel from the registry and a locale from
the order's ``language``. Templates are **bilingual, chosen by the customer's language** (§10/§12,
Q4) and live in the backend-owned :mod:`app.services.notifications.templates` registry — not in the
frontend next-intl files (different runtime). No user-facing string is hardcoded here (Rule 4/5).
"""

from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass

from app.core.config import settings
from app.services.notifications.templates import UnknownTemplate, render


class NotificationChannelKind(enum.StrEnum):
    """The delivery channels §10 names. Structural, like ``PaymentMethod``; the registry keys on it.

    WhatsApp is primary in this market, SMS the fallback, Email for invoices/receipts.
    """

    whatsapp = "whatsapp"
    sms = "sms"
    email = "email"


class NotificationError(Exception):
    """Base class for notification domain errors."""


@dataclass(slots=True)
class NotificationMessage:
    """A rendered, enqueue-ready notification.

    Returned by :meth:`NotificationChannel.send` so the caller (T8/T10) and the tests can inspect
    exactly what was dispatched. ``subject`` is used by the email channel; WhatsApp/SMS use
    ``body``.
    """

    channel: NotificationChannelKind
    recipient: str
    locale: str
    template: str
    subject: str
    body: str


class NotificationChannel(ABC):
    """Interface every channel implements (§10).

    ``send`` renders the bilingual template once (so locale selection lives in one place, never
    duplicated per channel) and delegates the actual delivery to :meth:`_deliver`. The §10 shape is
    ``send(template, recipient, context)``; ``locale`` is a keyword refinement selecting the
    bilingual template by the customer's language (§10/§12, Q4), defaulting to the Arabic default.
    """

    #: The channel this class handles; the registry keys on it.
    kind: NotificationChannelKind

    async def send(
        self,
        template: str,
        recipient: str,
        context: Mapping[str, object],
        *,
        locale: str = settings.default_locale,
    ) -> NotificationMessage:
        """Render ``template`` in ``locale`` with ``context`` and dispatch it via this channel.

        Raises :class:`~app.services.notifications.templates.UnknownTemplate` when the template name
        is unknown in every locale.
        """
        subject, body = render(template, locale, context)
        message = NotificationMessage(
            channel=self.kind,
            recipient=recipient,
            locale=locale,
            template=template,
            subject=subject,
            body=body,
        )
        await self._deliver(message)
        return message

    @abstractmethod
    async def _deliver(self, message: NotificationMessage) -> None:
        """Deliver a rendered message. Phase-2 stubs log/enqueue; a real send is wired later."""


__all__ = [
    "NotificationChannel",
    "NotificationChannelKind",
    "NotificationError",
    "NotificationMessage",
    "UnknownTemplate",
]
