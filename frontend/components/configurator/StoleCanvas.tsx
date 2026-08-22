"use client";

import { useEffect, useRef } from "react";
import { Canvas, Rect, type FabricObject } from "fabric";

import { deriveUsedColors } from "../../lib/canvas/used-colors";
import { useConfiguratorStore } from "../../lib/store/configurator";

// The Fabric.js editor surface (SPEC §5.3/§5.4). Loaded via `dynamic(…, { ssr: false })` from
// ConfiguratorCanvas because Fabric touches `window` at import time and crashes the server render.
//
// Rule 6 / §5.3: Fabric owns geometry; this component reads its scene *once* from props on mount
// and pushes derived facts (usedColors, isDirty, activeObjectId) into the Zustand store, debounced,
// one-way. There is deliberately no effect that writes Fabric object properties from store state —
// that is the render-loop failure mode the spec calls out. A stole change remounts this component
// (ConfiguratorCanvas keys it on the stole id), so the scene re-inits cleanly from fresh props.
//
// §5.4: the internal coordinate system is millimetres (1 unit = 1 mm); the viewport is scaled for
// display via `setZoom`. Design geometry stays in true physical units so the server pipeline
// (Phase 4) reads real dimensions, never an arbitrary pixel space.

type StoleCanvasProps = {
  widthMm: number;
  heightMm: number;
  // The stole fabric colour — a simple hex backdrop (§5.6 / Q12; the layered multiply overlay is
  // Phase 5).
  backdropHex: string;
  label: string;
};

// Display box the print area is scaled to fit (CSS px). The stole platen is tall and narrow, so
// height usually binds.
const MAX_DISPLAY_WIDTH = 360;
const MAX_DISPLAY_HEIGHT = 640;
// Millimetres of margin drawn around the print area so the dashed rect is fully visible.
const MARGIN_MM = 24;
// Debounce for the canvas → store sync (§5.3).
const SYNC_DEBOUNCE_MS = 300;
// UI-chrome colour for the print-area guide (presentational, not a stole/vinyl colour — Rule 4).
const PRINT_GUIDE_STROKE = "#64748b";

// App-level object ids are a convention (T10 assigns them); read defensively without assuming the
// property is typed on FabricObject.
function readObjectId(object: FabricObject | undefined): string | null {
  const id = (object as { id?: unknown } | undefined)?.id;
  return typeof id === "string" ? id : null;
}

export default function StoleCanvas({
  widthMm,
  heightMm,
  backdropHex,
  label,
}: StoleCanvasProps) {
  const canvasElementRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const element = canvasElementRef.current;
    if (!element) return;

    // mm → px display scale; fit the print area plus its margin into the display box.
    const sceneWidthMm = widthMm + MARGIN_MM * 2;
    const sceneHeightMm = heightMm + MARGIN_MM * 2;
    const scale = Math.min(
      MAX_DISPLAY_WIDTH / sceneWidthMm,
      MAX_DISPLAY_HEIGHT / sceneHeightMm,
    );

    const canvas = new Canvas(element, {
      width: sceneWidthMm * scale,
      height: sceneHeightMm * scale,
      preserveObjectStacking: true,
      selection: true,
    });
    // 1 unit = 1 mm internally; the viewport is scaled for display (§5.4).
    canvas.setZoom(scale);

    // Scene scaffolding: the stole-coloured backdrop and the dashed print-area rect. Both are
    // excluded from export (they are not design content, Rule 1) and non-interactive, so they never
    // count toward usedColors and cannot be selected or dragged.
    const backdrop = new Rect({
      left: 0,
      top: 0,
      width: sceneWidthMm,
      height: sceneHeightMm,
      fill: backdropHex,
      selectable: false,
      evented: false,
      excludeFromExport: true,
      hoverCursor: "default",
    });
    // Stroke widths/dashes are in mm (scaled by zoom), so divide by scale to keep them a constant
    // on-screen thickness regardless of stole size.
    const printArea = new Rect({
      left: MARGIN_MM,
      top: MARGIN_MM,
      width: widthMm,
      height: heightMm,
      fill: "transparent",
      stroke: PRINT_GUIDE_STROKE,
      strokeWidth: 1.5 / scale,
      strokeDashArray: [8 / scale, 6 / scale],
      strokeUniform: true,
      selectable: false,
      evented: false,
      excludeFromExport: true,
    });
    canvas.add(backdrop, printArea);
    canvas.renderAll();

    // canvas → store, debounced (§5.3). Reading the store's actions via getState() keeps them out of
    // the effect deps (they are stable) so this effect only re-runs when the stole dimensions change.
    let syncTimer: ReturnType<typeof setTimeout> | null = null;
    const scheduleSync = () => {
      if (syncTimer) clearTimeout(syncTimer);
      syncTimer = setTimeout(() => {
        // One canvas → store push: the derived colours + the serialized design snapshot (scaffold
        // is excludeFromExport, so toJSON() is the clean design payload). Bumps designRevision so
        // the live quote re-fetches (§5.3).
        useConfiguratorStore.getState().syncDesign(deriveUsedColors(canvas), canvas.toJSON());
      }, SYNC_DEBOUNCE_MS);
    };

    // Selection is immediate (cheap, and the toolbar needs it now); geometry/colour changes are
    // debounced.
    const syncSelection = () =>
      useConfiguratorStore.getState().setActiveObjectId(readObjectId(canvas.getActiveObject()));
    const clearSelection = () => useConfiguratorStore.getState().setActiveObjectId(null);

    canvas.on("object:added", scheduleSync);
    canvas.on("object:modified", scheduleSync);
    canvas.on("object:removed", scheduleSync);
    canvas.on("text:changed", scheduleSync);
    canvas.on("selection:created", syncSelection);
    canvas.on("selection:updated", syncSelection);
    canvas.on("selection:cleared", clearSelection);

    return () => {
      if (syncTimer) clearTimeout(syncTimer);
      void canvas.dispose();
    };
  }, [widthMm, heightMm, backdropHex]);

  // The canvas element is not mirrored under RTL — canvas geometry never flips (§12); only the
  // (later) toolbar mirrors. The wrapper uses logical centring only.
  return (
    <div className="flex justify-center">
      <canvas ref={canvasElementRef} aria-label={label} />
    </div>
  );
}
