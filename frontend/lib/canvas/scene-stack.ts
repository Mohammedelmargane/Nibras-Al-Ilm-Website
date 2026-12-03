// Seating the configurator's scene scaffolding around the customer's design (SPEC §5.4, §5.6).
//
// The canvas holds two very different populations: the **design**, which the customer owns and which
// `loadFromJSON` replaces wholesale, and the **scene** — print guides and the §5.6 stole composite —
// which must always sit in the same places relative to it. The scene's assets load asynchronously
// and a design load clears the canvas out from under them, so "whatever was added last is on top" is
// not a usable rule; the order has to be re-stated whenever either population changes.
//
// **Fabric's stacking calls are unconditional**, and that is the whole reason this module exists:
//
//     sendObjectToBack(o)    →  removeFromArray(this._objects, o); this._objects.unshift(o)
//     bringObjectToFront(o)  →  removeFromArray(this._objects, o); this._objects.push(o)
//
// `removeFromArray` is a no-op when the object is absent, so **calling either on an object the canvas
// does not hold silently adds it**. During `loadFromJSON` the canvas is cleared and then the design
// objects are added one at a time, each firing `object:added`; a restack on that event ran while the
// scene objects were out of the canvas and put them back — and the later `addScaffold()` added them
// again. The result was every scene layer present twice, with the second copy of the **opaque stole
// silhouette sitting above the design**: a customer loading a template got a text box they could
// select and no visible text, at every stole colour, because what covered it was the stole
// (2026-08-29).
//
// So both operations here are stated in terms of what the canvas *currently holds*.
//
// Pure of Fabric — it needs four methods, not the library — so the ordering is unit-checkable
// off-DOM against a fake with the same unconditional semantics (CONVENTIONS §Frontend tests).

// The slice of a Fabric canvas this needs. Structural, so the tests can supply a fake that
// reproduces Fabric's traps rather than asserting against a mock that cannot have them.
export interface StackableCanvas<T> {
  contains(object: T): boolean;
  add(...objects: T[]): void;
  sendObjectToBack(object: T): void;
  bringObjectToFront(object: T): void;
}

// Add only the objects the canvas is missing, and report them.
//
// `canvas.add()` is as unconditional as the stacking calls: adding an object already present pushes
// a **second reference to the same instance**, and it is then drawn twice. The scaffold is re-seated
// after every design load, when some of it may still be in the canvas and some may not, so "add what
// is missing" is the only safe form of that.
export function addMissing<T>(canvas: StackableCanvas<T>, objects: readonly T[]): T[] {
  const missing = objects.filter((object) => !canvas.contains(object));
  if (missing.length > 0) canvas.add(...missing);
  return missing;
}

// Seat the scene around the design.
//
// `backToFront` are the layers that belong *behind* the design, ordered back to front; `front` is
// what belongs above it. Anything not named stays where it is — which is exactly the design, so the
// customer's own stacking survives.
//
// The back layers are seated front-most group first, because each `sendObjectToBack` claims the
// backmost slot from the one before it, so the **last** call is the one that ends up furthest back.
// Within a layer the members are walked in reverse for the same reason — sending them to the back in
// order would leave the layer reversed. That is invisible while a layer's members are disjoint (one
// silhouette per panel, and panels do not overlap), which is exactly why it is worth pinning here
// rather than discovering it the first time two of them do.
export function restackScene<T>(
  canvas: StackableCanvas<T>,
  backToFront: readonly (readonly T[])[],
  front: readonly T[],
): void {
  for (let layer = backToFront.length - 1; layer >= 0; layer -= 1) {
    const members = backToFront[layer];
    for (let index = members.length - 1; index >= 0; index -= 1) {
      const object = members[index];
      if (canvas.contains(object)) canvas.sendObjectToBack(object);
    }
  }
  for (const object of front) {
    if (canvas.contains(object)) canvas.bringObjectToFront(object);
  }
}
