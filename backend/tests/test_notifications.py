"""Notification channel + bilingual template tests (SPEC §10, §12, §13.7).

Pure units — the Phase-2 channels are stubs that only log/enqueue, so no DB, Redis, or network is
touched. Covers: the registry returns the right channel per kind; ``send`` renders the bilingual
template (ar/en) with context interpolation and dispatches to the selected stub; a missing locale
falls back to Arabic and an unknown template raises; a missing context key degrades to empty; and
the recipient (phone/email PII) is redacted in logs (§13.7).
"""

from __future__ import annotations

import pytest
from app.core.logging import REDACTED, redact_pii
from app.services.notifications import (
    EmailChannel,
    NotificationChannel,
    NotificationChannelKind,
    NotificationMessage,
    SmsChannel,
    UnknownTemplate,
    WhatsAppChannel,
    get_notification_channel,
)
from app.services.notifications.templates import render

_CONTEXT = {"order_number": "NB-2026-0001", "customer_name": "Saif"}


class _SpyChannel(NotificationChannel):
    """Records the message it was asked to deliver — proves ``send`` dispatches to ``_deliver``."""

    kind = NotificationChannelKind.whatsapp

    def __init__(self) -> None:
        self.delivered: list[NotificationMessage] = []

    async def _deliver(self, message: NotificationMessage) -> None:
        self.delivered.append(message)


def test_registry_returns_right_channel_per_kind() -> None:
    assert isinstance(get_notification_channel(NotificationChannelKind.whatsapp), WhatsAppChannel)
    assert isinstance(get_notification_channel(NotificationChannelKind.sms), SmsChannel)
    assert isinstance(get_notification_channel(NotificationChannelKind.email), EmailChannel)


def test_unknown_kind_raises() -> None:
    with pytest.raises(KeyError):
        get_notification_channel("carrier-pigeon")  # type: ignore[arg-type]


async def test_send_dispatches_to_deliver_and_returns_message() -> None:
    channel = _SpyChannel()
    message = await channel.send("order_confirmation", "0910000000", _CONTEXT, locale="en")

    assert channel.delivered == [message]
    assert message.channel is NotificationChannelKind.whatsapp
    assert message.recipient == "0910000000"
    assert message.locale == "en"
    assert message.template == "order_confirmation"
    assert "NB-2026-0001" in message.body


async def test_send_renders_ar_and_en_distinctly_with_interpolation() -> None:
    channel = _SpyChannel()
    ar = await channel.send("order_confirmation", "0910000000", _CONTEXT, locale="ar")
    en = await channel.send("order_confirmation", "0910000000", _CONTEXT, locale="en")

    # Both interpolate the order number, but the language differs.
    assert "NB-2026-0001" in ar.body and "NB-2026-0001" in en.body
    assert ar.body != en.body
    assert "نبراس" in ar.body  # Arabic content
    assert "Nibras" in en.body  # English content


def test_render_missing_locale_falls_back_to_arabic() -> None:
    # A locale with no template file resolves against the Arabic default (§12 graceful fallback).
    subject, body = render("order_confirmation", "fr", _CONTEXT)
    ar_subject, ar_body = render("order_confirmation", "ar", _CONTEXT)
    assert (subject, body) == (ar_subject, ar_body)


def test_render_unknown_template_raises() -> None:
    with pytest.raises(UnknownTemplate):
        render("no_such_template", "ar", _CONTEXT)


def test_render_missing_context_key_renders_empty() -> None:
    # order_shipped_with_waybill references {waybill_number}; omitting it degrades gracefully with
    # no KeyError. The *selection* of that template is the caller's job — `admin_orders._notify`
    # only picks it for an order that has the number — so this asserts the formatter, not the copy.
    _, body = render("order_shipped_with_waybill", "en", {"order_number": "NB-2026-0002"})
    assert "NB-2026-0002" in body
    assert "{waybill_number}" not in body


def test_the_plain_shipped_template_promises_no_waybill() -> None:
    """The defect this split fixes: an empty value left the clause behind, not the value.

    ``_SafeFormatDict`` renders a missing key as empty, which is graceful for a value *inside* a
    sentence and wrong for the sentence itself — every shipped customer was sent
    "Waybill number: ." for as long as the column had no write path. A shipped order without a
    number now gets a sentence that does not mention one, in both locales.
    """
    for locale in ("ar", "en"):
        _, body = render("order_shipped", locale, {"order_number": "NB-2026-0003"})
        assert "NB-2026-0003" in body
        assert "{waybill_number}" not in body
        # No dangling label, and no orphaned punctuation where the number would have been.
        assert "waybill" not in body.lower()
        assert "بوليصة" not in body
        assert ": ." not in body and ": " not in body.rstrip(".")


async def test_email_channel_carries_subject() -> None:
    message = await get_notification_channel(NotificationChannelKind.email).send(
        "order_confirmation", "customer@example.com", _CONTEXT, locale="en"
    )
    assert message.subject
    assert "NB-2026-0001" in message.subject


@pytest.mark.parametrize("kind", list(NotificationChannelKind))
async def test_all_stubs_deliver_without_network(kind: NotificationChannelKind) -> None:
    # Stubs only log/enqueue — a send completes with no network egress and no error.
    message = await get_notification_channel(kind).send(
        "payment_confirmed", "0910000000", _CONTEXT, locale="ar"
    )
    assert message.channel is kind


def test_recipient_is_redacted_in_logs() -> None:
    # The stubs log the recipient under a ``recipient`` key; §13.7 must mask that PII.
    for recipient in ("0910000000", "customer@example.com"):
        event = {"event": "notification enqueued", "channel": "whatsapp", "recipient": recipient}
        out = redact_pii(None, "info", event)
        assert out["recipient"] == REDACTED
        assert out["channel"] == "whatsapp"  # non-sensitive fields pass through
