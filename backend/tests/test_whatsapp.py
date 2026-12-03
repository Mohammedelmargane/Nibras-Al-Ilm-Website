"""Click-to-send WhatsApp links — `app.core.whatsapp` (SPEC §10, T35).

`customer_phone` is free text a customer typed at checkout, and `wa.me` needs full international
digits with no `+`. Everything here is about that gap. A wrong number is the failure that matters:
a staff member clicks, WhatsApp opens on the wrong chat or an empty one, and nobody finds out until
the customer says they were never told.
"""

from __future__ import annotations

import pytest
from app.core.whatsapp import UnusableNumber, normalise_msisdn, wa_me_url

_LY = "218"


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        # The national spellings a Libyan customer actually types.
        ("0912345678", "218912345678"),
        ("091 234 5678", "218912345678"),
        ("091-234-5678", "218912345678"),
        ("(091) 234 5678", "218912345678"),
        # Already international, in each of its three spellings.
        ("+218912345678", "218912345678"),
        ("218912345678", "218912345678"),
        ("00218912345678", "218912345678"),
        ("+218 91 234 5678", "218912345678"),
        # No trunk prefix at all.
        ("912345678", "218912345678"),
    ],
)
def test_every_spelling_of_one_number_normalises_to_the_same_digits(
    typed: str, expected: str
) -> None:
    assert normalise_msisdn(typed, country_code=_LY) == expected


def test_a_plus_prefixed_country_code_setting_is_tolerated() -> None:
    """The shop may well type `+218` into the settings screen; it means the same thing."""
    assert normalise_msisdn("0912345678", country_code="+218") == "218912345678"


@pytest.mark.parametrize("useless", ["", "   ", "abc", "+", "--"])
def test_a_number_with_no_digits_is_refused(useless: str) -> None:
    """Refused rather than linked to nothing.

    A link to nowhere is worse than no link: a staff member clicks it, WhatsApp opens on an empty
    chat, and they reasonably assume the message went somewhere.
    """
    with pytest.raises(UnusableNumber):
        normalise_msisdn(useless, country_code=_LY)


def test_no_country_code_configured_sends_what_the_customer_gave() -> None:
    """Being wrong out loud beats guessing a country.

    With no `notifications.whatsapp_country_code` row the digits are passed through for WhatsApp to
    reject, rather than a country being invented on the shop's behalf.
    """
    assert normalise_msisdn("0912345678", country_code="") == "912345678"


def test_the_link_carries_the_message_percent_encoded() -> None:
    url = wa_me_url("0912345678", "Your order NB-2026-0001 has shipped.", country_code=_LY)
    assert url.startswith("https://wa.me/218912345678?text=")
    assert "NB-2026-0001" in url
    assert " " not in url, "a raw space would truncate the message in some clients"


def test_arabic_and_newlines_survive_the_link() -> None:
    """The primary locale is Arabic and the templates are multi-line — both must arrive intact."""
    text = "تم شحن طلبك NB-2026-0001.\nرقم بوليصة الشحن: LY-99812."
    url = wa_me_url("+218912345678", text, country_code=_LY)
    from urllib.parse import unquote

    assert unquote(url.split("?text=", 1)[1]) == text
