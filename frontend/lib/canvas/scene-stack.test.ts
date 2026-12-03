import { describe, expect, it } from "vitest";

import { addMissing, restackScene, type StackableCanvas } from "./scene-stack";

// A canvas with **Fabric's actual semantics, traps included** — `add` pushes unconditionally, and
// the stacking calls remove-then-insert whether or not the object was there. Asserting against a
// tidier fake would prove nothing: the bug this module exists for is precisely that those three
// calls do something surprising when handed an object the canvas no longer holds.
function fakeCanvas(): StackableCanvas<string> & { objects: string[] } {
  const objects: string[] = [];
  const drop = (object: string) => {
    const at = objects.indexOf(object);
    if (at !== -1) objects.splice(at, 1);
  };
  return {
    objects,
    contains: (object) => objects.includes(object),
    add: (...added) => void objects.push(...added),
    sendObjectToBack: (object) => {
      drop(object);
      objects.unshift(object);
    },
    bringObjectToFront: (object) => {
      drop(object);
      objects.push(object);
    },
  };
}

const SILHOUETTES = ["sil-L", "sil-R"];
const FOLDS = ["fold-L", "fold-R"];
const GUIDES = ["guide-L", "guide-R"];
const CONTACTS = ["contact-L", "contact-R"];
const BACK = [SILHOUETTES, FOLDS, GUIDES];

describe("restackScene", () => {
  it("seats the layers back to front around the design", () => {
    const canvas = fakeCanvas();
    canvas.add(...SILHOUETTES, ...FOLDS, ...GUIDES, ...CONTACTS, "design");
    restackScene(canvas, BACK, CONTACTS);
    expect(canvas.objects).toEqual([
      ...SILHOUETTES,
      ...FOLDS,
      ...GUIDES,
      "design",
      ...CONTACTS,
    ]);
  });

  it("keeps a design object added later beneath the contact pass", () => {
    const canvas = fakeCanvas();
    canvas.add(...SILHOUETTES, ...FOLDS, ...GUIDES, ...CONTACTS);
    canvas.add("late-design"); // lands on top, as every Fabric add does
    restackScene(canvas, BACK, CONTACTS);
    expect(canvas.objects.indexOf("late-design")).toBeLessThan(canvas.objects.indexOf("contact-L"));
    expect(canvas.objects.indexOf("late-design")).toBeGreaterThan(canvas.objects.indexOf("guide-R"));
  });

  // The regression. `loadFromJSON` clears the canvas and then adds the design objects one at a
  // time, each firing `object:added` → restack, while the scene objects are *not* in the canvas.
  it("does not resurrect scene objects the canvas no longer holds", () => {
    const canvas = fakeCanvas();
    canvas.add("design-1", "design-2"); // the state right after loadFromJSON cleared and reloaded
    restackScene(canvas, BACK, CONTACTS);
    expect(canvas.objects).toEqual(["design-1", "design-2"]);
  });

  it("seats a partially-present scene without duplicating the present half", () => {
    const canvas = fakeCanvas();
    // The asset load finished for one layer only — the state a restack can genuinely catch.
    canvas.add(...GUIDES, "design");
    restackScene(canvas, BACK, CONTACTS);
    expect(canvas.objects).toEqual([...GUIDES, "design"]);
  });
});

describe("addMissing", () => {
  it("adds only what the canvas lacks, so nothing is drawn twice", () => {
    const canvas = fakeCanvas();
    canvas.add(...GUIDES);
    const added = addMissing(canvas, [...GUIDES, ...CONTACTS]);
    expect(added).toEqual(CONTACTS);
    expect(canvas.objects).toEqual([...GUIDES, ...CONTACTS]);
  });

  it("is a no-op when everything is already seated", () => {
    const canvas = fakeCanvas();
    canvas.add(...GUIDES);
    expect(addMissing(canvas, GUIDES)).toEqual([]);
    expect(canvas.objects).toEqual(GUIDES);
  });
});

// The sequence that produced the bug, end to end: composite live → template load (clear, then a
// per-object restack) → the scaffold re-seated. Every layer exactly once, design under the contact
// pass and above everything else.
describe("a template load over a live composite", () => {
  it("leaves each scene layer present exactly once, with nothing over the design", () => {
    const canvas = fakeCanvas();
    canvas.add(...SILHOUETTES, ...FOLDS, ...GUIDES, ...CONTACTS);
    restackScene(canvas, BACK, CONTACTS);

    // loadFromJSON: clear, then add each design object — every add fires a restack.
    canvas.objects.length = 0;
    for (const object of ["design-1", "design-2"]) {
      canvas.add(object);
      restackScene(canvas, BACK, CONTACTS);
    }
    // applyLoadedDesign: re-seat the scaffold.
    addMissing(canvas, [...SILHOUETTES, ...FOLDS, ...CONTACTS, ...GUIDES]);
    restackScene(canvas, BACK, CONTACTS);

    expect(canvas.objects).toEqual([
      ...SILHOUETTES,
      ...FOLDS,
      ...GUIDES,
      "design-1",
      "design-2",
      ...CONTACTS,
    ]);
    // Said explicitly, because this is the symptom: an opaque stole silhouette above the design is
    // a text box the customer can select and text they cannot see, at every stole colour.
    for (const scene of [...SILHOUETTES, ...FOLDS]) {
      expect(canvas.objects.indexOf(scene)).toBeLessThan(canvas.objects.indexOf("design-1"));
    }
  });
});
