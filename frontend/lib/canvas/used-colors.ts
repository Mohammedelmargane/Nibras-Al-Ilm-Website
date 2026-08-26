// The §5.1 "colours used" derivation, kept as a pure function decoupled from Fabric so it is
// unit-checkable off-DOM and has one home (the canvas → store sync in StoleCanvas calls it, and
// T9's vinyl-colour rule reads the result). Scene scaffolding — the stole backdrop and the dashed
// print-area rect — carries `excludeFromExport: true` (it is not design content, Rule 1), so it is
// filtered out here; only real design-object fills count. Fills are normalised to lowercase so
// "#ABCDEF" and "#abcdef" collapse to one colour (the vinyl match is case-insensitive, mirroring
// the T5 validator).
//
// A **painted stroke counts as its own colour** (§5.7 / phase-5 Q6, T6): the server cuts a stroked
// object as two layers, so its stroke is stock-checked, counts toward the §5.1 colour cap and adds a
// press pass exactly like a fill. If this only counted fills, the palette would show fewer colours
// than the validator enforces and a customer would hit the cap with no warning from the UI.

export interface CanvasObjectLike {
  fill: unknown;
  // Fabric paints a stroke only when both a colour and a width are set, so a `stroke` with
  // `strokeWidth` 0 draws nothing and must not be counted (the same rule the validator applies).
  stroke?: unknown;
  strokeWidth?: unknown;
  excludeFromExport?: boolean;
}

export interface CanvasLike {
  getObjects(): CanvasObjectLike[];
}

// Distinct lowercase string fills of the non-scaffold objects, in first-seen order. Non-string
// fills (gradients/patterns) are ignored — vinyl/sublimation colours are solid hex.
export function deriveUsedColors(canvas: CanvasLike): string[] {
  const seen = new Set<string>();
  const add = (value: unknown) => {
    if (typeof value === "string" && value.length > 0) seen.add(value.toLowerCase());
  };
  for (const object of canvas.getObjects()) {
    if (object.excludeFromExport) continue;
    add(object.fill);
    if (typeof object.strokeWidth === "number" && object.strokeWidth > 0) add(object.stroke);
  }
  return [...seen];
}
