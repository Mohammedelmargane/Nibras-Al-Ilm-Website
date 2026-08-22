// The §5.1 "colours used" derivation, kept as a pure function decoupled from Fabric so it is
// unit-checkable off-DOM and has one home (the canvas → store sync in StoleCanvas calls it, and
// T9's vinyl-colour rule reads the result). Scene scaffolding — the stole backdrop and the dashed
// print-area rect — carries `excludeFromExport: true` (it is not design content, Rule 1), so it is
// filtered out here; only real design-object fills count. Fills are normalised to lowercase so
// "#ABCDEF" and "#abcdef" collapse to one colour (the vinyl match is case-insensitive, mirroring
// the T5 validator).

export interface CanvasObjectLike {
  fill: unknown;
  excludeFromExport?: boolean;
}

export interface CanvasLike {
  getObjects(): CanvasObjectLike[];
}

// Distinct lowercase string fills of the non-scaffold objects, in first-seen order. Non-string
// fills (gradients/patterns) are ignored — vinyl/sublimation colours are solid hex.
export function deriveUsedColors(canvas: CanvasLike): string[] {
  const seen = new Set<string>();
  for (const object of canvas.getObjects()) {
    if (object.excludeFromExport) continue;
    const { fill } = object;
    if (typeof fill === "string" && fill.length > 0) {
      seen.add(fill.toLowerCase());
    }
  }
  return [...seen];
}
