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
import re
from pathlib import Path

import pytest
from app.models.production import ProductionFileKind
from app.services import design_validation, personalization_rows, preflight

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
# Where the §9 preflight results read their wording from, keyed on the check's code suffix and then
# on the severity. These are **customer-facing** ("your file is 96 DPI at the size ordered"), not an
# admin label, which is why Rule 5 puts them here rather than trusting them to read acceptably as
# translated engineering strings.
PREFLIGHT_BAG = "Preflight"
# Every severity `run_checks` can emit. A check that gains a seventh code, or a severity that gains
# a fourth member, fails this file until both locales can say what it means.
PREFLIGHT_SEVERITIES = (
    preflight.SEVERITY_OK,
    preflight.SEVERITY_WARN,
    preflight.SEVERITY_NOT_CHECKED,
)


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


# --- §9 preflight checks ⇄ the customer's wording (phase-7 T3) ----------------------------------


def _preflight_bag(locale: str) -> dict[str, object]:
    data = json.loads((MESSAGES_DIR / f"{locale}.json").read_text(encoding="utf-8"))
    assert PREFLIGHT_BAG in data, f"{locale}.json has no {PREFLIGHT_BAG} bag"
    return data[PREFLIGHT_BAG]


def test_preflight_actually_defines_checks() -> None:
    """Guards this guard: an empty ALL_CHECKS would pass everything below."""
    assert len(preflight.ALL_CHECKS) == 6


@pytest.mark.parametrize("locale", LOCALES)
def test_every_preflight_check_can_be_worded_at_every_severity(locale: str) -> None:
    """§9 records the customer's acknowledgement of each warning — so each must be *sayable*.

    A finding whose code has no wording reaches the customer as a bare machine key beside a
    checkbox asking them to accept it, which is worse than no warning at all.
    """
    bag = _preflight_bag(locale)
    missing = [
        f"{key}.{severity}"
        for code in preflight.ALL_CHECKS
        for key in (code.removeprefix("preflight."),)
        for severity in PREFLIGHT_SEVERITIES
        if not isinstance(bag.get(key), dict) or severity not in bag[key]  # type: ignore[operator]
    ]
    assert not missing, f"{locale}.json is missing preflight wording for: {missing}"


@pytest.mark.parametrize("locale", LOCALES)
def test_the_one_hard_block_has_wording(locale: str) -> None:
    """`CorruptArtwork` is the only refusal §9 permits; the customer is told what to do about it."""
    bag = _preflight_bag(locale)
    key = preflight.PREFLIGHT_CORRUPT.removeprefix("preflight.")
    assert isinstance(bag.get(key), str) and bag[key].strip()


@pytest.mark.parametrize("locale", LOCALES)
def test_the_preflight_bag_words_no_check_that_cannot_be_emitted(locale: str) -> None:
    """Wording for a code nothing raises is dead copy a translator maintains forever."""
    known = {code.removeprefix("preflight.") for code in preflight.ALL_CHECKS}
    known.add(preflight.PREFLIGHT_CORRUPT.removeprefix("preflight."))
    assert set(_preflight_bag(locale)) <= known


def test_both_locales_word_the_same_preflight_results() -> None:
    """Arabic-first, and complete in both (Rule 5) — including the optional extra keys."""
    ar, en = _preflight_bag("ar"), _preflight_bag("en")
    assert set(ar) == set(en)
    for key in ar:
        if isinstance(ar[key], dict):
            assert set(ar[key]) == set(en[key]), f"{key} differs between locales"  # type: ignore[arg-type]


@pytest.mark.parametrize("locale", LOCALES)
def test_no_preflight_message_is_blank(locale: str) -> None:
    for key, value in _preflight_bag(locale).items():
        if isinstance(value, str):
            assert value.strip(), f"{locale}.json {PREFLIGHT_BAG}.{key} is blank"
            continue
        for severity, message in value.items():  # type: ignore[union-attr]
            assert message.strip(), f"{locale}.json {PREFLIGHT_BAG}.{key}.{severity} is blank"


# --- The §11 admin inventory screens (phase-7 T14a, T15) --------------------------------------
# These two are the admin surface's own bags, and unlike the four above they mirror no backend enum
# — they are screen copy, so there is nothing to enumerate them against. What there *is* to guard is
# drift between the locales: these are the bags a new inventory screen adds keys to, and adding them
# to `en.json` alone is the exact way Arabic quietly becomes a translation layer added later, which
# Rule 5 exists to prevent. Nothing else checks whole-bag parity for any namespace.
#
# `AdminInventory` (T15) joined `AdminConfigurator` here rather than getting its own copy of the two
# tests: it is the same invariant on a second bag, and the §11 admin surface will grow more of them.
#
# `Admin` (the §11 product editor's own bag) joined at phase-7 T16, which added ~30 keys to it for
# the variants panel — the first substantial growth it has had since Phase 1, and therefore the
# first real chance for the two locales to drift apart in it.
#
# `AdminReports` (T17) joined at the moment the bag was created, before the T18 screen that
# will fill it: it ships with the two range refusals its router raises, and the guard is what
# stops the dashboard's copy from landing in `en.json` alone when T18 adds it.
ADMIN_BAGS = ("Admin", "AdminConfigurator", "AdminInventory", "AdminReports")


def _admin_bag(bag: str, locale: str) -> dict[str, object]:
    data = json.loads((MESSAGES_DIR / f"{locale}.json").read_text(encoding="utf-8"))
    assert bag in data, f"{locale}.json has no {bag} bag"
    return data[bag]


@pytest.mark.parametrize("bag", ADMIN_BAGS)
def test_both_locales_carry_the_same_admin_screen_keys(bag: str) -> None:
    """Arabic-first (Rule 5): the two bags rise together, nested groups included."""
    ar, en = _admin_bag(bag, "ar"), _admin_bag(bag, "en")
    assert set(ar) == set(en)
    for key, value in ar.items():
        if isinstance(value, dict):
            assert isinstance(en[key], dict), f"{key} is a group in ar and not in en"
            assert set(value) == set(en[key]), f"{key} differs between locales"  # type: ignore[arg-type]


@pytest.mark.parametrize("bag", ADMIN_BAGS)
@pytest.mark.parametrize("locale", LOCALES)
def test_no_admin_screen_message_is_blank(locale: str, bag: str) -> None:
    for key, value in _admin_bag(bag, locale).items():
        if isinstance(value, str):
            assert value.strip(), f"{locale}.json {bag}.{key} is blank"
            continue
        assert isinstance(value, dict)
        for name, message in value.items():
            assert isinstance(message, str) and message.strip(), (
                f"{locale}.json {bag}.{key}.{name} is blank"
            )


# --- Admin machine codes ⇄ the dashboard's wording (phase-7 T16) --------------------------------
# The same invariant as the `design.*` bag at the top of this file, for the other family of codes
# the platform raises — and the one with the worse record. `admin.*` codes have twice been shipped
# with no wording in either locale and reached staff as *"Something went wrong. Please try again."*:
# the nine `admin.style_in_use` / `admin.panel_*` codes sat unworded from T13 until T14b worded them
# with the screens that raise them, and `admin.variant_sku_taken` / `admin.variant_not_found` sat
# unworded from **Phase-1 T6 until T16** — the whole life of the variant API before it had a screen.
# BUILD_STATE recorded both, and a recorded gap is not a forcing function.
#
# T16 is the first moment every `admin.*` and `admin_orders.*` code the backend can raise has
# wording in both locales, which is exactly when this becomes assertable rather than aspirational.
#
# **Read off the source rather than off a constant**, unlike the four families above. These codes
# have no enum: some are values in a router's `_ERROR_STATUS` map, some are literals in an inline
# `HTTPException` (the upload type/size refusals), and two are constructor arguments in
# `services/admin_configurator`. A scan for the string literal is the only enumeration that sees all
# three shapes, and it fails safe — a code written any other way is not a code this can guard, and
# the count assertion below notices if the scan stops finding them at all.
#
# **The floor, not the ceiling.** `useApiErrorMessage` resolves a code against the *calling
# surface's* bag, so this asserts only that some admin surface can say what each code means. It does
# not prove the right screen has it — but the failure it does catch is the one that has actually
# happened twice, and a per-surface map would have to guess which router each screen calls.
# Where the codes are written, and where the wording lives.
BACKEND_APP = Path(__file__).resolve().parents[1] / "app"
ADMIN_ERROR_BAGS_PREFIX = "Admin"
# A machine code exactly as it is written on the wire: quoted, dotted, lower snake case. Both admin
# families — `admin.*` (catalogue + configurator) and `admin_orders.*` (the §11 order queue, which
# takes its own namespace because the same conditions refuse a production render).
ADMIN_CODE_RE = re.compile(r'"(admin(?:_orders)?\.[a-z_]+)"')


def _admin_codes() -> set[str]:
    """Every `admin.*` / `admin_orders.*` code written anywhere under `app/`."""
    return {
        match.group(1)
        for path in BACKEND_APP.rglob("*.py")
        for match in ADMIN_CODE_RE.finditer(path.read_text(encoding="utf-8"))
    }


def _admin_error_keys(locale: str) -> set[str]:
    """The union of the `errors` sub-bags of every `Admin*` namespace, for one locale."""
    data = json.loads((MESSAGES_DIR / f"{locale}.json").read_text(encoding="utf-8"))
    keys: set[str] = set()
    for name, bag in data.items():
        if name.startswith(ADMIN_ERROR_BAGS_PREFIX) and isinstance(bag, dict):
            errors = bag.get("errors")
            if isinstance(errors, dict):
                keys |= set(errors)
    return keys


def test_the_scan_actually_finds_admin_codes() -> None:
    """Guards the guard: a scan that silently matched nothing would pass the test below."""
    assert len(_admin_codes()) >= 25


@pytest.mark.parametrize("locale", LOCALES)
def test_every_admin_code_has_wording(locale: str) -> None:
    """A code with no message reaches staff as `errors.generic` — §13.1's specificity, discarded."""
    expected = {code.replace(".", "_") for code in _admin_codes()}
    missing = sorted(expected - _admin_error_keys(locale))
    assert not missing, f"{locale}.json has no admin error wording for: {missing}"
