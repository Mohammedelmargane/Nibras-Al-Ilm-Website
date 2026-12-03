// Reading the style x colour matrix (SPEC §5.1, §4; product owner 2026-08-28).
//
// The configurator sells one product along two independent dimensions — how the stole is **cut**
// and what **colour** the fabric is — and a `stole` row is one cell of that matrix: the pair the
// shop actually offers, at that pair's price. Three cuts in four colours is three style buttons and
// four swatches, not twelve swatches.
//
// **Availability is the presence of a cell.** There is no "available" flag to fall out of step with
// the catalogue: a pair the shop does not sell simply has no row, so the picker greys it, the quote
// cannot name it, and no design can be built on it. That is why every question here is answered by
// looking for a cell rather than by consulting a rule.
//
// Pure and framework-free so it is unit-checkable off-DOM (CONVENTIONS §Frontend tests).

import type { StoleList } from "../api/configurator";
import type {
  CrossAlign,
  LinePolicy,
  PanelRole,
  StyleLayout,
  TextAlign,
  TextOrientation,
} from "../canvas/panels";

export type Catalogue = Pick<StoleList, "styles" | "colours" | "stoles">;
export type Style = StoleList["styles"][number];
export type Colour = StoleList["colours"][number];
export type Stole = StoleList["stoles"][number];

// The cell for a (style, colour) pair, or undefined when the shop does not sell it.
export function findPair(
  catalogue: Catalogue,
  styleId: number | null,
  colourId: number | null,
): Stole | undefined {
  if (styleId === null || colourId === null) return undefined;
  return catalogue.stoles.find(
    (stole) => stole.style_id === styleId && stole.colour_id === colourId,
  );
}

// Whether a colour is offered in a style — what the swatch's disabled state reads.
export function isAvailable(
  catalogue: Catalogue,
  styleId: number | null,
  colourId: number,
): boolean {
  return findPair(catalogue, styleId, colourId) !== undefined;
}

// The colours a style is offered in, in catalogue order. Used to repair a selection when the
// customer switches to a style their current colour is not cut in: rather than leaving them on a
// dead pair, the picker moves them to the first colour that *is* available and says so.
export function coloursForStyle(catalogue: Catalogue, styleId: number | null): Colour[] {
  return catalogue.colours.filter((colour) => isAvailable(catalogue, styleId, colour.id));
}

export function styleById(catalogue: Catalogue, styleId: number | null): Style | undefined {
  return catalogue.styles.find((style) => style.id === styleId);
}

export function colourById(catalogue: Catalogue, colourId: number | null): Colour | undefined {
  return catalogue.colours.find((colour) => colour.id === colourId);
}

// The (style, colour) a `stole_base_id` stands for — how a resumed design restores both pickers
// from the single id it was saved with.
export function pairOfStole(
  catalogue: Catalogue,
  stoleId: number | null,
): { styleId: number; colourId: number } | undefined {
  const stole = catalogue.stoles.find((candidate) => candidate.id === stoleId);
  return stole ? { styleId: stole.style_id, colourId: stole.colour_id } : undefined;
}

// A style row as the **canvas** needs it: its print areas, the gap between them and how they line
// up (`lib/canvas/panels`).
//
// One home for this mapping because three surfaces need it and they must not drift: the editor
// canvas draws these rects, the style picker plans a switch against them, and the §7 per-row
// preview redraws the same platen for one graduate. A style that laid out differently in the
// preview would show the customer a name inside a print area it is not actually inside.
//
// The enum-ish fields arrive as raw strings so a vocabulary the server grows never fails the parse
// (Rule 4, `lib/api/configurator.ts`); they are narrowed here, at the one boundary that consumes
// them.
export function styleLayoutOf(style: Style): StyleLayout {
  return {
    panels: style.panels.map((panel) => ({
      role: panel.role as PanelRole,
      widthMm: panel.print_area_width_mm,
      heightMm: panel.print_area_height_mm,
      orientation: panel.orientation as TextOrientation,
      linePolicy: panel.line_policy as LinePolicy,
      defaultAlign: panel.default_align as TextAlign,
    })),
    gapMm: style.panel_gap_mm,
    crossAlign: style.cross_align as CrossAlign,
  };
}
