// Carrying a design across a style change (SPEC §5.3; step 6).
//
// A style decides the panel set, and every object's coordinates are absolute canvas millimetres
// against *that* set — so switching cuts cannot keep positions: a 450 mm back panel is not where a
// 250 mm side panel was, and the American band has no second side at all. The failure mode to avoid
// is the obvious one: **silently wiping the customer's work.**
//
// So the switch is deliberately lossy in a way the customer is told about first:
//
//   * **Content is carried by role.** LEFT keeps LEFT's text, RIGHT keeps RIGHT's. A role is a
//     physical place on the garment, so it is the only thing that means the same in both styles —
//     panel *index* would move a side print onto the yoke the moment a cut has a different order.
//   * **Placement is dropped, never remapped.** Position, scale and rotation are re-run from the
//     target panel's defaults. Remapping them would be arithmetic dressed up as intent: a rotation
//     that was right down a 1600 mm strip is wrong across a 450 mm yoke, and a scale that fit one
//     is not a scale that fits the other.
//   * **Content on a role the target style lacks is discarded** — but only after the caller has
//     shown the customer exactly what will be lost. :func:`planStyleSwitch` answers that question
//     without changing anything, so the confirm can name the text before it goes.
//
// Pure and Fabric-free so it is unit-checkable off-DOM (CONVENTIONS §Frontend tests).

import type { Panel, PanelRole } from "./panels";

// The properties a switch reads off a serialized object. Everything else rides along untouched.
export interface DesignObject {
  type?: string;
  text?: string;
  left?: number;
  top?: number;
  width?: number;
  height?: number;
  angle?: number;
  scaleX?: number;
  scaleY?: number;
  panelRole?: PanelRole;
  [key: string]: unknown;
}

export interface DroppedObject {
  role: PanelRole;
  // What the customer will lose, in their own words — the confirm names it rather than saying
  // "some objects". Empty for a clip-art mark, which has no text.
  text: string;
}

export interface SwitchPlan {
  kept: DesignObject[];
  dropped: DroppedObject[];
}

// How far down a panel the first carried-across object is placed, and how far each subsequent one
// is stepped so two runs on the same panel do not land on top of each other. Fractions of the
// panel's own height, so they read the same on a 1600 mm strip and a 450 mm yoke.
const FIRST_PLACEMENT = 0.4;
const PLACEMENT_STEP = 0.12;
const INSET = 0.1;

// The role an object sits on: its own stamped label if it has one, else the panel containing its
// origin.
//
// The label is the editor's, written on insert and whenever an object is dropped on a different
// panel. Falling back to geometry is what lets a design saved before the label existed still switch
// — and `left`/`top` is a safe probe because the §5.4 clamp keeps an object's whole box inside one
// panel, so its origin corner is inside that panel too.
export function roleOf(object: DesignObject, panels: readonly Panel[]): PanelRole | undefined {
  if (object.panelRole && panels.some((panel) => panel.role === object.panelRole)) {
    return object.panelRole;
  }
  const x = object.left ?? 0;
  const y = object.top ?? 0;
  const containing = panels.find(
    (panel) =>
      x >= panel.left &&
      x <= panel.left + panel.width &&
      y >= panel.top &&
      y <= panel.top + panel.height,
  );
  return containing?.role;
}

// What a switch would keep and what it would discard — **without changing anything**.
//
// The caller shows `dropped` to the customer and only migrates if they accept. An object whose role
// cannot be resolved at all is treated as dropped rather than silently relocated: we do not know
// where it belongs, and guessing is how work disappears.
export function planStyleSwitch(
  objects: readonly DesignObject[],
  fromPanels: readonly Panel[],
  toPanels: readonly Panel[],
): SwitchPlan {
  const targetRoles = new Set(toPanels.map((panel) => panel.role));
  const kept: DesignObject[] = [];
  const dropped: DroppedObject[] = [];

  for (const object of objects) {
    const role = roleOf(object, fromPanels);
    if (role !== undefined && targetRoles.has(role)) {
      kept.push(object);
    } else {
      dropped.push({ role: role ?? ("" as PanelRole), text: (object.text ?? "").trim() });
    }
  }
  return { kept, dropped };
}

// Whether switching would discard anything — the difference between a warning and a confirmation.
export function switchDiscards(plan: SwitchPlan): boolean {
  return plan.dropped.length > 0;
}

// The design as it should arrive on the target style: content carried by role, placement re-run.
//
// Scale and rotation are reset rather than translated, and `left`/`top` are placed from the target
// panel's own geometry. `autoFitWidth` and the §5.4 clamp then run over the result in the canvas,
// which is what actually sizes each box for its new panel — this only has to put objects somewhere
// sane inside the right panel.
export function migrateDesign(
  objects: readonly DesignObject[],
  fromPanels: readonly Panel[],
  toPanels: readonly Panel[],
): SwitchPlan {
  const plan = planStyleSwitch(objects, fromPanels, toPanels);
  const placedPerRole = new Map<PanelRole, number>();

  const kept = plan.kept.map((object) => {
    const role = roleOf(object, fromPanels) as PanelRole;
    const panel = toPanels.find((candidate) => candidate.role === role)!;
    const index = placedPerRole.get(role) ?? 0;
    placedPerRole.set(role, index + 1);

    return {
      ...object,
      panelRole: role,
      left: panel.left + panel.width * INSET,
      top: panel.top + panel.height * Math.min(FIRST_PLACEMENT + index * PLACEMENT_STEP, 0.9),
      // Dropped, not remapped: the new panel decides these, via `applyPanelDefaults` and the fit.
      angle: 0,
      scaleX: 1,
      scaleY: 1,
    };
  });

  return { kept, dropped: plan.dropped };
}
