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

The same invariant is asserted here for the **production-file kinds** (phase-6 T15). They are the
other backend enum the frontend renders by name: the §11 panel labels every artefact from
``AdminOrders.production.kind.<value>``, falling back to the raw machine value. T8 added
``master_index`` and both message files stayed as they were, so the master index sat in the staff
panel labelled ``master_index`` for two tasks — exactly the silent gap this file exists to close.

And for the §7 **row verdict codes** (phase-7 T1), which have exactly the same shape and exactly the
same failure: ``RowVerdicts.tsx`` falls back to *"This row needs a look"* for a code it has no
wording for, so an unlabelled code turns "this name would print 0.2 mm off the platen, re-save the
design" into a shrug. T1 added two codes at once, which is the moment to make the file say so
instead of trusting whoever adds the third.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from app.models.production import ProductionFileKind
from app.services import design_validation, personalization_rows

# frontend/messages/{ar,en}.json, from backend/tests/.
MESSAGES_DIR = Path(__file__).resolve().parents[2] / "frontend" / "messages"
LOCALES = ("ar", "en")
# The one bag every `design.*` code must be answerable from. Surfaces may override a code in their
# own bag (the editor's wording can assume the customer is standing in the editor); this is the
# floor that means no code reaches a customer as `generic`.
SHARED_BAG = "DesignErrors"
# Where the §11 staff panel reads an artefact's label from, keyed on the machine enum value.
KIND_BAG = ("AdminOrders", "production", "kind")
# Where the §7 class table reads a row verdict's wording from (`components/personalization/
# RowVerdicts.tsx`), keyed on the machine code with dots turned to underscores.
ROW_BAG = ("Personalization", "rowIssues")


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


# --- Production-file kinds ⇄ the §11 panel's labels (phase-6 T15) -------------------------------


def _kind_bag(locale: str) -> dict[str, str]:
    node = json.loads((MESSAGES_DIR / f"{locale}.json").read_text(encoding="utf-8"))
    for key in KIND_BAG:
        assert key in node, f"{locale}.json has no {'.'.join(KIND_BAG)} bag"
        node = node[key]
    return node


@pytest.mark.parametrize("locale", LOCALES)
def test_every_production_file_kind_has_a_label(locale: str) -> None:
    """A kind with no message reaches staff as its machine value — `master_index`, verbatim."""
    missing = sorted({kind.value for kind in ProductionFileKind} - set(_kind_bag(locale)))
    assert not missing, f"{locale}.json is missing production-file labels for: {missing}"


@pytest.mark.parametrize("locale", LOCALES)
def test_no_label_names_a_kind_the_renderer_cannot_emit(locale: str) -> None:
    stale = sorted(set(_kind_bag(locale)) - {kind.value for kind in ProductionFileKind})
    assert not stale, f"{locale}.json labels artefact kinds that no longer exist: {stale}"


def test_both_locales_label_the_same_kinds() -> None:
    assert set(_kind_bag("ar")) == set(_kind_bag("en"))


# --- Row verdict codes ⇄ the §7 class table's wording (phase-7 T1) ------------------------------


def _row_codes() -> set[str]:
    """Every ``personalization.row_*`` code a verdict can carry, read off the module itself."""
    return {
        value
        for value in vars(personalization_rows).values()
        if isinstance(value, str) and value.startswith("personalization.row_")
    }


def _row_bag(locale: str) -> dict[str, str]:
    node = json.loads((MESSAGES_DIR / f"{locale}.json").read_text(encoding="utf-8"))
    for key in ROW_BAG:
        assert key in node, f"{locale}.json has no {'.'.join(ROW_BAG)} bag"
        node = node[key]
    return node


def test_the_verdict_actually_defines_row_codes() -> None:
    """Guards this guard too — an enumeration finding nothing would pass the two tests below."""
    assert len(_row_codes()) >= 6


@pytest.mark.parametrize("locale", LOCALES)
def test_every_row_code_has_wording(locale: str) -> None:
    missing = sorted({code.replace(".", "_") for code in _row_codes()} - set(_row_bag(locale)))
    assert not missing, f"{locale}.json is missing row-issue wording for: {missing}"


def test_both_locales_word_the_same_row_codes() -> None:
    """The class table is the §7 surface a representative reads in Arabic first (Rule 5)."""
    assert set(_row_bag("ar")) == set(_row_bag("en"))
