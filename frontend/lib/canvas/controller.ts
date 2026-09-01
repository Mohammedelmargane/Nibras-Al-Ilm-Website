// The imperative bridge between the toolbar (TextTool / DesignActions) and the Fabric canvas that
// StoleCanvas owns (SPEC §5.3). Toolbar controls call these methods from **event handlers** — a
// user action, never a reactive `useEffect` syncing store→Fabric (Rule 6). StoleCanvas populates a
// `CanvasController` into a shared ref on mount; consumers read it via `useCanvasController()`.

// The editable, object-level text properties the tool can set. `styles` is deliberately absent —
// text objects stay uniformly styled so Fabric keeps the single-`fillText` fast path (§5.8-1 / ADR-001).
export interface TextProps {
  fontFamily: string;
  fontSize: number;
  fill: string;
  charSpacing: number;
  textAlign: string;
  // The optional §5.7 decorative stroke — a colour and a width in mm the customer sets, *not* the
  // mandatory §6 glyph outlining every artefact gets regardless. For vinyl the server cuts this as a
  // second layer in its own colour (phase-5 Q6), so it is stock-checked and priced like any fill.
  // `strokeWidth: 0` means no stroke; `strokeUniform` is deliberately never set, because Fabric's
  // default (the stroke scales with the object) is what the server's `_stroke_path` reproduces.
  stroke: string;
  strokeWidth: number;
}

export interface CanvasController {
  // Add a new editable, RTL-capable text object at the print-area centre and start editing it.
  // `text` is the localized placeholder the tool supplies — the object is created carrying it and
  // opens with it selected, so typing replaces it. An empty box would otherwise show the caret in a
  // seemingly oversized rectangle, since a text box is always at least one line tall.
  addText(options: { fontFamily: string; fill: string; text: string }): void;
  // Apply object-level props to the active text object (imperative; never writes `styles`).
  updateActiveText(props: Partial<TextProps>): void;
  // Insert a clip-art mark: a `fabric.Path` built from the row's normalised mm geometry, carrying
  // only a `clipArtId` reference + fill (Rule 3 — the server re-resolves the geometry). Placed at
  // the print-area centre and snapped inside the platen like any object.
  addClipArt(options: { clipArtId: number; svgPath: string; fill: string }): void;
  // Insert a customer image (§5.7, sublimation only). The object carries the `UploadedAsset` id as
  // its design datum — `src` is only what Fabric fetches to draw the bitmap, and the server ignores
  // it entirely (Rule 3, the same shape as `clipArtId`). `placedWidthMm`/`placedHeightMm` are the
  // physical size to place it at, which the tool derives from the asset's preflight so a new image
  // starts above the §5.7 warn level; the canvas scales the raster's pixel box to reach it and
  // clamps into the platen like any other object. Async because Fabric has to fetch the bitmap
  // before it knows its intrinsic size.
  addImage(options: {
    assetId: string;
    src: string;
    placedWidthMm: number;
    placedHeightMm: number;
  }): Promise<void>;
  // Recolour the active (non-scaffold) object — the §5.7 clip-art recolour. Applies the picker's
  // selected colour, which the vinyl palette / hex picker already constrain per method.
  recolourActive(fill: string): void;
  // The distinct colours **on the canvas right now** — `deriveUsedColors` against the live objects.
  //
  // The store carries the same list, but debounced: it is pushed by the canvas → store sync and is
  // therefore up to one debounce interval behind. That is fine for rendering a counter and wrong
  // for deciding whether a gesture is allowed — two quick paints inside one interval would both see
  // the same stale count and both be permitted. The §5.1 cap is enforced against this, and the
  // store's copy drives only what the palette *displays*.
  usedColors(): string[];
  // Set the §5.7 curve on the active text object: a signed percentage in ±`MAX_CURVATURE`, 0 being
  // straight. Deliberately not part of `TextProps` — the tool sets a *number* and the canvas
  // derives the arc `Path` Fabric draws along from it plus the box's current width
  // (`lib/canvas/curve`), so the geometry never round-trips through React. Latin only: §5.8 item 4
  // disables it for Arabic in the tool, and the canvas straightens a box the moment Arabic is typed
  // into it.
  setCurve(curvature: number): void;
  // Mark the active text object as the §7 personalisation field `key`, or clear the mark with
  // `null`. Deliberately not part of `TextProps` for the same reason `setCurve` is not: the tool
  // sets a **key**, and what that key means on the canvas — which property carries it, how a marked
  // box is drawn, what happens to it on a save or an undo — is the canvas layer's business.
  //
  // The canvas carries the key and never the substituted name: the server writes each graduate's
  // name in from a validated row at checkout, so no text a customer authored here can reach a
  // print file (Rule 3). Same shape as `clipArtId` and `curvature` — a reference, not content.
  setPersonalizationField(key: string | null): void;
  // Rotate the active (non-scaffold) object to an absolute angle in degrees. Rotation belongs to
  // every object type, not just text, so it is deliberately not part of `TextProps`. The canvas
  // rotates about the object's own `left`/`top` pivot — the same pivot `render/scene._placement`
  // uses server-side — and re-clamps, so a turned object cannot end up off the platen (§5.4).
  rotateActive(angle: number): void;
  // Remove the active object from the canvas.
  deleteActive(): void;
  // Replace everything on the canvas with a whole serialized design (§5.7 templates). The same
  // `loadFromJSON` the resume path uses, driven from a click handler rather than an effect
  // (Rule 6). It exists as a controller method because the canvas is only rebuilt when the platen
  // changes: a template drawn for the cut the customer is already on causes no remount, so the
  // staged-resume path would never run for it. The caller sets the store's stole/method/design id;
  // this only draws, and the canvas re-syncs itself afterwards as it does after any edit.
  loadDesign(canvasJson: unknown): void;
  // Step the canvas back / forward through the §5.3 bounded stack of serialised states
  // (`lib/canvas/history`, cap 30). A no-op at either end of the stack; the toolbar's buttons and
  // its keyboard shortcuts both land here, and the canvas restores through the same `loadFromJSON`
  // a resume uses. Imperative for the same reason `loadDesign` is: it is a user action, and a
  // reactive store→Fabric effect is exactly what Rule 6 forbids.
  undo(): void;
  redo(): void;
  // Discard the stack and restart it at the current canvas, because the *configuration* under the
  // design changed and the recorded states are no longer safe to walk back into. Phase-5 Q13's
  // case is the print method: an older snapshot restored after a switch to vinyl would resurrect
  // objects in colours the method forbids. A style change needs no call — it remounts the canvas,
  // and the stack lives with the canvas instance.
  clearHistory(): void;
  // A small PNG preview of the current design for the saved thumbnail (Rule 1 — a preview, not a
  // print file). Null on the server / before the canvas exists.
  toThumbnailDataUrl(): string | null;
}
