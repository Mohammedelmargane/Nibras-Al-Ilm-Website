"""Unicode bidirectional itemisation — the run split harfbuzz needs (UAX #9, SPEC §6, ADR-001).

Harfbuzz shapes **one run, in one direction**. It does not do bidi and says so: resolving a mixed
Arabic/Latin line into directional runs is the caller's job, and until this module existed
``render/shaping`` was not doing it — a text object was handed to harfbuzz whole, in one declared
direction, so a Latin segment inside an Arabic line came back reversed. That is not a shaping
subtlety. ``خريج 2026`` printed as ``خريج 6202``, and all three seeded templates carry a year.

**What this implements.** The parts of UAX #9 that real stole text exercises, on the stdlib's own
character database (``unicodedata.bidirectional``), with no dependency:

* **P2/P3** — the paragraph level, when the caller says ``"auto"``.
* **W1–W7** — the weak-type resolution. This is the half that fixes the digits: a European Number
  after an Arabic letter becomes an Arabic Number (W2) and is laid out left-to-right *inside* a
  right-to-left line, which is precisely what a browser does and what the shop expects to read.
* **N1/N2** — neutrals (spaces, punctuation) take the surrounding direction, else the paragraph's.
* **I1/I2** — implicit embedding levels.
* **L1/L2** — the reordering: trailing whitespace resets to the base level, then each maximal
  sequence at or above every odd level is reversed, highest level first.

**What it deliberately does not implement, and what happens instead.** The explicit formatting
codes — ``RLE LRE RLO LRO PDF`` and the isolates ``RLI LRI FSI PDI`` (the X rules) — raise
:class:`BidiUnsupported`. They cannot be typed on a stole and they cannot be resolved correctly by
a subset, so the pipeline refuses the design by name rather than printing a line it has guessed at;
``design_validation`` turns that into ``design.bidi_unsupported``. **N0, the bracket-pair rule, is
not implemented**: a bracket resolves as an ordinary neutral (N1/N2). The visible consequence is
narrow — ``(2026)`` inside an Arabic line keeps its parentheses in logical rather than mirrored
order — and it is recorded as a deviation rather than hidden.

**Mirroring is not done here either.** UAX #9 L4 mirrors ``(`` to ``)`` in an RTL run; that is a
glyph-selection concern and harfbuzz applies it itself when the buffer direction is RTL, which it
now is for those runs.

The contract is deliberately narrow: this module reads a string and returns integer levels and
slices. It loads no font, shapes nothing, and knows nothing about millimetres.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Literal

# A resolved base direction. ``shaping.Direction`` additionally allows "auto", which is what P2/P3
# answers; by the time a level exists the question is settled.
BaseDirection = Literal["rtl", "ltr", "auto"]

# The explicit formatting codes (X rules). Present in a design → refuse rather than guess.
_EXPLICIT = frozenset({"RLE", "LRE", "RLO", "LRO", "PDF", "RLI", "LRI", "FSI", "PDI"})

# "NI" in the specification: neutral or isolate formatting characters, resolved by N1/N2.
_NEUTRAL = frozenset({"B", "S", "WS", "ON", "FSI", "LRI", "RLI", "PDI"})

# The strong types, for P2/P3 and for the "last strong" the W rules track.
_STRONG = frozenset({"L", "R", "AL"})


class BidiUnsupported(ValueError):
    """The string carries explicit bidi formatting codes this subset will not resolve.

    Raised rather than approximated: an embedding override changes what the line *says*, and a
    wrong guess reaches the customer as pressed vinyl.
    """


@dataclass(frozen=True)
class BidiRun:
    """One directional run, in **visual** order — left to right on the page.

    ``start`` indexes the original string, so a caller that must map a shaped glyph back to the
    character it came from (the §5.7 arc path walks clusters) can add it to harfbuzz's own
    cluster index and land on the right character.
    """

    text: str
    start: int
    level: int

    @property
    def direction(self) -> Literal["rtl", "ltr"]:
        """Odd levels are right-to-left — the whole of the level's meaning."""
        return "rtl" if self.level % 2 else "ltr"


def _types(text: str) -> list[str]:
    """The bidi class of each character. An unassigned codepoint reports ``""`` — treat as ON."""
    return [unicodedata.bidirectional(ch) or "ON" for ch in text]


def base_level(text: str, direction: BaseDirection = "auto") -> int:
    """The paragraph embedding level: 0 for left-to-right, 1 for right-to-left.

    An explicit ``direction`` wins (UAX #9 HL1 — a higher-level protocol may set the level), which
    is what the text object's own ``direction`` property is. ``"auto"`` applies **P2/P3**: the first
    strong character decides, and a string with none is left-to-right.
    """
    if direction == "rtl":
        return 1
    if direction == "ltr":
        return 0
    for kind in _types(text):
        if kind in ("R", "AL"):
            return 1
        if kind == "L":
            return 0
    return 0


def _resolve_weak(types: list[str], sos: str) -> None:
    """W1–W7, in place. ``sos`` is the strong type the sequence is entered with."""
    # W1 — a non-spacing mark takes the type of the character before it.
    previous = sos
    for i, kind in enumerate(types):
        if kind == "NSM":
            types[i] = previous
        previous = types[i]

    # W2 — a European Number becomes an Arabic Number when the last strong type was an Arabic
    # letter. This is the rule that makes "2026" inside an Arabic line behave like an Arabic
    # numeral: laid out left to right, positioned as part of the right-to-left line.
    strong = sos
    for i, kind in enumerate(types):
        if kind in _STRONG:
            strong = kind
        elif kind == "EN" and strong == "AL":
            types[i] = "AN"

    # W3 — Arabic letters are right-to-left from here on.
    for i, kind in enumerate(types):
        if kind == "AL":
            types[i] = "R"

    # W4 — a single separator between two numbers of the same kind joins them: "1,000", "1.5".
    for i in range(1, len(types) - 1):
        before, kind, after = types[i - 1], types[i], types[i + 1]
        if kind == "ES" and before == "EN" and after == "EN":
            types[i] = "EN"
        elif kind == "CS" and before == after and before in ("EN", "AN"):
            types[i] = before

    # W5 — a run of European Terminators adjacent to a European Number becomes number: "$50", "%".
    i = 0
    while i < len(types):
        if types[i] != "ET":
            i += 1
            continue
        run_end = i
        while run_end < len(types) and types[run_end] == "ET":
            run_end += 1
        before = types[i - 1] if i > 0 else sos
        after = types[run_end] if run_end < len(types) else None
        if before == "EN" or after == "EN":
            for j in range(i, run_end):
                types[j] = "EN"
        i = run_end

    # W6 — every separator/terminator still standing is an ordinary neutral.
    for i, kind in enumerate(types):
        if kind in ("ET", "ES", "CS"):
            types[i] = "ON"

    # W7 — a European Number after a left-to-right strong type simply *is* left-to-right.
    strong = sos
    for i, kind in enumerate(types):
        if kind in ("L", "R"):
            strong = kind
        elif kind == "EN" and strong == "L":
            types[i] = "L"


def _resolve_neutral(types: list[str], sos: str, eos: str, embedding: str) -> None:
    """N1/N2, in place — N0 (bracket pairs) is out of scope, see the module docstring.

    For the purposes of "what is on each side", a number counts as right-to-left: that is what
    makes the space in ``خريج 2026`` part of the Arabic line rather than a left-to-right island.
    """

    def as_direction(kind: str) -> str:
        return "R" if kind in ("R", "EN", "AN") else kind

    i = 0
    while i < len(types):
        if types[i] not in _NEUTRAL:
            i += 1
            continue
        run_end = i
        while run_end < len(types) and types[run_end] in _NEUTRAL:
            run_end += 1
        before = as_direction(types[i - 1]) if i > 0 else sos
        after = as_direction(types[run_end]) if run_end < len(types) else eos
        # N1 — surrounded by the same direction, take it. N2 — otherwise take the paragraph's.
        resolved = before if before == after and before in ("L", "R") else embedding
        for j in range(i, run_end):
            types[j] = resolved
        i = run_end


def resolve_levels(text: str, direction: BaseDirection = "auto") -> list[int]:
    """The resolved embedding level of every character (W, N and I rules).

    Raises :class:`BidiUnsupported` when the string carries explicit formatting codes.
    """
    types = _types(text)
    if any(kind in _EXPLICIT for kind in types):
        raise BidiUnsupported("explicit bidi formatting codes are not supported")

    base = base_level(text, direction)
    embedding = "R" if base else "L"
    # With no explicit codes the whole paragraph is one isolating run sequence, so the types it is
    # entered and left with are the paragraph's own direction (UAX #9 X10).
    _resolve_weak(types, embedding)
    _resolve_neutral(types, embedding, embedding, embedding)

    levels: list[int] = []
    for kind in types:
        if base % 2 == 0:
            # I1 — from an even level: R goes up one, the numbers up two.
            levels.append(base + 1 if kind == "R" else base + 2 if kind in ("AN", "EN") else base)
        else:
            # I2 — from an odd level: everything that is not R goes up one.
            levels.append(base + 1 if kind in ("L", "AN", "EN") else base)

    # Boundary neutrals (ZWJ/ZWNJ and the control characters) are removed by X9 for the purposes of
    # the algorithm, but they are still in the string and still matter to the shaper — a zero-width
    # joiner is how a customer forces a connected form. Keep them attached to what precedes them so
    # they stay inside the same harfbuzz run rather than splitting it in two.
    original = _types(text)
    for i, kind in enumerate(original):
        if kind == "BN" and i > 0:
            levels[i] = levels[i - 1]

    _reset_trailing(text, original, levels, base)
    return levels


def _reset_trailing(text: str, types: list[str], levels: list[int], base: int) -> None:
    """L1 — separators, and any whitespace trailing the line, return to the paragraph level.

    Without this a line typed with a trailing space in an Arabic box hangs that space on the wrong
    end of the line, which reads as a stray indent on the pressed stole.
    """
    for i, kind in enumerate(types):
        if kind in ("B", "S"):
            levels[i] = base
    for i in range(len(text) - 1, -1, -1):
        if types[i] not in ("WS", "B", "S", "BN"):
            break
        levels[i] = base


def visual_runs(text: str, direction: BaseDirection = "auto") -> list[BidiRun]:
    """Split ``text`` into directional runs, **ordered left to right as they are drawn** (L2).

    The caller shapes each run on its own, in ``run.direction``, and walks one pen across the list
    in the order returned. An empty string yields no runs.

    Raises :class:`BidiUnsupported` for explicit formatting codes.
    """
    if not text:
        return []

    levels = resolve_levels(text, direction)

    # Group into maximal spans of equal level — these are the runs, still in logical order.
    spans: list[tuple[int, int, int]] = []  # (start, end, level)
    start = 0
    for i in range(1, len(text) + 1):
        if i == len(text) or levels[i] != levels[start]:
            spans.append((start, i, levels[start]))
            start = i

    # L2 — reverse any contiguous sequence of runs at or above each level, from the highest level
    # down to the lowest odd one. This is the whole of the reordering: everything above is about
    # deciding the levels, and this is what turns them into an order on the page.
    highest = max(level for _, _, level in spans)
    lowest_odd = min((level for _, _, level in spans if level % 2), default=highest + 1)
    for level in range(highest, lowest_odd - 1, -1):
        i = 0
        while i < len(spans):
            if spans[i][2] < level:
                i += 1
                continue
            j = i
            while j < len(spans) and spans[j][2] >= level:
                j += 1
            spans[i:j] = reversed(spans[i:j])
            i = j

    return [BidiRun(text=text[s:e], start=s, level=level) for s, e, level in spans]


def is_mixed(text: str, direction: BaseDirection = "auto") -> bool:
    """Whether ``text`` resolves to more than one directional run.

    A convenience for the tests and for any caller that wants to know whether the single-run fast
    path applies; nothing in the pipeline branches on it, because :func:`visual_runs` already
    returns one run for the single-direction case.
    """
    return len({run.level % 2 for run in visual_runs(text, direction)}) > 1


__all__ = [
    "BaseDirection",
    "BidiRun",
    "BidiUnsupported",
    "base_level",
    "is_mixed",
    "resolve_levels",
    "visual_runs",
]
