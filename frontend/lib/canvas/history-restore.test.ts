import { beforeAll, describe, expect, it } from "vitest";

import { createDesignHistory } from "./history";

// Drives the **real** pinned Fabric to check the claims `StoleCanvas`'s undo wiring rests on. The
// pure stack is covered in `history.test.ts`; what is covered here is the part that only Fabric can
// answer, and that T12 was caught out by once already: *what a `loadFromJSON` does to the canvas's
// own event stream*, and whether the sync it triggers can be told apart from a real edit.
//
// The failure this exists to catch is silent. If a restore's trailing sync were recorded as an
// edit, the canvas would still look right — the customer would just find redo greyed out one tick
// after every undo, with nothing on screen to explain why. No screenshot shows that; only replaying
// the wiring does.
//
// **What this cannot check:** anything needing a real DOM — the toolbar buttons, the keyboard
// shortcuts, and the §5.6 scene re-seating are still live-walkthrough work.

type FabricModule = typeof import("fabric/node");
let fabric: FabricModule;

beforeAll(async () => {
  fabric = await import("fabric/node");
});

// The custom design properties `StoleCanvas` serialises (`CUSTOM_PROPS`), of which only the ones a
// plain Textbox carries matter here.
const CUSTOM_PROPS = ["clipArtId", "autoFitWidth", "panelRole", "curvature", "assetId"];

function text(label: string, left: number) {
  return new fabric.Textbox(label, { left, top: 0, width: 200, fontSize: 50 });
}

// Scene scaffolding, in the one respect that matters to a history entry: `excludeFromExport`
// (Rule 1). A snapshot that captured it would put the §5.6 stole composite inside the undo stack —
// and, since the same snapshot feeds the quote and the saved design, inside those too.
function scaffold() {
  return new fabric.Rect({
    left: 0,
    top: 0,
    width: 250,
    height: 1600,
    excludeFromExport: true,
  });
}

// `applyLoadedDesign`'s stand-in. The real one re-stamps the panel's defaults on every loaded
// object and re-clamps it to this platen, and **that is why the suppression flag has to exist**: it
// leaves the canvas holding a state that no longer serialises identically to the entry that was
// restored, so "the snapshot didn't change" cannot be what protects the redo branch. Re-stamping
// one serialised property here reproduces that faithfully enough to keep the two mechanisms apart.
async function restore(
  canvas: InstanceType<FabricModule["StaticCanvas"]>,
  snapshot: unknown,
): Promise<void> {
  await canvas.loadFromJSON(snapshot as Record<string, unknown>);
  for (const object of canvas.getObjects()) {
    (object as { panelRole?: string }).panelRole = "side";
  }
}

// A miniature of `StoleCanvas`'s wiring: the same events subscribe to the same debounced sync, and
// the sync captures into the same history. The debounce is replaced by an explicit `flushSync()` so
// a test can say *when* the 300 ms window closes — the timing is not the subject, the ordering is.
function wire(canvas: InstanceType<FabricModule["StaticCanvas"]>) {
  const history = createDesignHistory<unknown>();
  let pending = false;
  const scheduleSync = () => {
    pending = true;
  };
  const flushSync = () => {
    if (!pending) return false;
    pending = false;
    history.capture(canvas.toObject(CUSTOM_PROPS));
    return true;
  };
  canvas.on("object:added", scheduleSync);
  canvas.on("object:removed", scheduleSync);
  canvas.on("object:modified", scheduleSync);
  return { history, flushSync, syncPending: () => pending };
}

const labelsOf = (canvas: InstanceType<FabricModule["StaticCanvas"]>) =>
  canvas
    .getObjects()
    .filter((object) => !object.excludeFromExport)
    .map((object) => (object as InstanceType<FabricModule["Textbox"]>).text);

describe("a recorded snapshot is a restorable canvas state", () => {
  it("round-trips through loadFromJSON with the design intact and the scaffold excluded", async () => {
    const canvas = new fabric.StaticCanvas(undefined, { width: 250, height: 1600 });
    canvas.add(scaffold(), text("Class of 2026", 10), text("خريج", 40));

    const snapshot = canvas.toObject(CUSTOM_PROPS) as { objects: unknown[] };
    // Rule 1: the scene layer is not in the entry, so it cannot reach the stack, the quote or a
    // production artefact through it.
    expect(snapshot.objects).toHaveLength(2);

    canvas.remove(...canvas.getObjects());
    await canvas.loadFromJSON(snapshot as Record<string, unknown>);

    expect(labelsOf(canvas)).toEqual(["Class of 2026", "خريج"]);
    // Stable under a second round-trip: an entry that drifted on restore would make every undo
    // land somewhere slightly different from where the customer was.
    expect(canvas.toObject(CUSTOM_PROPS)).toEqual(snapshot);
  });
});

describe("the restore's own sync must not be recorded", () => {
  // The Fabric fact the suppression exists for. If this ever stopped being true the suppression
  // would be dead code rather than load-bearing, so it is pinned rather than assumed.
  it("loadFromJSON fires the very events that drive the sync", async () => {
    const canvas = new fabric.StaticCanvas(undefined, { width: 250, height: 1600 });
    canvas.add(text("a", 10));
    const wiring = wire(canvas);
    wiring.flushSync();

    await canvas.loadFromJSON({ objects: [] } as Record<string, unknown>);
    expect(wiring.syncPending()).toBe(true);
  });

  it("keeps redo alive across the sync a restore triggers", async () => {
    const canvas = new fabric.StaticCanvas(undefined, { width: 250, height: 1600 });
    canvas.add(scaffold());
    const { history, flushSync } = wire(canvas);
    history.reset(canvas.toObject(CUSTOM_PROPS)); // the empty stole the editor opens on

    canvas.add(text("Class of 2026", 10));
    flushSync();
    canvas.add(text("خريج", 40));
    flushSync();
    expect(labelsOf(canvas)).toEqual(["Class of 2026", "خريج"]);

    // Undo, restored through the same loadFromJSON the resume path uses.
    const back = history.undo();
    expect(back).not.toBeNull();
    await restore(canvas, back);
    expect(labelsOf(canvas)).toEqual(["Class of 2026"]);

    // …and the sync that load triggered now fires. Recording it here is the silent bug.
    flushSync();
    expect(history.flags()).toEqual({ canUndo: true, canRedo: true });

    const forward = history.redo();
    expect(forward).not.toBeNull();
    await restore(canvas, forward);
    flushSync();
    expect(labelsOf(canvas)).toEqual(["Class of 2026", "خريج"]);
  });

  it("walks a delete and a move back to where the customer left them", async () => {
    const canvas = new fabric.StaticCanvas(undefined, { width: 250, height: 1600 });
    canvas.add(scaffold());
    const { history, flushSync } = wire(canvas);
    history.reset(canvas.toObject(CUSTOM_PROPS));

    const mark = text("Class of 2026", 10);
    canvas.add(mark);
    flushSync();

    mark.set("left", 120);
    canvas.fire("object:modified", { target: mark });
    flushSync();

    canvas.remove(mark);
    flushSync();
    expect(labelsOf(canvas)).toEqual([]);

    // Back over the delete: the object returns, at the moved position.
    await restore(canvas, history.undo());
    flushSync();
    expect(labelsOf(canvas)).toEqual(["Class of 2026"]);
    expect(canvas.getObjects().find((object) => !object.excludeFromExport)?.left).toBe(120);

    // Back over the move: same object, original position.
    await restore(canvas, history.undo());
    flushSync();
    expect(canvas.getObjects().find((object) => !object.excludeFromExport)?.left).toBe(10);

    // Back over the insert: the empty stole the stack was seeded at.
    await restore(canvas, history.undo());
    flushSync();
    expect(labelsOf(canvas)).toEqual([]);
    expect(history.flags().canUndo).toBe(false);
  });
});
