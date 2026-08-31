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

Phase-6 T7 added the last step below the divider: :func:`materialise_units`, which turns a roster
into the N ``Design`` rows §7 item 4 asks for. It runs **once**, inside the transaction that freezes
the order (phase-6 Q6), and it is the only place a derived design is ever written.
"""

from __future__ import annotations

import copy
import math
import secrets
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import tabular
from app.core.fabric import canvas_objects, is_text, personalization_field
from app.models.cart import CartItem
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
# A roster with no rows: it cannot be added to a cart and it cannot be ordered, because a line's
# quantity *is* its row count (phase-6 Q5) and `cart_item.quantity > 0` is a CHECK.
SET_EMPTY = "personalization.set_empty"
# Emptying a roster that a cart line still references — refused rather than allowed to produce that
# same impossible line (Phase-6 T7; see :class:`SetInCart`).
SET_IN_CART = "personalization.set_in_cart"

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


def derive_canvas(
    canvas_json: dict,
    values: Mapping[str, str],
    fitted_sizes: Mapping[int, float] | None = None,
) -> dict:
    """One graduate's canvas: the master, substituted, at the size their name actually fits at.

    :func:`substitute` plus phase-6 Q10's **auto-shrink, never grow**. ``fitted_sizes`` maps a
    *master object index* to the font size that object must be pressed at for this row — the number
    :func:`app.services.personalization_rows.verdict_for_row` solved by shaping the value with
    harfbuzz. Baking it in here is what makes the preview, the proof and the cut file carry one
    number instead of three independently re-derived ones.

    The index space is :func:`~app.core.fabric.canvas_objects`' — the same one
    :func:`~app.services.personalization_rows.field_slots` indexes its slots by, and the one
    :func:`substitute` walks — so the two need agree on nothing but a position in that list.

    Only ``fontSize`` moves. The Textbox's ``width`` is left as the master drew it: a shrink can
    only make the run *shorter*, so a field that was inside its panel stays inside it, and rewriting
    the box would change where a right-aligned or centred name sits for no gain. A non-finite or
    non-positive size is ignored rather than written — an object that inks nothing is the renderer's
    existing case, and it should not become one here by way of a bad float.
    """
    result = substitute(canvas_json, values)
    if not fitted_sizes:
        return result
    objects = canvas_objects(result)
    for index, size in fitted_sizes.items():
        if not 0 <= index < len(objects):
            continue
        if not math.isfinite(size) or size <= 0:
            continue
        objects[index]["fontSize"] = size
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


class SetEmpty(PersonalizationError):
    """A roster with no rows cannot be bought (Phase-6 T7).

    A personalised line's quantity **is** its row count (phase-6 Q5) and ``cart_item.quantity > 0``
    is a CHECK, so a zero-row set has no line it could take. Refused where the roster enters
    commerce — the cart add and the checkout freeze — rather than corrected into a quantity nobody
    asked for (§13.1).
    """

    def __init__(self, reference: object) -> None:
        super().__init__(SET_EMPTY, detail=str(reference))


class SetInCart(PersonalizationError):
    """The table may not be emptied while a cart line is sold against it (Phase-6 T7).

    The mirror of :class:`SetEmpty`, one step earlier: rather than let a roster reach zero rows and
    then decide what to do with the line that was sixty stoles a moment ago, the *input* that would
    break the invariant is what gets refused, with its own code, which is §13.1's own posture.
    Replacing sixty rows with fifty-eight is untouched — the count is re-derived at the next price
    (:func:`app.services.cart.sync_personalization_quantities`); only emptying it is refused, and
    removing the cart line lifts the refusal.

    Decided with the product owner, 2026-08-31. The alternatives were silently dropping the
    customer's cart line, and a cart that answers 422 to every read including the ``DELETE`` that
    would have fixed it.
    """

    def __init__(self, reference: object) -> None:
        super().__init__(SET_IN_CART, detail=str(reference))


class RowRejected(PersonalizationError):
    """One row of the table stops the order, and this says which row and why (§7 item 3, §13.1).

    Raised by :func:`materialise_units` at the first row whose verdict blocks checkout. ``code`` is
    that row's **own** verdict code (``personalization.row_field_empty``,
    ``row_unsupported_characters``, ``row_text_overflow``) rather than a generic "a row is bad",
    and ``row_index`` / ``field`` locate it in the table the representative is looking at — a
    sixty-row roster refused without a row number is a refusal nobody can act on.

    The first blocking row wins. The whole verdict list is one ``GET /rows`` away and is what the
    class table renders; repeating it inside a checkout refusal would return the same measurement
    twice in two shapes.
    """

    def __init__(self, code: str, *, row_index: int, field: str) -> None:
        super().__init__(code, detail=f"row {row_index}: {field}")
        self.row_index = row_index
        self.field = field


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
      whether a name fits its panel is measured with harfbuzz in the verdicts;
    * **emptying a table a cart line is sold against** (:class:`SetInCart`, Phase-6 T7) — the line's
      quantity is this row count, and zero is not a quantity a line can hold.

    A declared field the row **omits** is stored as ``""`` rather than refused, so the stored table
    is rectangular exactly as :class:`~app.core.tabular.ParsedTable` guarantees an imported one is,
    and the missing value surfaces where it belongs — as that row's ``row_field_empty`` verdict,
    beside every other thing wrong with the row.
    """
    personalization_set, master = await get_set(db, owner, set_id)
    fields = fields_in(master.canvas_json)

    if not rows and await _is_in_a_cart(db, set_id):
        raise SetInCart(set_id)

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


async def _is_in_a_cart(db: AsyncSession, set_id: uuid.UUID) -> bool:
    """Whether any cart line is currently sold against this roster.

    Deliberately not owner-scoped: a set has exactly one owner and therefore at most one cart that
    could reference it, so the row's existence is the whole answer and re-deriving the owner would
    only add a way for the two to disagree.
    """
    return bool(
        await db.scalar(
            select(CartItem.id).where(CartItem.personalization_set_id == set_id).limit(1)
        )
    )


async def row_count(db: AsyncSession, set_id: uuid.UUID) -> int:
    """How many rows the roster holds — a personalised cart line's quantity (phase-6 Q5).

    One indexed count rather than loading the entries, because the two callers that need only the
    number (:func:`app.services.cart.add_personalization_item` and
    :func:`app.services.cart.sync_personalization_quantities`) run it on every cart read. Owner
    scoping belongs to :func:`get_set`, which those callers do first.
    """
    return int(
        await db.scalar(
            select(func.count())
            .select_from(PersonalizationEntry)
            .where(PersonalizationEntry.set_id == set_id)
        )
        or 0
    )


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


@dataclass(frozen=True)
class DerivedUnit:
    """One graduate's stole: their row, the design derived from it, and where it sits in the order.

    ``unit_index`` is **1-based** — it is §7 item 6's folder index (``001_``, phase-6 Q14), which
    T8 zero-pads to the row count's width. Everything a caller needs to freeze the unit is here, so
    the checkout snapshot is built by reading this list rather than by re-walking the roster.
    """

    unit_index: int
    entry: PersonalizationEntry
    design: Design
    canvas_json: dict


async def materialise_units(
    db: AsyncSession, owner: DesignOwner, set_id: uuid.UUID
) -> tuple[PersonalizationSet, Design, list[DerivedUnit]]:
    """Turn a roster into the N derived designs §7 item 4 asks for — or refuse the order (Rule 3).

    Called **once**, from inside the transaction that freezes the order (phase-6 Q6). Generating
    earlier would leave sixty rows per abandoned cart and a staleness problem every time the master
    or the table changed; generating here means a derived design exists only for a stole somebody
    has actually bought.

    Three things happen, in this order, and the order is the point:

    1. **Every row is re-measured** (:func:`verdicts_for`) against the master's *current* geometry
       and the shop's *current* ``configurator.min_text_height_mm``. A verdict is never stored (T5),
       so this is not a cached judgement being trusted — it is the §13.1 "verify again at checkout"
       check, run on the one part of a personalised order that is not the master's own already-
       validated design: the sixty untrusted strings.
    2. **The first blocking row stops the order** with :class:`RowRejected` — that row's own code
       and index — before a single ``Design`` is written. Never a silent drop: a name that cannot be
       pressed is the customer's to fix, and a class of sixty arriving fifty-nine strong is the
       failure this refusal exists to prevent.
    3. Only then is one ``Design`` written per entry, from :func:`derive_canvas` — the substituted
       text plus the shrunk sizes the verdict just solved (phase-6 Q10) — and linked back from
       ``PersonalizationEntry.design_id``.

    The derived rows are constructed here rather than through
    :func:`app.services.design.create_design`, whose contract is to run the full ``validate_design``
    on the way in. That would be sixty scene builds (~1 s) re-checking geometry that belongs to the
    **master**, which the same request has already validated while re-pricing the line. What varies
    per row is the text, and step 1 *is* its server-side re-validation — measured with harfbuzz
    against the panel the name will print on, which is exactly what §13.1's bounds rule asks for.

    They are owned by the roster's owner and carry their own ``share_token``, so a derived unit is
    an ordinary design in every respect except that nobody had to draw it.
    """
    personalization_set, master = await get_set(db, owner, set_id)
    entries = await entries_of(db, set_id)
    if not entries:
        raise SetEmpty(set_id)

    table = await verdicts_for(db, master, [entry.field_values for entry in entries], owner=owner)
    for verdict in table.verdicts:
        blocking = next((issue for issue in verdict.issues if issue.severity == "error"), None)
        if blocking is not None:
            raise RowRejected(blocking.code, row_index=verdict.row_index, field=blocking.field)

    units: list[DerivedUnit] = []
    for unit_index, (entry, verdict) in enumerate(zip(entries, table.verdicts, strict=True), 1):
        canvas_json = derive_canvas(master.canvas_json, entry.field_values, verdict.fitted_sizes)
        design = Design(
            user_id=personalization_set.user_id,
            session_id=personalization_set.session_id,
            stole_base_id=master.stole_base_id,
            method=master.method,
            canvas_json=canvas_json,
            thumbnail_url=master.thumbnail_url,
            share_token=secrets.token_urlsafe(_SHARE_TOKEN_BYTES),
        )
        db.add(design)
        units.append(
            DerivedUnit(
                unit_index=unit_index,
                entry=entry,
                design=design,
                canvas_json=canvas_json,
            )
        )
    await db.flush()
    for unit in units:
        unit.entry.design_id = unit.design.id
    await db.flush()
    return personalization_set, master, units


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
