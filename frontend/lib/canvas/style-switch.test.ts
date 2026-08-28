import { describe, expect, it } from "vitest";

import { panelLayout, type PanelRole, type PanelSpec, type StyleLayout } from "./panels";
import {
  migrateDesign,
  planStyleSwitch,
  roleOf,
  switchDiscards,
  type DesignObject,
} from "./style-switch";

// Step 6: switching cuts must never silently wipe a design. Content is carried by **role**,
// placement is dropped, and anything with nowhere to go is reported before it is discarded.

const side = (role: PanelSpec["role"]): PanelSpec => ({
  role,
  widthMm: 250,
  heightMm: 1600,
  orientation: "ALONG_LENGTH",
  linePolicy: "SINGLE_LINE_AUTOFIT",
  defaultAlign: "start",
});

const back = (): PanelSpec => ({
  role: "BACK",
  widthMm: 450,
  heightMm: 450,
  orientation: "HORIZONTAL",
  linePolicy: "MULTI_LINE_WRAP",
  defaultAlign: "center",
});

const layout = (panels: PanelSpec[]) =>
  panelLayout({ panels, gapMm: 40, crossAlign: "TOP" } as StyleLayout);

const STANDARD = layout([side("LEFT"), side("RIGHT")]);
const THREE_PLACE = layout([side("LEFT"), side("RIGHT"), back()]);
const AMERICAN = layout([side("BAND")]);

const text = (
  role: PanelRole | undefined,
  body: string,
  left: number,
  top = 100,
): DesignObject => ({
  type: "Textbox",
  text: body,
  left,
  top,
  width: 200,
  angle: 90,
  scaleX: 2,
  scaleY: 2,
  ...(role ? { panelRole: role } : {}),
});

describe("roleOf", () => {
  it("prefers the object's own stamped role", () => {
    expect(roleOf(text("RIGHT", "x", 10), STANDARD)).toBe("RIGHT");
  });

  it("falls back to geometry for a design saved before the label existed", () => {
    // No `panelRole` — the origin lands in the second panel, so that is its role.
    expect(roleOf(text(undefined, "x", 300), STANDARD)).toBe("RIGHT");
    expect(roleOf(text(undefined, "x", 10), STANDARD)).toBe("LEFT");
  });

  it("ignores a stamped role the current style does not have", () => {
    // A BACK label on a two-panel design is stale; geometry decides instead.
    expect(roleOf(text("BACK", "x", 10), STANDARD)).toBe("LEFT");
  });
});

describe("planStyleSwitch", () => {
  it("keeps everything when every role survives", () => {
    const objects = [text("LEFT", "مبروك", 10), text("RIGHT", "خريج", 300)];

    const plan = planStyleSwitch(objects, STANDARD, THREE_PLACE);

    expect(plan.kept).toHaveLength(2);
    expect(switchDiscards(plan)).toBe(false);
  });

  it("reports what a narrower style would discard, by name, without changing anything", () => {
    const objects = [
      text("LEFT", "مبروك", 10),
      text("RIGHT", "خريج", 300),
      text("BACK", "دفعة ٢٠٢٦", 600),
    ];

    const plan = planStyleSwitch(objects, THREE_PLACE, STANDARD);

    expect(plan.kept.map((o) => o.text)).toEqual(["مبروك", "خريج"]);
    // The confirm names the text, not "some objects" — that is what makes it a real choice.
    expect(plan.dropped).toEqual([{ role: "BACK", text: "دفعة ٢٠٢٦" }]);
    // Nothing was mutated by planning it.
    expect(objects[2]).toMatchObject({ left: 600, angle: 90 });
  });

  it("discards both sides for the single-band cut, naming each", () => {
    const objects = [text("LEFT", "مبروك", 10), text("RIGHT", "خريج", 300)];

    const plan = planStyleSwitch(objects, STANDARD, AMERICAN);

    expect(plan.kept).toEqual([]);
    expect(plan.dropped.map((d) => d.role)).toEqual(["LEFT", "RIGHT"]);
  });

  it("treats an unplaceable object as dropped rather than relocating it", () => {
    // Stranded in the gap: we do not know where it belongs, and guessing is how work disappears.
    const plan = planStyleSwitch([text(undefined, "ghost", 265)], STANDARD, THREE_PLACE);

    expect(plan.kept).toEqual([]);
    expect(plan.dropped[0].text).toBe("ghost");
  });
});

describe("migrateDesign", () => {
  it("carries content by role and re-runs placement from the target panel", () => {
    const objects = [text("LEFT", "مبروك", 10), text("RIGHT", "خريج", 300)];

    const { kept } = migrateDesign(objects, STANDARD, THREE_PLACE);

    expect(kept.map((o) => o.text)).toEqual(["مبروك", "خريج"]);
    // Placement is dropped, never remapped: a rotation that suited a 1600 mm strip is not a fact
    // about the target panel, and the canvas re-fits from these defaults.
    for (const object of kept) {
      expect(object.angle).toBe(0);
      expect(object.scaleX).toBe(1);
      expect(object.scaleY).toBe(1);
    }
    // Each lands inside the panel matching its own role.
    expect(kept[0].left).toBeGreaterThanOrEqual(THREE_PLACE[0].left);
    expect(kept[0].left).toBeLessThan(THREE_PLACE[0].left + THREE_PLACE[0].width);
    expect(kept[1].left).toBeGreaterThanOrEqual(THREE_PLACE[1].left);
    expect(kept[1].left).toBeLessThan(THREE_PLACE[1].left + THREE_PLACE[1].width);
  });

  it("places a run on the back panel inside the yoke's own much smaller box", () => {
    const objects = [text("BACK", "دفعة ٢٠٢٦", 600, 20)];

    const [yoke] = migrateDesign(objects, THREE_PLACE, THREE_PLACE).kept;

    const panel = THREE_PLACE[2];
    expect(yoke.left).toBeGreaterThanOrEqual(panel.left);
    expect(yoke.top).toBeLessThan(panel.top + panel.height);
  });

  it("does not stack two runs from one panel on the same spot", () => {
    const objects = [text("LEFT", "one", 10, 100), text("LEFT", "two", 10, 800)];

    const { kept } = migrateDesign(objects, STANDARD, THREE_PLACE);

    expect(kept[0].top).not.toBe(kept[1].top);
  });

  it("stamps the carried role so the next switch matches without re-deriving geometry", () => {
    const { kept } = migrateDesign([text(undefined, "x", 300)], STANDARD, THREE_PLACE);

    expect(kept[0].panelRole).toBe("RIGHT");
  });
});
