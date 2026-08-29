import { describe, expect, it } from "vitest";

import { HISTORY_LIMIT, createDesignHistory } from "./history";

// The snapshots are opaque to the module, so a test only needs something serialisable that is
// recognisable when it comes back. Shaped like a `canvas.toObject()` payload so the stringify-based
// no-op check is exercised on the real thing rather than on a bare string.
const design = (label: string) => ({ version: "6.0.0", objects: [{ type: "Textbox", text: label }] });

// What the canvas actually holds after a restore. `applyLoadedDesign` re-stamps the panel's
// defaults on every loaded object and re-clamps it to the platen, so the trailing sync's snapshot
// is **not** byte-identical to the entry that was restored. That matters to these tests: with an
// identical snapshot the unchanged-design check would swallow the trailing capture on its own, and
// the suppression the restore actually depends on would go untested.
const restamped = (snapshot: unknown) => ({
  ...(snapshot as object),
  objects: [{ ...(snapshot as { objects: object[] }).objects[0], panelRole: "side" }],
});

// The call sequence `StoleCanvas` makes for one edit: the debounced sync fires once and captures.
// Written as a helper because every test below is a *sequence*, and the sequences are the subject.
function edits(history: ReturnType<typeof createDesignHistory<object>>, count: number, from = 0) {
  for (let index = 0; index < count; index += 1) history.capture(design(`edit-${from + index}`));
}

describe("createDesignHistory", () => {
  it("starts empty, with nothing to undo or redo", () => {
    const history = createDesignHistory<object>();
    expect(history.flags()).toEqual({ canUndo: false, canRedo: false });
    expect(history.undo()).toBeNull();
    expect(history.redo()).toBeNull();
  });

  it("makes the seeded state reachable, so the first edit is undoable", () => {
    const history = createDesignHistory<object>();
    history.reset(design("empty"));
    history.capture(design("first"));
    expect(history.flags().canUndo).toBe(true);
    expect(history.undo()).toEqual(design("empty"));
  });

  // §5.3: "a bounded stack of serialised canvas states (cap at 30 entries)". The phase-5 verify
  // states it as behaviour: 35 edits, then repeated undo stops at 30 and never throws.
  it("caps the stack at 30 entries and stops there without throwing", () => {
    const history = createDesignHistory<object>();
    history.reset(design("empty"));
    edits(history, 35);
    expect(history.depth().past).toBe(HISTORY_LIMIT);

    const restored: unknown[] = [];
    for (let step = 0; step < HISTORY_LIMIT; step += 1) {
      const snapshot = history.undo();
      expect(snapshot).not.toBeNull();
      restored.push(snapshot);
    }
    // The 31st and beyond are refused rather than throwing or handing back a stale entry.
    expect(history.undo()).toBeNull();
    expect(history.undo()).toBeNull();
    expect(history.flags().canUndo).toBe(false);

    // The oldest end is what was dropped: 35 edits over a seed leaves edits 4..34 reachable, so
    // the deepest undo lands on edit-4 — never on the seed, and never on a discarded entry.
    expect(restored[HISTORY_LIMIT - 1]).toEqual(design("edit-4"));
  });

  it("round-trips undo → redo to the same state", () => {
    const history = createDesignHistory<object>();
    history.reset(design("empty"));
    history.capture(design("a"));
    history.capture(design("b"));

    expect(history.undo()).toEqual(design("a"));
    expect(history.flags()).toEqual({ canUndo: true, canRedo: true });
    // The restore's own trailing sync is what the real canvas produces; redo must survive it.
    history.capture(restamped(design("a")));
    expect(history.redo()).toEqual(design("b"));
    expect(history.flags()).toEqual({ canUndo: true, canRedo: false });
  });

  // The failure this module's suppression exists for. A restore is a `loadFromJSON`, which fires
  // object:added/removed and so schedules the canvas's ordinary sync; if that sync recorded, it
  // would push the pre-undo state back onto `past` and empty `future` — redo would grey out one
  // tick after every undo, with nothing on screen to explain it.
  it("swallows the sync a restore produces, so redo survives it", () => {
    const history = createDesignHistory<object>();
    history.reset(design("empty"));
    history.capture(design("a"));
    history.capture(design("b"));

    const before = history.depth();
    const restored = history.undo();
    history.capture(restamped(restored)); // the trailing sync, ~300 ms later

    expect(history.depth()).toEqual({ past: before.past - 1, future: 1 });
    expect(history.flags().canRedo).toBe(true);
  });

  it("arms that suppression only when a step actually happened", () => {
    const history = createDesignHistory<object>();
    history.reset(design("empty"));
    // Nothing to undo: the no-op must not leave a suppression armed for the next real edit.
    expect(history.undo()).toBeNull();
    history.capture(design("a"));
    expect(history.flags().canUndo).toBe(true);
    expect(history.undo()).toEqual(design("empty"));
  });

  it("invalidates redo when a new edit lands after an undo", () => {
    const history = createDesignHistory<object>();
    history.reset(design("empty"));
    history.capture(design("a"));
    history.capture(design("b"));

    const restored = history.undo();
    history.capture(restamped(restored)); // the restore's trailing sync
    expect(history.flags().canRedo).toBe(true);

    history.capture(design("c")); // a genuine new edit — the branch to "b" is gone
    expect(history.flags()).toEqual({ canUndo: true, canRedo: false });
    expect(history.redo()).toBeNull();
    expect(history.undo()).toEqual(design("a"));
  });

  // The canvas syncs on `object:added`, and the §5.6 preview layers add themselves whenever they
  // finish decoding — on a design that has not changed. Recording those would put a no-op step on
  // the stack before the customer has done anything.
  it("does not record a sync that leaves the design unchanged", () => {
    const history = createDesignHistory<object>();
    history.reset(design("empty"));
    history.capture(design("empty"));
    history.capture(design("empty"));
    expect(history.depth()).toEqual({ past: 0, future: 0 });
    expect(history.flags().canUndo).toBe(false);
  });

  it("compares snapshots by value, not identity", () => {
    const history = createDesignHistory<object>();
    history.reset(design("a"));
    history.capture(design("a")); // an equal but distinct object — still not an edit
    expect(history.flags().canUndo).toBe(false);
    history.capture(design("b"));
    expect(history.flags().canUndo).toBe(true);
  });

  // A design load (resume, a carry-across remount, a §5.7 template) restarts the stack there.
  it("restarts the stack at a loaded design", () => {
    const history = createDesignHistory<object>();
    history.reset(design("empty"));
    edits(history, 3);
    history.undo();

    history.reset(design("template"));
    expect(history.flags()).toEqual({ canUndo: false, canRedo: false });
    expect(history.depth()).toEqual({ past: 0, future: 0 });
    // …and the loaded design is the state the next edit is undoable back to.
    history.capture(design("edit-on-template"));
    expect(history.undo()).toEqual(design("template"));
  });

  // Phase-5 Q13: a method change makes every recorded state unsafe to walk back into, because an
  // older snapshot would resurrect objects in colours the new method forbids.
  it("clears the stack when the configuration changes under the design", () => {
    const history = createDesignHistory<object>();
    history.reset(design("empty"));
    edits(history, 3);
    history.undo();
    expect(history.flags()).toEqual({ canUndo: true, canRedo: true });

    history.clear(design("edit-1"));
    expect(history.flags()).toEqual({ canUndo: false, canRedo: false });
    expect(history.undo()).toBeNull();
    expect(history.redo()).toBeNull();
  });

  it("honours a caller-supplied cap", () => {
    const history = createDesignHistory<object>(3);
    history.reset(design("empty"));
    edits(history, 10);
    expect(history.depth().past).toBe(3);
  });
});
