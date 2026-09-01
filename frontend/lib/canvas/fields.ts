// The §7 personalisation field a text object stands in for — the **frontend twin** of
// `backend/app/core/fabric.py` (Phase-6 T1, phase-6 Q1).
//
// A master design marks one or more text objects as fields; a class order then fills each in per
// graduate. The canvas carries a field **key**, never the substituted text: the server writes the
// name in from a validated row value, so a customer can never author what is printed into a field
// (Rule 3). That is the same shape `clipArtId` and `curvature` already use — the canvas holds a
// reference or a parameter, never content.
//
// The editor and the server-side validator must agree on *which* objects are fields and on which
// keys are usable, so — as with `app/core/arabic.py` / `lib/arabic.ts` and `MAX_CURVATURE` — the
// values live in both tiers and a test owns their equality: `backend/tests/test_personalization.py`
// reads this file and asserts the key and the pattern match. Change one, change the other.
//
// Pure and Fabric-free, so it is unit-testable off-DOM (CONVENTIONS §8).

// The custom Fabric property. `toObject()` drops properties Fabric does not know about, so the
// editor must serialise with this in its custom-props list for a marked field to reach the server.
export const PERSONALIZATION_FIELD_KEY = "personalizationField";

// A usable field key: lowercase ASCII letter first, then letters, digits or underscores, 32 max.
//
// **The key is machinery, not a label.** It identifies the same field across the canvas, the row
// table, the derived design and a production folder name (§7 item 6), so it stays ASCII and free of
// anything a path, a header or a URL would have to escape. The label a customer reads is a
// separate, bilingual thing — and an imported spreadsheet's headers are not required to be ASCII
// either; mapping a header like `الاسم` onto a key is the import step's job.
export const FIELD_KEY_PATTERN = /^[a-z][a-z0-9_]{0,31}$/;

// Whether `key` is a usable personalisation field key.
export function isFieldKey(key: string): boolean {
  return FIELD_KEY_PATTERN.test(key);
}

// The field key an object claims to stand in for, or `null` for none.
//
// **Absent, or `null`, means no claim; anything else is a claim** — matching the backend reader
// exactly, including its refusal to quietly drop a non-string. A field the client stopped seeing is
// a name that never gets substituted, so a malformed claim surfaces as an invalid *key* rather than
// as ordinary text.
//
// **A non-string claim is the empty key, not that value stringified.** `String(true)` is `"true"`,
// which matches the key syntax, while Python's `str(True)` is `"True"`, which does not — coercing
// would have this tier read a valid field where the validator read a malformed one. The empty key
// is unusable in both by construction.
export function personalizationField(obj: Record<string, unknown>): string | null {
  const value = obj[PERSONALIZATION_FIELD_KEY];
  if (value === null || value === undefined) return null;
  if (typeof value !== "string") return "";
  return value.trim();
}

// A canvas object as this module reads it: the scaffold flag, and nothing else. The claim itself is
// deliberately **not** in the type — `PERSONALIZATION_FIELD_KEY` is the one home for that property
// name, and naming it a second time here is exactly the drift this file exists to prevent, so the
// object is widened at the read below instead. Otherwise the same shape
// `lib/canvas/used-colors.ts` derives from: both are a fact the canvas owns, pulled out as a pure
// function so the canvas → store sync can push it without Fabric leaving the canvas layer (Rule 6).
export interface FieldObjectLike {
  excludeFromExport?: boolean;
}

export interface CanvasLike {
  getObjects(): FieldObjectLike[];
}

// The distinct field keys a design declares, in canvas order.
//
// The **twin of `app.services.personalization.fields_in`, with one deliberate difference**: this one
// drops a claim the key syntax refuses, and that one returns every key as claimed. The difference is
// what each list is for. `fields_in` answers "what does this master declare", so it must not hide a
// malformed key from a validator that is about to reject it; this answers "which fields can the
// customer put on another panel with one click", and a key the server will refuse is not one to
// offer. Neither list is a verdict — `validate_design` is, on every quote (Rule 3).
//
// Scene scaffolding (`excludeFromExport`, the stole and the dashed print-area rects) carries no
// claim and is skipped for the same reason `deriveUsedColors` skips it: it is not design content.
export function deriveFieldKeys(canvas: CanvasLike): string[] {
  const keys: string[] = [];
  for (const object of canvas.getObjects()) {
    if (object.excludeFromExport) continue;
    const key = personalizationField(object as Record<string, unknown>);
    if (key === null || !isFieldKey(key)) continue;
    if (!keys.includes(key)) keys.push(key);
  }
  return keys;
}
