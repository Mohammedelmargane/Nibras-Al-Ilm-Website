"""The §7 class-roster wire contract for the ``/personalization-sets`` routes (SPEC §7, §13).

A set is one master design plus a table of graduates. Three shapes carry the whole surface:

* **the set** — what it derives from, its class link, and how many rows it holds;
* **the table** — one row per graduate, each with the verdict §7 item 3 requires: does the name
  fit, can the font draw it, is the cell empty, and at what size it will actually be pressed;
* **the import preview** — the same table, parsed out of an uploaded file and **not yet saved**
  (phase-6 Q16), so the representative reviews the warnings before committing.

The preview and the committed table deliberately share :class:`PersonalizationRowOut`, so the
class table (T12) renders one component for both.

**Rule 3 lives in what is absent here.** No row carries substituted text, a font size the client
chose, or a price. A row is *values*; the canvas that reaches a print file is built server-side by
``services.personalization.substitute``, the fitted size is the server's own measurement, and the
line's price is the PricingService's (T6). **Rule 1:** nothing in this module is a print file.

Error codes are machine keys (``personalization.*``) resolved to message files by the client, never
user-facing literals (§13.1, CONVENTIONS §3).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.core.tabular import DEFAULT_MAX_CELL_LENGTH, DEFAULT_MAX_ROWS

# Body-shape bounds, deliberately **looser** than the `Setting` rows the service enforces (Rule 4):
# a shop that raises `personalization.max_rows` must not have to redeploy to be able to send that
# many, and a request that overshoots should be refused with the domain's own
# `personalization.too_many_rows` — which names the actual cap — rather than as a 422 shape error
# that says only "too many items". These exist so a hostile body cannot be parsed into memory at
# all, which is a different job from the policy the shop sets.
_MAX_ROWS_IN_BODY = 10 * DEFAULT_MAX_ROWS
_MAX_CELL_IN_BODY = 10 * DEFAULT_MAX_CELL_LENGTH

# One cell as the body may carry it. The shop's own `personalization.max_cell_length` is
# enforced in the service with its own code; this is only the memory bound.
CellValue = Annotated[str, StringConstraints(max_length=_MAX_CELL_IN_BODY)]


class PersonalizationSetCreateRequest(BaseModel):
    """Open a roster against a master design (§7 item 1).

    The master's id is the **entire** payload: the field keys are read off its canvas server-side
    (``services.personalization.fields_in``), never declared by the client — the same Rule-3 shape
    ``clipArtId`` and ``curvature`` take. A client that believes the master has a ``nickname`` field
    it does not have is refused at the first row it sends, not silently believed.
    """

    master_design_id: uuid.UUID


class PersonalizationSetOut(BaseModel):
    """A roster: what it personalises, who may fill it in, and how big it currently is.

    ``share_token`` is the **set's own** class-link credential, never the master design's (phase-6
    Q11): a design token opens the editor on the whole design, this one opens a name form.
    """

    id: uuid.UUID
    master_design_id: uuid.UUID
    share_token: str
    entries_open: bool
    # The master's marked fields, in canvas order — the table's columns and the only keys a row may
    # carry. Read off the master, so this is the authority a client builds its table from.
    fields: list[str]
    row_count: int
    created_at: datetime
    updated_at: datetime


class RowIn(BaseModel):
    """One graduate's cells: field key → value.

    A key the master does not declare is refused (``personalization.unknown_field``) rather than
    dropped, matching what an import does with an unrecognised column; a declared key the row omits
    is stored empty and reported as that row's ``row_field_empty`` verdict.
    """

    values: dict[str, CellValue] = Field(default_factory=dict)


class RowsReplaceRequest(BaseModel):
    """Replace the whole table (§7 item 2) — the set's one write path.

    Inline entry and a reviewed import both land here, which is why ``source`` is on the request
    and not on the row: replacing the table is a single act by a single person, and it is the act,
    not each cell, that came from a file or from the table UI. ``self_service`` is deliberately not
    accepted — a classmate's own submission arrives through the class link (T9), never through the
    representative's table.
    """

    source: Literal["inline", "import"] = "inline"
    rows: list[RowIn] = Field(default_factory=list, max_length=_MAX_ROWS_IN_BODY)


class RowIssueOut(BaseModel):
    """One thing wrong with one row, in one field (§7 item 3).

    ``severity`` is what separates phase-6 Q9's two tiers: a ``warning`` is a shrink the
    representative may accept, an ``error`` stops the order. ``characters`` names the glyphs a font
    cannot draw — the honest answer to "characters unsupported by the chosen font", rather than a
    generic failure the person cannot act on.
    """

    code: str
    severity: Literal["warning", "error"]
    field: str
    object_index: int
    characters: list[str] = Field(default_factory=list)
    fitted_size_mm: float | None = None
    required_size_mm: float | None = None


class PersonalizationRowOut(BaseModel):
    """One row of the class table with the server's verdict on it.

    ``fitted_sizes`` maps a **master object index** to the size that object must be pressed at for
    this row (phase-6 Q10 — auto-shrink, never grow); an absent index means the master's own size
    stands. Keyed by index rather than by field key because one field may sit on both panels of a
    stole at different sizes.

    ``design_id`` is null until checkout materialises the derived design (phase-6 Q6); it is
    exposed because a row that has been ordered is not a row the table may still edit.
    """

    row_index: int
    values: dict[str, str]
    source: Literal["import", "inline", "self_service"] | None = None
    status: Literal["ok", "warning", "error"]
    blocks_checkout: bool
    issues: list[RowIssueOut] = Field(default_factory=list)
    fitted_sizes: dict[int, float] = Field(default_factory=dict)
    design_id: uuid.UUID | None = None


class PersonalizationRowsOut(BaseModel):
    """The whole table and its verdicts — §7 item 3's "per-row preview with warnings".

    ``flagged_count`` and ``blocks_checkout`` are the two numbers the table header shows: how many
    rows need a look, and whether the order can proceed at all. Both are derivable from ``rows``
    and are returned anyway, because they are what the §15 acceptance counts ("sixty rows in, sixty
    verdicts out, exactly three flagged") and a client should not have to re-derive the rule that
    an empty cell blocks and a shrink does not.
    """

    set_id: uuid.UUID
    fields: list[str]
    rows: list[PersonalizationRowOut]
    row_count: int
    flagged_count: int
    blocks_checkout: bool


class ImportPreviewOut(BaseModel):
    """A parsed class list, measured but **not saved** (§7 item 2, phase-6 Q16).

    The representative reviews this and commits it with ``PUT /rows``; nothing about the set has
    changed when this response is written. The rows carry their verdicts so a name too long for a
    side panel is seen *before* it is committed rather than after — the review is the point.

    ``source_format`` is what the **bytes** turned out to be (§13.6), which is not necessarily what
    the filename claimed: a ``.csv`` that is really a workbook is reported here as ``xlsx``.
    """

    source_format: Literal["csv", "xlsx"]
    fields: list[str]
    rows: list[PersonalizationRowOut]
    row_count: int
    flagged_count: int
    blocks_checkout: bool
