import { describe, expect, it } from "vitest";

import {
  blankPanel,
  panelToForm,
  repeatedRoles,
  toGeometryInput,
  toMillimetres,
  type PanelFormState,
} from "./stole-style";
import type { AdminStolePanel } from "../api/admin-configurator";

// The geometry seam of the stole-style screen: what the admin types, and what
// `PUT /admin/configurator/stole-styles/{id}/panels` receives. Two things are worth asserting off
// the DOM — that a print area reaches the wire as the integer millimetres the column stores, and
// that a repeated role is caught before the round trip, because `role` is the identity a design's
// content is carried across a style change by.

function panel(overrides: Partial<PanelFormState> = {}): PanelFormState {
  return { ...blankPanel(), widthMm: "250", heightMm: "1600", ...overrides };
}

describe("blankPanel", () => {
  it("offers the first role that is not already used", () => {
    const first = blankPanel();
    const second = blankPanel([first.role]);
    expect(second.role).not.toBe(first.role);
  });

  it("falls back to a role rather than to undefined when every role is taken", () => {
    // The form still has to render; the duplicate check is what explains the problem.
    const all = blankPanel();
    const exhausted = blankPanel(["LEFT", "RIGHT", "BACK", "BAND"]);
    expect(exhausted.role).toBe(all.role);
  });

  it("starts with empty dimensions, so nothing is saved by not touching a field", () => {
    expect(blankPanel().widthMm).toBe("");
    expect(blankPanel().heightMm).toBe("");
  });
});

describe("toMillimetres", () => {
  it("reads a whole number of millimetres", () => {
    expect(toMillimetres("250")).toBe(250);
    expect(toMillimetres(" 1600 ")).toBe(1600);
    expect(toMillimetres("0")).toBe(0);
  });

  it("truncates inwards — a print area is a rectangle the press has to clear", () => {
    expect(toMillimetres("249.9")).toBe(249);
  });

  it("yields NaN for a value that is not a number", () => {
    expect(toMillimetres("")).toBeNaN();
    expect(toMillimetres("wide")).toBeNaN();
  });
});

describe("repeatedRoles", () => {
  it("is empty when every panel claims its own role", () => {
    expect(repeatedRoles([panel({ role: "LEFT" }), panel({ role: "RIGHT" })])).toEqual([]);
  });

  it("names a role two panels claim", () => {
    expect(repeatedRoles([panel({ role: "LEFT" }), panel({ role: "LEFT" })])).toEqual(["LEFT"]);
  });

  it("names each repeated role once, however many panels claim it", () => {
    expect(
      repeatedRoles([
        panel({ role: "LEFT" }),
        panel({ role: "LEFT" }),
        panel({ role: "LEFT" }),
        panel({ role: "BACK" }),
      ]),
    ).toEqual(["LEFT"]);
  });
});

describe("toGeometryInput", () => {
  it("sends integer millimetres and no position — array order is the position", () => {
    const geometry = toGeometryInput(
      [panel({ role: "LEFT" }), panel({ role: "RIGHT" })],
      "40",
      "TOP",
    );

    expect(geometry.panel_gap_mm).toBe(40);
    expect(geometry.cross_align).toBe("TOP");
    expect(geometry.panels).toHaveLength(2);
    expect(geometry.panels[0]).toEqual({
      role: "LEFT",
      print_area_width_mm: 250,
      print_area_height_mm: 1600,
      orientation: geometry.panels[0].orientation,
      line_policy: geometry.panels[0].line_policy,
      default_align: geometry.panels[0].default_align,
    });
    expect(geometry.panels[1].role).toBe("RIGHT");
    // `position` is the server's to derive; sending one would be a second source of truth.
    expect(geometry.panels[0]).not.toHaveProperty("position");
  });

  it("round-trips a panel the API returned", () => {
    const stored: AdminStolePanel = {
      id: 7,
      position: 0,
      role: "BACK",
      print_area_width_mm: 450,
      print_area_height_mm: 450,
      orientation: "HORIZONTAL",
      line_policy: "MULTI_LINE_WRAP",
      default_align: "center",
    };

    const [sent] = toGeometryInput([panelToForm(stored)], "0", "TOP").panels;

    expect(sent).toEqual({
      role: stored.role,
      print_area_width_mm: stored.print_area_width_mm,
      print_area_height_mm: stored.print_area_height_mm,
      orientation: stored.orientation,
      line_policy: stored.line_policy,
      default_align: stored.default_align,
    });
  });
});
