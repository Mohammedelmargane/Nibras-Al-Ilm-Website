"""Click-to-send WhatsApp links (SPEC §10, T35).

§10 makes WhatsApp the shop's primary channel, and the platform's own delivery is a stub
(`services/notifications/whatsapp._deliver` logs). Wiring a real provider is a decision with a
cost; **click-to-send is the version that needs no provider at all**: the shop opens a `wa.me` link
with the message already written, in its own WhatsApp account, and presses send.

It is deliberately honest about what it is. A click-to-send link cannot report delivery — we hand a
composed message to a person and never learn whether they sent it — so nothing here pretends to
track that. What it does is remove the two things that actually stop a small shop: retyping the
message, and looking up the customer's number. When Meta's Cloud API (or another provider) is wired
into `_deliver`, the enqueued path starts working and this stays as the manual fallback; neither
replaces the other.

**The hard part is the phone number, not the link.** `wa.me` needs full international digits with no
`+`, and `customer_phone` is free text a customer typed at checkout — `0912345678`,
`+218 91 234 5678`, `00218912345678`, with spaces, dashes or brackets. Normalising that is the whole
of this module.
"""

from __future__ import annotations

import re
from urllib.parse import quote

#: The `Setting` row holding the shop's country calling code, digits only (Rule 4 — the shop's
#: country is a fact about the shop, not a constant for the platform). Libya is 218.
COUNTRY_CODE_SETTING = "notifications.whatsapp_country_code"

_DIGITS = re.compile(r"\D+")


class UnusableNumber(ValueError):
    """The phone number carries no digits, so no link can be built for it."""


def normalise_msisdn(phone: str, *, country_code: str) -> str:
    """A free-text phone number as full international digits, no ``+`` — what ``wa.me`` wants.

    The rules, in the order they are tried:

    * **Strip to digits.** Spaces, dashes, brackets and a leading ``+`` all carry no information
      that survives into the link.
    * **A ``00`` prefix is the international one** dialled from a landline — drop it and what
      remains is already international.
    * **Already starting with the country code** is left alone. This is a heuristic and is stated
      as one: a national number that happened to begin with those digits would be misread. It is
      safe for Libya, whose mobile numbers all begin ``9``, and the fallback below is what would
      catch a country where it is not.
    * **A leading ``0`` is the national trunk prefix** — drop it and prefix the country code.
    * **Anything else** is assumed national and gets the country code.

    Raises :class:`UnusableNumber` when nothing is left, which is the one case a caller must handle:
    a link to nowhere is worse than no link, because a staff member would click it and see WhatsApp
    open on an empty chat.
    """
    digits = _DIGITS.sub("", phone or "")
    code = _DIGITS.sub("", country_code or "")
    if not digits:
        raise UnusableNumber("the phone number contains no digits")
    if not code:
        # No country code configured: send what the customer gave us rather than nothing, and let
        # WhatsApp reject it. Guessing a country would be worse than being wrong out loud.
        return digits.lstrip("0") or digits

    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith(code):
        return digits
    if digits.startswith("0"):
        return code + digits.lstrip("0")
    return code + digits


def wa_me_url(phone: str, text: str, *, country_code: str) -> str:
    """A ``wa.me`` link that opens WhatsApp with ``text`` already written.

    ``text`` is percent-encoded whole, newlines included, so a multi-line message arrives intact.
    Raises :class:`UnusableNumber` for a number no link can be built from.
    """
    return f"https://wa.me/{normalise_msisdn(phone, country_code=country_code)}?text={quote(text)}"


__all__ = ["COUNTRY_CODE_SETTING", "UnusableNumber", "normalise_msisdn", "wa_me_url"]
