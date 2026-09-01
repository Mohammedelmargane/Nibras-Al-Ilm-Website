"""Validator ⇄ message-file parity for the `design.*` codes (SPEC §13.1, §12).

§13.1 requires the server to *"reject with a specific error, never silently correct"*, and
:mod:`app.services.design_validation` does: every refusal carries its own machine code. That
specificity is only worth what the last step preserves. It was being thrown away — the
``Configurator.errors`` bag covered 12 of the codes and ``Cart.errors`` covered none, so
``useApiErrorMessage`` fell through to ``generic`` and the customer read *"Something went wrong.
Please try again."* for an out-of-stock vinyl colour, a retired stole or a fifth colour.

The codes are Python constants and the messages are frontend JSON, so like
``test_capability_parity`` this invariant belongs to neither module and is asserted here against
both at once. **A forcing function, not a description:** a new ``design.*`` constant fails this file
until both locales can say what it means.

``validate_design`` runs on a quote, a design save, a cart re-price and again at checkout, so any of
these codes can surface anywhere a design travels — which is why they live in one shared
``DesignErrors`` bag rather than being copied into each surface's own.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.services import design_validation

# frontend/messages/{ar,en}.json, from backend/tests/.
MESSAGES_DIR = Path(__file__).resolve().parents[2] / "frontend" / "messages"
LOCALES = ("ar", "en")
# The one bag every `design.*` code must be answerable from. Surfaces may override a code in their
# own bag (the editor's wording can assume the customer is standing in the editor); this is the
# floor that means no code reaches a customer as `generic`.
SHARED_BAG = "DesignErrors"


def _codes() -> set[str]:
    """Every ``design.*`` machine code the validator can raise, read off the module itself.

    Enumerated rather than listed, so the test cannot fall behind the constants it guards.
    """
    return {
        value
        for value in vars(design_validation).values()
        if isinstance(value, str) and value.startswith("design.")
    }


def _bag(locale: str) -> dict[str, str]:
    data = json.loads((MESSAGES_DIR / f"{locale}.json").read_text(encoding="utf-8"))
    assert SHARED_BAG in data, f"{locale}.json has no {SHARED_BAG} bag"
    return data[SHARED_BAG]


def test_the_validator_actually_defines_codes() -> None:
    """Guards the guard: an enumeration that silently found nothing would pass every test below."""
    assert len(_codes()) >= 25


@pytest.mark.parametrize("locale", LOCALES)
def test_every_design_code_has_a_message(locale: str) -> None:
    expected = {code.replace(".", "_") for code in _codes()}
    missing = sorted(expected - set(_bag(locale)))
    assert not missing, f"{locale}.json is missing messages for: {missing}"


@pytest.mark.parametrize("locale", LOCALES)
def test_the_bag_carries_no_code_the_validator_cannot_raise(locale: str) -> None:
    """The other direction: a stale key is a message nothing can ever show."""
    expected = {code.replace(".", "_") for code in _codes()}
    stale = sorted(set(_bag(locale)) - expected)
    assert not stale, f"{locale}.json has messages for codes that no longer exist: {stale}"


def test_both_locales_say_the_same_things() -> None:
    """Arabic is not a translation layer added later (Rule 5) — the two bags rise together."""
    assert set(_bag("ar")) == set(_bag("en"))


@pytest.mark.parametrize("locale", LOCALES)
def test_no_message_is_blank(locale: str) -> None:
    blank = sorted(key for key, value in _bag(locale).items() if not value.strip())
    assert not blank, f"{locale}.json has empty messages for: {blank}"
