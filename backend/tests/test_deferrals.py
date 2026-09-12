"""Every deferral is answered for — `docs/DEFERRALS.md` against the phase plans (T27).

**The failure this exists to make impossible.** A phase plan's *"Deferred out of Phase N (do not
build now)"* list is the right way to record a decision not to build something, and it is also
where two requirements went to be forgotten:

* ``font_licensing_surcharge`` / ``rush_fee`` sat in ``phase-5.md``'s list under the words *"both
  usually zero and neither requested"*. Two of §4's eight pricing terms had never been written, and
  T24 declared the project feature-complete on top of them. **T25** built them.
* **§11's production-day view** sat in ``phase-6.md``'s list as *"— Phase 7."* Its sibling in the
  same bullet was built at T15; it was not. **T26** built it.

Both were invisible for the same reason: the gap register is what an audit reads, and neither item
was in it. So this asserts the one link that was missing — **every bullet in every plan's deferred
list has a row in `docs/DEFERRALS.md`**, and every row that says ``carried`` names a phrase that is
findable in BUILD_STATE's *"Known gaps / deferred"*, where triggers and owners live.

It is a docs test in the backend suite because that is where the suite is; it imports no
application code and touches no database.

**What it deliberately does not do.** It does not judge whether a ``built`` row is true — nothing
short of reading the code can — and it does not see deferrals recorded anywhere but a plan's §5.
T26's bidi finding lived in a task entry and a docstring, and this would not have caught it. The
claim is narrow and exact: *nothing is deferred in a phase plan without being answered for.*
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_DOCS = Path(__file__).resolve().parents[2] / "docs"
_PLANS = sorted(_DOCS.glob("phases/phase-*.md"))
_DEFERRALS = _DOCS / "DEFERRALS.md"

#: Statuses a row may carry. `carried` is the only one with something still owed, and the only one
#: the test follows through into another document.
_STATUSES = {"built", "carried", "closed"}


def _deferred_section(plan: Path) -> str:
    """The plan's *"Deferred out of Phase N"* section, or "" if it has none.

    Phases 1–3 predate the convention and have no such section; that is not a failure.
    """
    text = plan.read_text(encoding="utf-8")
    heading = re.search(r"^##\s+\d+\.\s+Deferred out of Phase \d+.*$", text, re.M)
    if heading is None:
        return ""
    rest = text[heading.end() :]
    following = re.search(r"^##\s", rest, re.M)
    return rest[: following.start()] if following else rest


def _bullets(section: str) -> list[str]:
    """Top-level bullets, each one deferred item. Continuation lines belong to their bullet."""
    return [
        " ".join(bullet.split())
        for bullet in re.findall(r"^- (.+?)(?=\n- |\Z)", section, re.M | re.S)
    ]


def _rows() -> list[dict[str, str]]:
    """Every table row of ``DEFERRALS.md``, as ``{phase, num, item, status, evidence}``."""
    rows: list[dict[str, str]] = []
    phase = ""
    for line in _DEFERRALS.read_text(encoding="utf-8").splitlines():
        heading = re.match(r"^##\s+Phase (\d+)", line)
        if heading:
            phase = heading.group(1)
            continue
        cells = [cell.strip() for cell in line.split("|")[1:-1]] if line.startswith("|") else []
        # A data row: four cells (#, item, status, evidence), and a first cell that is an item
        # number rather than a header or the `---` separator.
        if len(cells) == 4 and re.fullmatch(r"\d+[a-z]?", cells[0]):
            rows.append(
                {
                    "phase": phase,
                    "num": cells[0],
                    "item": cells[1],
                    "status": cells[2].strip("* "),
                    "evidence": cells[3],
                }
            )
    return rows


def _known_gaps() -> str:
    """BUILD_STATE from the gap register to the end — the register plus the deviations behind it."""
    text = (_DOCS / "BUILD_STATE.md").read_text(encoding="utf-8")
    return text[text.index("## Known gaps / deferred") :]


def test_the_plans_have_deferred_sections_to_check() -> None:
    """Guard the guard: a scan that silently found nothing would pass everything below."""
    with_sections = [plan.name for plan in _PLANS if _deferred_section(plan)]
    assert len(with_sections) >= 4, f"expected several deferred sections, found {with_sections}"


def test_every_row_carries_a_known_status() -> None:
    rows = _rows()
    assert rows, "no rows parsed from DEFERRALS.md — the table shape changed"
    for row in rows:
        assert row["status"] in _STATUSES, (
            f"Phase {row['phase']} item {row['num']} has status {row['status']!r}; "
            f"expected one of {sorted(_STATUSES)}"
        )


def test_every_row_cites_evidence() -> None:
    """A status with nothing behind it is the thing this file was created to stop being possible."""
    for row in _rows():
        assert row["evidence"].strip(), (
            f"Phase {row['phase']} item {row['num']} ({row['item']}) claims "
            f"{row['status']!r} with no evidence"
        )


@pytest.mark.parametrize("plan", _PLANS, ids=lambda p: p.name)
def test_every_deferred_bullet_has_a_row(plan: Path) -> None:
    """The load-bearing assertion: nothing is deferred in a plan without being answered for.

    Matched by count rather than by text, because a bullet often defers several things at once and
    the table splits those into ``5a``/``5b``/``5c`` rows — the split is the useful part (Phase-6
    bullet 4 paired the low-stock UI, which was built at T15, with the production-day view, which
    was not, and pairing them is how the second one hid). So: **at least one row per bullet, and
    every bullet number represented.**
    """
    section = _deferred_section(plan)
    if not section:
        pytest.skip(f"{plan.name} predates the deferred-list convention")

    phase = re.search(r"phase-(\d+)", plan.name).group(1)
    bullets = _bullets(section)
    numbered = {row["num"] for row in _rows() if row["phase"] == phase}
    assert numbered, f"DEFERRALS.md has no rows for Phase {phase}"

    for index in range(1, len(bullets) + 1):
        covered = {num for num in numbered if re.fullmatch(rf"{index}[a-z]?", num)}
        assert covered, (
            f"Phase {phase} bullet {index} is deferred in {plan.name} and has no row in "
            f"docs/DEFERRALS.md:\n    {bullets[index - 1][:150]}"
        )

    # …and no row invents a bullet the plan does not have.
    for num in numbered:
        index = int(re.match(r"\d+", num).group())
        assert index <= len(bullets), (
            f"DEFERRALS.md row {num} claims a Phase-{phase} bullet {index}, "
            f"but {plan.name} lists only {len(bullets)}"
        )


def test_every_carried_row_is_findable_in_the_gap_register() -> None:
    """``carried`` is the status with something still owed, so it must reach the register.

    The register is where the trigger and the owner live, and it is what an audit reads. A deferral
    carried only in a phase plan is exactly the state `font_licensing_surcharge` was in for two
    phases. The evidence cell quotes a phrase; the phrase has to be there.
    """
    register = _known_gaps()
    missing: list[str] = []
    for row in _rows():
        if row["status"] != "carried":
            continue
        quoted = re.search(r'"([^"]+)"', row["evidence"])
        assert quoted, (
            f"Phase {row['phase']} item {row['num']} ({row['item']}) is carried, so its evidence "
            'must quote the phrase to find it by in the gap register, e.g. "weight_based"'
        )
        phrase = quoted.group(1)
        if phrase.lower() not in register.lower():
            missing.append(f"Phase {row['phase']} {row['num']} ({row['item']}): {phrase!r}")
    assert not missing, (
        "carried deferrals with no entry in BUILD_STATE's 'Known gaps / deferred':\n  "
        + "\n  ".join(missing)
    )
