// The form state behind a stole style's geometry, and its conversion to the wire shape.
//
// A style *is* its ordered panel set (SPEC §3, §5.4), and the API replaces that set as a whole —
// `PUT /admin/configurator/stole-styles/{id}/panels` — because a design's canvas coordinates are
// absolute millimetres and are meaningless without every panel, the gap and the cross-axis
// alignment together. So the form edits a list, not a row at a time, and this module owns the two
// things about that list which are logic rather than markup: turning typed strings into the
// integer millimetres the column stores, and spotting a repeated role before the round trip.
//
// Pure and React-free so it is unit-checkable off-DOM (CONVENTIONS §Frontend tests) — the same
// split `lib/format/length` makes for the vinyl roll.

import {
  LINE_POLICIES,
  PANEL_ROLES,
  TEXT_ALIGNS,
  TEXT_ORIENTATIONS,
  type AdminStolePanel,
  type CrossAlign,
  type LinePolicy,
  type PanelRole,
  type StoleStyleGeometryInput,
  type TextAlign,
  type TextOrientation,
} from "../api/admin-configurator";

/**
 * One panel as the form holds it: dimensions are strings, because they are the raw values of
 * number inputs and an input must stay controlled while it is empty or half-typed.
 */
export type PanelFormState = {
  role: PanelRole;
  widthMm: string;
  heightMm: string;
  orientation: TextOrientation;
  linePolicy: LinePolicy;
  defaultAlign: TextAlign;
};

/**
 * A new, empty panel row.
 *
 * The role offered is the first one **not already used**, which is the only choice that cannot be
 * an immediate duplicate; when every role is taken it falls back to the first, and the form's own
 * duplicate check then explains why the style cannot be saved.
 *
 * The behaviours default to the first option of each vocabulary rather than to something derived
 * from the role. A side panel's text running along its length is a fact about *this shop's cut*,
 * not about the platform — deciding it here would put the manufacturing rule in the frontend and
 * hand the admin a form that quietly disagrees with the garment in front of them.
 */
export function blankPanel(used: readonly PanelRole[] = []): PanelFormState {
  return {
    role: PANEL_ROLES.find((role) => !used.includes(role)) ?? PANEL_ROLES[0],
    widthMm: "",
    heightMm: "",
    orientation: TEXT_ORIENTATIONS[0],
    linePolicy: LINE_POLICIES[0],
    defaultAlign: TEXT_ALIGNS[0],
  };
}

/** An existing panel row as form state — the inverse of {@link toGeometryInput} for one panel. */
export function panelToForm(panel: AdminStolePanel): PanelFormState {
  return {
    role: panel.role,
    widthMm: String(panel.print_area_width_mm),
    heightMm: String(panel.print_area_height_mm),
    orientation: panel.orientation,
    linePolicy: panel.line_policy,
    defaultAlign: panel.default_align,
  };
}

/**
 * Integer millimetres from a number input's raw string.
 *
 * Truncating rather than rounding: a print area is a physical rectangle the press has to clear, so
 * a fractional millimetre resolves *inwards*. A value that is not a well-formed number yields
 * `NaN`, which the (required, min, step=1) inputs already exclude for a submitted form — the empty
 * string included, which `Number` would otherwise read as a zero-width print area.
 */
export function toMillimetres(value: string): number {
  const trimmed = value.trim();
  const parsed = trimmed === "" ? NaN : Number(trimmed);
  return Number.isFinite(parsed) ? Math.trunc(parsed) : NaN;
}

/**
 * The roles claimed by more than one panel, in the order they first repeat.
 *
 * `role` is the identity that carries a design's content across a style change
 * (`lib/canvas/panels`, `core.panels.panel_by_role`), so two panels claiming one role make that
 * carry-over pick arbitrarily. The server refuses it (`admin.duplicate_panel_role`); this is the
 * same check said before the round trip, so the form can point at the rows.
 */
export function repeatedRoles(panels: readonly PanelFormState[]): PanelRole[] {
  const seen = new Set<PanelRole>();
  const repeated: PanelRole[] = [];
  for (const panel of panels) {
    if (seen.has(panel.role)) {
      if (!repeated.includes(panel.role)) {
        repeated.push(panel.role);
      }
    }
    seen.add(panel.role);
  }
  return repeated;
}

/**
 * The whole geometry on the wire.
 *
 * Array order *is* `position` — the server derives it and refuses to accept one — so the list the
 * admin arranged is the order the panels sit in on the canvas and the order artefacts are emitted
 * in.
 */
export function toGeometryInput(
  panels: readonly PanelFormState[],
  panelGapMm: string,
  crossAlign: CrossAlign,
): StoleStyleGeometryInput {
  return {
    panels: panels.map((panel) => ({
      role: panel.role,
      print_area_width_mm: toMillimetres(panel.widthMm),
      print_area_height_mm: toMillimetres(panel.heightMm),
      orientation: panel.orientation,
      line_policy: panel.linePolicy,
      default_align: panel.defaultAlign,
    })),
    panel_gap_mm: toMillimetres(panelGapMm),
    cross_align: crossAlign,
  };
}
