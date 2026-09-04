// One graduate's canvas, for drawing on screen (SPEC §7 item 3, Phase-6 T13).
//
// The **frontend twin of `app.services.personalization.derive_canvas`** — the function that builds
// the canvas checkout freezes into `OrderItem.design_json` and the §6 pipeline renders at physical
// size. Held to the same parity discipline as `lib/canvas/fields.ts` / `app/core/fabric.py` and
// `lib/canvas/panels.ts` / `app/core/panels.py`: `backend/tests/test_personalization.py` reads this
// file and pins the shared vocabulary, because a preview that derives a *different* canvas from the
// one the shop presses is worse than no preview at all — it is a picture the customer approves of
// something else.
//
// **Nothing here decides anything (Rule 3).** The values are the server's stored row; the sizes are
// the server's own harfbuzz solve, arriving on the row as `fitted_sizes`. This function performs
// the substitution a *second* time, on the client, for one purpose: putting it on a screen. The
// canvas it returns is never uploaded, never quoted and never printed — the derived design that is
// manufactured is written server-side, once, inside the checkout transaction (phase-6 Q6).
//
// **Rule 1** is the reason that separation is stated rather than assumed: this output looks exactly
// like a design payload, and the moment one of these is sent anywhere it becomes a client-authored
// canvas claiming to be a graduate's stole. It has one consumer, `components/personalization/
// RowPreview.tsx`, which hands it to a `StaticCanvas` and nothing else.
//
// Pure and Fabric-free so it is unit-checkable off-DOM (CONVENTIONS §8).

import { personalizationField } from "./fields";
import type { DesignObject } from "./style-switch";

// A serialized canvas as the API hands it over — `Design.canvas_json`.
export interface CanvasDocument {
  objects?: unknown;
  [key: string]: unknown;
}

// The Fabric type tags that carry `text`. The twin of `app.core.fabric.TEXT_TYPES`, lowercased at
// the comparison exactly as `object_type` lowercases there, so `"Textbox"` off the wire and
// `"textbox"` in a fixture are the same thing on both tiers.
export const TEXT_TYPES: readonly string[] = ["textbox", "text", "i-text", "itext"];

export function isTextObject(object: DesignObject): boolean {
  return TEXT_TYPES.includes(String(object.type ?? "").toLowerCase());
}

// The design objects of a serialized canvas, in order — the twin of
// `app.core.fabric.canvas_objects`, including its tolerance. A canvas with no `objects` key, a
// non-list value or non-dict entries yields what it can: "this payload is malformed" is not a
// useful thing to draw, and an entry dropped here was never a design object. **The index of an
// object in this list is the index space `fitted_sizes` is keyed by**, which is the only thing the
// two tiers must agree on beyond the field key itself.
export function canvasObjects(canvas: CanvasDocument): DesignObject[] {
  const raw = canvas?.objects;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (object): object is DesignObject =>
      typeof object === "object" && object !== null && !Array.isArray(object),
  );
}

// A `fitted_sizes` / `fitted_widths` map off the wire, keyed by number.
//
// JSON object keys are strings even where the server keys them by integer index, so the row's
// `fitted_sizes` arrives as `{"3": 6.2}`. Anything that is not a plain non-negative integer key is
// dropped rather than coerced: `Number("3px")` is `NaN` and `Number("")` is `0`, and a size applied
// at object 0 because a key was empty would resize the wrong object — silently, in the one place
// whose whole job is showing the customer the truth.
export function fittedSizesByIndex(sizes: Record<string, number>): Map<number, number> {
  const byIndex = new Map<number, number>();
  for (const [key, value] of Object.entries(sizes ?? {})) {
    if (!/^\d+$/.test(key)) continue;
    byIndex.set(Number(key), value);
  }
  return byIndex;
}

// One graduate's canvas: the master, substituted, at the size their name actually fits at.
//
// Three rules, each of them the backend's:
//
// 1. **Every object carrying the key is substituted, not just the first** (phase-6 Q1). A stole
//    hangs as two panels and the name belongs down both; a key names a *field*, not an object.
// 2. **A key absent from `values` keeps the master's own text.** Whether a missing or empty value is
//    acceptable is the row verdict's question, already answered on the row this preview is drawn
//    from — substituting a blank here would hide the empty cell §7 item 3 requires be *shown*.
// 3. **Only text objects are written to.** The validator refuses a field key on a clip-art path
//    (`design.field_on_non_text`); the guard keeps that true by construction on any canvas that has
//    not been through it.
//
// Then the two numbers the server solved for this row, each keyed by master object index:
// `fittedSizes` is phase-6 Q10's **auto-shrink, never grow**, and `fittedWidths` is T16's box
// re-fit — the width the graduate's name is given, hugged to its shaped advance and capped at the
// run its panel offers, the same way the editor sizes a box while the customer types.
//
// **Both are applied here because both are in the derived design.** The width used to be left at
// whatever the master's placeholder needed, and this comment used to explain why: a preview that
// widened the box would draw one line where the press printed two. That was right about the
// principle and wrong about the fact — the press was printing three, mid-word, and the preview
// faithfully drew it. Now `derive_canvas` sizes the box server-side and this draws what it made.
// Neither number is computed here (Rule 3); this file only puts them on the object.
//
// The master is deep-copied, never mutated: one master feeds every row in the table, and a shallow
// copy would let the row being previewed edit the roster's own master.
export function deriveRowCanvas(
  master: CanvasDocument,
  values: Record<string, string>,
  fittedSizes: Map<number, number> = new Map(),
  fittedWidths: Map<number, number> = new Map(),
): CanvasDocument {
  const derived = structuredClone(master);
  const objects = canvasObjects(derived);

  for (const object of objects) {
    if (!isTextObject(object)) continue;
    const key = personalizationField(object);
    if (key === null || !(key in values)) continue;
    object.text = values[key];
  }

  // A non-finite or non-positive number is ignored rather than written, for either property: an
  // object that inks nothing is a case the renderer already has, and it should not be created here
  // by a bad float.
  for (const [index, size] of fittedSizes) {
    const object = objects[index];
    if (object === undefined || !Number.isFinite(size) || size <= 0) continue;
    object.fontSize = size;
  }

  for (const [index, width] of fittedWidths) {
    const object = objects[index];
    if (object === undefined || !Number.isFinite(width) || width <= 0) continue;
    object.width = width;
  }

  return derived;
}
