import type { PrintMethod } from "../api/configurator";

// What colour a **newly created** object starts in (SPEC §5.1, Hard Rule 4).
//
// The two print methods answer this differently, and the difference is not cosmetic:
//
// * **Vinyl has no default colour, because it has no free colours.** Every fill on a vinyl design
//   must match an active `VinylColor` row — `design_validation._check_vinyl_colors` matches the
//   normalised hex against the table and refuses anything else with `design.vinyl_color_not_found`.
//   So inventing a starting colour here does not produce a design in a default colour; it produces
//   a design the server will not quote. The honest answer is `null`, and the control that would
//   have created the object is disabled until the customer picks a swatch.
//
// * **Sublimation prints any colour**, so §5.1 gives it a full hex picker and a starting value is a
//   UI default rather than a rule from a row. That value lives here, in one place, so the picker
//   and the two creation tools cannot disagree about what "nothing chosen yet" looks like.
//
// This replaced three separate `DEFAULT_FILL = "#000000"` constants — one in `TextTool`, one in
// `ClipArtPicker`, one in `SublimationColor`. On sublimation they were harmless; on vinyl they were
// a hardcoded stand-in for a database row, reachable on a customer's **first action**, since
// nothing auto-selects a swatch and neither creation control was gated on one.

// The sublimation picker's own starting value — the colour the `<input type="color">` shows before
// anyone touches it. Not a rule colour, and never applied to a vinyl design.
export const SUBLIMATION_START_FILL = "#000000";

/**
 * The fill a new text object or clip-art mark should take, or `null` when the customer has to
 * choose one first.
 *
 * `null` is a real answer and callers must handle it by refusing to create the object — returning
 * some colour anyway is exactly the bug this exists to remove.
 */
export function newObjectFill(
  method: PrintMethod | null,
  activeColor: string | null,
): string | null {
  // A chosen colour always wins, whatever the method: on vinyl it came from a swatch (the palette
  // is the only door), on sublimation from the picker.
  if (activeColor) return activeColor;
  // No choice yet: sublimation may start somewhere, vinyl may not.
  return method === "vinyl" ? null : SUBLIMATION_START_FILL;
}
