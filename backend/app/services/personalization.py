"""Bulk personalisation — the §7 master design and its substitution (SPEC §7, Rules 1/3).

§7 sells one **master design** N times with one or more marked fields filled in per graduate. This
module owns what that means at the canvas level: which fields a master declares, and what the
design for one row looks like.

**Substitution is server-side, and that is the whole security story.** A canvas object carries a
field *key* (:func:`~app.core.fabric.personalization_field`), never the substituted text, so the
text that reaches a print file comes from a validated row value and never from a client-authored
payload (Rule 3). The derived canvas is still a re-editing record and never a print file (Rule 1) —
the §6 pipeline renders each unit server-side at physical dimensions, as it has since Phase 4.

Pure by design: no ORM, no HTTP, no rendering. The row table, its verdicts and the set's API arrive
in later Phase-6 tasks and grow into this module; keeping the substitution itself dependency-free
is what lets it be exercised exhaustively without a database.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping

from app.core.fabric import canvas_objects, is_text, personalization_field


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
