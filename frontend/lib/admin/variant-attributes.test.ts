import { describe, expect, it } from "vitest";

import {
  attributeRows,
  attributesFromRows,
  summariseAttributes,
  type AttributeRow,
} from "./variant-attributes";

// What this module has to be right about is **the JSON type**, not the string.
//
// The seeded catalogue carries both kinds side by side in one dict — bilingual labels as strings
// and printed dimensions as numbers — and only one of them is load-bearing in a way that fails
// quietly: `preflight/findings.variantOrderedSize` answers `null` for a width that arrives as
// `"210"`, so §9's DPI check reports `not_checked` and no error is raised anywhere. An editor that
// round-tripped every value as text would introduce that the first time someone corrected a SKU.
// The assertions below are therefore on `typeof`, not on equality of the rendered form.

// The two real shapes, written out here rather than imported from the seed: a test that read the
// seed could not tell "the editor preserves types" from "the seed and the editor are wrong
// together", and naming a colour or a size in code would be Rule 4 besides.
const LABELLED = { color_ar: "كحلي", color_en: "Navy" };
const MEASURED = { size_ar: "مقاس A4", size_en: "A4", width_mm: 210, height_mm: 297 };

function rows(...entries: AttributeRow[]): AttributeRow[] {
  return entries;
}

describe("attributeRows", () => {
  it("reads a string as text and a number as number", () => {
    expect(attributeRows(MEASURED)).toEqual([
      { key: "size_ar", kind: "text", value: "مقاس A4" },
      { key: "size_en", kind: "text", value: "A4" },
      { key: "width_mm", kind: "number", value: "210" },
      { key: "height_mm", kind: "number", value: "297" },
    ]);
  });

  it("puts everything else in the json lane rather than flattening it", () => {
    expect(attributeRows({ a: true, b: null, c: [1, 2], d: { e: "f" } })).toEqual([
      { key: "a", kind: "json", value: "true" },
      { key: "b", kind: "json", value: "null" },
      { key: "c", kind: "json", value: "[1,2]" },
      { key: "d", kind: "json", value: '{"e":"f"}' },
    ]);
  });

  it("keeps the order the object carries", () => {
    expect(attributeRows(LABELLED).map((row) => row.key)).toEqual(["color_ar", "color_en"]);
  });
});

describe("a load-edit-save round trip", () => {
  // The whole point of the module: open a variant, change nothing, save — and the column is
  // byte-for-byte what it was, numbers included.
  it("returns both seeded shapes unchanged, with their types intact", () => {
    for (const original of [LABELLED, MEASURED]) {
      const result = attributesFromRows(attributeRows(original));
      expect(result.ok).toBe(true);
      if (!result.ok) return;
      expect(result.attributes).toEqual(original);
      for (const [key, value] of Object.entries(original)) {
        expect(typeof result.attributes[key]).toBe(typeof value);
      }
    }
  });

  it("survives the values the json lane exists for", () => {
    const original = { a: true, b: null, c: [1, "two"], d: { e: 3 } };
    const result = attributesFromRows(attributeRows(original));
    expect(result.ok && result.attributes).toEqual(original);
  });

  it("writes a number typed into the number lane as a JSON number", () => {
    const result = attributesFromRows(rows({ key: "width_mm", kind: "number", value: "210" }));
    expect(result.ok && typeof result.attributes.width_mm).toBe("number");
  });

  it("writes digits typed into the text lane as a string, because that is what was asked for", () => {
    const result = attributesFromRows(rows({ key: "size_en", kind: "text", value: "210" }));
    expect(result.ok && result.attributes.size_en).toBe("210");
  });
});

describe("attributesFromRows refusals", () => {
  it("refuses a blank key", () => {
    const result = attributesFromRows(rows({ key: "  ", kind: "text", value: "x" }));
    expect(result).toEqual({ ok: false, errors: [{ index: 0, reason: "emptyKey" }] });
  });

  it("refuses a repeated key rather than dropping one of the two values", () => {
    const result = attributesFromRows(
      rows(
        { key: "size_en", kind: "text", value: "A4" },
        { key: " size_en ", kind: "text", value: "A3" },
      ),
    );
    expect(result).toEqual({ ok: false, errors: [{ index: 1, reason: "duplicateKey" }] });
  });

  it.each(["", " ", "twenty", "1e", "0x1f", "Infinity", "12,5", "1.2.3"])(
    "refuses %o in the number lane",
    (value) => {
      const result = attributesFromRows(rows({ key: "width_mm", kind: "number", value }));
      expect(result).toEqual({ ok: false, errors: [{ index: 0, reason: "invalidNumber" }] });
    },
  );

  it.each(["-1", "0", "210", "12.5", "1e3", "-0.25"])(
    "accepts %o in the number lane",
    (value) => {
      const result = attributesFromRows(rows({ key: "n", kind: "number", value }));
      expect(result.ok && result.attributes.n).toBe(Number(value));
    },
  );

  it("refuses text that is not JSON in the json lane", () => {
    const result = attributesFromRows(rows({ key: "a", kind: "json", value: "{oops" }));
    expect(result).toEqual({ ok: false, errors: [{ index: 0, reason: "invalidJson" }] });
  });

  it("reports every bad row at once, so one submit answers the whole form", () => {
    const result = attributesFromRows(
      rows(
        { key: "ok", kind: "text", value: "fine" },
        { key: "", kind: "text", value: "x" },
        { key: "n", kind: "number", value: "nope" },
        { key: "j", kind: "json", value: "{" },
      ),
    );
    expect(result).toEqual({
      ok: false,
      errors: [
        { index: 1, reason: "emptyKey" },
        { index: 2, reason: "invalidNumber" },
        { index: 3, reason: "invalidJson" },
      ],
    });
  });

  it("takes an empty form as an empty dict, not as a refusal", () => {
    expect(attributesFromRows([])).toEqual({ ok: true, attributes: {} });
  });
});

describe("summariseAttributes", () => {
  it("lists the shop's own keys against their values", () => {
    expect(summariseAttributes(LABELLED)).toBe("color_ar: كحلي · color_en: Navy");
  });

  it("summarises an empty dict as nothing, leaving the wording to the table", () => {
    expect(summariseAttributes({})).toBe("");
  });
});
