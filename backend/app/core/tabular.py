"""The §7 class-list import: CSV and XLSX bytes to a rectangular table (SPEC §7 item 2, §13.6).

A class representative supplies sixty graduates' names by sending whatever their phone's
spreadsheet app exported. That file is **the least trustworthy input in the phase** — it arrives
over an unauthenticated form, its bytes decide what gets pressed onto sixty stoles, and its
extension is a client-supplied string. So it is validated by *content* (§13.6), bounded *while*
being read (§14), and **refused with a specific code rather than truncated or guessed at** (§13.1,
Rule 3).

Pure and dependency-free of the ORM, HTTP and the render stack — the same posture
:mod:`app.core.svgclipart`, :mod:`app.core.imagetype` and :mod:`app.core.fonttype` take at the other
upload boundaries, and the reason the whole surface can be exercised from bytes in a test with no
database. The caps are **parameters**: their ``Setting`` keys are named beside their fallbacks here
(Rule 4), and the caller resolves the rows (the pattern :mod:`app.services.assets` established with
``configurator.max_image_bytes``).

**What this module decides is whether the file is *readable*, never whether a value is *good*.** An
empty cell, a name too long for a side panel, a character the chosen face cannot draw — all three
are row verdicts (:mod:`app.services.personalization_rows`, Phase-6 T3) and are deliberately not
touched here. What comes out is a table; what it *means* is decided downstream.

**Columns are fields, and the header is matched to the key** (decided with the product owner
2026-08-30). A header resolves to a declared field key by normalising it — NFKC, edge marks and
whitespace stripped, casefolded, inner spaces to underscores — and matching exactly. Anything else
is refused **naming that column**: an Arabic label such as ``الاسم``, a serial-number column, a
field the master no longer declares. Phase-6 Q1 is explicit that nothing may *assume* header == key,
which is exactly why the resolution is a named step with its own failure code — a header-mapping UI
can be added at T12 without changing this contract, whereas a silent positional guess would eat the
first graduate's name from a file that turned out to have no header row at all.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

TableFormat = Literal["csv", "xlsx"]

# --- The bounds (Rule 4: the numbers are DB rows; these are the keys and the fallbacks) ---------

# How many graduates one set may carry (phase-6 Q8). Named here, read from the database by the
# import endpoint (T5) — this module is pure and takes the resolved number.
MAX_ROWS_SETTING = "personalization.max_rows"
DEFAULT_MAX_ROWS = 200

# The per-cell character bound. **Not** a fit rule — whether a name fits a panel is measured with
# harfbuzz in `services/personalization_rows` — this is the abuse/memory bound, and a cell past it
# is a mis-parsed file (a whole paragraph landing in one cell), not a long name. Refusing the file
# and naming the cell is the §13.1 posture; truncating would print a cut-off name on a stole.
MAX_CELL_LENGTH_SETTING = "personalization.max_cell_length"
DEFAULT_MAX_CELL_LENGTH = 200

# The upload bound, the twin of `configurator.max_image_bytes`. A 200-row class list is a few
# kilobytes; the cap exists so a hostile upload is refused before a parser sees it.
MAX_IMPORT_BYTES_SETTING = "personalization.max_import_bytes"
DEFAULT_MAX_IMPORT_BYTES = 5 * 1024 * 1024

# A run of blank rows this long ends the read. Spreadsheet padding is normal — Excel writes empty
# rows below the used range and a re-saved file keeps them — but a hundred consecutive blanks in
# the middle of a class list is not data. **This is also what bounds a decompression bomb**: an
# XLSX is a ZIP, and a few kilobytes can declare a sheet dimension of a million rows that
# `iter_rows` would otherwise walk in full.
_BLANK_RUN_LIMIT = 100

# --- Magic bytes (§13.6) -----------------------------------------------------------------------

# XLSX is a ZIP container. The three signatures are a normal archive, an empty one and a spanned
# one; openpyxl decides whether the archive is actually a workbook.
_ZIP_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")

# The OLE2 compound-file header: a legacy `.xls`, and by far the likeliest wrong file to arrive
# (the shop's rep clicks "Excel 97-2003"). Recognised only so the refusal can say what to do.
_OLE2_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# Excel's "Unicode Text" export is UTF-16 with a BOM; the ladder below tries the BOM first because
# UTF-16 text is full of NULs and would otherwise be refused as binary.
_UTF16_BOMS = ((b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"))

# Tried in order. `utf-8-sig` covers plain UTF-8 *and* the BOM Excel writes on an Arabic Windows —
# the BOM is consumed rather than left to become a glyph on the front of the first header.
# **cp1256 is last on purpose**: it is Windows' Arabic code page and decodes almost any byte
# sequence, so trying it earlier would turn a UTF-8 file into mojibake instead of failing.
_TEXT_ENCODINGS = ("utf-8-sig", "cp1256")

# Delimiters the sniffer may choose between. `;` is not exotic: Windows exports CSV with the
# locale's list separator, which is `;` across most of the Arabic-locale settings.
_DELIMITERS = ",;\t"

# Invisible characters a spreadsheet leaves on the edge of a cell: NBSP, the zero-width family and
# the bidi marks. Stripped from both ends of every value — a trailing RLM prints as nothing but
# makes two identical names compare unequal. **Only at the edges**: a mark *inside* a name is part
# of the name and is never touched.
_EDGE_MARKS = (
    "\u00a0"  # no-break space
    "\u200b\u200c\u200d"  # zero-width space / non-joiner / joiner
    "\u200e\u200f"  # left-to-right and right-to-left marks
    "\u202a\u202b\u202c\u202d\u202e"  # bidi embedding/override
    "\u2066\u2067\u2068\u2069"  # bidi isolates
    "\ufeff"  # a BOM left mid-file by a concatenated export
)


class TableRejected(ValueError):
    """An uploaded class list cannot become a table.

    ``code`` is the machine reason, one distinct value per cause, which the import endpoint (T5)
    surfaces as ``personalization.import_<code>`` — the same shape
    :class:`app.core.svgclipart.ClipArtRejected` uses at the admin upload boundary, and for the same
    reason: the person is told *what to fix* rather than "invalid file".

    ``row`` and ``column`` carry the location when the cause has one. ``row`` is the **1-based row
    of the source file, header included** — the number in Excel's row gutter, so the rep can go
    straight to it — and ``column`` is the header text as written.
    """

    def __init__(
        self, code: str, detail: str, *, row: int | None = None, column: str | None = None
    ) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.row = row
        self.column = column


@dataclass(frozen=True, slots=True)
class ParsedTable:
    """A readable class list: which fields the file supplied, and one dict per graduate.

    Every row carries **every declared field** — a column the file omitted cannot happen (that is
    ``missing_column``), and a short row's absent cells are ``""`` — so the table handed on is
    rectangular and the row verdicts never have to ask whether a key is present before judging it.
    """

    source_format: TableFormat
    fields: tuple[str, ...]
    rows: tuple[dict[str, str], ...]


def parse_table(
    data: bytes,
    *,
    fields: Sequence[str],
    max_rows: int = DEFAULT_MAX_ROWS,
    max_cell_length: int = DEFAULT_MAX_CELL_LENGTH,
    max_bytes: int = DEFAULT_MAX_IMPORT_BYTES,
) -> ParsedTable:
    """Read an uploaded class list, or raise :class:`TableRejected`.

    ``fields`` is what the master design declares (``services.personalization.fields_in``), and it
    is the *only* vocabulary the header may use. A master declaring no fields cannot be imported
    into at all; that is a caller error rather than a bad file, so it raises :class:`ValueError`.

    The format is decided by the leading bytes and never by the filename or the
    ``Content-Type`` (§13.6): a ``.csv`` whose bytes are a ZIP is an XLSX, and a ``.xlsx`` that
    is really text is a CSV. Both happen, because a phone's spreadsheet app names the file
    after whatever the person typed.

    The caps are enforced **while reading**, not applied to a parsed result: nothing beyond one row
    is ever held before it has been checked, which is the entire point of bounding a file whose
    author is a stranger (§14).
    """
    if not fields:
        raise ValueError("parse_table needs the master's declared field keys")
    if len(data) > max_bytes:
        raise TableRejected("too_large", f"{len(data)} bytes exceeds the {max_bytes}-byte cap")

    # The same three-way decision :func:`sniff_tabular` makes, taken inline so the decode that
    # answers "is this text?" is the decode the CSV reader then uses, rather than being run twice.
    source_format: TableFormat
    if data.startswith(_ZIP_SIGNATURES):
        source_format = "xlsx"
        rows = _iter_xlsx_rows(data, max_columns=len(fields) + 1)
    elif data.startswith(_OLE2_SIGNATURE):
        raise TableRejected(
            "not_tabular", "a legacy .xls workbook; re-save it as .xlsx or export it as CSV"
        )
    else:
        text = _decode_text(data)
        if text is None:
            raise TableRejected("not_tabular", "the bytes are neither a spreadsheet nor text")
        source_format = "csv"
        rows = _iter_csv_rows(text)

    columns, parsed = _consume(
        rows, fields=fields, max_rows=max_rows, max_cell_length=max_cell_length
    )
    return ParsedTable(source_format=source_format, fields=columns, rows=parsed)


# --- Decoding --------------------------------------------------------------------------------


def _decode_text(data: bytes) -> str | None:
    """The decoding ladder, or ``None`` when the bytes are not text at all."""
    for bom, encoding in _UTF16_BOMS:
        if data.startswith(bom):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                return None
    for encoding in _TEXT_ENCODINGS:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        # A NUL is the tell that this is a binary file cp1256 was willing to "decode", or UTF-16
        # with no BOM. Either way it is not a CSV, and reading it as one produces nonsense columns
        # instead of a refusal.
        return None if "\x00" in text else text
    return None


# --- Row sources -------------------------------------------------------------------------------


def _iter_csv_rows(text: str) -> Iterator[list[str]]:
    """Yield each physical CSV row as a list of raw cell strings."""
    try:
        dialect: Any = csv.Sniffer().sniff(text[:8192], delimiters=_DELIMITERS)
    except csv.Error:
        # A single-column file gives the sniffer nothing to detect; a comma is the right default
        # and a one-column file parses identically under any of them.
        dialect = csv.excel
    try:
        yield from csv.reader(io.StringIO(text, newline=""), dialect)
    except csv.Error as exc:
        raise TableRejected("malformed", f"the CSV cannot be read: {exc}") from exc


def _iter_xlsx_rows(data: bytes, *, max_columns: int) -> Iterator[list[str]]:
    """Yield each row of the workbook's first sheet, streamed.

    ``read_only`` streams the sheet XML instead of building a cell object per cell (phase-6 Q7),
    and ``data_only`` reads the value Excel **cached** for a formula — the formula itself is never
    evaluated, here or anywhere. A formula no spreadsheet ever opened has no cached value and reads
    as empty, which the row verdicts then report as an empty cell rather than as a broken import.

    Only the first ``max_columns`` are read: one more than the master has fields, which is enough
    to notice a column that should not be there without walking a sheet 16 384 columns wide.
    """
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - declared in pyproject
        raise TableRejected("malformed", "no XLSX reader is available") from exc

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        # openpyxl raises a wide family (zipfile, XML, KeyError on a missing part) for the many
        # ways a ZIP can fail to be a workbook; all of them mean the same thing to the uploader.
        raise TableRejected(
            "not_tabular", f"the archive is not a readable workbook: {exc}"
        ) from exc
    try:
        if not workbook.worksheets:
            raise TableRejected("empty", "the workbook has no sheets")
        sheet = workbook.worksheets[0]
        for values in sheet.iter_rows(max_col=max_columns, values_only=True):
            yield [_cell_text(value) for value in values]
    finally:
        workbook.close()


def _cell_text(value: object) -> str:
    """One XLSX cell as the string that will be printed, never ``str(float)``.

    A year typed into a spreadsheet arrives as ``2026.0`` and must not reach a stole that way; a
    date cell arrives as a ``datetime`` and is written in ISO form, which is unambiguous in both
    locales (§12 formats numerals at the view layer, never in stored data).
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    if isinstance(value, Decimal):
        return str(value.to_integral_value()) if value == value.to_integral_value() else str(value)
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat(sep=" ")
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    return str(value)


# --- The shared consumer -----------------------------------------------------------------------


def _trim(value: str) -> str:
    """Whitespace and invisible edge marks off both ends; the interior untouched."""
    previous = None
    while previous != value:
        previous = value
        value = value.strip().strip(_EDGE_MARKS)
    return value


def _normalise_header(header: str) -> str:
    """A header reduced to the form a field key is written in (see the module docstring)."""
    folded = unicodedata.normalize("NFKC", _trim(header)).casefold()
    return "_".join(folded.split())


def _consume(
    rows: Iterator[list[str]],
    *,
    fields: Sequence[str],
    max_rows: int,
    max_cell_length: int,
) -> tuple[tuple[str, ...], tuple[dict[str, str], ...]]:
    """Resolve the header, then read data rows under the caps. The one place both formats meet."""
    by_normalised = {_normalise_header(key): key for key in fields}
    columns: dict[int, str] = {}
    header_line = 0
    header_texts: list[str] = []

    for line, raw in enumerate(rows, start=1):
        cells = [_trim(cell) for cell in raw]
        if not any(cells):
            continue
        header_line = line
        header_texts = cells
        for index, text in enumerate(cells):
            if not text:
                # Excel's trailing-comma artefact. Dropped, but the column is not forgotten: a
                # value appearing under it below is `unknown_column`, never silently discarded.
                continue
            key = by_normalised.get(_normalise_header(text))
            if key is None:
                raise TableRejected(
                    "unknown_column",
                    f"column {text!r} is not a personalised field of this design",
                    row=line,
                    column=text,
                )
            if key in columns.values():
                raise TableRejected(
                    "duplicate_column", f"field {key!r} appears twice", row=line, column=text
                )
            columns[index] = key
        break

    if not header_line:
        raise TableRejected("empty", "the file has no rows")
    missing = [key for key in fields if key not in columns.values()]
    if missing:
        raise TableRejected(
            "missing_column",
            f"no column for {', '.join(repr(key) for key in missing)}",
            row=header_line,
        )

    parsed: list[dict[str, str]] = []
    blank_run = 0
    for line, raw in enumerate(rows, start=header_line + 1):
        cells = [_trim(cell) for cell in raw]
        if not any(cells):
            # Padding below the used range, not a graduate. Skipped rather than carried as a row of
            # empty cells the rep would have to delete one by one in the review table.
            blank_run += 1
            if blank_run >= _BLANK_RUN_LIMIT:
                break
            continue
        blank_run = 0
        if len(parsed) >= max_rows:
            raise TableRejected("too_many_rows", f"more than {max_rows} rows in the file", row=line)
        parsed.append(
            _row(cells, line=line, columns=columns, headers=header_texts, cap=max_cell_length)
        )

    if not parsed:
        raise TableRejected("empty", "the file has a header row but no data rows", row=header_line)
    return tuple(columns[index] for index in sorted(columns)), tuple(parsed)


def _row(
    cells: list[str],
    *,
    line: int,
    columns: dict[int, str],
    headers: list[str],
    cap: int,
) -> dict[str, str]:
    """One data row, checked cell by cell as it is read."""
    row: dict[str, str] = {key: "" for key in columns.values()}
    for index, value in enumerate(cells):
        key = columns.get(index)
        if key is None:
            if value:
                # A value in a column the header never named: a ragged row, or a column whose
                # header was blank. Either way something was typed that nothing will print.
                raise TableRejected(
                    "unknown_column",
                    f"a value in column {index + 1}, which has no field header",
                    row=line,
                    column=headers[index] if index < len(headers) else None,
                )
            continue
        if len(value) > cap:
            raise TableRejected(
                "cell_too_long",
                f"{len(value)} characters exceeds the {cap}-character cap",
                row=line,
                column=headers[index] if index < len(headers) else None,
            )
        row[key] = value
    return row
