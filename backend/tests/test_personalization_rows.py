"""§7 item 3's row verdicts — fit, font coverage, empty cells (Phase-6 T3).

DB-free, like the primitive it builds on (``tests/test_personalization.py``): the verdicts decide
what a hundred strangers' names do to a garment, and that should be exercisable exhaustively without
a database, a session or a request.

Three claims carry the task. **A name's fit is measured, never estimated** — the assertions go
through harfbuzz and the panel geometry, and one of them shows a lam-alef string measuring far
narrower than its character count implies, which is exactly the thing ``len()`` gets wrong.
**Overflow has two tiers** (phase-6 Q9): a shrink the representative may accept, and a block that
stops the order, with the boundary sitting exactly on ``configurator.min_text_height_mm``. And
**every problem in a row is reported at once**, unlike the validator, because the person reading it
is fixing a table rather than submitting a design.
"""

from __future__ import annotations

import time

import pytest
from app.core import panels, textfit
from app.services import design_metrics, design_validation
from app.services import personalization_rows as rows
from app.services.personalization import derive_canvas
from app.services.render import fonts as render_fonts
from app.services.render import scene
from app.services.render.shaping import advance_mm

# The seeded family hashes (tests/test_shaping.py HASHES) — the verified server binaries.
CAIRO_SHA = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"
ROBOTO_SHA = "e899ddffc224cb5db4f6c31eb9e3f08adf691a02c0284d2ccad853cce619d138"
AMIRI_SHA = "8f4a9e621ca328439dfe83e25ac9016f7e5b56a497512fd83da14b82f5401747"

# A seeded STANDARD stole: two 250 x 1600 side strips, text turned 90° and running down each.
PANEL_W = 250.0
PANEL_H = 1600.0

MIN_TEXT_MM = 10.0  # a plausible `configurator.min_text_height_mm`; the seed ships 0 (Rule 4)


@pytest.fixture(scope="module")
def fonts() -> dict[str, render_fonts.ResolvedFont]:
    return {
        "Cairo": render_fonts.resolve_font("Cairo", CAIRO_SHA),
        "Roboto": render_fonts.resolve_font("Roboto", ROBOTO_SHA),
        "Amiri": render_fonts.resolve_font("Amiri", AMIRI_SHA),
    }


# The same two panels, as a module constant as well as a fixture: the helpers below need it to ask
# the T1 placement question, and a helper cannot take a fixture.
LAYOUT = panels.panel_layout(
    panels.uniform_specs(width_mm=PANEL_W, height_mm=PANEL_H, panel_count=2)
)


@pytest.fixture(scope="module")
def layout() -> tuple[panels.Panel, ...]:
    return LAYOUT


def _field(**over: object) -> dict:
    """A name field as the editor draws one on a side strip: rotated 90°, Arabic, one line.

    ``left`` is the cross axis at 90°, and it must clear the face's own ink band, not Fabric's line
    box: the renderer inks from ``fontSize × 1.13 − ascent`` to ``fontSize × 1.13 + descent``, which
    for Cairo at 40 mm reaches 68.0 mm across. It was 60 until phase-7 T1, which is a *master* whose
    substituted names land off the platen — the exact defect T1 fixes, sitting unnoticed in the
    fixture because nothing measured that axis.
    """
    obj: dict = {
        "type": "textbox",
        "text": "اسم",
        "fontFamily": "Cairo",
        "fontSize": 40,
        "fill": "#ffffff",
        "left": 70,
        "top": 100,
        "angle": 90,
        "direction": "rtl",
        "textAlign": "left",
        "width": 200,
        "personalizationField": "name",
    }
    obj.update(over)
    return obj


def _canvas(*objects: dict) -> dict:
    return {"version": "6.9.1", "objects": list(objects)}


def _slots(layout: tuple[panels.Panel, ...], fonts: dict, *objects: dict) -> tuple:
    return rows.field_slots(_canvas(*objects), layout=layout, fonts=fonts)


def _verdict(
    slots: tuple,
    fonts: dict,
    name: str,
    *,
    minimum: float = MIN_TEXT_MM,
    layout: tuple[panels.Panel, ...] = LAYOUT,
):
    return rows.verdict_for_row(
        slots, {"name": name}, fonts=fonts, layout=layout, min_text_height_mm=minimum
    )


def _codes(verdict) -> list[str]:
    return [issue.code for issue in verdict.issues]


# --- Where a field sits, and how much room that leaves it ---------------------------------------


def test_a_field_is_found_on_the_panel_it_prints_on(layout: tuple, fonts: dict) -> None:
    (slot,) = _slots(layout, fonts, _field())

    assert slot.key == "name"
    assert slot.object_index == 0
    assert slot.panel_index == 0  # the LEFT strip
    assert slot.font_family == "Cairo"
    assert slot.font_size_mm == 40


def test_the_room_shrinks_as_the_field_moves_toward_the_panel_edge(
    layout: tuple, fonts: dict
) -> None:
    """The reason the editor's own cap is not enough on its own.

    ``platen_run_length`` answers "how long a run does this panel hold at this angle" and is the
    same 1600 mm wherever the box is; the editor can afford that because it clamps a growing box
    back inside the panel. The server is measuring a name it cannot move, so a field anchored near
    the far edge has to be told what is actually left in front of it.
    """
    room = [_slots(layout, fonts, _field(top=top))[0].run_length_mm for top in (100, 800, 1400)]

    assert room == sorted(room, reverse=True)
    assert room[0] > 1400  # near the top of the strip: nearly the whole 1600 mm
    assert room[2] < 250  # near the bottom: only what is left below it
    # And never more than the panel itself offers, whatever the position.
    assert max(room) <= PANEL_H


def test_the_run_grows_forward_along_the_baseline(layout: tuple, fonts: dict) -> None:
    """The direction ``_forward_headroom`` assumes, checked against the renderer itself.

    Fabric pins a Textbox by ``left``/``top`` and grows its width, so a longer line extends along
    the object's local +x — which at 90° is canvas +y. Measured rather than asserted from the
    transform, so this fails if the placement model ever changes underneath.
    """
    short = design_metrics.measure_design(
        _canvas(_field(text="اسم")), width_mm=500, height_mm=PANEL_H, fonts=fonts
    ).bounds[0]
    long = design_metrics.measure_design(
        _canvas(_field(text="اسم الخريج المبروك الطرابلسي")),
        width_mm=500,
        height_mm=PANEL_H,
        fonts=fonts,
    ).bounds[0]

    assert long.max_y_mm > short.max_y_mm  # forward: the leading edge moved
    assert long.min_y_mm == pytest.approx(short.min_y_mm, abs=0.5)  # the anchor did not


def test_a_blank_placeholder_is_still_a_field(layout: tuple, fonts: dict) -> None:
    """A name field drawn empty inks nothing, so it has no measured box — and still has a panel."""
    (slot,) = _slots(layout, fonts, _field(text="", top=200))

    assert slot.key == "name"
    assert slot.run_length_mm == pytest.approx(PANEL_H - 200, abs=1.0)


def test_an_unmarked_object_is_not_a_field(layout: tuple, fonts: dict) -> None:
    obj = _field()
    del obj["personalizationField"]
    assert _slots(layout, fonts, obj) == ()


def test_a_hidden_field_is_skipped_like_the_renderer_skips_it(layout: tuple, fonts: dict) -> None:
    """A field that lays no ink cannot block a checkout over a name that is never pressed."""
    assert _slots(layout, fonts, _field(visible=False)) == ()


def test_a_field_outside_every_panel_is_left_to_the_validator(layout: tuple, fonts: dict) -> None:
    """The design is already unmanufacturable; repeating that per row buries the row problems."""
    assert _slots(layout, fonts, _field(top=-500)) == ()


# --- The fit: two tiers, both measured (phase-6 Q9/Q10) -----------------------------------------


def test_a_name_that_fits_is_reported_ok(layout: tuple, fonts: dict) -> None:
    """The §15 acceptance's own comparison: the same name at 12 characters fits the field."""
    slots = _slots(layout, fonts, _field(top=1400))
    verdict = _verdict(slots, fonts, "سارة")

    assert verdict.status == "ok"
    assert verdict.issues == ()
    assert verdict.fitted_sizes == {}
    assert not verdict.blocks_checkout


def test_a_long_name_is_shrunk_and_the_size_is_reported(layout: tuple, fonts: dict) -> None:
    """A name that fits only by shrinking, but stays legible — Q9's first tier, a warning."""
    slots = _slots(layout, fonts, _field(top=1400))
    verdict = _verdict(slots, fonts, "سارة المبروك")

    assert verdict.status == "warning"
    assert not verdict.blocks_checkout
    (issue,) = verdict.issues
    assert issue.code == rows.ROW_TEXT_SHRUNK
    assert issue.field == "name"
    assert issue.fitted_size_mm is not None
    assert issue.fitted_size_mm < 40  # smaller than the master drew it...
    assert issue.fitted_size_mm >= MIN_TEXT_MM  # ...but still legible
    assert verdict.fitted_sizes == {0: issue.fitted_size_mm}


def test_the_reported_size_actually_fits(layout: tuple, fonts: dict) -> None:
    """The number is a promise, so it is checked by re-measuring rather than trusted."""
    slots = _slots(layout, fonts, _field(top=1400))
    (slot,) = slots
    name = "سارة المبروك"
    (issue,) = _verdict(slots, fonts, name).issues

    assert issue.fitted_size_mm is not None
    fitted = advance_mm(name, fonts["Cairo"], font_size_mm=issue.fitted_size_mm, direction="rtl")
    assert fitted <= slot.run_length_mm
    # ...and it is the *largest* size that does: a hair bigger and it no longer fits, so the shrink
    # is minimal rather than merely safe (phase-6 Q10 — never smaller than it has to be).
    bigger = advance_mm(
        name, fonts["Cairo"], font_size_mm=issue.fitted_size_mm * 1.02, direction="rtl"
    )
    assert bigger > slot.run_length_mm


def test_a_name_that_cannot_fit_even_at_the_minimum_blocks_the_row(
    layout: tuple, fonts: dict
) -> None:
    """Q9's second tier, and §5.4's *"impossible to submit"* — with the size it would need."""
    slots = _slots(layout, fonts, _field(text="", top=1550))
    verdict = _verdict(slots, fonts, "عبد الرحمن بن محمد المبروك الطرابلسي الغرياني")

    assert verdict.status == "error"
    assert verdict.blocks_checkout
    (issue,) = verdict.issues
    assert issue.code == rows.ROW_TEXT_OVERFLOW
    assert issue.required_size_mm is not None
    assert issue.required_size_mm < MIN_TEXT_MM
    assert issue.fitted_size_mm is None
    # A blocked row is recorded at the floor, not at a size no press could hold — a preview (T13)
    # shows the smallest legible type rather than a hairline.
    assert verdict.fitted_sizes == {0: MIN_TEXT_MM}


def test_the_boundary_between_a_warning_and_a_block_is_the_setting(
    layout: tuple, fonts: dict
) -> None:
    """The two tiers meet exactly at ``configurator.min_text_height_mm`` — Rule 4, no second number.

    The same name and the same field, judged twice: once with a minimum just under the size it needs
    and once with one just over. Nothing else moves.
    """
    slots = _slots(layout, fonts, _field(top=1400))
    name = "سارة المبروك الطرابلسي"
    needed = _verdict(slots, fonts, name, minimum=0.0).issues[0].fitted_size_mm
    assert needed is not None

    below = _verdict(slots, fonts, name, minimum=needed - 0.5)
    above = _verdict(slots, fonts, name, minimum=needed + 0.5)

    assert _codes(below) == [rows.ROW_TEXT_SHRUNK]
    assert _codes(above) == [rows.ROW_TEXT_OVERFLOW]


def test_an_unset_minimum_turns_the_hard_tier_off(layout: tuple, fonts: dict) -> None:
    """The seeded value is 0: what is too small to press is measured on the shop's own equipment.

    Absent configuration is a shop state, not a customer error — the same reading
    ``design_validation.threshold_mm`` already gives a missing row — so every overflow is a shrink
    warning until the shop records a number.
    """
    slots = _slots(layout, fonts, _field(text="", top=1550))
    verdict = _verdict(slots, fonts, "عبد الرحمن بن محمد المبروك الطرابلسي الغرياني", minimum=0.0)

    assert _codes(verdict) == [rows.ROW_TEXT_SHRUNK]
    assert not verdict.blocks_checkout


def test_a_field_is_never_grown_to_fill_the_panel(layout: tuple, fonts: dict) -> None:
    """Auto-shrink, **never grow** (Q10): a three-letter name must not become enormous."""
    slots = _slots(layout, fonts, _field(top=100))  # ~1500 mm of room for a 3-letter name
    verdict = _verdict(slots, fonts, "علي")

    assert verdict.status == "ok"
    assert verdict.fitted_sizes == {}


def test_fit_is_harfbuzz_and_not_a_character_count(layout: tuple, fonts: dict) -> None:
    """The assertion that proves the measurement is real (§5.8-5).

    Eight characters of lam-alef shape into four ligatures and print far narrower than eight
    characters that do not ligate. A verdict counting characters would flag the wrong one of these
    two names; measuring the shaped run flags neither, or the right one.
    """
    ligating = "لالالالا"
    plain = "لململململ"[:8]
    assert len(ligating) == len(plain) == 8

    cairo = fonts["Cairo"]
    assert (
        advance_mm(ligating, cairo, font_size_mm=40, direction="rtl")
        < advance_mm(plain, cairo, font_size_mm=40, direction="rtl") - 20
    )

    # ...and the verdicts follow the ink, not the count: a field with room for the ligated string
    # but not the plain one splits them, where any character-count rule would treat them alike.
    room = advance_mm(ligating, cairo, font_size_mm=40, direction="rtl") + 5
    slots = _slots(layout, fonts, _field(text="", top=PANEL_H - room))
    assert _verdict(slots, fonts, ligating).status == "ok"
    assert _codes(_verdict(slots, fonts, plain)) == [rows.ROW_TEXT_SHRUNK]


def test_two_objects_sharing_a_key_are_both_fitted(layout: tuple, fonts: dict) -> None:
    """A stole hangs as two panels and the name belongs on both (phase-6 Q1).

    The narrower of the two decides its own object's size: each panel is pressed on its own, so a
    field crowded on the right strip must not silently shrink the left one, and a field with room
    must not be shrunk to match its twin.
    """
    slots = _slots(
        layout,
        fonts,
        _field(text="", top=200),  # LEFT: plenty of room
        _field(text="", left=320, top=1450),  # RIGHT: nearly at the bottom edge
    )
    assert [slot.panel_index for slot in slots] == [0, 1]

    verdict = _verdict(slots, fonts, "سارة المبروك الطرابلسي")

    assert _codes(verdict) == [rows.ROW_TEXT_SHRUNK]  # only the crowded one complains
    assert set(verdict.fitted_sizes) == {1}
    assert verdict.fitted_sizes[1] < 40


# --- Empty cells (§7 item 3) --------------------------------------------------------------------


@pytest.mark.parametrize("values", [{}, {"name": ""}, {"name": "   "}, {"name": None}])
def test_a_missing_or_blank_cell_blocks_the_row(layout: tuple, fonts: dict, values: dict) -> None:
    """An unfilled field prints the *placeholder*, not a blank — a stole reading "اسم".

    ``substitute`` leaves an object the row does not fill exactly as the master drew it, so this is
    not a cosmetic omission: it is a garment pressed with the word "Name" on it, unfixable once the
    press has closed. Decided with the product owner, 2026-08-30.
    """
    slots = _slots(layout, fonts, _field())
    verdict = rows.verdict_for_row(
        slots, values, fonts=fonts, layout=layout, min_text_height_mm=MIN_TEXT_MM
    )

    assert _codes(verdict) == [rows.ROW_FIELD_EMPTY]
    assert verdict.blocks_checkout
    assert verdict.issues[0].field == "name"


def test_an_empty_cell_is_not_also_measured(layout: tuple, fonts: dict) -> None:
    """One problem, one issue: there is no name to report a fit for."""
    slots = _slots(layout, fonts, _field(top=1400))
    verdict = rows.verdict_for_row(
        slots, {}, fonts=fonts, layout=layout, min_text_height_mm=MIN_TEXT_MM
    )

    assert len(verdict.issues) == 1
    assert verdict.fitted_sizes == {}


def test_a_value_for_a_field_the_master_does_not_declare_is_ignored(
    layout: tuple, fonts: dict
) -> None:
    """Mapping a spreadsheet's headers onto field keys is the import step's job (T4).

    A stray column is not a fact about the graduate, so it must not turn an otherwise good row red.
    """
    slots = _slots(layout, fonts, _field(top=100))
    verdict = rows.verdict_for_row(
        slots,
        {"name": "سارة", "faculty": "الهندسة"},
        fonts=fonts,
        layout=layout,
        min_text_height_mm=MIN_TEXT_MM,
    )

    assert verdict.status == "ok"


# --- Font coverage (§7 item 3) ------------------------------------------------------------------


def test_characters_the_font_cannot_draw_are_named(layout: tuple, fonts: dict) -> None:
    """ "Unsupported by the chosen font" is only actionable if the customer is told which ones."""
    slots = _slots(layout, fonts, _field(fontFamily="Roboto", direction="ltr", text="Name"))
    verdict = _verdict(slots, fonts, "Sara 商品")

    assert rows.ROW_UNSUPPORTED_CHARACTERS in _codes(verdict)
    issue = next(i for i in verdict.issues if i.code == rows.ROW_UNSUPPORTED_CHARACTERS)
    assert issue.characters == ("商", "品")
    assert issue.severity == "error"
    assert verdict.blocks_checkout


def test_an_arabic_name_in_a_latin_only_family_is_caught(layout: tuple, fonts: dict) -> None:
    """The realistic failure: a class picks a display face, then types Arabic names into it."""
    slots = _slots(layout, fonts, _field(fontFamily="Roboto", text="Name"))
    verdict = _verdict(slots, fonts, "سارة")

    issue = next(i for i in verdict.issues if i.code == rows.ROW_UNSUPPORTED_CHARACTERS)
    assert set(issue.characters) == set("سارة")


# --- A row reports everything wrong with it -----------------------------------------------------


def test_every_problem_in_a_row_is_reported_at_once(layout: tuple, fonts: dict) -> None:
    """Unlike the validator, which stops at the first failure because it guards one submission.

    The representative is fixing a table: a name that is both unprintable in this font *and* too
    long should not need two passes to discover.
    """
    slots = _slots(layout, fonts, _field(fontFamily="Roboto", text="", direction="ltr", top=1550))
    verdict = _verdict(slots, fonts, "Abdurrahman 商品 Al-Tarabulsi Al-Ghiryani")

    assert _codes(verdict) == [rows.ROW_UNSUPPORTED_CHARACTERS, rows.ROW_TEXT_OVERFLOW]
    assert verdict.status == "error"


def test_a_warning_and_an_error_together_still_block(layout: tuple, fonts: dict) -> None:
    """``error`` beats ``warning`` beats ``ok`` — the one word the table's row shows."""
    slots = _slots(
        layout,
        fonts,
        _field(text="", top=1400),  # room to shrink into
        _field(text="", left=310, top=1595),  # essentially no room at all
    )
    verdict = _verdict(slots, fonts, "سارة المبروك")

    assert {issue.severity for issue in verdict.issues} == {"warning", "error"}
    assert verdict.status == "error"
    assert verdict.blocks_checkout


# --- The whole table ----------------------------------------------------------------------------


def test_sixty_rows_in_sixty_verdicts_out_exactly_three_flagged(layout: tuple, fonts: dict) -> None:
    """The §15 acceptance's own shape, at the level that decides it.

    Fifty-seven ordinary names and three that overflow the field, which is precisely what the
    acceptance says the representative sees.
    """
    slots = _slots(layout, fonts, _field(text="", top=1400))
    table = [{"name": "سارة"} for _ in range(57)]
    table += [{"name": "عبد الرحمن بن محمد المبروك الطرابلسي"} for _ in range(3)]
    verdicts = rows.verdicts_for_rows(
        slots, table, fonts=fonts, layout=layout, min_text_height_mm=MIN_TEXT_MM
    )

    assert len(verdicts) == 60
    assert [verdict.row_index for verdict in verdicts] == list(range(60))
    assert sum(1 for verdict in verdicts if verdict.status != "ok") == 3
    assert {verdict.status for verdict in verdicts[:57]} == {"ok"}


def test_a_sixty_row_pass_is_measured_and_bounded(layout: tuple, fonts: dict) -> None:
    """Q8's cost model, asserted rather than assumed.

    The design deliberately builds **one** scene for the whole set — enough to place each field on
    its panel — and then spends only a shaping advance per row, because
    :func:`~app.services.render.shaping.advance_mm` measures the pen without drawing outlines. The
    alternative, a ~17 ms scene build per row, is what put Q8's 200-row cap at ~3.5 s.

    The ceiling is loose on purpose: this is a regression guard against the per-row scene build
    creeping back, not a benchmark.
    """
    slots = _slots(layout, fonts, _field(text="", top=1400))
    table = [{"name": f"سارة المبروك {index}"} for index in range(60)]
    rows.verdicts_for_rows(
        slots, table[:2], fonts=fonts, layout=layout, min_text_height_mm=MIN_TEXT_MM
    )  # warm

    started = time.perf_counter()
    verdicts = rows.verdicts_for_rows(
        slots, table, fonts=fonts, layout=layout, min_text_height_mm=MIN_TEXT_MM
    )
    elapsed = time.perf_counter() - started

    assert len(verdicts) == 60
    assert elapsed < 1.0


def test_a_master_with_no_fields_yields_no_verdicts(layout: tuple, fonts: dict) -> None:
    """Q19: a design with no marked field is an ordinary design, and the bulk flow is inert."""
    plain = _field()
    del plain["personalizationField"]
    slots = _slots(layout, fonts, plain)

    verdicts = rows.verdicts_for_rows(
        slots, [{"name": "سارة"}], fonts=fonts, layout=layout, min_text_height_mm=MIN_TEXT_MM
    )

    assert [verdict.status for verdict in verdicts] == ["ok"]


# --- The box, not just the type (T16) -----------------------------------------------------------
#
# A verdict decides two things about a graduate's name: the size it is pressed at, and the width of
# the box it is pressed in. The second half arrived last, after the §15 acceptance run showed what
# leaving it out cost — so these assertions go all the way through to `render/scene._lines_of`,
# which is the function that actually breaks a line in a print file.


def _editor_field(fonts: dict, *, text: str = "سارة", **over: object) -> dict:
    """A field as the **editor** leaves it: box hugged to the placeholder, `autoFitWidth` on.

    The hug is the point. `platen_run_length` caps it, `fitBoxWidth` sizes it, and the resulting
    `width` is therefore a fact about the *placeholder* — which is exactly why a derived canvas may
    not keep it.
    """
    advance = advance_mm(
        text, fonts["Cairo"], font_size_mm=50.0, direction="rtl", letter_spacing_mm=0.0
    )
    obj = _field(text=text, fontSize=50, left=150, top=200, width=advance + 2.0)
    obj["splitByGrapheme"] = True  # the §5.4 single-line auto-fit, as a side panel carries it
    obj.update(over)
    return obj


def _lines(canvas: dict, fonts: dict) -> list[str]:
    """The lines the production renderer would break this canvas's first object into."""
    obj = canvas["objects"][0]
    return scene._lines_of(obj, fonts["Cairo"], font_size_mm=obj["fontSize"], letter_spacing_mm=0.0)


def _derived(layout: tuple, fonts: dict, master_obj: dict, name: str) -> dict:
    master = _canvas(master_obj)
    slots = rows.field_slots(master, layout=layout, fonts=fonts)
    verdict = rows.verdict_for_row(
        slots, {"name": name}, fonts=fonts, layout=layout, min_text_height_mm=MIN_TEXT_MM
    )
    return derive_canvas(master, {"name": name}, verdict.fitted_sizes, verdict.fitted_widths)


def test_a_name_longer_than_the_placeholder_is_pressed_on_one_line(
    layout: tuple, fonts: dict
) -> None:
    """**The defect T13 found, at the renderer.**

    A master drawn with «سارة» hugs its box to «سارة». «سارة المبروك» is a longer name that fits
    the *panel* comfortably — the verdict says ``ok`` and nothing shrinks — and before T16 the
    renderer wrapped it at the placeholder's width anyway, mid-word, because a side panel carries
    ``splitByGrapheme``. Asserted through ``_lines_of`` rather than through the width, because the
    lines are what gets pressed.
    """
    master_obj = _editor_field(fonts)
    slots = _slots(layout, fonts, master_obj)
    verdict = _verdict(slots, fonts, "سارة المبروك")
    assert verdict.status == "ok"  # the row the customer is told is fine

    # What the master's own box would have done to it, had the derived canvas kept it…
    kept = derive_canvas(_canvas(master_obj), {"name": "سارة المبروك"}, verdict.fitted_sizes)
    assert len(_lines(kept, fonts)) > 1

    # …and what it does now.
    assert _lines(_derived(layout, fonts, master_obj, "سارة المبروك"), fonts) == ["سارة المبروك"]


def test_a_shrunk_name_is_pressed_on_one_line_too(layout: tuple, fonts: dict) -> None:
    """Q10's shrink and T16's box are one answer, not two: the box is solved at the shrunk size."""
    master_obj = _editor_field(fonts)
    long_name = ("عبد الرحمن محمد المبروك الفيتوري الترهوني " * 3).strip()
    slots = _slots(layout, fonts, master_obj)
    verdict = _verdict(slots, fonts, long_name)
    assert verdict.status == "warning"
    assert _codes(verdict) == [rows.ROW_TEXT_SHRUNK]

    derived = _derived(layout, fonts, master_obj, long_name)
    assert derived["objects"][0]["fontSize"] == pytest.approx(verdict.fitted_sizes[0])
    assert _lines(derived, fonts) == [long_name]


def test_a_shorter_name_narrows_the_box(layout: tuple, fonts: dict) -> None:
    """Hug, both directions — the derived box is what the editor would have drawn for this name."""
    master_obj = _editor_field(fonts, text="سارة المبروك")
    derived = _derived(layout, fonts, master_obj, "نور")
    assert derived["objects"][0]["width"] < master_obj["width"]
    assert _lines(derived, fonts) == ["نور"]


def test_the_widened_box_never_leaves_its_panel(layout: tuple, fonts: dict) -> None:
    """The cap that makes widening safe, checked where it actually matters — the ink.

    Measured through :func:`~app.services.design_metrics.measure_design` and
    :func:`~app.core.panels.panel_of`, which is the same pair ``validate_design`` uses, so this is
    the question T7's re-validation will ask of the derived design at checkout.

    The master here is the adversarial one: its placeholder is **already too wide for its own box**,
    which is the case that made ``spent + headroom`` overstate the run and pushed a derived name to
    1630.9 mm down a 1600 mm strip before ``box_run_mm`` existed.
    """
    master_obj = _field(text="سارة", fontSize=50, left=150, top=200, width=80.375)
    master_obj["splitByGrapheme"] = True
    canvas_w, canvas_h = panels.canvas_size(layout)

    for name in ("سارة المبروك", "نور", "ع" * 95):
        derived = _derived(layout, fonts, master_obj, name)
        measured = design_metrics.measure_design(
            derived, width_mm=canvas_w, height_mm=canvas_h, fonts=fonts, clip_art={}, images={}
        ).bounds[0]
        box = panels.Box(measured.min_x_mm, measured.min_y_mm, measured.max_x_mm, measured.max_y_mm)
        assert panels.panel_of(box, layout) is not None, name


def test_a_hand_sized_box_is_left_exactly_as_the_customer_set_it(
    layout: tuple, fonts: dict
) -> None:
    """`autoFitWidth: false` is the ml/mr drag — a deliberate width, not a leftover placeholder."""
    master_obj = _editor_field(fonts, autoFitWidth=False)
    slots = _slots(layout, fonts, master_obj)

    assert slots[0].refits_box is False
    assert _verdict(slots, fonts, "سارة المبروك").fitted_widths == {}
    derived = _derived(layout, fonts, master_obj, "سارة المبروك")
    assert derived["objects"][0]["width"] == master_obj["width"]


def test_a_field_on_a_wrapping_panel_keeps_the_whole_run(fonts: dict) -> None:
    """A back yoke is meant to wrap at word boundaries; hugging would flatten it into one line."""
    back = panels.panel_layout(
        (
            panels.PanelSpec(
                role=panels.PanelRole.back,
                width_mm=450.0,
                height_mm=450.0,
                orientation=panels.TextOrientation.horizontal,
                line_policy=panels.LinePolicy.multi_line_wrap,
                default_align=panels.TextAlign.center,
            ),
        )
    )
    assert back[0].wraps
    master_obj = _field(text="اسم الخريج", fontSize=30, angle=0, left=20, top=20, width=400)
    slots = rows.field_slots(_canvas(master_obj), layout=back, fonts=fonts)

    assert slots[0].refits_box is False
    verdict = rows.verdict_for_row(
        slots, {"name": "سارة"}, fonts=fonts, layout=back, min_text_height_mm=MIN_TEXT_MM
    )
    assert verdict.fitted_widths == {}


def test_a_curved_field_keeps_the_box_its_arc_was_drawn_from(layout: tuple, fonts: dict) -> None:
    """An arc's length *is* the box width, and this module's run model describes a straight line."""
    master_obj = _editor_field(fonts, text="Sara", fontFamily="Roboto", direction="ltr")
    master_obj["curvature"] = 40
    slots = _slots(layout, fonts, master_obj)

    assert slots[0].refits_box is False
    assert _verdict(slots, fonts, "Sara Almabrouk").fitted_widths == {}


def test_an_empty_cell_solves_no_box(layout: tuple, fonts: dict) -> None:
    """There is nothing to hug, and the row is blocked anyway (an empty cell is a row error)."""
    slots = _slots(layout, fonts, _editor_field(fonts))
    verdict = _verdict(slots, fonts, "   ")

    assert _codes(verdict) == [rows.ROW_FIELD_EMPTY]
    assert verdict.fitted_widths == {}


def test_the_solved_box_is_floored_at_the_editors_minimum(layout: tuple, fonts: dict) -> None:
    """A three-letter name still gets a box a caret fits in — the twin's `MIN_TEXT_BOX_MM`."""
    slots = _slots(layout, fonts, _editor_field(fonts))
    verdict = _verdict(slots, fonts, "أ")

    assert verdict.fitted_widths[0] >= textfit.MIN_TEXT_BOX_MM


# --- The cross axis: does the substituted ink still land on a panel? (phase-7 T1) ---------------
#
# The §15 Phase-6 acceptance run, reduced to its measurements. The editor placed a rotated
# side-panel field by reserving `ascent + descent` **downward from the object's pivot**, while the
# renderer inks from `1.13·fontSize − ascent` to `1.13·fontSize + descent` — the same height,
# 0.30 mm lower for the seeded Amiri at 50 mm. On a 90°-turned run that 0.30 mm is canvas *x*, so
# six graduates of sixty inked to x = −0.20 mm against a panel starting at x = 0, `panel_of`
# answered None, and the renderer emitted a weeding guide with no cut file beside it. Nothing
# measured that axis, so nothing refused.

# What `StoleCanvas.addText` + `constrain` left a field at, before and after the fix. Both are the
# *clamp*, not a taste: the old model required `left >= ascent + descent`, the new one
# `left >= 1.13·fontSize + descent`.
OLD_LEFT_MM = 87.9
NEW_LEFT_MM = 88.2
# «إبراهيم الشريف» is `e2e/fixtures/class-master.ts`'s NAME_POOL[7], which is why the browser spec
# reproduces the loss on demand.
ALEF_NAME = "إبراهيم الشريف"


def _amiri_master(fonts: dict, left: float, *, top: float = 640.0) -> dict:
    """A name field as the editor leaves one on the LEFT strip, at a given cross-axis placement."""
    line = scene.single_line_width_mm(
        "سارة",
        fonts["Amiri"],
        font_size_mm=50.0,
        direction="rtl",
        letter_spacing_mm=0.0,
        split_by_grapheme=True,
    )
    return _field(
        text="سارة",
        fontFamily="Amiri",
        fontSize=50,
        left=left,
        top=top,
        width=textfit.fit_box_width(line_width_mm=line, max_width_mm=PANEL_H),
        splitByGrapheme=True,
    )


def test_the_t16_acceptance_case_is_refused_at_the_placement_that_lost_it(fonts: dict) -> None:
    """The launch blocker, as a test: this row is refused instead of silently dropped.

    `materialise_units` promises in its own docstring that *"a class of sixty arriving fifty-nine
    strong is the failure this refusal exists to prevent"*, and until T1 the only thing it could
    refuse on was the run-length verdict — which called this row `ok`.
    """
    slots = _slots(LAYOUT, fonts, _amiri_master(fonts, OLD_LEFT_MM))
    verdict = _verdict(slots, fonts, ALEF_NAME)

    assert _codes(verdict) == [rows.ROW_OFF_PANEL]
    assert verdict.blocks_checkout
    (issue,) = verdict.issues
    # A fifth of a millimetre. The number is reported because "outside" and "outside by this much"
    # call for different actions, and D4 draws its stale/dragged line at 1 mm on the same measure.
    assert issue.off_panel_mm == pytest.approx(0.204, abs=0.01)
    assert issue.off_panel_mm < design_validation.STALE_PLACEMENT_TOLERANCE_MM


def test_the_same_name_passes_once_the_placement_is_fixed(fonts: dict) -> None:
    """Half B's 0.30 mm, from the other end: the row that was lost is now an ordinary row."""
    slots = _slots(LAYOUT, fonts, _amiri_master(fonts, NEW_LEFT_MM))

    assert _verdict(slots, fonts, ALEF_NAME).status == "ok"


def test_the_measured_row_is_the_one_derive_canvas_will_write(fonts: dict) -> None:
    """The check must measure the *actual* derived object, not a reconstruction of it.

    A second model of the object would be a second chance to disagree about exactly the ink/box
    question T1 exists to settle, so `derived_object` is pinned against `derive_canvas` here rather
    than trusted to stay in step.
    """
    master_obj = _amiri_master(fonts, NEW_LEFT_MM)
    slots = _slots(LAYOUT, fonts, master_obj)
    verdict = _verdict(slots, fonts, "سارة المبروك الطرابلسي الغرياني")

    slot = slots[0]
    from_rows = rows.derived_object(
        slot,
        "سارة المبروك الطرابلسي الغرياني",
        font_size_mm=verdict.fitted_sizes.get(slot.object_index),
        width_mm=verdict.fitted_widths.get(slot.object_index),
    )
    from_canvas = derive_canvas(
        _canvas(master_obj),
        {"name": "سارة المبروك الطرابلسي الغرياني"},
        verdict.fitted_sizes,
        verdict.fitted_widths,
    )["objects"][0]

    assert from_rows == from_canvas


def test_a_name_of_invisible_marks_is_refused_rather_than_pressed_blank(fonts: dict) -> None:
    """Not empty, so the empty-cell rule passes it; draws nothing, so the stole comes off blank.

    The same silent short delivery as the six lost units, one step further on — and the case that
    used to reach `production` and emit a weeding guide for a graduate with nothing to weed.
    """
    slots = _slots(LAYOUT, fonts, _amiri_master(fonts, NEW_LEFT_MM))
    verdict = _verdict(slots, fonts, "\u200f\u200e")  # RLM + LRM: real characters, no glyphs

    assert _codes(verdict) == [rows.ROW_NO_INK]
    assert verdict.blocks_checkout


def test_a_shrunk_name_is_measured_at_the_size_it_will_be_pressed(fonts: dict) -> None:
    """The band scales with the size, so a shrink can only move ink *away* from a panel edge.

    Asserted rather than assumed because the check runs on the derived object: measuring the name at
    the master's size while pressing it at the shrunk one would flag rows that print perfectly.
    """
    slots = _slots(LAYOUT, fonts, _amiri_master(fonts, NEW_LEFT_MM, top=1400.0))
    verdict = _verdict(slots, fonts, "عبد الرحمن بن محمد المبروك الطرابلسي الغرياني")

    assert _codes(verdict) == [rows.ROW_TEXT_SHRUNK]  # a warning, and no placement complaint
    assert not verdict.blocks_checkout


def test_a_row_already_blocked_on_the_run_axis_is_not_also_placed(fonts: dict) -> None:
    """The size recorded for an overflowing row is the §5.4 floor, not anything that gets pressed.

    Reporting millimetres off a panel for a stole nobody is making would bury the one
    instruction the representative can act on.
    """
    slots = _slots(LAYOUT, fonts, _amiri_master(fonts, OLD_LEFT_MM, top=1500.0))
    verdict = _verdict(slots, fonts, "عبد الرحمن بن محمد المبروك الطرابلسي الغرياني")

    assert _codes(verdict) == [rows.ROW_TEXT_OVERFLOW]


def test_a_correctly_placed_roster_never_pays_for_a_scene_build(fonts: dict) -> None:
    """The cost claim behind the two-step check, measured (phase-7 T1).

    Sixty rows, all clearing their panel, must answer from `text_ink_bound` alone — about 0.05 ms a
    row. A scene build per row would be ~5.7 ms each, which is the ~350 ms this design exists to
    avoid on a table the representative re-reads while typing.
    """
    slots = _slots(LAYOUT, fonts, _amiri_master(fonts, NEW_LEFT_MM))
    given = ["سارة", "محمد", "خديجة", "يوسف", "عائشة", "مريم"]
    table = [{"name": f"{given[index % len(given)]} المبروك"} for index in range(60)]
    rows.verdicts_for_rows(
        slots, table[:2], fonts=fonts, layout=LAYOUT, min_text_height_mm=MIN_TEXT_MM
    )

    started = time.perf_counter()
    verdicts = rows.verdicts_for_rows(
        slots, table, fonts=fonts, layout=LAYOUT, min_text_height_mm=MIN_TEXT_MM
    )
    elapsed = time.perf_counter() - started

    assert all(verdict.status == "ok" for verdict in verdicts)
    assert elapsed < 0.20, f"sixty rows took {elapsed * 1000:.0f} ms"
