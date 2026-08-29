// Undo / redo for the configurator canvas (SPEC §5.3).
//
// §5.3 is explicit about the shape: **"a bounded stack of serialised canvas states (cap at 30
// entries), not via mutation replay"**. Replay would mean an inverse operation per gesture — and
// this editor's gestures are not individually invertible. A drop re-stamps the panel's defaults,
// a rotation re-fits the box against a different run length, a text edit re-wraps and re-clamps;
// the §5.4 snap-back can move an object the customer never touched. Every one of those is a
// *consequence* of the edit, applied by the canvas after the fact, so the only honest thing to
// step back to is the whole state.
//
// Pure of Fabric — the snapshot is opaque here — so the sequencing is unit-checkable off-DOM
// (CONVENTIONS §Frontend tests), like `lib/canvas/scene-stack`. The bugs this module can have are
// all *ordering* bugs, and ordering is exactly what a test can pin without a browser.
//
// The caller (`StoleCanvas`) feeds it the same debounced `canvas.toObject()` snapshot it already
// hands the store, so a history entry is by construction free of every `excludeFromExport` scene
// layer (Rule 1) and the 300 ms sync window coalesces a burst of typing into one entry for free.

// §5.3's cap. Bounds `past` — the number of steps a customer can walk back — which is what
// "cap at 30 entries" is asking for. `future` needs no cap of its own: only `undo` feeds it, and
// `undo` can only run as often as `past` is deep.
export const HISTORY_LIMIT = 30;

// What the toolbar needs to know, pushed canvas → store (Rule 6).
export interface HistoryFlags {
  canUndo: boolean;
  canRedo: boolean;
}

export interface DesignHistory<T> {
  // A debounced sync fired: record it as the new present, unless this sync is the tail of a
  // restore (see `undo`).
  capture(snapshot: T): void;
  // A whole design was loaded — resume, a carry-across remount, or a §5.7 template. The stack
  // starts here: those loads bring in a design drawn for a different moment (and, for a template,
  // switch the print method under it), so stepping back across one is not meaningful.
  reset(snapshot: T): void;
  // Configuration changed under the design and the recorded states are no longer safe to walk
  // back into — the phase-5 Q13 case: a method change, after which an older snapshot would
  // resurrect objects in colours the new method forbids.
  clear(snapshot: T): void;
  // The snapshot to restore, or null when there is nothing to step to. Returning a snapshot arms
  // the restore suppression that `capture` consumes.
  undo(): T | null;
  redo(): T | null;
  flags(): HistoryFlags;
  // Stack depths, for tests and diagnostics. Not part of the editor's behaviour.
  depth(): { past: number; future: number };
}

// The stringified form of a snapshot, cached beside it so an unchanged `capture` costs one
// serialisation rather than two. Snapshots are plain `toObject()` records of at most a handful of
// design objects, so this is cheap at the once-per-300 ms it is called.
interface Entry<T> {
  snapshot: T;
  key: string;
}

function entryOf<T>(snapshot: T): Entry<T> {
  return { snapshot, key: JSON.stringify(snapshot) ?? "" };
}

export function createDesignHistory<T>(limit: number = HISTORY_LIMIT): DesignHistory<T> {
  let past: Entry<T>[] = [];
  let present: Entry<T> | null = null;
  let future: Entry<T>[] = [];
  // Set by an `undo`/`redo` that actually returns a snapshot, and consumed by the single sync that
  // restoring one always produces. **This is the mechanism §5.3's "suppress capture while
  // restoring" names, and without it redo is dead on arrival**: the restore's `loadFromJSON`
  // fires object:added/removed, the canvas schedules its usual sync, and that sync would record
  // the state we just stepped *back* to as a brand-new edit — pushing the pre-undo state onto
  // `past` and emptying `future`. The customer would then see redo grey out one tick after every
  // undo, with no indication why.
  //
  // Only an effective undo/redo arms it, so a no-op undo at the bottom of the stack cannot lie in
  // wait and swallow the customer's next real edit.
  let restoring = false;

  // Both entry points that discard the stack — a design load and a configuration change — start
  // it again at whatever the canvas holds now. Two names because the *reasons* are different and
  // the call sites should say which one they mean; one body because the effect is identical.
  const startAt = (snapshot: T) => {
    past = [];
    future = [];
    present = entryOf(snapshot);
    restoring = false;
  };

  return {
    capture(snapshot) {
      if (restoring) {
        restoring = false;
        return;
      }
      const entry = entryOf(snapshot);
      // An unchanged design is not an edit. The canvas syncs on `object:added`, and the §5.6
      // preview assets add themselves whenever they finish decoding — so without this the editor
      // would come up with a no-op undo step already on the stack, and the button would offer to
      // undo something the customer never did.
      if (present !== null && present.key === entry.key) return;
      if (present !== null) {
        past.push(present);
        // Bounded from the *oldest* end: the cap is on how far back you can go, so it is the
        // stale end that is dropped, never the recent one.
        if (past.length > limit) past = past.slice(past.length - limit);
      }
      present = entry;
      // A new edit invalidates redo — the branch it led to no longer exists.
      future = [];
    },

    reset: startAt,

    clear: startAt,

    undo() {
      const previous = past.pop();
      if (previous === undefined) return null;
      if (present !== null) future.unshift(present);
      present = previous;
      restoring = true;
      return previous.snapshot;
    },

    redo() {
      const next = future.shift();
      if (next === undefined) return null;
      if (present !== null) past.push(present);
      present = next;
      restoring = true;
      return next.snapshot;
    },

    flags() {
      return { canUndo: past.length > 0, canRedo: future.length > 0 };
    },

    depth() {
      return { past: past.length, future: future.length };
    },
  };
}
