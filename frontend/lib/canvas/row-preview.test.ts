// The per-row preview's canvas derivation (Phase-6 T13) — the editor-tier half of what the server
// bakes into a derived design.
//
// The cases below are deliberately the **same cases** `backend/tests/test_personalization.py` runs
// against `substitute` / `derive_canvas`, asserted the same way: by diffing the two documents rather
// than by reading the interesting object. That is what makes a divergence between the picture the
// customer approves and the canvas the shop presses a test failure rather than a discovery on
// sixty stoles.

import { describe, expect, it } from "vitest";

import { PERSONALIZATION_FIELD_KEY } from "./fields";
import {
  TEXT_TYPES,
  canvasObjects,
  deriveRowCanvas,
  fittedSizesByIndex,
  isTextObject,
} from "./row-preview";
import type { CanvasDocument } from "./row-preview";
import type { DesignObject } from "./style-switch";

const FIELD = PERSONALIZATION_FIELD_KEY;

function text(value: string, over: Partial<DesignObject> = {}): DesignObject {
  return { type: "textbox", text: value, fontFamily: "Cairo", fontSize: 40, ...over };
}

function canvas(...objects: DesignObject[]): CanvasDocument {
  return { version: "6.9.1", objects };
}

// The values a row carries, as the API hands them over.
const SARA = { name: "سارة المبروك" };

describe("isTextObject", () => {
  it.each(TEXT_TYPES)("accepts the %o tag", (type) => {
    expect(isTextObject({ type })).toBe(true);
  });

  it("is case-insensitive, because Fabric serializes `Textbox` and the backend compares lowercased", () => {
    expect(isTextObject({ type: "Textbox" })).toBe(true);
    expect(isTextObject({ type: "IText" })).toBe(true);
  });

  it.each([{ type: "Path" }, { type: "Image" }, { type: "Group" }, {}])("rejects %o", (object) => {
    expect(isTextObject(object)).toBe(false);
  });
});

describe("canvasObjects", () => {
  it("reads the objects in order — the index space `fitted_sizes` is keyed by", () => {
    const document = canvas(text("أ"), text("ب"));
    expect(canvasObjects(document).map((object) => object.text)).toEqual(["أ", "ب"]);
  });

  it.each([{}, { objects: null }, { objects: "objects" }, { objects: {} }])(
    "yields nothing for %o rather than throwing",
    (document) => {
      expect(canvasObjects(document as CanvasDocument)).toEqual([]);
    },
  );

  it("drops entries that were never design objects, and keeps the rest in place", () => {
    const document = { objects: [null, "text", 7, [], text("أ")] } as unknown as CanvasDocument;
    expect(canvasObjects(document)).toEqual([text("أ")]);
  });
});

describe("fittedSizesByIndex", () => {
  it("reads the wire's string keys as the integer indices they are", () => {
    expect([...fittedSizesByIndex({ "0": 6.2, "12": 40 })]).toEqual([
      [0, 6.2],
      [12, 40],
    ]);
  });

  it("drops a key that is not a plain non-negative integer", () => {
    // `Number("")` is 0 and `Number("3px")` is NaN: coercing either would apply a size to an object
    // nobody measured — object 0 being the one a design almost always has.
    const sizes = { "": 6.2, "3px": 6.2, "-1": 6.2, "1.5": 6.2, x: 6.2 };
    expect(fittedSizesByIndex(sizes as unknown as Record<string, number>).size).toBe(0);
  });
});

describe("deriveRowCanvas", () => {
  it("changes the field text and nothing else", () => {
    const master = canvas(
      text("الاسم", { [FIELD]: "name", left: 10, top: 20, fill: "#ffffff" }),
      text("دفعة 2026", { left: 10, top: 90 }),
    );
    const before = structuredClone(master);

    const derived = deriveRowCanvas(master, SARA);

    // Every other property of the substituted object — including the field key, so the derived
    // canvas still knows what it is — and the whole of every other object is untouched.
    const expected = structuredClone(before);
    (expected.objects as DesignObject[])[0].text = SARA.name;
    expect(derived).toEqual(expected);
    // And the master is not mutated: one master feeds every row in the table.
    expect(master).toEqual(before);
  });

  it("substitutes every object carrying the key, not just the first", () => {
    // A stole hangs as two panels and the name belongs down both (phase-6 Q1): a key names a
    // field, not an object.
    const master = canvas(
      text("الاسم", { [FIELD]: "name", left: 10 }),
      text("الاسم", { [FIELD]: "name", left: 300 }),
      text("القسم", { [FIELD]: "department" }),
    );
    const derived = deriveRowCanvas(master, { name: "سارة", department: "الهندسة" });
    expect(canvasObjects(derived).map((object) => object.text)).toEqual([
      "سارة",
      "سارة",
      "الهندسة",
    ]);
  });

  it("keeps the master's text for a field the row has no value for", () => {
    // An empty cell is a verdict the row already carries (`personalization.row_field_empty`).
    // Drawing a blank here would hide the thing §7 item 3 asks be shown.
    const master = canvas(
      text("الاسم", { [FIELD]: "name" }),
      text("القسم", { [FIELD]: "department" }),
    );
    const derived = deriveRowCanvas(master, { name: "سارة" });
    expect(canvasObjects(derived).map((object) => object.text)).toEqual(["سارة", "القسم"]);
  });

  it("ignores a value for a field the design does not have", () => {
    const master = canvas(text("الاسم", { [FIELD]: "name" }));
    const derived = deriveRowCanvas(master, { name: "سارة", honours: "بامتياز" });
    expect(derived).toEqual(canvas(text("سارة", { [FIELD]: "name" })));
  });

  it("never writes text onto a non-text object", () => {
    // The validator refuses a field key on a clip-art path (`design.field_on_non_text`); this keeps
    // that true by construction for a canvas that has not been through it.
    const master = canvas(
      { type: "Path", clipArtId: 1, fill: "#ffffff", [FIELD]: "name" },
      text("الاسم", { [FIELD]: "name" }),
    );
    const derived = deriveRowCanvas(master, { name: "سارة" });
    expect(canvasObjects(derived)[0]).not.toHaveProperty("text");
    expect(canvasObjects(derived)[1].text).toBe("سارة");
  });

  it("copies deeply, so one row cannot reach into the master or into another row", () => {
    const master = canvas(text("الاسم", { [FIELD]: "name", styles: {} }));
    const first = deriveRowCanvas(master, { name: "سارة" });
    const second = deriveRowCanvas(master, { name: "أحمد" });

    (canvasObjects(first)[0].styles as Record<string, unknown>)["0"] = { fill: "#ff0000" };
    expect(canvasObjects(master)[0].styles).toEqual({});
    expect(canvasObjects(second)[0].styles).toEqual({});
    expect(canvasObjects(second)[0].text).toBe("أحمد");
  });

  it("reproduces the master when there is nothing to substitute", () => {
    const master = canvas(text("الاسم", { [FIELD]: "name" }), text("2026"));
    expect(deriveRowCanvas(master, {})).toEqual(master);
  });

  describe("the fitted size (phase-6 Q10 — auto-shrink, never grow)", () => {
    const master = () =>
      canvas(
        text("الاسم", { [FIELD]: "name", width: 120 }),
        text("الاسم", { [FIELD]: "name", width: 120 }),
        text("دفعة 2026"),
      );

    it("presses the named object at the size the server solved, and no other", () => {
      const derived = deriveRowCanvas(master(), SARA, new Map([[1, 6.2]]));
      expect(canvasObjects(derived).map((object) => object.fontSize)).toEqual([40, 6.2, 40]);
    });

    it("leaves the box width alone when the row solved none", () => {
      // No entry means the server decided not to re-fit this field — a hand-sized box, a wrapping
      // panel, a curved run. The preview must not invent a width the derived design will not have.
      const derived = deriveRowCanvas(master(), SARA, new Map([[0, 6.2]]));
      expect(canvasObjects(derived)[0].width).toBe(120);
    });

    it("applies the box width the row solved, so the preview wraps where the renderer wraps", () => {
      // T16. The width the master was drawn at hugs the *placeholder*, and `derive_canvas` now
      // replaces it with the width this graduate's name needs — so drawing the master's width here
      // would show two lines where the press prints one.
      const derived = deriveRowCanvas(master(), SARA, new Map(), new Map([[0, 268.55]]));
      expect(canvasObjects(derived)[0].width).toBe(268.55);
      expect(canvasObjects(derived)[1].width).toBe(120);
    });

    it.each([
      ["an index no object has", new Map([[9, 268.55]])],
      ["a width that is not a number", new Map([[0, Number.NaN]])],
      ["an infinite width", new Map([[0, Number.POSITIVE_INFINITY]])],
      ["zero", new Map([[0, 0]])],
      ["a negative width", new Map([[0, -268.55]])],
    ])("ignores %s rather than drawing a box that holds nothing", (_label, widths) => {
      const derived = deriveRowCanvas(master(), SARA, new Map(), widths);
      expect(canvasObjects(derived).map((object) => object.width)).toEqual([120, 120, undefined]);
    });

    it("takes the widths straight off a row, string keys and all", () => {
      const derived = deriveRowCanvas(
        master(),
        SARA,
        new Map(),
        fittedSizesByIndex({ "0": 268.55, "1": 268.55 }),
      );
      expect(canvasObjects(derived).map((object) => object.width)).toEqual([
        268.55,
        268.55,
        undefined,
      ]);
    });

    it.each([
      ["an index no object has", new Map([[9, 6.2]])],
      ["a size that is not a number", new Map([[0, Number.NaN]])],
      ["an infinite size", new Map([[0, Number.POSITIVE_INFINITY]])],
      ["zero", new Map([[0, 0]])],
      ["a negative size", new Map([[0, -6.2]])],
    ])("ignores %s rather than drawing an object that inks nothing", (_label, sizes) => {
      const derived = deriveRowCanvas(master(), SARA, sizes);
      expect(canvasObjects(derived).map((object) => object.fontSize)).toEqual([40, 40, 40]);
    });

    it("takes the sizes straight off a row, string keys and all", () => {
      const derived = deriveRowCanvas(master(), SARA, fittedSizesByIndex({ "0": 6.2, "1": 6.2 }));
      expect(canvasObjects(derived).map((object) => object.fontSize)).toEqual([6.2, 6.2, 40]);
    });
  });
});
