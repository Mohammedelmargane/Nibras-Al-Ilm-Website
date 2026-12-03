"""§7 class-list import: CSV and XLSX bytes to a rectangular table (Phase-6 T4).

Pure — no database, no HTTP, no rendering — because the uploaded file is the least trustworthy
input in the phase and the whole point of parsing it in a DB-free module is that every hostile and
every clumsy shape can be exercised from bytes.

Two claims carry the task. **The file is read by its content, never its name** (§13.6): the same
bytes parse the same way whatever a phone called them, and a ZIP arriving as `class.csv` is a
workbook. And **a file that cannot be read is refused, never truncated or guessed at** (§13.1,
Rule 3) — every failure below asserts a specific code, and the row-cap test asserts that *nothing*
came back, because a parser that silently keeps the first 200 of 10 000 rows is a class order with
forty graduates missing.

The XLSX fixtures are written with openpyxl rather than checked in as blobs, so the reader is
exercised against what the library actually emits.
"""

from __future__ import annotations

import datetime as dt
import io
import re
import zipfile

import pytest
from app.core.tabular import (
    DEFAULT_MAX_CELL_LENGTH,
    ParsedTable,
    TableRejected,
    parse_table,
)
from openpyxl import Workbook

FIELDS = ("name",)
TWO_FIELDS = ("name", "department")

# Three names that exercise the reasons `len()` is not a measurement: a lam-alef ligature, a
# tatweel, and a plain two-word name.
NAMES = ("سارة المبروك", "عبدالله الفيتوري", "خالد بن سالم")


def _xlsx(rows: list[list[object]], *, sheets: int = 1) -> bytes:
    """A real workbook, written by openpyxl, as bytes."""
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    for index in range(1, sheets):
        book.create_sheet(f"extra{index}")
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _xlsx_with_formula(*, formula: str, cached: str) -> bytes:
    """A workbook whose A2 is a formula **with the value Excel last computed for it**.

    openpyxl writes formulas but never caches results, so the cell is rewritten in the sheet XML —
    the only way to present the reader with the shape a real Excel file has, which is what
    ``data_only=True`` exists to read.
    """
    base = _xlsx([["name"], ["placeholder"]])
    cell = f'<c r="A2" t="str"><f>{formula}</f><v>{cached}</v></c>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base)) as source, zipfile.ZipFile(buffer, "w") as target:
        for item in source.infolist():
            body = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                body = re.sub(rb'<c r="A2".*?</c>', cell.encode(), body, count=1)
            target.writestr(item, body)
    return buffer.getvalue()


def _parse(data: bytes, **over: object) -> ParsedTable:
    kwargs: dict[str, object] = {"fields": FIELDS}
    kwargs.update(over)
    return parse_table(data, **kwargs)  # type: ignore[arg-type]


def _rejected(data: bytes, **over: object) -> TableRejected:
    with pytest.raises(TableRejected) as caught:
        _parse(data, **over)
    return caught.value


# --- §13.6: the format is what the bytes are ---------------------------------------------------


def test_an_image_is_refused_rather_than_read_as_a_table():
    assert _rejected(b"\x89PNG\r\n\x1a\n\x00\x00").code == "not_tabular"


def test_a_csv_whose_bytes_are_a_zip_is_read_as_a_workbook():
    """The extension is a client-supplied string; a phone names the file whatever the rep typed."""
    data = _xlsx([["name"], [NAMES[0]]])  # the caller believes this is `class.csv`
    table = _parse(data)

    assert table.source_format == "xlsx"
    assert table.rows == ({"name": NAMES[0]},)


def test_a_workbook_that_is_really_text_is_read_as_csv():
    table = _parse(f"name\n{NAMES[0]}\n".encode())  # the caller believes this is `class.xlsx`

    assert table.source_format == "csv"
    assert table.rows == ({"name": NAMES[0]},)


def test_a_legacy_xls_is_refused_with_advice_rather_than_mis_parsed():
    ole2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512

    rejected = _rejected(ole2)

    assert rejected.code == "not_tabular"
    assert ".xlsx" in rejected.detail


def test_a_zip_that_is_not_a_workbook_is_refused_not_read():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("hello.txt", "not a workbook")

    assert _rejected(buffer.getvalue()).code == "not_tabular"


def test_binary_that_windows_1256_would_happily_decode_is_refused():
    """cp1256 decodes almost any byte sequence; a NUL is the tell that this is not text."""
    assert _rejected(b"\x00\x01\x02\x03name\x00\x00").code == "not_tabular"


# --- Encodings: what an Arabic Windows actually exports ----------------------------------------


def test_excel_on_arabic_windows_utf8_bom_crlf_leaves_no_bom_on_the_header():
    """The BOM must be consumed by the decoder, not left to become a glyph in front of `name`."""
    body = "name\r\n" + "\r\n".join(NAMES) + "\r\n"
    data = b"\xef\xbb\xbf" + body.encode("utf-8")

    table = _parse(data)

    # Asserted on the resolved field, not on the raw header: a leaked BOM would have made the
    # header unresolvable and the file would have been refused as an unknown column.
    assert table.fields == ("name",)
    assert [row["name"] for row in table.rows] == list(NAMES)


def test_windows_1256_decodes_to_the_same_names_as_its_utf8_twin():
    body = "name\r\n" + "\r\n".join(NAMES) + "\r\n"

    legacy = _parse(body.encode("cp1256"))
    modern = _parse(body.encode("utf-8"))

    assert legacy.rows == modern.rows


def test_excel_unicode_text_export_utf16_with_a_bom_is_read():
    body = "name\tdepartment\r\n" + f"{NAMES[0]}\tالهندسة\r\n"

    table = parse_table(body.encode("utf-16"), fields=TWO_FIELDS)

    assert table.rows == ({"name": NAMES[0], "department": "الهندسة"},)


def test_a_semicolon_delimited_export_is_read():
    """Windows exports CSV with the locale's list separator, which is `;` on an Arabic install."""
    body = "name;department\r\n" + ";".join((NAMES[0], "الهندسة")) + "\r\n"

    table = parse_table(body.encode("utf-8"), fields=TWO_FIELDS)

    assert table.rows == ({"name": NAMES[0], "department": "الهندسة"},)


# --- The header resolves to field keys, or the file is refused ---------------------------------


def test_a_header_is_matched_to_the_key_case_and_space_insensitively():
    body = f"  Name ;  DEPARTMENT \n{NAMES[0]};الهندسة\n"

    table = parse_table(body.encode(), fields=TWO_FIELDS)

    assert table.fields == ("name", "department")


def test_columns_may_arrive_in_any_order():
    body = f"department,name\nالهندسة,{NAMES[0]}\n"

    table = parse_table(body.encode(), fields=TWO_FIELDS)

    assert table.fields == ("department", "name")
    assert table.rows == ({"name": NAMES[0], "department": "الهندسة"},)


def test_an_arabic_header_is_refused_naming_the_column():
    """Q1: nothing may assume header == key. The mapping is refused loudly, never guessed."""
    body = f"الاسم\n{NAMES[0]}\n"

    rejected = _rejected(body.encode())

    assert rejected.code == "unknown_column"
    assert rejected.column == "الاسم"
    assert rejected.row == 1


def test_a_column_naming_a_field_the_master_does_not_declare_is_refused():
    body = f"name,year\n{NAMES[0]},2026\n"

    rejected = _rejected(body.encode())

    assert (rejected.code, rejected.column) == ("unknown_column", "year")


def test_a_field_with_no_column_is_refused():
    body = f"name\n{NAMES[0]}\n"

    rejected = _rejected(body.encode(), fields=TWO_FIELDS)

    assert rejected.code == "missing_column"
    assert "department" in rejected.detail


def test_the_same_field_twice_is_refused():
    body = f"name,Name\n{NAMES[0]},{NAMES[1]}\n"

    assert _rejected(body.encode()).code == "duplicate_column"


def test_a_file_with_no_header_row_is_refused_rather_than_eating_the_first_name():
    """The alternative — treating a lone column as the field — silently drops a graduate."""
    body = "\n".join(NAMES) + "\n"

    rejected = _rejected(body.encode())

    assert (rejected.code, rejected.column) == ("unknown_column", NAMES[0])


def test_an_empty_file_and_a_header_only_file_are_both_empty():
    assert _rejected(b"").code == "empty"
    assert _rejected(b"name\n").code == "empty"


def test_a_master_with_no_fields_is_a_caller_error_not_a_bad_file():
    with pytest.raises(ValueError, match="field keys"):
        parse_table(b"name\nx\n", fields=())


# --- Rows: what is kept, what is padded, what is refused ---------------------------------------


def test_trailing_empty_columns_are_excels_artefact_and_are_dropped():
    body = f"name,,\n{NAMES[0]},,\n"

    table = _parse(body.encode())

    assert table.fields == ("name",)
    assert table.rows == ({"name": NAMES[0]},)


def test_a_value_under_a_column_with_no_header_is_refused_not_discarded():
    body = f"name,,\n{NAMES[0]},0912345678,\n"

    rejected = _rejected(body.encode())

    assert rejected.code == "unknown_column"
    assert rejected.row == 2


def test_a_short_row_pads_its_missing_cells_and_leaves_the_verdict_to_t3():
    body = f"name,department\n{NAMES[0]}\n"

    table = parse_table(body.encode(), fields=TWO_FIELDS)

    # Empty, not absent: `personalization_rows` reports it as `row_field_empty`, which blocks
    # checkout. Deciding that here would put the same rule in two places.
    assert table.rows == ({"name": NAMES[0], "department": ""},)


def test_blank_padding_rows_are_skipped_and_do_not_become_graduates():
    body = "name\n" + f"{NAMES[0]}\n" + "\n\n\n" + f"{NAMES[1]}\n" + "\n" * 20

    table = _parse(body.encode())

    assert [row["name"] for row in table.rows] == [NAMES[0], NAMES[1]]


def test_a_hundred_consecutive_blank_rows_end_the_read():
    """What bounds a workbook that declares a million-row sheet dimension in a few kilobytes."""
    body = "name\n" + f"{NAMES[0]}\n" + "\n" * 150 + f"{NAMES[1]}\n"

    table = _parse(body.encode())

    assert [row["name"] for row in table.rows] == [NAMES[0]]


def test_ten_thousand_rows_are_refused_at_the_cap_not_parsed_and_truncated():
    body = "name\n" + "".join(f"{NAMES[0]}\n" for _ in range(10_000))

    with pytest.raises(TableRejected) as caught:
        _parse(body.encode(), max_rows=200)

    # Nothing came back: a parser that quietly keeps the first 200 is a class order with 9 800
    # graduates missing, and the memory bound is the whole reason the cap is checked while reading.
    assert caught.value.code == "too_many_rows"
    assert caught.value.row == 202


def test_the_row_cap_is_the_callers_number_not_a_constant():
    """Rule 4: the value is `personalization.max_rows`, resolved by the caller from its row."""
    body = "name\n" + "".join(f"{name}\n" for name in NAMES)

    assert len(_parse(body.encode(), max_rows=3).rows) == 3
    assert _rejected(body.encode(), max_rows=2).code == "too_many_rows"


def test_a_cell_past_the_cap_refuses_the_file_naming_the_cell():
    at_cap = "ا" * DEFAULT_MAX_CELL_LENGTH
    over = "ا" * (DEFAULT_MAX_CELL_LENGTH + 1)

    assert _parse(f"name\n{at_cap}\n".encode()).rows == ({"name": at_cap},)

    rejected = _rejected(f"name\n{NAMES[0]}\n{over}\n".encode())
    assert rejected.code == "cell_too_long"
    assert (rejected.row, rejected.column) == (3, "name")


def test_an_oversized_upload_is_refused_before_anything_parses_it():
    assert _rejected(b"name\n" + b"x" * 100, max_bytes=32).code == "too_large"


def test_edge_marks_are_trimmed_and_interior_marks_are_left_alone():
    interior = "عبد‏الله"  # an RLM *inside* the name is part of the name
    body = f" name \n‏ {NAMES[0]} \n{interior}\n"

    table = _parse(body.encode())

    assert [row["name"] for row in table.rows] == [NAMES[0], interior]


# --- XLSX specifics ----------------------------------------------------------------------------


def test_a_formula_yields_its_cached_value_and_is_never_evaluated():
    """A class list built with `=A2&" "&B2` is normal; the cache is what Excel already computed."""
    data = _xlsx_with_formula(formula='CONCATENATE("x","y")', cached=NAMES[0])

    table = _parse(data)

    assert table.rows == ({"name": NAMES[0]},)
    # The formula's own text never becomes a value — evaluating it would put the workbook's code
    # on the server, and carrying it would press `CONCATENATE(...)` onto a stole.
    assert "CONCATENATE" not in table.rows[0]["name"]


def test_a_formula_no_spreadsheet_has_opened_reads_as_an_empty_cell():
    """Nothing evaluates it, so the row survives as empty and T3 reports `row_field_empty`."""
    data = _xlsx([["name", "department"], ["=UPPER(B2)", "الهندسة"]])

    table = parse_table(data, fields=TWO_FIELDS)

    assert table.rows == ({"name": "", "department": "الهندسة"},)


def test_numbers_and_dates_do_not_reach_a_stole_as_repr():
    data = _xlsx([["name", "department"], [2026, dt.datetime(2026, 6, 30)]])

    table = parse_table(data, fields=TWO_FIELDS)

    assert table.rows == ({"name": "2026", "department": "2026-06-30"},)


def test_only_the_first_worksheet_is_read():
    data = _xlsx([["name"], [NAMES[0]]], sheets=3)

    assert _parse(data).rows == ({"name": NAMES[0]},)


def test_the_workbook_row_cap_is_enforced_while_streaming():
    data = _xlsx([["name"], *[[NAMES[0]] for _ in range(500)]])

    assert _rejected(data, max_rows=200).code == "too_many_rows"


# --- The §15 acceptance's own shape -------------------------------------------------------------


def test_sixty_names_parse_to_sixty_rows_keyed_by_field():
    """The file T5's "sixty in, sixty verdicts out" test stands on."""
    names = [f"{NAMES[index % len(NAMES)]} {index}" for index in range(60)]
    body = "name\r\n" + "\r\n".join(names) + "\r\n"

    table = parse_table(b"\xef\xbb\xbf" + body.encode("utf-8"), fields=FIELDS)

    assert len(table.rows) == 60
    assert [row["name"] for row in table.rows] == names
    assert all(set(row) == {"name"} for row in table.rows)
