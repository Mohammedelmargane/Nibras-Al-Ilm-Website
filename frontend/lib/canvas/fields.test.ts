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
  isFieldKey,
  personalizationField,
} from "./fields";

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
