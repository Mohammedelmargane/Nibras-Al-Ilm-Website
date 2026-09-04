"""Shared reader for Fabric.js canvas-JSON objects (SPEC §5.3/§5.8, Rule 3).

One home for *how a server module reads a serialized Fabric object*, used by **both** the design
validator (``services/design_validation``) and the production renderer
(``services/render/scene``). The two must never drift on what counts as a text object or on how a
malformed numeric property is treated: the validator decides whether a design is accepted, the
renderer decides what gets printed, and a disagreement between them means an accepted design that
renders wrong. This mirrors the §5.8 item 7 principle already applied to Arabic detection
(:mod:`app.core.arabic`) — one shared utility, not an inline copy in each module.

Deliberately dependency-free (no ORM, no render stack) so either tier can import it.

Fabric v6 serializes ``type`` as the class name (``"Textbox"``); v5 emitted ``"textbox"``. Both are
matched case-insensitively so a canvas frozen by either version reads the same.

:data:`SUPPORTED_OBJECT_TYPES` is the strongest form of that shared-reader principle: it is the one
place that answers *"can this platform manufacture this kind of object?"*, and both tiers ask it.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

# Fabric text-object type tags, lowercased.
TEXT_TYPES = frozenset({"textbox", "text", "i-text", "itext"})

# The one Fabric text type that **wraps at its box width**. `Text` and `IText` lay a paragraph out
# at its natural advance and ignore `width` entirely, which is why several rules — the renderer's
# line breaking, and T16's derived-box re-fit — apply to a `Textbox` and to nothing else.
TEXTBOX_TYPE = "textbox"

# Fabric type tags a **customer image placement** arrives as (Phase-5 T10). Fabric v6 serializes
# a raster as "Image"; within this platform an image object *is* a customer upload, because the
# editor offers no other way to make one — clip art is a `Path` and text is a `Textbox`.
IMAGE_TYPES = frozenset({"image"})

# Fabric type tags a **clip-art placement** arrives as (Phase-5 T4). Fabric v6 serializes a `Path`
# as "Path"; within this platform a path object *is* a placed clip-art mark, because nothing else
# creates one — the editor's only other tool makes text.
CLIP_ART_TYPES = frozenset({"path"})

# The §5.7 curve control's range, as a signed percentage: ±100 is the tightest arc the platform
# draws (a half turn — see `services/render/curve`), 0 is straight. The **frontend twin** is
# `MAX_CURVATURE` in `frontend/lib/canvas/curve.ts`; the two are asserted equal by
# `tests/test_curve.py`, the same parity discipline `app.core.arabic` / `lib/arabic.ts` keep.
#
# Geometry, not a business rule: it is the shape of the control and of the arc it generates, in the
# same category as the Fabric layout constants in `render/scene` (Rule 4 governs colours, methods
# and prices, all of which remain DB rows).
MAX_CURVATURE = 100.0

# A plain hex fill, the only colour form the pipeline can carry: vinyl separates by it (§6) and the
# sublimation correction table is keyed on it. Shared, because the validator deciding a fill is
# acceptable and the renderer deciding it is separable must be the same judgement.
_HEX_FILL = re.compile(r"^#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$")

# The custom Fabric property naming the §7 personalisation field a text object stands in for
# (Phase-6 T1, phase-6 Q1). The **frontend twin** is `PERSONALIZATION_FIELD_KEY` in
# `frontend/lib/canvas/fields.ts`; the two are asserted equal by `tests/test_personalization.py`,
# the same parity discipline `MAX_CURVATURE` and `app.core.arabic` / `lib/arabic.ts` keep.
PERSONALIZATION_FIELD_KEY = "personalizationField"

# A usable field key: lowercase ASCII letter first, then letters, digits or underscores, 32 max.
#
# **The key is machinery, not a label.** It identifies the same field across the canvas, the row
# table, the derived design and — via §7 item 6 — a production folder name, so it stays ASCII and
# free of anything a path, a header or a URL would have to escape. The *label* a customer reads is
# a separate, bilingual thing.
#
# **This does not mean an imported spreadsheet's headers must be ASCII.** A Libyan class
# representative will send a sheet headed `الاسم`, and mapping that header onto this key is the
# import step's job (Phase-6 T4/T5) — nothing anywhere may assume header == key.
_FIELD_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

# --- The capability registry (SPEC §13.1, §6, Rules 1/3) ----------------------------------------
#
# Every Fabric object type this platform can carry **end to end**: the validator has a rule for it
# and the production renderer has a builder for it. The validator rejects anything outside this set
# (`design.unsupported_object`) and the renderer refuses it too, so an order can never be accepted
# for a design the shop cannot manufacture — the failure mode this registry exists to prevent, where
# a design is quoted, paid for and frozen, and only fails when the press operator needs the files.
#
# **Adding a type is a two-tier change.** A tag goes in here only once *both* halves exist. Adding
# it early does not "enable" the feature, it re-opens the gap: the validator would start accepting
# an object the renderer cannot build. `tests/test_capability_parity.py` enforces this — it walks
# this set and requires each member to survive validation *and* produce geometry.
#
# This is structural capability, not a business rule, so it lives in code beside the model it
# mirrors (Rule 4 governs colours, methods and prices — all of which remain DB rows).
SUPPORTED_OBJECT_TYPES = TEXT_TYPES | CLIP_ART_TYPES | IMAGE_TYPES


def canvas_objects(canvas_json: dict) -> list[dict[str, Any]]:
    """The design objects in a serialized canvas — the one way to read that list.

    Tolerant by design: a canvas with no ``objects`` key, a non-list value, or non-dict entries
    yields what it can rather than raising, because *"this payload is malformed"* is not a useful
    thing to tell a customer. Whether the objects it does yield are acceptable is the validator's
    question (§13.1), and an object this drops was never a design object to begin with.
    """
    raw = canvas_json.get("objects") if isinstance(canvas_json, dict) else None
    if not isinstance(raw, list):
        return []
    return [obj for obj in raw if isinstance(obj, dict)]


def object_type(obj: dict[str, Any]) -> str:
    """Return an object's Fabric ``type`` tag, lowercased (``""`` when absent)."""
    return str(obj.get("type", "")).lower()


def is_text(obj: dict[str, Any]) -> bool:
    """Return whether a serialized Fabric object is a text object."""
    return object_type(obj) in TEXT_TYPES


def is_textbox(obj: dict[str, Any]) -> bool:
    """Return whether a serialized Fabric object is a ``Textbox`` — the text type that wraps."""
    return object_type(obj) == TEXTBOX_TYPE


def is_clip_art(obj: dict[str, Any]) -> bool:
    """Return whether a serialized Fabric object is a placed clip-art mark."""
    return object_type(obj) in CLIP_ART_TYPES


def is_image(obj: dict[str, Any]) -> bool:
    """Return whether a serialized Fabric object is a placed customer image (§5.7, Phase-5 T10)."""
    return object_type(obj) in IMAGE_TYPES


def asset_id(obj: dict[str, Any]) -> uuid.UUID | None:
    """The ``UploadedAsset`` an image object references, or ``None`` if it names none usably.

    **The reference is the entire payload the server reads from an image object**, exactly as for
    :func:`clip_art_id`. Fabric also serializes the object's ``src`` — the URL the *browser* fetches
    to draw the bitmap — and **both tiers ignore it completely**: the validator resolves this id
    against ``UploadedAsset`` and the renderer reads the bytes back through that row's
    ``storage_key``. Nothing anywhere dereferences a client-supplied address, so the SSRF case
    (``src`` pointing at a link-local metadata address) is closed structurally rather than by a
    blocklist, and a design survives the shop moving its storage base URL.

    A forged ``src`` therefore changes only what the customer's own screen draws; the
    server-rendered proof they approve at the §8 gate is built from the referenced asset
    (Rule 1/3).

    ``True``/``False`` and non-strings are rejected before parsing — a canvas sending
    ``"assetId": true`` is malformed, not a reference.
    """
    value = obj.get("assetId")
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def clip_art_id(obj: dict[str, Any]) -> int | None:
    """The ``ClipArt`` row a clip-art object references, or ``None`` if it names none usably.

    **The reference is the entire payload the server reads from a clip-art object** (phase-5 Q3).
    A Fabric ``Path`` also serializes its own ``path`` array; both tiers ignore it and re-resolve
    the geometry from the row, so a customer cannot inject arbitrary geometry into a design (Rule 3)
    and a placed mark cannot drift from the library. Reading the reference lives here, beside the
    registry, so the validator and the renderer cannot come to disagree about what a design refers
    to — the whole reason this module exists.

    ``True``/``False`` are rejected explicitly: ``bool`` is an ``int`` subclass in Python, and a
    canvas that sends ``"clipArtId": true`` is malformed, not a reference to row 1.
    """
    value = obj.get("clipArtId")
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def is_field_key(key: str) -> bool:
    """Whether ``key`` is a usable §7 personalisation field key (see :data:`_FIELD_KEY`)."""
    return bool(_FIELD_KEY.match(key))


def personalization_field(obj: dict[str, Any]) -> str | None:
    """The §7 personalisation field an object claims to stand in for, or ``None`` for none.

    **The key is the entire personalisation payload the server reads from an object**, the same
    Rule-3 shape as :func:`clip_art_id` and :func:`curvature`: the canvas carries a *name*, and the
    substituted text is written server-side from a validated row value (Phase-6 T7). A customer can
    therefore never author what is printed into a field, only say which field an object is.

    **Absent, or ``null``, means no claim.** Anything else *is* a claim — a non-string is
    deliberately not dropped. Reading ``{"personalizationField": 42}`` as ordinary text would be a
    field the server quietly stopped seeing, which is a name that never gets substituted on a
    garment somebody paid for; returning the claim lets the validator reject it as an invalid *key*,
    which is the specific and actionable failure (§13.1 rejects, it never silently corrects).

    **A non-string claim is the empty key, in both tiers, rather than that value stringified.**
    Coercing would put each language's own rules inside a shared one: ``str(True)`` is ``"True"``
    here and ``String(true)`` is ``"true"`` in the twin — and ``true`` *matches* the key syntax, so
    one tier would read a valid field where the other read a malformed one. The empty key is
    unusable in both by construction, so every non-string payload lands on the same verdict.

    Whether the claimed key is usable is :func:`is_field_key`; this only answers what was claimed.
    Reading it lives here, beside the other reference readers, so the validator's rules and the
    substitution cannot come to disagree about which objects are fields.
    """
    value = obj.get(PERSONALIZATION_FIELD_KEY)
    if value is None:
        return None
    if not isinstance(value, str):
        return ""
    return value.strip()


def normalise_hex_fill(obj: dict[str, Any]) -> str | None:
    """An object's fill as a lowercase ``#rrggbb``/``#rrggbbaa`` string, or ``None`` if it is not
    a hex colour at all (a gradient, a pattern, a named colour, ``rgb(...)``, or absent).

    Shorthand is expanded, so ``#fff`` and ``#FFFFFF`` are the same colour to every caller — which
    matters because the vinyl stock lookup and the cut-file separation both key on this string.
    Returning ``None`` rather than raising lets each tier answer in its own terms: the validator
    rejects the design, the renderer refuses to guess a colour for a print file.
    """
    raw = obj.get("fill")
    if not isinstance(raw, str):
        return None
    value = raw.strip().lower()
    if not _HEX_FILL.match(value):
        return None
    if len(value) in (4, 5):  # #rgb / #rgba shorthand
        return "#" + "".join(char * 2 for char in value[1:])
    return value


def normalise_hex_stroke(obj: dict[str, Any]) -> str | None:
    """An object's **stroke** colour as a lowercase hex string, or ``None`` if it is not a hex
    colour (§5.7 text stroke, Phase-5 T6).

    The exact twin of :func:`normalise_hex_fill` reading ``stroke`` instead of ``fill`` — a stroke
    is a second vinyl colour (its own cut layer, stock check, cap slot and press pass), so the
    validator deciding it is acceptable and the renderer deciding it is separable must be the same
    judgement, exactly as for a fill. Whether the object *has* a stroke (``strokeWidth > 0``)
    is the caller's question; this only answers "is the stroke colour a printable hex".
    """
    raw = obj.get("stroke")
    if not isinstance(raw, str):
        return None
    value = raw.strip().lower()
    if not _HEX_FILL.match(value):
        return None
    if len(value) in (4, 5):  # #rgb / #rgba shorthand
        return "#" + "".join(char * 2 for char in value[1:])
    return value


def fnum(obj: dict[str, Any], key: str, default: float = 0.0) -> float:
    """Read a numeric Fabric property tolerantly (missing/malformed → ``default``).

    Client canvas JSON is never trusted (Rule 3): a property that is absent, ``null`` or a
    non-numeric string falls back to the caller's default rather than raising.
    """
    value = obj.get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def curvature(obj: dict[str, Any]) -> float:
    """An object's §5.7 curve as a signed percentage in ``[-100, 100]``; ``0.0`` when straight.

    **The scalar is the entire curve payload the server reads** — Fabric also serializes the
    generated ``path`` it draws the text along, and both tiers ignore it, re-deriving the arc from
    this number and the object's own ``width`` (:mod:`app.services.render.curve`). That is the same
    Rule-3 shape as :func:`clip_art_id`: the canvas carries a *parameter*, never geometry, so a
    customer cannot inject arbitrary path data into a print file and the drawn curve cannot drift
    from the one the platform knows how to manufacture.

    Reading it lives here, beside the registry, so the validator's §5.8-4 Arabic gate and the
    renderer's placement cannot come to disagree about whether an object is curved.

    ``True``/``False`` are rejected explicitly (``bool`` is an ``int`` subclass), and anything
    outside the control's range is clamped rather than refused — an out-of-range number is a stale
    or forged payload, and the nearest buildable arc is a truthful reading of it, not a correction
    of the customer's intent (§13.1 forbids silently correcting a *rule* violation, which this is
    not).
    """
    value = obj.get("curvature")
    if isinstance(value, bool):
        return 0.0
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    if number != number:  # NaN — not a curve, and it would poison every downstream coordinate
        return 0.0
    return max(-MAX_CURVATURE, min(MAX_CURVATURE, number))
