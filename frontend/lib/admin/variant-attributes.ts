// `ProductVariant.attributes` (SPEC §3) as editable rows, and back again without losing a type.
//
// The column is free-form JSONB, and the catalogue proves it carries **two JSON types that both
// matter**. Bilingual labels are strings — `{"color_ar": "…", "color_en": "Navy"}` — because §12
// puts content in both languages at the database level. Physical dimensions are numbers —
// `{"width_mm": 210, "height_mm": 297}` — and those are load-bearing: `preflight/findings`
// `variantOrderedSize` answers `null` unless `typeof width === "number"`, and
// `services/preflight.ordered_size` reads the same pair off the same JSONB (phase-7 D12). They live
// on the variant precisely so no code maps a SKU to a paper size (Rule 4).
//
// So a key/value editor that stored every field as a string would be a silent data loss: the first
// admin who fixed a typo in a SKU would rewrite `210` as `"210"`, §9's DPI check would fall to
// `not_checked` with a reason, and nothing anywhere would have reported an error. Each row
// therefore carries an explicit **kind**, and `json` is the residual lane that keeps the round trip
// lossless for anything an API caller put there that this editor did not write — a boolean, a null,
// an array, a nested object. Nothing in the catalogue uses it today; it exists so that opening a
// variant cannot destroy a value the form has no field for.
//
// Refusals are returned as **message-key suffixes**, never as copy (Rule 5): the component resolves
// them against `Admin.attributeErrors.*`. And they are refusals rather than corrections (§13.1) —
// a value the shop typed as a number that is not one is a question for the shop, not something to
// quietly store as text.

/** How one attribute's value is edited, and therefore what JSON type it is written back as. */
export type AttributeKind = "text" | "number" | "json";

/** The order the kinds are offered in — plainest first; `json` is the escape hatch. */
export const ATTRIBUTE_KINDS: readonly AttributeKind[] = ["text", "number", "json"];

/** One editable row. `value` is always the raw string in the input, whatever the kind. */
export type AttributeRow = {
  key: string;
  kind: AttributeKind;
  value: string;
};

/** Why a row could not be encoded, and which row it was. `reason` is a message-key suffix. */
export type AttributeRowError = {
  index: number;
  reason: "emptyKey" | "duplicateKey" | "invalidNumber" | "invalidJson";
};

export type AttributesResult =
  | { ok: true; attributes: Record<string, unknown> }
  | { ok: false; errors: AttributeRowError[] };

/**
 * A stored attributes dict as editable rows, in the order the object carries them.
 *
 * `Object.entries` is insertion order for string keys, which is the order the row was written in
 * and the order the shop will expect to read it back in.
 */
export function attributeRows(attributes: Record<string, unknown>): AttributeRow[] {
  return Object.entries(attributes).map(([key, value]) => {
    if (typeof value === "string") {
      return { key, kind: "text", value };
    }
    // `Number.isFinite` rather than `typeof === "number"`: NaN and the infinities are not JSON
    // values, so they cannot have come from the column, but a caller could hand one in and the
    // `number` lane could not write it back.
    if (typeof value === "number" && Number.isFinite(value)) {
      return { key, kind: "number", value: String(value) };
    }
    return { key, kind: "json", value: JSON.stringify(value) ?? "null" };
  });
}

/** A blank row for the "add attribute" button — text, because most attributes are labels. */
export function blankAttributeRow(): AttributeRow {
  return { key: "", kind: "text", value: "" };
}

// A decimal number as JSON writes one: an optional sign, digits, an optional fraction, an optional
// exponent. Deliberately stricter than `Number()`, which accepts "0x1f", "1e", " ", "Infinity" and
// the empty string — every one of which would be stored as something the shop did not type.
const DECIMAL = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/;

/**
 * Editable rows back into the dict the API takes, or the reasons they cannot be.
 *
 * Every row is checked before anything is reported, so a form with three bad rows marks all three
 * rather than making the shop resubmit to find the next one. Keys are trimmed; a text value is
 * trimmed too (a leading space in a label is a typo, not content), while a `json` value is parsed,
 * which ignores surrounding whitespace anyway.
 */
export function attributesFromRows(rows: readonly AttributeRow[]): AttributesResult {
  const errors: AttributeRowError[] = [];
  const attributes: Record<string, unknown> = {};
  const seen = new Set<string>();

  rows.forEach((row, index) => {
    const key = row.key.trim();
    if (key === "") {
      errors.push({ index, reason: "emptyKey" });
      return;
    }
    // A JSON object cannot hold the same key twice, so accepting this would silently drop one of
    // the two values the shop entered — the exact silent correction §13.1 forbids.
    if (seen.has(key)) {
      errors.push({ index, reason: "duplicateKey" });
      return;
    }
    seen.add(key);

    if (row.kind === "text") {
      attributes[key] = row.value.trim();
      return;
    }
    if (row.kind === "number") {
      const raw = row.value.trim();
      if (!DECIMAL.test(raw)) {
        errors.push({ index, reason: "invalidNumber" });
        return;
      }
      attributes[key] = Number(raw);
      return;
    }
    try {
      attributes[key] = JSON.parse(row.value) as unknown;
    } catch {
      errors.push({ index, reason: "invalidJson" });
    }
  });

  return errors.length > 0 ? { ok: false, errors } : { ok: true, attributes };
}

/**
 * A one-line summary of a variant's attributes for the table — `key: value` pairs, joined.
 *
 * The separator is punctuation rather than copy, and the keys are the shop's own (Rule 4), so this
 * needs no message file. An empty dict summarises as the empty string; the table shows its own
 * "no attributes" wording for that rather than a blank cell.
 */
export function summariseAttributes(attributes: Record<string, unknown>): string {
  return attributeRows(attributes)
    .map((row) => `${row.key}: ${row.value}`)
    .join(" · ");
}
