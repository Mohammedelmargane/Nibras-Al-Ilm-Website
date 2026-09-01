// The §7 personalisation field key, editor half (Phase-6 T1).
//
// The claims worth pinning are the ones the backend twin makes too, because a divergence between
// them is a field the two tiers disagree about: which values count as a claim, and which keys are
// usable. `backend/tests/test_personalization.py` reads `fields.ts` and asserts the literals match;
// this asserts the behaviour those literals produce.

import { describe, expect, it } from "vitest";

import {
  FIELD_KEY_PATTERN,
  PERSONALIZATION_FIELD_KEY,
  deriveFieldKeys,
  isFieldKey,
  personalizationField,
} from "./fields";
import { panelLayout, type PanelSpec, type StyleLayout } from "./panels";
import { migrateDesign, type DesignObject } from "./style-switch";

describe("isFieldKey", () => {
  it.each(["name", "n", "dept_2", "graduation_year", "a".repeat(32)])("accepts %o", (key) => {
    expect(isFieldKey(key)).toBe(true);
  });

  it.each([
    "", // nothing to identify
    "Name", // the key is machinery, not a label — case would make two keys look like one
    "1name", // must start with a letter, so it can head a column or a folder
    "name-2", // a hyphen is fine in a label and awkward in a path
    "name 2",
    "الاسم", // an Arabic *header* is expected; an Arabic *key* is not (the import maps one to the other)
    "a".repeat(33),
  ])("rejects %o", (key) => {
    expect(isFieldKey(key)).toBe(false);
  });

  it("is anchored, so a usable key inside a longer string is still rejected", () => {
    expect(isFieldKey("../../name")).toBe(false);
    expect(isFieldKey("name\nother")).toBe(false);
  });

  it("has no `g` flag, so repeated calls do not alternate on lastIndex", () => {
    expect(FIELD_KEY_PATTERN.flags).not.toContain("g");
    expect(isFieldKey("name")).toBe(true);
    expect(isFieldKey("name")).toBe(true);
  });
});

describe("personalizationField", () => {
  it("reads the key off an object that claims one", () => {
    expect(personalizationField({ [PERSONALIZATION_FIELD_KEY]: "name" })).toBe("name");
  });

  it("treats absent and null as no claim at all", () => {
    expect(personalizationField({})).toBeNull();
    expect(personalizationField({ [PERSONALIZATION_FIELD_KEY]: null })).toBeNull();
    expect(personalizationField({ [PERSONALIZATION_FIELD_KEY]: undefined })).toBeNull();
  });

  it("trims, so a stray space cannot make two spellings of one field", () => {
    expect(personalizationField({ [PERSONALIZATION_FIELD_KEY]: "  name  " })).toBe("name");
  });

  // The point of not dropping a malformed claim: it surfaces as an invalid *key*, which the
  // validator rejects, rather than as "this is ordinary text" — a field nothing would ever fill in.
  it.each([42, true, false, ["name"], { a: 1 }, 3.5, "   "])(
    "keeps the malformed claim %o as a claim with an unusable key",
    (value) => {
      const claimed = personalizationField({ [PERSONALIZATION_FIELD_KEY]: value });
      expect(claimed).not.toBeNull();
      expect(isFieldKey(claimed as string)).toBe(false);
    },
  );

  // The near-miss this pair of readers was written twice to catch: `String(true)` is `"true"`,
  // which *matches* the key syntax, while Python's `str(True)` is `"True"`, which does not. Had
  // either tier stringified, one would have seen a valid field where the other saw a malformed one.
  it("does not stringify a boolean into a key that happens to be valid", () => {
    expect(personalizationField({ [PERSONALIZATION_FIELD_KEY]: true })).toBe("");
    expect(isFieldKey("true")).toBe(true); // which is exactly why coercion was the wrong call
  });
});

describe("deriveFieldKeys", () => {
  const canvas = (objects: Record<string, unknown>[]) => ({ getObjects: () => objects });
  const marked = (key: unknown, extra: Record<string, unknown> = {}) => ({
    type: "Textbox",
    [PERSONALIZATION_FIELD_KEY]: key,
    ...extra,
  });

  it("is empty for a design with no fields — every design the platform has taken so far", () => {
    expect(deriveFieldKeys(canvas([{ type: "Textbox", text: "مبروك" }, { type: "Path" }]))).toEqual(
      [],
    );
  });

  it("returns the keys in canvas order", () => {
    expect(deriveFieldKeys(canvas([marked("name"), marked("department")]))).toEqual([
      "name",
      "department",
    ]);
  });

  // Q1: a key names a *field*, not an object. A stole hangs as two side panels and the graduate's
  // name belongs on both, so the same key on two objects is one column in the class table — which
  // is exactly what the toolbar's reuse chips have to offer.
  it("collapses two objects sharing one key into a single field", () => {
    const keys = deriveFieldKeys(canvas([marked("name"), marked("year"), marked("name")]));

    expect(keys).toEqual(["name", "year"]);
  });

  it("skips scene scaffolding, which is not design content", () => {
    const stole = marked("name", { excludeFromExport: true });

    expect(deriveFieldKeys(canvas([stole, marked("year")]))).toEqual(["year"]);
  });

  // The deliberate divergence from `fields_in`: this list is what the toolbar offers for reuse, so
  // a key the server would refuse has no business being on a chip. The validator still sees the
  // claim and still rejects it — dropping it here hides nothing (Rule 3).
  it.each([["Name"], [""], ["1st"], ["a".repeat(33)], [42], [true]])(
    "drops the unusable claim %o rather than offering it",
    (key) => {
      expect(deriveFieldKeys(canvas([marked(key), marked("name")]))).toEqual(["name"]);
    },
  );
});

// The mark is a plain serialized property, so the paths that carry a design somewhere else carry it
// too. A style change is the one that could plausibly drop it: it rebuilds every kept object rather
// than moving it, so the master's fields would be silently lost on a cut change — and the customer
// would find out sixty names later.
describe("a marked field through a style change", () => {
  const side = (role: PanelSpec["role"]): PanelSpec => ({
    role,
    widthMm: 250,
    heightMm: 1600,
    orientation: "ALONG_LENGTH",
    linePolicy: "SINGLE_LINE_AUTOFIT",
    defaultAlign: "start",
  });
  const layout = (panels: PanelSpec[]) =>
    panelLayout({ panels, gapMm: 40, crossAlign: "TOP" } as StyleLayout);

  it("survives the migration", () => {
    const object: DesignObject = {
      type: "Textbox",
      text: "سارة",
      left: 10,
      top: 100,
      panelRole: "LEFT",
      [PERSONALIZATION_FIELD_KEY]: "name",
    };

    const { kept } = migrateDesign(
      [object],
      layout([side("LEFT"), side("RIGHT")]),
      layout([side("LEFT"), side("RIGHT"), side("BAND")]),
    );

    expect(kept).toHaveLength(1);
    expect(personalizationField(kept[0])).toBe("name");
  });
});
