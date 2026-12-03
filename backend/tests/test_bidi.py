"""Unicode bidi itemisation (UAX #9 subset) — `app.services.render.bidi`.

The defect these cover is not subtle and was measured before it was fixed: harfbuzz shapes one run
in one direction, so ``خريج 2026`` handed over whole as RTL came back ``خريج 6202``. All three
seeded templates carry a year, so every one of them printed a reversed number while the editor —
which uses the browser's own bidi — showed it correctly.

The assertions are about **visual order**: the sequence of runs a pen walks left to right across
the page, and the level of each. That is the contract `render/shaping` consumes, so testing it here
means the shaping tests do not have to re-derive it.
"""

from __future__ import annotations

import pytest
from app.services.render import bidi

# The three seeded template lines (`scripts/seed.py`), which are the reason this exists.
_GRADUATE = "خريج 2026"
_CLASS_OF = "دفعة 2026"


def _visual(text: str, direction: str = "auto") -> list[tuple[str, int]]:
    return [(run.text, run.level) for run in bidi.visual_runs(text, direction)]


# --- Base level (P2/P3, HL1) --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("خريج", 1),  # first strong is Arabic
        ("Class", 0),
        (_GRADUATE, 1),  # the digits are not strong; the Arabic decides
        ("2026", 0),  # no strong character at all → left-to-right
        ("", 0),
        ("!؟ خريج", 1),  # leading neutrals are skipped, not decisive
    ],
)
def test_auto_base_level_is_the_first_strong_character(text: str, expected: int) -> None:
    assert bidi.base_level(text, "auto") == expected


def test_a_declared_direction_overrides_the_content() -> None:
    """HL1: the text object's own ``direction`` is a higher-level protocol and wins."""
    assert bidi.base_level("Class of 2026", "rtl") == 1
    assert bidi.base_level("خريج", "ltr") == 0


# --- The digits, which are the whole point ------------------------------------------------------


@pytest.mark.parametrize("text", [_GRADUATE, _CLASS_OF])
def test_a_year_inside_an_arabic_line_is_its_own_left_to_right_run(text: str) -> None:
    """W2 + I2: an Arabic-context number is level 2 — even, therefore laid out left to right.

    Level 2 rather than 0 matters: it is *inside* the right-to-left line (so L2 places it to the
    left of the Arabic), while its own digits still run in reading order.
    """
    runs = bidi.visual_runs(text, "rtl")
    assert [run.text for run in runs] == ["2026", text[:5]]
    digits, arabic = runs
    assert (digits.level, digits.direction) == (2, "ltr")
    assert (arabic.level, arabic.direction) == (1, "rtl")


def test_the_digits_keep_their_character_order() -> None:
    """The regression in one line: the run's text is never reversed, only its placement moves."""
    digits = bidi.visual_runs(_GRADUATE, "rtl")[0]
    assert digits.text == "2026"
    assert _GRADUATE[digits.start : digits.start + len(digits.text)] == "2026"


def test_a_latin_line_with_a_year_stays_one_run() -> None:
    """W7: after a Latin strong type a number simply *is* Latin — no split, no reordering."""
    assert _visual("Class of 2026", "ltr") == [("Class of 2026", 0)]


def test_a_pure_arabic_line_stays_one_run() -> None:
    assert _visual("كلية الهندسة", "rtl") == [("كلية الهندسة", 1)]


# --- Mixed script -------------------------------------------------------------------------------


def test_a_latin_word_in_an_arabic_line_is_placed_left_of_it() -> None:
    assert _visual("مبروك Ahmed", "rtl") == [("Ahmed", 2), ("مبروك ", 1)]


def test_an_arabic_word_in_a_latin_line_is_placed_right_of_it() -> None:
    assert _visual("Ahmed مبروك", "ltr") == [("Ahmed ", 0), ("مبروك", 1)]


def test_three_segments_reorder_as_a_browser_does() -> None:
    """Logical خريج|2026|مبروك in an RTL line reads مبروك 2026 خريج from the left."""
    assert [text for text, _ in _visual("خريج 2026 مبروك", "rtl")] == [
        " مبروك",
        "2026",
        "خريج ",
    ]


# --- Weak types ---------------------------------------------------------------------------------


def test_a_thousands_separator_does_not_split_a_number() -> None:
    """W4: a comma between two European numbers joins them rather than breaking the run."""
    runs = bidi.visual_runs("1,000 د.ل", "rtl")
    assert "1,000" in [run.text for run in runs]


def test_a_combining_mark_stays_with_its_base() -> None:
    """W1: a non-spacing mark takes the type of what it sits on, so it cannot form its own run."""
    assert _visual("مُبارك", "rtl") == [("مُبارك", 1)]


def test_a_zero_width_joiner_stays_inside_the_arabic_run() -> None:
    """A joiner is how a customer forces a connected form; splitting the run would undo it.

    ZWJ is a boundary neutral, which UAX #9 removes for the algorithm — but it is still in the
    string and still reaches the shaper, so it has to keep the level of what precedes it.
    """
    assert _visual("ك‍م", "rtl") == [("ك‍م", 1)]


# --- Whitespace ---------------------------------------------------------------------------------


def test_trailing_whitespace_returns_to_the_base_level() -> None:
    """L1: otherwise a trailing space hangs off the wrong end and reads as a stray indent."""
    runs = bidi.visual_runs("خريج 2026 ", "rtl")
    assert runs[0].text == " " and runs[0].level == 1


def test_a_string_of_only_spaces_is_one_run_at_the_base_level() -> None:
    assert _visual("   ", "rtl") == [("   ", 1)]


def test_an_empty_string_has_no_runs() -> None:
    assert bidi.visual_runs("", "auto") == []


# --- The refusal ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "control",
    [
        "‪",  # LRE
        "‫",  # RLE
        "‬",  # PDF
        "‭",  # LRO
        "‮",  # RLO
        "⁦",  # LRI
        "⁧",  # RLI
        "⁨",  # FSI
        "⁩",  # PDI
    ],
)
def test_explicit_formatting_codes_are_refused_not_guessed_at(control: str) -> None:
    """An override changes what the line *says*, and the output of this tier is pressed vinyl.

    The subset cannot resolve these faithfully, so it refuses by name and `design_validation` turns
    that into ``design.bidi_unsupported`` — a specific code the customer can act on, rather than a
    line the shop prints wrong.
    """
    with pytest.raises(bidi.BidiUnsupported):
        bidi.visual_runs(f"خريج{control}2026", "rtl")


# --- Invariants -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [_GRADUATE, _CLASS_OF, "Class of 2026", "كلية الهندسة", "مبروك Ahmed", "1,000 د.ل", "   "],
)
@pytest.mark.parametrize("direction", ["rtl", "ltr", "auto"])
def test_runs_partition_the_string_exactly(text: str, direction: str) -> None:
    """Every character appears in exactly one run, and no run invents or drops one.

    Reassembling by ``start`` must give the original string back — the property that keeps the
    shaper's cluster indices pointing at the characters the customer actually typed.
    """
    runs = bidi.visual_runs(text, direction)
    rebuilt = "".join(run.text for run in sorted(runs, key=lambda r: r.start))
    assert rebuilt == text
    assert sum(len(run.text) for run in runs) == len(text)
    for run in runs:
        assert text[run.start : run.start + len(run.text)] == run.text


@pytest.mark.parametrize("text", [_GRADUATE, "Class of 2026", "مبروك Ahmed"])
def test_a_level_is_a_direction(text: str) -> None:
    for run in bidi.visual_runs(text, "auto"):
        assert run.direction == ("rtl" if run.level % 2 else "ltr")


def test_is_mixed_names_the_two_cases() -> None:
    assert bidi.is_mixed(_GRADUATE, "rtl") is True
    assert bidi.is_mixed("كلية الهندسة", "rtl") is False
