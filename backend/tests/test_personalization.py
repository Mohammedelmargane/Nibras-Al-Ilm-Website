"""§7 personalisation fields: the shared reader and server-side substitution (Phase-6 T1).

Pure — no database, no HTTP, no rendering — because the substitution is the primitive every later
Phase-6 task builds on and it should be exercisable exhaustively without any of them.

Two claims carry the task. **The derived design differs from the master in exactly one way**: the
text of the objects that claim a substituted field, and nothing else — asserted by diffing the two
documents rather than by reading the interesting object. And **the canvas carries a key, never the
text** (Rule 3), which is what makes the reader's tolerance interesting: a malformed claim must
survive as a claim so the validator can reject it, instead of disappearing into "ordinary text".
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
from app.core.fabric import (
    PERSONALIZATION_FIELD_KEY,
    TEXT_TYPES,
    is_field_key,
    personalization_field,
)
from app.services.personalization import derive_canvas, fields_in, substitute

_FIELD = PERSONALIZATION_FIELD_KEY


def _text(text: str, **over: object) -> dict:
    base: dict = {"type": "textbox", "text": text, "fontFamily": "Cairo", "fontSize": 40}
    base.update(over)
    return base


def _canvas(*objects: dict) -> dict:
    return {"version": "6.9.1", "objects": list(objects)}


# --- The reader: what counts as a claim ---------------------------------------------------


@pytest.mark.parametrize(
    ("obj", "expected"),
    [
        ({}, None),  # no claim
        ({_FIELD: None}, None),  # explicit null is no claim either
        ({_FIELD: "name"}, "name"),
        ({_FIELD: "  name  "}, "name"),  # trimmed: one field, not two spellings of it
        # Malformed claims are kept **as claims**, not dropped. Dropping one would read the object
        # as ordinary text, so the name would silently never be substituted on a paid-for garment;
        # keeping it sends an unusable *key* to the validator, which has a specific code for that.
        # A non-string is the **empty** key rather than that value stringified — see
        # `test_a_boolean_claim_is_not_stringified` for the divergence that would otherwise open.
        ({_FIELD: 42}, ""),
        ({_FIELD: True}, ""),
        ({_FIELD: ""}, ""),
        ({_FIELD: "   "}, ""),
        ({_FIELD: ["name"]}, ""),
    ],
)
def test_the_shared_reader_says_what_was_claimed(obj: dict, expected: str | None) -> None:
    assert personalization_field(obj) == expected


def test_a_boolean_claim_is_not_stringified() -> None:
    """The near-miss this reader exists in two tiers to catch.

    ``str(True)`` is ``"True"`` in Python and ``String(true)`` is ``"true"`` in JavaScript — and
    ``true`` **matches** the key syntax. Had either tier coerced, a payload sending
    ``{"personalizationField": true}`` would be a valid field to the editor and a malformed one to
    the validator: the same design, two answers. Both now read the empty key, which is unusable
    everywhere by construction.
    """
    assert personalization_field({_FIELD: True}) == ""
    assert is_field_key("true")  # which is exactly why coercion was the wrong call


@pytest.mark.parametrize("key", ["name", "n", "dept_2", "graduation_year", "a" * 32])
def test_usable_field_keys(key: str) -> None:
    assert is_field_key(key)


@pytest.mark.parametrize(
    "key",
    [
        "",
        "Name",  # the key is machinery, not a label — case would make two keys look like one
        "1name",  # must start with a letter so it can head a column and name a folder
        "name-2",
        "name 2",
        "name.2",
        "../name",  # §7 item 6 makes a key part of a path; this is why it is anchored
        "name\nother",
        # An Arabic *header* is expected at import; an Arabic *key* is not (T4 maps one to
        # the other), because a key also has to name a folder and head a column.
        "الاسم",
        "a" * 33,
        "42",
        "True",
    ],
)
def test_unusable_field_keys(key: str) -> None:
    assert not is_field_key(key)


def test_every_malformed_claim_is_an_unusable_key() -> None:
    """The reader's tolerance and the validator's strictness are two halves of one rule.

    Anything the reader hands back for a malformed claim must fail :func:`is_field_key`, or a
    payload could slip a field past the validator by sending something that is not a string.
    """
    for value in (42, True, False, "", "   ", ["name"], {"a": 1}, 3.5):
        claimed = personalization_field({_FIELD: value})
        assert claimed is not None
        assert not is_field_key(claimed)


# --- fields_in ------------------------------------------------------------------------------


def test_fields_in_returns_distinct_keys_in_canvas_order() -> None:
    canvas = _canvas(
        _text("الاسم", **{_FIELD: "name"}),
        _text("Class of 2026"),
        _text("القسم", **{_FIELD: "department"}),
        # The same field again, on the stole's other panel — one field, not two.
        _text("الاسم", **{_FIELD: "name"}),
    )
    assert fields_in(canvas) == ["name", "department"]


def test_a_design_with_no_fields_declares_none() -> None:
    assert fields_in(_canvas(_text("Congratulations"))) == []
    assert fields_in({}) == []
    assert fields_in({"objects": "not a list"}) == []


# --- substitute -----------------------------------------------------------------------------


def test_substitution_changes_the_field_text_and_nothing_else() -> None:
    """The claim of the whole task, asserted by diff rather than by reading one object."""
    master = _canvas(
        _text("الاسم", **{_FIELD: "name", "left": 10, "top": 20, "fill": "#ffffff"}),
        _text("دفعة 2026", left=10, top=90),
    )
    before = copy.deepcopy(master)

    derived = substitute(master, {"name": "سارة المبروك"})

    assert derived["objects"][0]["text"] == "سارة المبروك"
    # Every other property of the substituted object, and the whole of every other object, is
    # untouched — including the field key itself, so the derived design still knows what it is.
    expected = copy.deepcopy(before)
    expected["objects"][0]["text"] = "سارة المبروك"
    assert derived == expected
    # And the master is not mutated: one master feeds dozens of rows.
    assert master == before


def test_every_object_carrying_the_key_is_substituted() -> None:
    """A graduation stole hangs as two panels and the name belongs on both (phase-6 Q1).

    A key names a *field*, not an object — substituting only the first match would print the name
    down one side of the stole and the placeholder down the other.
    """
    master = _canvas(
        _text("الاسم", **{_FIELD: "name", "left": 10}),
        _text("الاسم", **{_FIELD: "name", "left": 300}),
        _text("القسم", **{_FIELD: "department"}),
    )
    derived = substitute(master, {"name": "سارة", "department": "الهندسة"})
    assert [obj["text"] for obj in derived["objects"]] == ["سارة", "سارة", "الهندسة"]


def test_a_field_with_no_value_keeps_the_masters_text() -> None:
    """An empty cell is a row verdict (T3), not something this quietly papers over.

    Substituting a placeholder or a blank here would hide the missing name §7 item 3 requires be
    shown to the customer before they order.
    """
    master = _canvas(
        _text("الاسم", **{_FIELD: "name"}),
        _text("القسم", **{_FIELD: "department"}),
    )
    derived = substitute(master, {"name": "سارة"})
    assert [obj["text"] for obj in derived["objects"]] == ["سارة", "القسم"]


def test_a_value_for_a_field_the_design_does_not_have_is_ignored() -> None:
    master = _canvas(_text("الاسم", **{_FIELD: "name"}))
    derived = substitute(master, {"name": "سارة", "honours": "بامتياز"})
    assert derived == _canvas(_text("سارة", **{_FIELD: "name"}))


def test_a_non_text_object_is_never_written_to() -> None:
    """The validator refuses a field key on a clip-art path; this keeps that true by construction.

    Writing ``text`` onto a ``Path`` would produce an object neither the renderer nor the editor
    can read, so the guard is here as well as in the rule.
    """
    master = _canvas(
        {"type": "Path", "clipArtId": 1, "fill": "#ffffff", _FIELD: "name"},
        _text("الاسم", **{_FIELD: "name"}),
    )
    derived = substitute(master, {"name": "سارة"})
    assert "text" not in derived["objects"][0]
    assert derived["objects"][1]["text"] == "سارة"


def test_substitution_is_deep_so_a_row_cannot_reach_into_the_master() -> None:
    """Sixty rows are substituted from one master; a shallow copy would let one row edit it."""
    master = _canvas(_text("الاسم", **{_FIELD: "name", "styles": {}}))
    first = substitute(master, {"name": "سارة"})
    second = substitute(master, {"name": "أحمد"})

    first["objects"][0]["styles"]["0"] = {"fill": "#ff0000"}
    assert master["objects"][0]["styles"] == {}
    assert second["objects"][0]["styles"] == {}
    assert second["objects"][0]["text"] == "أحمد"


def test_substituting_nothing_reproduces_the_master() -> None:
    master = _canvas(_text("الاسم", **{_FIELD: "name"}), _text("2026"))
    assert substitute(master, {}) == master


# --- derive_canvas: the size and the box the verdict solved (T16) -------------------------------


def test_the_derived_canvas_carries_both_solved_numbers() -> None:
    """A graduate's canvas is the master, substituted, at their size **and** their box width.

    The width half arrived at T16. Until then a derived canvas kept the master's ``width`` — which
    the editor's ``autoFitWidth`` had hugged around the *placeholder* — so the renderer wrapped
    every longer name at it. Asserted by diff, like the substitution above: exactly three
    properties of exactly the marked object may differ from the master.
    """
    master = _canvas(
        _text("سارة", **{_FIELD: "name", "width": 80.375}),
        _text("دفعة 2026", width=120.0),
    )
    before = copy.deepcopy(master)

    derived = derive_canvas(master, {"name": "سارة المبروك"}, {0: 31.5}, {0: 132.0})

    expected = copy.deepcopy(before)
    expected["objects"][0].update({"text": "سارة المبروك", "fontSize": 31.5, "width": 132.0})
    assert derived == expected
    assert master == before


def test_a_solved_width_may_narrow_the_box_as_well_as_widen_it() -> None:
    """Hug, both directions (decided with the product owner, 2026-09-04).

    The derived box is what the editor would have drawn had this graduate typed their own name, so
    a name shorter than the placeholder gets a *shorter* box. Keeping the placeholder's width for
    short names would leave a centred or right-aligned field sitting differently from row to row.
    """
    master = _canvas(_text("سارة المبروك", **{_FIELD: "name", "width": 132.0}))
    derived = derive_canvas(master, {"name": "نور"}, {}, {0: 41.0})
    assert derived["objects"][0]["width"] == 41.0


def test_a_field_the_verdict_did_not_solve_keeps_the_masters_box() -> None:
    """No entry means no change: the verdict omits a field it decided not to re-fit."""
    master = _canvas(_text("سارة", **{_FIELD: "name", "width": 80.375, "autoFitWidth": False}))
    derived = derive_canvas(master, {"name": "سارة المبروك"}, {}, {})
    assert derived["objects"][0]["width"] == 80.375
    assert derived["objects"][0]["text"] == "سارة المبروك"


@pytest.mark.parametrize("bad", [0.0, -12.0, float("nan"), float("inf")])
def test_an_unusable_number_is_ignored_rather_than_written(bad: float) -> None:
    """For either property. An object that inks nothing is the renderer's existing case; it must
    not become one here by way of a bad float."""
    master = _canvas(_text("سارة", **{_FIELD: "name", "width": 80.375, "fontSize": 50}))
    derived = derive_canvas(master, {"name": "أحمد"}, {0: bad}, {0: bad})
    assert derived["objects"][0]["fontSize"] == 50
    assert derived["objects"][0]["width"] == 80.375


def test_an_index_outside_the_canvas_is_ignored() -> None:
    """The two maps are keyed by master object index, and a stale key must not write anywhere."""
    master = _canvas(_text("سارة", **{_FIELD: "name", "width": 80.375}))
    derived = derive_canvas(master, {"name": "أحمد"}, {7: 20.0}, {-1: 300.0, 7: 300.0})
    assert derived == _canvas(_text("أحمد", **{_FIELD: "name", "width": 80.375}))


def test_deriving_with_no_solved_numbers_is_exactly_substitution() -> None:
    master = _canvas(_text("سارة", **{_FIELD: "name", "width": 80.375}), _text("2026"))
    assert derive_canvas(master, {"name": "أحمد"}) == substitute(master, {"name": "أحمد"})


# --- Two-tier parity --------------------------------------------------------------------------


def test_the_frontend_twin_declares_the_same_key_and_syntax() -> None:
    """`frontend/lib/canvas/fields.ts` is the other half of this reader (§5.8-7, one utility).

    Read out of the source rather than duplicated as a literal, so the two cannot drift silently —
    the same parity discipline `test_curve.py` keeps for `MAX_CURVATURE` and `app.core.arabic` /
    `lib/arabic.ts` keep for Arabic detection. If they drift, the editor and the validator disagree
    about which objects are fields, which is a name that never gets printed.
    """
    source = (
        Path(__file__).resolve().parents[2] / "frontend" / "lib" / "canvas" / "fields.ts"
    ).read_text(encoding="utf-8")

    assert f'export const PERSONALIZATION_FIELD_KEY = "{PERSONALIZATION_FIELD_KEY}";' in source
    assert "export const FIELD_KEY_PATTERN = /^[a-z][a-z0-9_]{0,31}$/;" in source
    # The literal above must be the pattern this module actually enforces, not a lookalike.
    from app.core.fabric import _FIELD_KEY

    assert _FIELD_KEY.pattern == "^[a-z][a-z0-9_]{0,31}$"


def test_the_preview_twin_declares_the_same_text_types() -> None:
    """`frontend/lib/canvas/row-preview.ts` derives the canvas the customer *looks* at (T13).

    The canvas the shop presses is :func:`derive_canvas`'s; the one on screen is that module's, and
    the two agree only while they agree on what a text object is. A tag in one list and not the
    other is an object the preview substitutes and the press does not, or the reverse — a name the
    customer approved on a stole that will not carry it.

    Read out of the source for the same reason the key above is, and pinned as a *set* so the two
    may not drift by order either.
    """
    source = (
        Path(__file__).resolve().parents[2] / "frontend" / "lib" / "canvas" / "row-preview.ts"
    ).read_text(encoding="utf-8")

    declaration = re.search(
        r"export const TEXT_TYPES: readonly string\[\] = \[(.*?)\];", source, re.DOTALL
    )
    assert declaration is not None, "row-preview.ts no longer declares TEXT_TYPES"
    assert set(re.findall(r'"([^"]+)"', declaration.group(1))) == set(TEXT_TYPES)
