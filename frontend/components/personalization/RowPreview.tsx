"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";
import type { FabricObject, StaticCanvas as StaticCanvasType } from "fabric";

import type { PersonalizationRow } from "../../lib/api/personalization";
import { designQuery, fontsQuery, stolesQuery } from "../../lib/api/queries";
import { canvasSize, panelLayout } from "../../lib/canvas/panels";
import { deriveRowCanvas, fittedSizesByIndex } from "../../lib/canvas/row-preview";
import { addMissing, restackScene } from "../../lib/canvas/scene-stack";
import { createShapedTextbox } from "../../lib/canvas/shaped-textbox";
import {
  FABRIC_CONTACT_OPACITY,
  FOLD_OVERLAY_OPACITY,
  STOLE_FOLD_OVERLAY_SRC,
  STOLE_SILHOUETTE_SRC,
  fitToPanel,
} from "../../lib/canvas/stole-preview";
import { fitCanvas, fitTransform } from "../../lib/canvas/viewport";
import { colourById, pairOfStole, styleById, styleLayoutOf } from "../../lib/configurator/catalogue";
import { designFontAssets, designFontsReady } from "../../lib/fonts/design-fonts";
import { formatNumber, numeralSystemForLocale } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { RowVerdicts } from "./RowVerdicts";
import type { Locale } from "../../i18n/routing";

// §7 item 3's last clause — *"Show a per-row preview with warnings"* (Phase-6 T13).
//
// The table tells a representative that a name will be *"printed smaller than the design, at 6.2 mm"*.
// This draws it: the master's own canvas with this graduate's values substituted, each field at the
// size the server solved for it, on the §5.6 stole, beside that row's warnings.
//
// **Its own surface, and nothing else's (Rule 6).** A `StaticCanvas` on this component's own
// element: no selection, no controller, no history, no `useConfiguratorStore` — this file imports
// neither the store nor any editor component, which is the claim, made by absence. Loading a
// substituted canvas into the *live* editor instance would show the customer a classmate's name in
// their own editor and would put a store-driven write on the geometry path.
//
// **It draws; it never decides (Rule 3).** The values are the stored row and the sizes are the
// server's harfbuzz solve, both arriving on `row`. Nothing here measures text, and nothing here
// judges whether a name fits — the four `personalization.row_*` verdicts beside the picture are the
// server's, rendered by the same `RowVerdicts` the table uses.
//
// **And it is not a print file (Rule 1).** The canvas built here is handed to Fabric and to nothing
// else: it is never uploaded, never quoted and never ordered. What the shop presses is written
// server-side inside the checkout transaction, from the master and the validated row (phase-6 Q6);
// what the customer approves is the §8 proof, rendered by the §6 pipeline at physical size.

// Display ceilings for the preview surface. Smaller than the editor's, and deliberately: this sits
// under a sixty-row table that the representative is working down, so it has to be a picture they
// can take in beside the row, not a second editor. The §5.4 mm → px fit is `lib/canvas/viewport`'s,
// the same arithmetic the canvas uses.
const PREVIEW_MAX_WIDTH = 280;
const PREVIEW_MAX_HEIGHT = 420;
// Screen-px padding so the dashed print-area border is fully visible (viewport-only).
const PREVIEW_PAD_PX = 8;
// The §5.4 print-area guide, in screen px. Static: this canvas has no zoom to divide by.
const GUIDE_STROKE_PX = 1;
const GUIDE_DASH_PX = 6;
const GUIDE_GAP_PX = 4;
const PRINT_GUIDE_STROKE = "#64748b";

export function RowPreview({
  masterDesignId,
  row,
  onClose,
}: {
  masterDesignId: string;
  row: PersonalizationRow;
  onClose: () => void;
}) {
  const t = useTranslations("Personalization.preview");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const errorMessage = useApiErrorMessage("Personalization.errors");
  const canvasElementRef = useRef<HTMLCanvasElement | null>(null);
  // Whether the surface has something on it. Drives the loading line only — it is set from the
  // effect's own async flow, never read back into Fabric.
  const [drawn, setDrawn] = useState(false);
  const [failed, setFailed] = useState(false);

  const queryClient = useQueryClient();
  const master = useQuery(designQuery(masterDesignId));
  const stoles = useQuery(stolesQuery(locale));

  // What to draw, and on what: the substituted canvas plus the stole's own geometry and colour
  // (Rule 4 — a platen and a fabric colour are catalogue rows, never constants here).
  //
  // Memoised on the row and the master because the effect below tears down and rebuilds a Fabric
  // canvas whenever this identity changes; without it, every parent render would redraw.
  const scene = useMemo(() => {
    const design = master.data;
    const catalogue = stoles.data;
    if (!design || !catalogue) return null;
    const pair = pairOfStole(catalogue, design.stole_base_id);
    const style = styleById(catalogue, pair?.styleId ?? null);
    const colour = colourById(catalogue, pair?.colourId ?? null);
    if (!style || !colour) return null;
    return {
      canvas: deriveRowCanvas(
        design.canvas_json,
        row.values,
        fittedSizesByIndex(row.fitted_sizes),
        fittedSizesByIndex(row.fitted_widths),
      ),
      layout: styleLayoutOf(style),
      hex: colour.hex,
    };
  }, [master.data, stoles.data, row.values, row.fitted_sizes, row.fitted_widths]);

  useEffect(() => {
    const element = canvasElementRef.current;
    if (!element || !scene) return;

    let disposed = false;
    // Fabric's own cancellation path: `enlivenObjects` subscribes to this and *rejects* on abort,
    // so the internal `.then` that clears the canvas never runs and the cleanup below can dispose
    // immediately — which the next mount needs, because `createLowerCanvas` refuses an element that
    // still carries `data-fabric` (the trap `StoleCanvas` documents).
    const abort = new AbortController();
    let canvas: StaticCanvasType | null = null;

    const draw = async () => {
      // Fabric touches `window` at import time, so it is imported **here** rather than at module
      // scope: no server render ever loads it, and it stays in its own lazy chunk off this route's
      // first download (§14).
      const { FabricImage, Group, Rect, StaticCanvas, Textbox, classRegistry, loadSVGFromURL } =
        await import("fabric");
      if (disposed) return;

      // The §5.8-5 measurement fix, registered exactly as the editor registers it: `loadFromJSON`
      // looks a class up by the serialized `type`, and the subclass inherits `type = "Textbox"`, so
      // this replaces the registration under the same key. Without it a preview would wrap Arabic
      // on Fabric's inflated per-character measure while the editor and the renderer both break on
      // the shaped run — a preview that puts a name on two lines where the press puts it on one.
      classRegistry.setClass(createShapedTextbox(Textbox));

      // Before anything is measured, not after: a run measured between `FontFace.load()` and the
      // font set settling is measured against a substitute face, and the shipped binary *is* the
      // metric (§5.8-6). A family that will not load is not fatal — the preview draws in whatever
      // the browser falls back to, which is visibly wrong rather than silently absent.
      // The shop's own families as well as the bundled four (phase-7 T14c): a master design may
      // name a family the shop uploaded, and a preview drawn in a fallback face would put a name
      // on two lines where the press puts it on one.
      const fontRows = await queryClient.fetchQuery(fontsQuery()).catch(() => []);
      await designFontsReady(designFontAssets(fontRows)).catch(() => undefined);
      if (disposed) return;

      // §5.4: 1 canvas unit = 1 mm. The panels are the platen limits of one pressing each, laid
      // out by the shared module, and the viewport scales them for display without touching a
      // single object coordinate.
      const panels = panelLayout(scene.layout);
      const surface = canvasSize(panels);
      const fit = fitCanvas(
        surface,
        { width: PREVIEW_MAX_WIDTH, height: PREVIEW_MAX_HEIGHT },
        PREVIEW_PAD_PX,
      );

      const staticCanvas = new StaticCanvas(element, { width: fit.width, height: fit.height });
      canvas = staticCanvas;
      staticCanvas.setViewportTransform(
        fitTransform(fit.scale, surface, fit, PREVIEW_PAD_PX),
      );

      // The row's design. `loadFromJSON` clears the canvas, so every scene layer is seated *after*
      // it — the ordering trap `lib/canvas/scene-stack` exists for.
      await staticCanvas.loadFromJSON(scene.canvas, undefined, { signal: abort.signal });
      if (disposed) return;

      const printAreas = panels.map(
        (panel) =>
          new Rect({
            left: panel.left,
            top: panel.top,
            width: panel.width,
            height: panel.height,
            fill: "transparent",
            stroke: PRINT_GUIDE_STROKE,
            // Stroked in mm and scaled by the viewport, so the divisor is what keeps the dashes a
            // constant thickness on screen.
            strokeWidth: GUIDE_STROKE_PX / fit.scale,
            strokeDashArray: [GUIDE_DASH_PX / fit.scale, GUIDE_GAP_PX / fit.scale],
            strokeUniform: true,
            excludeFromExport: true,
          }),
      );

      // The §5.6 composite: a silhouette tinted from the stole row's own hex, the fold overlay
      // multiplied over it, and a weaker second pass **above** the design so the print reads as
      // sitting on cloth. One asset serves every colour because multiply against near-white is a
      // no-op. A failure here is not fatal — the flat rects below are the pre-§5.6 look, which is a
      // stole of the right colour rather than an empty box.
      let backToFront: FabricObject[][] = [];
      let front: FabricObject[] = [];
      try {
        const [parsed, folds, contacts] = await Promise.all([
          Promise.all(panels.map(() => loadSVGFromURL(STOLE_SILHOUETTE_SRC))),
          Promise.all(panels.map(() => FabricImage.fromURL(STOLE_FOLD_OVERLAY_SRC))),
          Promise.all(panels.map(() => FabricImage.fromURL(STOLE_FOLD_OVERLAY_SRC))),
        ]);
        if (disposed) return;

        const silhouettes = panels.map((panel, index) => {
          const parts = parsed[index].objects.filter(
            (object): object is FabricObject => object !== null,
          );
          if (parts.length === 0) throw new Error("stole silhouette parsed to no drawable objects");
          const silhouette = new Group(parts);
          silhouette.set({
            ...fitToPanel({ width: silhouette.width, height: silhouette.height }, panel),
            excludeFromExport: true,
          });
          // Leaf by leaf: setting `fill` on a Group does nothing, because Fabric renders a group by
          // rendering its children.
          for (const part of silhouette.getObjects()) part.set("fill", scene.hex);
          return silhouette;
        });

        // Both overlay passes are clipped to the silhouette's own shape, or `multiply` paints the
        // overlay's bare grey outside it. Cloned from the placed group (`absolutePositioned`, so
        // the clip reads in canvas coordinates) because the parsed parts are already its children.
        const clips = await Promise.all(silhouettes.flatMap((s) => [s.clone(), s.clone()]));
        if (disposed) return;
        for (const clip of clips) clip.absolutePositioned = true;

        panels.forEach((panel, index) => {
          for (const [image, opacity, clip] of [
            [folds[index], FOLD_OVERLAY_OPACITY, clips[index * 2]],
            [contacts[index], FABRIC_CONTACT_OPACITY, clips[index * 2 + 1]],
          ] as const) {
            image.set({
              ...fitToPanel({ width: image.width, height: image.height }, panel),
              opacity,
              globalCompositeOperation: "multiply",
              clipPath: clip,
              excludeFromExport: true,
            });
          }
        });

        backToFront = [silhouettes, folds, printAreas];
        front = contacts;
      } catch {
        const backdrops = panels.map(
          (panel) =>
            new Rect({
              left: panel.left,
              top: panel.top,
              width: panel.width,
              height: panel.height,
              fill: scene.hex,
              excludeFromExport: true,
            }),
        );
        backToFront = [backdrops, printAreas];
      }
      if (disposed) return;

      addMissing(staticCanvas, [...backToFront.flat(), ...front]);
      restackScene(staticCanvas, backToFront, front);
      staticCanvas.renderAll();
      setDrawn(true);
    };

    void draw().catch(() => {
      // An aborted load rejects by design, so this is the normal teardown path as well as the
      // error one; only a live component has anything to report.
      if (!disposed) setFailed(true);
    });

    return () => {
      disposed = true;
      abort.abort();
      canvas?.dispose();
      canvas = null;
    };
  }, [scene]);

  const rowNumber = formatNumber(row.row_index + 1, { locale, numeralSystem });
  const pending = master.isPending || stoles.isPending;
  const error = master.isError || stoles.isError;

  return (
    <section aria-labelledby="row-preview-heading" className="space-y-2 rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="row-preview-heading" className="text-sm font-medium">
          {t("title", { row: rowNumber })}
        </h2>
        <button
          type="button"
          onClick={onClose}
          className="rounded-md border border-neutral-300 px-3 py-1.5 text-sm"
        >
          {t("close")}
        </button>
      </div>

      {error ? (
        <p role="alert" className="text-sm text-red-600">
          {errorMessage(master.error ?? stoles.error)}
        </p>
      ) : (
        <div className="flex flex-wrap items-start gap-3">
          {/* The canvas element is always mounted once the data is in: the effect needs something
              to attach to, and swapping it for a spinner would tear the surface down mid-draw. */}
          <div className="shrink-0">
            {!pending && (
              <canvas
                ref={canvasElementRef}
                role="img"
                aria-label={t("canvasLabel", { row: rowNumber })}
              />
            )}
            {(pending || (!drawn && !failed)) && (
              <p className="text-sm text-neutral-500">{t("loading")}</p>
            )}
            {failed && (
              <p role="alert" className="text-sm text-amber-700">
                {t("unavailable")}
              </p>
            )}
          </div>
          <div className="min-w-40 flex-1 space-y-2">
            {/* The server's verdicts for this row, in the same component the table's warnings
                column uses — the picture and the reason for the flag, side by side. */}
            <RowVerdicts issues={row.issues} />
            <p className="text-xs text-neutral-500">{t("note")}</p>
          </div>
        </div>
      )}
    </section>
  );
}
