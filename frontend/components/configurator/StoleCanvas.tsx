"use client";

import { useEffect, useRef } from "react";
import { Canvas, Path, Rect, Textbox, type FabricObject } from "fabric";

import { deriveUsedColors } from "../../lib/canvas/used-colors";
import { clampDelta, rotatedBounds, type Bounds, type Box } from "../../lib/canvas/bounds";
import type { CanvasController } from "../../lib/canvas/controller";
import { isArabic } from "../../lib/arabic";
import { shaper } from "../../lib/shaper";
import { loadDesignFonts } from "../../lib/fonts/design-fonts";
import { useConfiguratorStore } from "../../lib/store/configurator";
import { useCanvasController } from "./CanvasControllerContext";

// The Fabric.js editor surface (SPEC §5.3/§5.4/§5.8). Loaded via `dynamic(…, { ssr: false })` from
// ConfiguratorCanvas because Fabric touches `window` at import time and crashes the server render.
//
// Rule 6 / §5.3: Fabric owns geometry. The canvas pushes derived facts (usedColors, activeText,
// canvasJson) into the store one-way + debounced. The toolbar edits objects through the imperative
// `CanvasController` this component registers (event-handler calls, never a store→Fabric useEffect —
// the render-loop failure mode). A stole change remounts this component (ConfiguratorCanvas keys it
// on the stole id), so the scene re-inits cleanly.
//
// §5.4: **1 canvas unit = 1 mm and the print area sits at the origin `[0,widthMm]×[0,heightMm]`** —
// the exact space the T5 server validator bounds-checks, so `canvas.toJSON()` coordinates are
// print-area-relative with no offset. The viewport is scaled for display and given a small screen-px
// padding (so the dashed border is visible) via `setViewportTransform`, which does not move object
// coordinates. §5.8: text objects are uniformly styled (we never write `styles`) and, when Arabic,
// forced into Fabric's `fillText` fast path (charSpacing 0, no justify, direction rtl); text uses
// Fabric's default top-left origin so its serialized `left/top` match the validator's origin.

type StoleCanvasProps = {
  widthMm: number;
  heightMm: number;
  backdropHex: string;
  label: string;
};

const MAX_DISPLAY_WIDTH = 360;
const MAX_DISPLAY_HEIGHT = 640;
// Screen-px padding around the print area so the dashed border is fully visible (viewport-only —
// does not affect object coordinates).
const VIEWPORT_PAD_PX = 12;
const SYNC_DEBOUNCE_MS = 300;
// Default height (mm) of a new text object. Sized for the 250 mm-wide platen the seeded stoles use:
// 30 mm read as small once the T2 bounds stopped over-estimating, so a new object now starts at a
// size that looks like stole lettering rather than a caption. The user can still scale it freely.
const DEFAULT_FONT_SIZE_MM = 50;
const PRINT_GUIDE_STROKE = "#64748b";
// The custom Fabric property carrying a clip-art object's `ClipArt` row reference (phase-5 Q3).
// `canvas.toJSON()` drops unknown props, so the sync serialises with `toObject([CLIP_ART_ID_KEY])`
// to carry it to the server, where the validator/renderer re-resolve the geometry from the row.
const CLIP_ART_ID_KEY = "clipArtId";
// Custom Fabric prop: whether a text box still hugs its content. A new box does; dragging the ml/mr
// (width) handle is the deliberate "I want this width" gesture and turns it off for good. Serialized
// alongside `clipArtId` so the flag survives a save/resume and a stole change.
const AUTO_FIT_KEY = "autoFitWidth";
// The custom props `toObject()` must carry — Fabric drops anything it does not know about.
const CUSTOM_PROPS = [CLIP_ART_ID_KEY, AUTO_FIT_KEY];
// The middle top/bottom handles are the only controls that distort: fabric@6.9.1 gives them
// `scalingYOrSkewingX` (vertical-only scale), while corners are `scalingEqually` (and
// `Canvas.uniformScaling` defaults to true) and a Textbox's ml/mr are overridden to `changeWidth`,
// which reflows rather than stretches. Hiding these two makes squashing text or a mark impossible
// while leaving "drag a corner to make it bigger" and "drag a side to set the width" intact.
const DISTORTING_CONTROLS = { mt: false, mb: false } as const;
// Minimum auto-fit box width (mm) — an empty box still needs somewhere to put the caret.
const MIN_TEXT_BOX_MM = 20;
// Slack (mm) added to the measured text so the caret and the final glyph are not clipped by the box
// edge, and so a sub-pixel rounding difference cannot re-trigger a wrap.
const CARET_SLACK_MM = 2;
// Transient stroke flashed on the print-area rect when an object is snapped back (§5.4).
const WARNING_STROKE = "#dc2626";
const WARNING_FLASH_MS = 600;

function readObjectId(object: FabricObject | undefined | null): string | null {
  const id = (object as { id?: unknown } | undefined | null)?.id;
  return typeof id === "string" ? id : null;
}

export default function StoleCanvas({ widthMm, heightMm, backdropHex, label }: StoleCanvasProps) {
  const canvasElementRef = useRef<HTMLCanvasElement | null>(null);
  const controllerRef = useCanvasController();
  // Handles the backdrop effect below needs. Held in refs, not state: they are Fabric instances, and
  // putting a Fabric object in React state is exactly what Rule 6 forbids.
  const fabricRef = useRef<Canvas | null>(null);
  const backdropRef = useRef<Rect | null>(null);

  useEffect(() => {
    const element = canvasElementRef.current;
    if (!element) return;
    const store = useConfiguratorStore;
    let disposed = false;

    // mm → px display scale; the print area is [0,widthMm]×[0,heightMm] in object space.
    const scale = Math.min(MAX_DISPLAY_WIDTH / widthMm, MAX_DISPLAY_HEIGHT / heightMm);

    const canvas = new Canvas(element, {
      width: widthMm * scale + VIEWPORT_PAD_PX * 2,
      height: heightMm * scale + VIEWPORT_PAD_PX * 2,
      preserveObjectStacking: true,
      selection: true,
    });
    // Scale for display + pad by screen px; object coordinates stay in print-area-relative mm.
    canvas.setViewportTransform([scale, 0, 0, scale, VIEWPORT_PAD_PX, VIEWPORT_PAD_PX]);

    // Scene scaffolding (Rule 1 — not design content): the stole backdrop + the dashed print-area
    // rect, both at the origin, non-interactive and excludeFromExport so they never enter usedColors
    // or toJSON(). Stroke widths/dashes are in mm (scaled by the viewport), divided by scale for a
    // constant on-screen thickness.
    const backdrop = new Rect({
      left: 0,
      top: 0,
      width: widthMm,
      height: heightMm,
      fill: backdropHex,
      selectable: false,
      evented: false,
      excludeFromExport: true,
      hoverCursor: "default",
    });
    const printArea = new Rect({
      left: 0,
      top: 0,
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
    const addScaffold = () => {
      canvas.add(backdrop, printArea);
      canvas.sendObjectToBack(printArea);
      canvas.sendObjectToBack(backdrop);
    };
    addScaffold();
    canvas.renderAll();
    fabricRef.current = canvas;
    backdropRef.current = backdrop;

    // Pinned design fonts must be registered before Arabic shapes correctly (§5.8-6 / ADR-001).
    void loadDesignFonts().then(() => {
      if (disposed) return;
      // Text measured before its pinned face was registered was measured against a substitute, so
      // its box is wrong until re-fitted (§5.8-6 — the shipped font binary *is* the metric).
      for (const object of canvas.getObjects()) {
        if (object instanceof Textbox) autoFitWidth(object);
      }
      canvas.requestRenderAll();
    });

    // The print-area bounds in object (mm) space — the same box the server checks (§5.4).
    const bounds: Bounds = { left: 0, top: 0, right: widthMm, bottom: heightMm };

    // canvas → store, debounced (§5.3). Actions read via getState() so they stay out of the effect
    // deps (they are stable); the effect re-runs only when the stole dimensions/colour change.
    let syncTimer: ReturnType<typeof setTimeout> | null = null;
    const scheduleSync = () => {
      if (syncTimer) clearTimeout(syncTimer);
      syncTimer = setTimeout(() => {
        // toObject (not toJSON) so the custom `clipArtId` reference is serialized for the server.
        store.getState().syncDesign(deriveUsedColors(canvas), canvas.toObject(CUSTOM_PROPS));
      }, SYNC_DEBOUNCE_MS);
    };

    // §5.8 (items 1–3): keep a text object inside Fabric's single-`fillText` fast path so the browser
    // shapes Arabic correctly. Never writes `styles`; forces charSpacing 0 + no justify for Arabic.
    const enforceArabic = (textbox: Textbox) => {
      const arabic = isArabic(textbox.text ?? "");
      textbox.set("direction", arabic ? "rtl" : "ltr");
      if (arabic) {
        if (textbox.charSpacing !== 0) textbox.set("charSpacing", 0);
        if (textbox.textAlign === "justify") textbox.set("textAlign", "right");
      }
    };

    // Shrink a text box to the width its content actually needs (clamped to the platen). Fabric's
    // Textbox holds a *fixed* width and wraps into it, so a box created at some arbitrary fraction of
    // the platen leaves a short word sitting in a huge selection rectangle — the reported clunkiness.
    // Measured per line through the shaper seam for Arabic (Fabric's bbox over-measures ligatures,
    // §5.8-5 — `measureWidth`'s own contract names auto-fit as a caller) and from Fabric's own line
    // widths otherwise. A no-op once the user has set a width by hand.
    // An auto-fit box never soft-wraps — it grows instead — so Fabric's wrap pass is bypassed. That
    // pass measures **per character**, which is exactly the measurement ADR-001 records as wrong for
    // Arabic (isolated glyphs do not ligate, so the sum runs ~9 % over what the browser draws). It
    // also computes `dynamicMinWidth`, which `initDimensions` uses to force the box back up to that
    // over-measure — so bypassing it is what makes a shaped-width box hold. Explicit newlines still
    // split, because those come from `super._splitTextIntoLines` before this runs.
    const setSoftWrap = (textbox: Textbox, enabled: boolean) => {
      const box = textbox as unknown as {
        _wrapText?: (lines: string[], desiredWidth: number) => string[][];
        graphemeSplit(value: string): string[];
      };
      if (enabled) delete box._wrapText;
      else box._wrapText = (lines) => lines.map((line) => box.graphemeSplit(line));
    };

    // Whether shrinking the box below Fabric's own line width would misplace the text. Fabric's
    // `_getLineLeftOffset` positions a line by `this.width - getLineWidth(i)`, so when those two
    // disagree the offset is only harmless where it collapses to zero — which it does for
    // rtl + right (and for ltr, where the two measures agree anyway because Latin does not ligate).
    // rtl + left/center would shift the text out of its own box, so those keep Fabric's measure.
    const canHugShapedInk = (textbox: Textbox) =>
      textbox.direction !== "rtl" || textbox.textAlign === "right";

    const autoFitWidth = (textbox: Textbox) => {
      if ((textbox as { autoFitWidth?: unknown }).autoFitWidth === false) return;
      const maxLocal = widthMm / (textbox.scaleX || 1);

      // The width the browser actually paints. Fabric renders an unstyled, charSpacing-0 line in one
      // `fillText` (its `shortCut` path — the ADR-001 fast path we deliberately keep text in), so the
      // rendered width is this whole-string measure, **not** the per-character sum the box was being
      // sized from. Sizing from the sum is what left Arabic sitting in a box several percent too
      // wide while Latin looked perfect.
      const font = { family: textbox.fontFamily || "sans-serif", sizePx: textbox.fontSize ?? 0 };
      const shaped = Math.max(
        ...(textbox.text ?? "").split("\n").map((line) => shaper.measureWidth(line, font)),
      );
      if (shaped > 0 && shaped + CARET_SLACK_MM <= maxLocal && canHugShapedInk(textbox)) {
        setSoftWrap(textbox, false);
        textbox.set("width", Math.max(shaped + CARET_SLACK_MM, MIN_TEXT_BOX_MM));
        textbox.initDimensions();
        textbox.setCoords();
        return;
      }

      // Fallback: text too long for the platen (so it must wrap), or an alignment where shrinking
      // would misplace it. Fabric wraps and measures on its own terms.
      setSoftWrap(textbox, true);

      // Here the box must accommodate Fabric's wrapping, so it is measured on Fabric's terms.
      // Measured at full platen width first so nothing soft-wraps: the resulting `textLines` are
      // then the logical lines, which avoids the circular "measure the already-wrapped lines" that
      // could never grow past its own box.
      const previous = textbox.width ?? 0;
      textbox.set("width", maxLocal);
      textbox.initDimensions();
      const lines = textbox.textLines ?? [];
      const natural = lines.length
        ? Math.max(...lines.map((_, index) => textbox.getLineWidth(index)))
        : 0;
      if (!Number.isFinite(natural) || natural <= 0) {
        textbox.set("width", previous || MIN_TEXT_BOX_MM);
        textbox.initDimensions();
        return;
      }
      // A hair of slack so the caret and the last glyph are never clipped by the box edge.
      const fitted = Math.min(Math.max(natural + CARET_SLACK_MM, MIN_TEXT_BOX_MM), maxLocal);
      textbox.set("width", fitted);
      textbox.initDimensions();
      textbox.setCoords();
    };

    // The `ClipArt` row a clip-art object references, or null for text/other/no selection. Read from
    // the live object's custom `clipArtId` prop (a positive integer); the picker's recolour reads it.
    const readClipArtId = (object: FabricObject | null): number | null => {
      const value = (object as { clipArtId?: unknown } | null)?.clipArtId;
      return typeof value === "number" && Number.isInteger(value) && value > 0 ? value : null;
    };

    const pushActiveText = () => {
      const active = canvas.getActiveObject();
      if (active instanceof Textbox) {
        store.getState().setActiveText({
          id: readObjectId(active),
          text: active.text ?? "",
          fontFamily: active.fontFamily ?? "",
          fontSize: active.fontSize ?? 0,
          fill: typeof active.fill === "string" ? active.fill : "",
          charSpacing: active.charSpacing ?? 0,
          textAlign: active.textAlign ?? "left",
          stroke: typeof active.stroke === "string" ? active.stroke : "",
          strokeWidth: active.strokeWidth ?? 0,
          angle: active.angle ?? 0,
        });
        store.getState().setActiveClipArt(null);
      } else {
        store.getState().setActiveText(null);
        store.getState().setActiveClipArt(readClipArtId(active ?? null));
      }
      store.getState().setActiveObjectId(readObjectId(active));
    };

    // The object's axis-aligned box in mm (Fabric's default top-left origin). For Arabic text, width
    // comes from the T7 shaper's whole-string native measure — Fabric's bbox over-measures ligatures
    // (§5.8-5).
    //
    // `getScaledWidth()`/`getScaledHeight()` are the object's **unrotated** scaled size — Fabric's
    // `_getTransformedDimensions()` applies scale/skew/strokeWidth but never `angle` — so the local
    // box is turned about the object's `left`/`top` pivot before it is measured. Without that a
    // rotated object reports the same extent at every angle, and since stole prints are usually
    // rotated (side prints) the clamp would fight the drag and still let real ink off the platen.
    // `rotatedBounds` mirrors `render/scene._placement`, so the editor and the server agree.
    const boxOf = (object: FabricObject): Box => {
      const height = object.getScaledHeight();
      let width = object.getScaledWidth();
      if (object instanceof Textbox && isArabic(object.text ?? "")) {
        const measured = shaper.measureWidth(object.text ?? "", {
          family: object.fontFamily || "sans-serif",
          sizePx: (object.fontSize ?? 0) * (object.scaleY ?? 1),
        });
        if (measured > 0) width = measured;
      }
      return rotatedBounds(
        { left: object.left ?? 0, top: object.top ?? 0, width, height },
        object.angle ?? 0,
      );
    };

    // Snap an object back inside the print area (§5.4). Returns whether it had to move.
    const constrain = (object: FabricObject): boolean => {
      const { dx, dy } = clampDelta(boxOf(object), bounds);
      if (dx === 0 && dy === 0) return false;
      object.set({ left: (object.left ?? 0) + dx, top: (object.top ?? 0) + dy });
      object.setCoords();
      return true;
    };

    let flashTimer: ReturnType<typeof setTimeout> | null = null;
    const flashWarning = () => {
      printArea.set("stroke", WARNING_STROKE);
      canvas.requestRenderAll();
      if (flashTimer) clearTimeout(flashTimer);
      flashTimer = setTimeout(() => {
        printArea.set("stroke", PRINT_GUIDE_STROKE);
        canvas.requestRenderAll();
      }, WARNING_FLASH_MS);
    };

    // Fabric reports the handle that produced a modification as `action`; `resizing` is the ml/mr
    // width drag (`changeWidth`), which is the user saying "this is the width I want" — so auto-fit
    // stands down for that object from then on.
    const onModified = (event: { target?: FabricObject; action?: string }) => {
      if (event.target) {
        if (event.target instanceof Textbox) {
          if (event.action === "resizing") {
            (event.target as { autoFitWidth?: boolean }).autoFitWidth = false;
          }
          enforceArabic(event.target);
          autoFitWidth(event.target);
        }
        if (constrain(event.target)) flashWarning();
        canvas.requestRenderAll();
      }
      pushActiveText();
      scheduleSync();
    };
    const onMoving = (event: { target?: FabricObject }) => {
      if (event.target) constrain(event.target);
    };
    const onTextChanged = (event: { target?: FabricObject }) => {
      if (event.target instanceof Textbox) {
        enforceArabic(event.target);
        autoFitWidth(event.target);
        constrain(event.target);
      }
      pushActiveText();
      scheduleSync();
    };

    canvas.on("object:added", scheduleSync);
    canvas.on("object:removed", scheduleSync);
    canvas.on("object:modified", onModified);
    canvas.on("object:moving", onMoving);
    canvas.on("object:scaling", onMoving);
    canvas.on("text:changed", onTextChanged);
    canvas.on("selection:created", pushActiveText);
    canvas.on("selection:updated", pushActiveText);
    canvas.on("selection:cleared", pushActiveText);

    // The imperative bridge the toolbar drives (Rule 6 — user actions, not reactive sync).
    const controller: CanvasController = {
      addText: ({ fontFamily, fill, text }) => {
        const textbox = new Textbox(text, {
          left: widthMm * 0.1,
          top: heightMm * 0.4,
          // Provisional only: `autoFitWidth` below sizes the box to the placeholder before the
          // object is ever drawn, so it never reserves a fixed slab of the platen.
          width: MIN_TEXT_BOX_MM,
          // New text is created at the angle the tool remembers, so a side print does not have to be
          // rotated by hand after every insert.
          angle: store.getState().textAngle,
          direction: "rtl",
          textAlign: "right",
          fontFamily,
          fill,
          fontSize: DEFAULT_FONT_SIZE_MM,
          // Unstroked to start: the §5.7 stroke is opt-in, and on vinyl it costs a second colour and
          // a press pass, so it is never applied on the customer's behalf. `strokeUniform` is left at
          // Fabric's default (false) so the stroke scales with the object — the behaviour the
          // server's `render/stroke` dilation reproduces, which is what keeps the two tiers in step.
          stroke: "",
          strokeWidth: 0,
          editable: true,
          splitByGrapheme: true,
        });
        (textbox as { id?: string }).id = crypto.randomUUID();
        (textbox as { autoFitWidth?: boolean }).autoFitWidth = true;
        textbox.setControlsVisibility(DISTORTING_CONTROLS);
        canvas.add(textbox);
        // Size the box to the placeholder before it is shown, so it never appears as an oversized
        // empty rectangle, and re-centre on the fitted width rather than the starting guess.
        enforceArabic(textbox);
        autoFitWidth(textbox);
        textbox.set("left", Math.max(0, (widthMm - textbox.getScaledWidth()) / 2));
        textbox.setCoords();
        if (constrain(textbox)) flashWarning();
        canvas.setActiveObject(textbox);
        textbox.enterEditing();
        // Placeholder selected, so the first keystroke replaces it instead of appending to it.
        textbox.selectAll();
        canvas.requestRenderAll();
        pushActiveText();
        scheduleSync();
      },
      updateActiveText: (props) => {
        const active = canvas.getActiveObject();
        if (!(active instanceof Textbox)) return;
        active.set(props);
        enforceArabic(active);
        constrain(active);
        canvas.requestRenderAll();
        pushActiveText();
        scheduleSync();
      },
      addClipArt: ({ clipArtId, svgPath, fill }) => {
        // The row geometry is mm with its bbox top-left at (0,0); strokeWidth 0 keeps the object's
        // left/top equal to that bbox top-left, so client placement matches the server's
        // translate(left, top)·rotate·scale over the same geometry (Rule 1/3 parity with T4).
        const path = new Path(svgPath, { strokeWidth: 0, fill });
        (path as { clipArtId?: number }).clipArtId = clipArtId;
        (path as { id?: string }).id = crypto.randomUUID();
        path.setControlsVisibility(DISTORTING_CONTROLS);
        // Centre the mark in the print area (clamped ≥ 0 for a mark larger than the platen — constrain
        // then snaps it fully inside and flashes the warning, exactly like a dragged-out object).
        path.set({
          left: Math.max(0, (widthMm - (path.width ?? 0)) / 2),
          top: Math.max(0, (heightMm - (path.height ?? 0)) / 2),
        });
        path.setCoords();
        canvas.add(path);
        canvas.setActiveObject(path);
        if (constrain(path)) flashWarning();
        canvas.requestRenderAll();
        pushActiveText();
        scheduleSync();
      },
      recolourActive: (fill) => {
        const active = canvas.getActiveObject();
        if (!active || (active as { excludeFromExport?: boolean }).excludeFromExport) return;
        active.set("fill", fill);
        canvas.requestRenderAll();
        pushActiveText();
        scheduleSync();
      },
      rotateActive: (angle) => {
        const active = canvas.getActiveObject();
        if (!active || (active as { excludeFromExport?: boolean }).excludeFromExport) return;
        active.set("angle", angle);
        active.setCoords();
        // A turn moves the object's real extent (see `rotatedBounds`), so it can push ink off the
        // platen exactly like a drag can — re-clamp and warn on the same terms (§5.4).
        if (constrain(active)) flashWarning();
        canvas.requestRenderAll();
        pushActiveText();
        scheduleSync();
      },
      deleteActive: () => {
        const active = canvas.getActiveObject();
        if (!active || (active as { excludeFromExport?: boolean }).excludeFromExport) return;
        canvas.remove(active);
        canvas.discardActiveObject();
        canvas.requestRenderAll();
        pushActiveText();
        scheduleSync();
      },
      toThumbnailDataUrl: () => {
        try {
          return canvas.toDataURL({ format: "png", multiplier: 0.5 });
        } catch {
          return null;
        }
      },
    };
    controllerRef.current = controller;

    // Report the selection state of this (still empty) canvas, so a remount cannot leave the toolbar
    // pointing at an object that belonged to the previous one. Canvas → store, as always.
    pushActiveText();

    // Resume (§5.3): a saved design's canvas_json holds only design objects (scaffold is excluded),
    // so load them, then re-seat the scaffold at the back and re-sync. This is also the path a stole
    // change takes — the cleanup below stages the live objects, so the design survives the remount.
    const pending = store.getState().consumePendingResume();
    // Held so the cleanup can tell a load that never finished from one that did, and hand the
    // payload back untouched in the first case.
    let loadInFlight: Promise<unknown> | null = null;
    // Distinct from `loadInFlight !== null`: the promise handle stays around after it settles, but
    // once the objects are in the canvas the canvas — not the payload — is the source of truth again.
    let loaded = false;
    // Fabric's own cancellation path. `enlivenObjects` subscribes to this signal and *rejects* on
    // abort, so the internal `.then` — the one that calls `clear()` → `clearContext` — never runs.
    // That is what makes it safe to dispose immediately in the cleanup below, which in turn is what
    // the *next* mount needs: `createLowerCanvas` refuses an element that still carries the
    // `data-fabric` attribute, and only `dispose()` removes it. Deferring dispose until the load
    // settled fixed the first crash and caused the second ("already been initialized"), because
    // React's dev double-invoke re-runs the effect on the same element straight after the cleanup.
    const loadAbort = new AbortController();
    if (pending) {
      loadInFlight = canvas
        .loadFromJSON(pending, undefined, { signal: loadAbort.signal })
        .then(() => {
          // Set before the disposed check: `loadFromJSON` resolves *after* clear() + add(), so by here
          // the objects really are in the canvas even if this component is on its way out.
          loaded = true;
          if (disposed) return;
          addScaffold();
          // Controls are runtime state, not serialized data, so re-apply the distortion lock; and
          // re-clamp, because a different stole's platen may be smaller than the one the design was
          // built on. Snapping here keeps "impossible to submit out of bounds" true across the switch.
          let moved = false;
          for (const object of canvas.getObjects()) {
            if ((object as { excludeFromExport?: boolean }).excludeFromExport) continue;
            object.setControlsVisibility(DISTORTING_CONTROLS);
            // The soft-wrap bypass is a function on the instance, so it cannot be serialized — a
            // resumed box would re-wrap on its stored (shaped) width until it was next edited.
            // Re-fitting reinstalls it and restores the box the design was saved with.
            if (object instanceof Textbox) autoFitWidth(object);
            if (constrain(object)) moved = true;
          }
          if (moved) flashWarning();
          canvas.requestRenderAll();
          scheduleSync();
        });
      // A failed *or aborted* resume must not take the editor down with it: an abort rejects this
      // promise by design, so swallowing it here is the normal path, not just the error path.
      void loadInFlight.catch(() => undefined);
    }

    return () => {
      disposed = true;
      // Cancel any in-flight enliven before anything else touches the canvas: `loadFromJSON`
      // resolves `enlivenObjects` and *then* calls `clear()` → `clearContext(this.contextContainer)`,
      // so a load still running when this canvas is disposed would render into a deleted context
      // ("Cannot read properties of undefined (reading 'clearRect')"). Aborting rejects that promise
      // instead, so the trailing `clear()` never happens.
      loadAbort.abort();
      if (syncTimer) clearTimeout(syncTimer);
      if (flashTimer) clearTimeout(flashTimer);
      if (controllerRef.current === controller) controllerRef.current = null;
      // Hand the design forward before the canvas goes away. A stole change remounts this component
      // (ConfiguratorCanvas keys it on the stole id), and without this the customer's work was
      // silently destroyed by a colour click. Staged live rather than reusing the debounced
      // `canvasJson`, so the last few hundred ms of typing are not lost either. Writing to the store
      // on the way out is the same canvas → store direction as the normal sync (Rule 6).
      //
      // If a resume never finished, the canvas holds nothing yet — staging it would serialise an
      // empty design over the payload we were still loading and lose it. Hand the payload back
      // instead, so the next mount picks up exactly what this one failed to finish.
      if (loadInFlight && !loaded) {
        store.getState().stageDesignForRemount(pending);
      } else {
        const design = canvas.toObject(CUSTOM_PROPS) as { objects?: unknown[] };
        if (design.objects?.length) store.getState().stageDesignForRemount(design);
      }
      fabricRef.current = null;
      backdropRef.current = null;
      // Dispose **synchronously**: `createLowerCanvas` refuses an element that still carries the
      // `data-fabric` attribute, and only `dispose()` removes it. Deferring this until the load
      // settled is what caused "Trying to initialize a canvas that has already been initialized" —
      // React's dev double-invoke re-runs the effect on the same element straight after the cleanup.
      canvas.dispose();
    };
    // `backdropHex` is deliberately **not** a dependency: it is read for the initial fill and then
    // maintained by the effect below. Rebuilding the whole canvas for a swatch change is what made a
    // stole-colour click tear down and reload the design (two disposal races, and a serialise/reload
    // round-trip on every click). The platen dimensions genuinely do require a rebuild, so they stay.
  }, [widthMm, heightMm, controllerRef]);

  // Recolour the stole backdrop in place (SPEC §5.1 — the swatch is data-driven, from the row's own
  // `hex`). **A considered exception to Hard Rule 6**, taken with the product owner 2026-08-27.
  //
  // Rule 6's subject is design geometry and configuration: Fabric owns the geometry, Zustand owns the
  // config, and the sync runs canvas → store so a store→Fabric effect cannot start a render loop.
  // The backdrop is neither. It is scene scaffolding — `excludeFromExport: true`, so it never enters
  // `toObject()`, `deriveUsedColors`, the quote or any production artefact (Rule 1) — and its colour
  // arrives as a *prop from TanStack server data*, not from the store, so there is no store→Fabric
  // path here and nothing this writes can ever be read back into the store.
  //
  // It stays a Fabric object rather than a CSS background because `toThumbnailDataUrl` renders the
  // canvas, and the saved thumbnail has to show the stole the design sits on.
  useEffect(() => {
    const canvas = fabricRef.current;
    const backdrop = backdropRef.current;
    if (!canvas || !backdrop) return;
    backdrop.set("fill", backdropHex);
    canvas.requestRenderAll();
  }, [backdropHex]);

  // The canvas element is not mirrored under RTL — canvas geometry never flips (§12); only the
  // toolbar mirrors. The wrapper uses logical centring only.
  return (
    <div className="flex justify-center">
      <canvas ref={canvasElementRef} aria-label={label} />
    </div>
  );
}
