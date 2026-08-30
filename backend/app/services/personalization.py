"""Bulk personalisation — the §7 master design and its substitution (SPEC §7, Rules 1/3).

§7 sells one **master design** N times with one or more marked fields filled in per graduate. This
module owns what that means at the canvas level: which fields a master declares, and what the
design for one row looks like.

**Substitution is server-side, and that is the whole security story.** A canvas object carries a
field *key* (:func:`~app.core.fabric.personalization_field`), never the substituted text, so the
text that reaches a print file comes from a validated row value and never from a client-authored
payload (Rule 3). The derived canvas is still a re-editing record and never a print file (Rule 1) —
the §6 pipeline renders each unit server-side at physical dimensions, as it has since Phase 4.

**Two layers, one divider.** Above it, the canvas primitives — :func:`fields_in` and
:func:`substitute` — are pure: no ORM, no HTTP, no rendering, which is what lets the thing that
decides what gets pressed onto sixty stoles be exercised exhaustively from a dict in a test.
Below it (Phase-6 T5) is the **set**: the class roster behind one master, its owner scoping, its
one write path for the table, and the per-row verdicts the representative reads. That half needs
the database, because the fields come off a stored master, the caps are ``Setting`` rows (Rule 4)
and a foreign set must be indistinguishable from a missing one. Nothing above the divider imports
anything below it.
"""

from __future__ import annotations

import copy
import secrets
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import tabular
from app.core.fabric import canvas_objects, is_text, personalization_field
from app.models.design import Design
from app.models.personalization import EntrySource, PersonalizationEntry, PersonalizationSet
from app.models.setting import Setting
from app.services import assets as asset_service
from app.services import design as design_service
from app.services import design_validation, personalization_rows
from app.services.design import DesignOwner

# --- Error codes (machine keys the client localizes; no user-facing literals) ------------------

SET_NOT_FOUND = "personalization.set_not_found"
MASTER_HAS_NO_FIELDS = "personalization.master_has_no_fields"
TOO_MANY_ROWS = "personalization.too_many_rows"
UNKNOWN_FIELD = "personalization.unknown_field"
CELL_TOO_LONG = "personalization.cell_too_long"
RATE_LIMITED = "personalization.rate_limited"

# The prefix an import refusal is reported under: `TableRejected.code` is the *cause*
# (`unknown_column`, `not_tabular`, …) and this makes it a namespaced key the client localizes,
# exactly as `design.*` and `asset.*` are namespaced.
IMPORT_CODE_PREFIX = "personalization.import_"

# Byte length of the class link's token before base64 expansion (~43 chars, inside the
# `PersonalizationSet.share_token` VARCHAR(64)) — the same budget `Design.share_token` uses.
_SHARE_TOKEN_BYTES = 32


def fields_in(canvas_json: dict) -> list[str]:
    """The distinct personalisation field keys a design declares, in canvas order.

    Returns the keys **as claimed**, without judging their syntax: on any design that has been
    through :func:`~app.services.design_validation.validate_design` every key here is already
    usable, and on one that has not, a caller wanting the verdict should ask the validator rather
    than infer it from a shortened list.
    """
    seen: list[str] = []
    for obj in canvas_objects(canvas_json):
        key = personalization_field(obj)
        if key is not None and key not in seen:
            seen.append(key)
    return seen


def substitute(canvas_json: dict, values: Mapping[str, str]) -> dict:
    """The master canvas with each marked field replaced by this row's value (§7 item 4).

    Returns a new canvas; the master is never mutated, because one master is substituted into
    dozens of rows and a mutation would leak the first graduate's name into the second.

    **Every object carrying the key is substituted, not just the first.** A graduation stole hangs
    as two panels, one down each side, and the name usually belongs on both — a key names a
    *field*, not an object (phase-6 Q1).

    A key absent from ``values`` leaves its object exactly as the master drew it. Whether a missing
    or empty value is acceptable is the row verdict's question (Phase-6 T3), not this function's:
    substituting a placeholder for a blank here would hide the empty cell §7 item 3 requires be
    shown to the customer.

    Only **text** objects are substituted. The validator already refuses a field key on anything
    else (``design.field_on_non_text``), and the guard keeps that true by construction for any
    caller reaching this with an unvalidated canvas — writing ``text`` onto a clip-art path would
    produce an object neither tier can read.
    """
    result = copy.deepcopy(canvas_json)
    for obj in canvas_objects(result):
        if not is_text(obj):
            continue
        key = personalization_field(obj)
        if key is None or key not in values:
            continue
        obj["text"] = values[key]
    return result


# --- The set: rows, owners and verdicts (Phase-6 T5) -------------------------------------------
#
# Everything above is pure. Everything below owns the §7 *set* — the class roster behind one
# master — and therefore touches the database. The two layers share a module because they are one
# concept read at two altitudes, and the split is the divider above: nothing below is imported by
# the substitution, and nothing above knows a row exists.


class PersonalizationError(Exception):
    """A set operation was refused; ``code`` is the machine error key (§13.1)."""

    def __init__(self, code: str, *, detail: str | None = None) -> None:
        super().__init__(code if detail is None else f"{code}: {detail}")
        self.code = code
        self.detail = detail


class SetNotFound(PersonalizationError):
    """No set with the given id **that this owner may see**.

    A set belonging to another session raises exactly this, so the router answers the same generic
    404 for "yours doesn't exist" and "someone else's does" — the anti-enumeration boundary
    :mod:`app.services.design` and :mod:`app.services.assets` already hold.
    """

    def __init__(self, reference: object) -> None:
        super().__init__(SET_NOT_FOUND, detail=str(reference))


@dataclass(frozen=True)
class SetRows:
    """A set's table and what the server has to say about each row (§7 item 3).

    Returned by both the committed read and the un-committed import preview, so the class table
    (T12) renders one component for a table it is reviewing and a table it has saved.
    """

    fields: tuple[str, ...]
    rows: tuple[dict[str, str], ...]
    verdicts: tuple[personalization_rows.RowVerdict, ...]

    @property
    def flagged_count(self) -> int:
        """How many rows carry anything at all — the number the §15 acceptance counts."""
        return sum(1 for verdict in self.verdicts if verdict.status != "ok")

    @property
    def blocks_checkout(self) -> bool:
        """Whether any row is a hard block (phase-6 Q9's second tier, or an unfilled field)."""
        return any(verdict.blocks_checkout for verdict in self.verdicts)


async def create_set(
    db: AsyncSession,
    owner: DesignOwner,
    *,
    master_design_id: uuid.UUID,
) -> tuple[PersonalizationSet, Design]:
    """Open a class roster against a master design this owner owns (§7 items 1/4).

    The master is resolved through :func:`app.services.design.get_design`, which is what makes a
    foreign master indistinguishable from a missing one, and **the fields are read off its canvas**
    (:func:`fields_in`) rather than declared by the client — the same Rule-3 shape as ``clipArtId``.

    A master with no marked fields is refused: there is nothing to fill in, so a set against it
    would price N identical stoles through a flow built to make them differ, and the person would
    find out only at the empty table. Marking a field is a one-click editor action (T10), so the
    refusal names the fix.

    The token minted here is the **set's own** class link, never the master's (phase-6 Q11): a
    design token opens the editor on the whole design, this one opens a name form.
    """
    try:
        master = await design_service.get_design(db, owner, master_design_id)
    except design_service.DesignNotFound as exc:
        raise SetNotFound(master_design_id) from exc

    if not fields_in(master.canvas_json):
        raise PersonalizationError(MASTER_HAS_NO_FIELDS, detail=str(master_design_id))

    personalization_set = PersonalizationSet(
        master_design_id=master.id,
        user_id=owner.user_id,
        session_id=None if owner.user_id is not None else owner.session_id,
        share_token=secrets.token_urlsafe(_SHARE_TOKEN_BYTES),
    )
    db.add(personalization_set)
    await db.flush()
    return personalization_set, master


async def get_set(
    db: AsyncSession, owner: DesignOwner, set_id: uuid.UUID
) -> tuple[PersonalizationSet, Design]:
    """Load a set the owner may see, with its master, or raise :class:`SetNotFound`.

    The master comes back with it because every caller needs it: the fields live on its canvas and
    the verdicts are measured against its geometry. Ownership is checked on the **set**, not on the
    master — they are always the same owner at creation, and re-deriving it from the master would
    make a set unreachable the day designs grow a transfer.
    """
    personalization_set = await db.get(PersonalizationSet, set_id)
    if personalization_set is None or not _owns(owner, personalization_set):
        raise SetNotFound(set_id)
    master = await db.get(Design, personalization_set.master_design_id)
    if master is None:  # pragma: no cover - RESTRICT on the FK makes this unreachable
        raise SetNotFound(set_id)
    return personalization_set, master


def _owns(owner: DesignOwner, personalization_set: PersonalizationSet) -> bool:
    """Whether ``owner`` may see this set — its user, or a matching guest session.

    The same test :func:`app.services.design._owns` applies to a design, restated rather than
    imported because it reads a different table; the two must stay identical, which is why a set
    reuses :class:`~app.services.design.DesignOwner` instead of declaring an owner type of its own.
    """
    if owner.user_id is not None:
        return personalization_set.user_id == owner.user_id
    return (
        personalization_set.user_id is None and personalization_set.session_id == owner.session_id
    )


async def entries_of(db: AsyncSession, set_id: uuid.UUID) -> list[PersonalizationEntry]:
    """This set's rows in table order. Owner scoping is :func:`get_set`'s job, done first."""
    result = await db.execute(
        select(PersonalizationEntry)
        .where(PersonalizationEntry.set_id == set_id)
        .order_by(PersonalizationEntry.row_index)
    )
    return list(result.scalars().all())


async def replace_rows(
    db: AsyncSession,
    owner: DesignOwner,
    set_id: uuid.UUID,
    *,
    rows: Sequence[Mapping[str, str]],
    source: EntrySource,
) -> tuple[PersonalizationSet, Design, list[PersonalizationEntry]]:
    """Replace the whole table (§7 item 2), or refuse it — the set's **one** write path.

    Inline entry and a reviewed import both land here, so there is exactly one place where a row
    becomes a stored row and exactly one set of rules it has to pass. Replace rather than merge:
    the table is what the representative sees, editing it is editing all of it, and a partial write
    would leave the roster in a state neither the table nor the server chose.

    Three refusals, each with its own code and none of them a silent correction (§13.1):

    * **more rows than** ``personalization.max_rows`` (phase-6 Q8, Rule 4) — the bound that keeps a
      verdict pass, N derived designs and N artefact sets a finite amount of work;
    * **a key the master does not declare** — the same posture the import takes on an unrecognised
      column (T4). Storing it would be data the shop can never print, and dropping it would lose a
      ``department`` the master had yesterday without saying so;
    * **a cell longer than** ``personalization.max_cell_length`` — the abuse bound, not a fit rule:
      whether a name fits its panel is measured with harfbuzz in the verdicts.

    A declared field the row **omits** is stored as ``""`` rather than refused, so the stored table
    is rectangular exactly as :class:`~app.core.tabular.ParsedTable` guarantees an imported one is,
    and the missing value surfaces where it belongs — as that row's ``row_field_empty`` verdict,
    beside every other thing wrong with the row.
    """
    personalization_set, master = await get_set(db, owner, set_id)
    fields = fields_in(master.canvas_json)

    max_rows = await _setting_int(db, tabular.MAX_ROWS_SETTING, tabular.DEFAULT_MAX_ROWS)
    if len(rows) > max_rows:
        raise PersonalizationError(TOO_MANY_ROWS, detail=f"{len(rows)} rows exceeds {max_rows}")
    max_cell = await _setting_int(
        db, tabular.MAX_CELL_LENGTH_SETTING, tabular.DEFAULT_MAX_CELL_LENGTH
    )

    normalised = [
        _normalised_row(values, fields, max_cell, row_index)
        for row_index, values in enumerate(rows)
    ]

    await db.execute(delete(PersonalizationEntry).where(PersonalizationEntry.set_id == set_id))
    entries = [
        PersonalizationEntry(
            set_id=set_id,
            row_index=row_index,
            field_values=values,
            source=source,
        )
        for row_index, values in enumerate(normalised)
    ]
    db.add_all(entries)
    await db.flush()
    return personalization_set, master, entries


def _normalised_row(
    values: Mapping[str, str], fields: Sequence[str], max_cell_length: int, row_index: int
) -> dict[str, str]:
    """One row reduced to exactly the master's fields, or the refusal that says why it can't be."""
    for key in values:
        if key not in fields:
            raise PersonalizationError(UNKNOWN_FIELD, detail=f"row {row_index}: {key!r}")
    row: dict[str, str] = {}
    for key in fields:
        value = str(values.get(key, "") or "")
        if len(value) > max_cell_length:
            raise PersonalizationError(
                CELL_TOO_LONG,
                detail=f"row {row_index}, {key!r}: {len(value)} characters exceeds "
                f"{max_cell_length}",
            )
        row[key] = value
    return row


async def verdicts_for(
    db: AsyncSession,
    master: Design,
    rows: Sequence[Mapping[str, str]],
    *,
    owner: DesignOwner,
) -> SetRows:
    """Measure every row against the master's fields (§7 item 3, Rule 3).

    The master's geometry is resolved **once** and the field slots built once
    (:func:`app.services.personalization_rows.field_slots`), because none of that depends on the
    row — which is what keeps a sixty-row table to one scene build plus a shaping advance per name
    rather than sixty scene builds (T3's measured budget).

    The §5.4 minimum is read through :func:`app.services.design_validation.threshold_mm`, the same
    reader the validator's own minimum-size check uses, so "no row recorded means the hard tier is
    off" means the same thing in both places (Rule 4).
    """
    geometry = await design_validation.resolve_geometry(
        db,
        stole_base_id=master.stole_base_id,
        method=master.method,
        canvas_json=master.canvas_json,
        # The master's owner is who the images on it are checked against (§5.7) — the two owner
        # types are siblings rather than one shared type, so the pair is restated, as
        # `services.design.create_design` restates it.
        asset_owner=asset_service.AssetOwner(user_id=owner.user_id, session_id=owner.session_id),
    )
    slots = personalization_rows.field_slots(
        master.canvas_json,
        layout=geometry.layout,
        fonts=geometry.fonts,
        clip_art=geometry.clip_art,
        images=geometry.images,
    )
    minimum = await design_validation.threshold_mm(db, design_validation.MIN_TEXT_HEIGHT_SETTING)
    verdicts = personalization_rows.verdicts_for_rows(
        slots, rows, fonts=geometry.fonts, min_text_height_mm=minimum
    )
    return SetRows(
        fields=tuple(fields_in(master.canvas_json)),
        rows=tuple(dict(values) for values in rows),
        verdicts=tuple(verdicts),
    )


async def parse_import(
    db: AsyncSession,
    master: Design,
    data: bytes,
    *,
    max_bytes: int,
) -> tabular.ParsedTable:
    """Read an uploaded class list against the master's fields (§7 item 2, §13.6).

    The caps are ``Setting`` rows resolved here and passed to the pure parser (Rule 4) — the
    pattern :mod:`app.services.assets` established with ``configurator.max_image_bytes``. Nothing
    is written: the parsed table goes back for review, and committing it is a
    :func:`replace_rows` call the representative makes (phase-6 Q16).

    Raises :class:`app.core.tabular.TableRejected`, which the router turns into one
    ``personalization.import_*`` code naming the row and column when the cause has them.
    """
    return tabular.parse_table(
        data,
        fields=fields_in(master.canvas_json),
        max_rows=await _setting_int(db, tabular.MAX_ROWS_SETTING, tabular.DEFAULT_MAX_ROWS),
        max_cell_length=await _setting_int(
            db, tabular.MAX_CELL_LENGTH_SETTING, tabular.DEFAULT_MAX_CELL_LENGTH
        ),
        max_bytes=max_bytes,
    )


async def max_import_bytes(db: AsyncSession) -> int:
    """The upload cap for a class list (Rule 4) — the router reads it to bound the request body."""
    return await _setting_int(
        db, tabular.MAX_IMPORT_BYTES_SETTING, tabular.DEFAULT_MAX_IMPORT_BYTES
    )


async def _setting_int(db: AsyncSession, key: str, default: int) -> int:
    """A positive integer ``Setting``, falling back when the row is absent or malformed (Rule 4).

    The same shape ``design_validation._max_vinyl_colors`` has: a shop that has not recorded a
    number, or has recorded a broken one, gets the platform's default rather than a 500 — and a
    zero or negative row is treated as unset, because "at most zero rows" is not a policy anyone
    means to write.
    """
    raw = await db.scalar(select(Setting.value).where(Setting.key == key))
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default
