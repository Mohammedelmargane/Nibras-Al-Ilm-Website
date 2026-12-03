"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import {
  Canvas,
  FabricImage,
  Group,
  Path,
  Rect,
  Textbox,
  cache,
  classRegistry,
  loadSVGFromURL,
  type FabricObject,
} from "fabric";

import { getAsset } from "../../lib/api/assets";
import { fontsQuery } from "../../lib/api/queries";
import {
  imageAssetIds,
  withImageSources,
  type CanvasDocument,
} from "../../lib/canvas/image-sources";
import { deriveUsedColors } from "../../lib/canvas/used-colors";
import {
  PERSONALIZATION_FIELD_KEY,
  deriveFieldKeys,
  isFieldKey,
  personalizationField,
} from "../../lib/canvas/fields";
import { BADGE_FONT_PX, badgeLayout } from "../../lib/canvas/field-badge";
import { clampDelta, rotatedBounds, rotatedBoundsAbout, type Box } from "../../lib/canvas/bounds";
import { arcPathD, curvedInkBox, isCurved, type PlacedGrapheme } from "../../lib/canvas/curve";
import {
  canvasSize,
  defaultTextAngle,
  nearestPanel,
  panelBounds,
  panelLayout,
  panelWraps,
  sameLayout,
  type Panel,
  type StyleLayout,
} from "../../lib/canvas/panels";
import {
  FABRIC_CONTACT_OPACITY,
  FOLD_OVERLAY_OPACITY,
  STOLE_FOLD_OVERLAY_SRC,
  STOLE_SILHOUETTE_SRC,
  fitToPanel,
} from "../../lib/canvas/stole-preview";
import {
  fitCanvas,
  fitTransform,
  gestureTransform,
  isFitted,
  touchSpan,
  type Gesture,
  type ScreenPoint,
  type ViewportTransform,
} from "../../lib/canvas/viewport";
import { createDesignHistory } from "../../lib/canvas/history";
import { addMissing, restackScene } from "../../lib/canvas/scene-stack";
import { migrateDesign, type DesignObject } from "../../lib/canvas/style-switch";
import {
  CARET_SLACK_MM,
  MIN_TEXT_BOX_MM,
  crossAxisBand,
  fitBoxWidth,
  platenRunLength,
  type CrossAxisBand,
} from "../../lib/canvas/text-fit";
import { createShapedTextbox, invalidateShapedRuns } from "../../lib/canvas/shaped-textbox";
import type { CanvasController } from "../../lib/canvas/controller";
import { isArabic, measureRunMetrics } from "../../lib/arabic";
import { designFontAssets, designFontsReady } from "../../lib/fonts/design-fonts";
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
// §5.4: **1 canvas unit = 1 mm**, and the stole's print areas are laid out in that space by
// `lib/canvas/panels` — one per panel, side by side, the first at the origin. That is the exact
// layout the T5 server validator bounds-checks against, so `canvas.toJSON()` coordinates need no
// offset and an object's panel is decided by where it sits. The viewport is scaled for display and
// given a small screen-px padding (so the dashed border is visible) via `setViewportTransform`,
// which does not move object coordinates. §5.8: text objects are uniformly styled (we never write `styles`) and, when Arabic,
// forced into Fabric's `fillText` fast path (charSpacing 0, no justify, direction rtl); text uses
// Fabric's default top-left origin so its serialized `left/top` match the validator's origin.

// The §5.8-5 measurement fix (ADR-001): a `Textbox` that measures Arabic as a whole shaped run
// instead of summing isolated per-character widths. Everything downstream of that sum — where a
// line wraps, how wide the box is, where the caret sits — was off by the ligature margin until this
// existed. See `lib/canvas/shaped-textbox.ts` for why the override lives at `_measureLine`.
//
// Built here rather than exported pre-bound because the factory module must stay importable under
// vitest's node environment, and `fabric`'s package exports map the `node` condition to `null`.
// This module is browser-only already (ConfiguratorCanvas imports it `dynamic(…, { ssr: false })`).
const ShapedTextbox = createShapedTextbox(Textbox);
// Enliven resumed designs as `ShapedTextbox` too. `loadFromJSON` looks the class up by the
// serialized `type`, and the subclass inherits Fabric's static `type = "Textbox"` — so this
// *replaces* the registration under the same key and the payload format does not change (the
// server validator keeps seeing `"Textbox"`). Without it, a saved design would reload as a plain
// `Textbox` and silently go back to wrapping on the inflated per-character measure.
classRegistry.setClass(ShapedTextbox);

type StoleCanvasProps = {
  // How this stole is cut: its print areas and how text behaves on each (`lib/canvas/panels`).
  // Every dimension the canvas uses comes from here — nothing about a platen is known locally.
  style: StyleLayout;
  // The selected colour's own `stole_base.hex` — the §5.6 silhouette's tint (Rule 4).
  stoleHex: string;
  label: string;
};

// Display ceilings, not display sizes. What the canvas is actually given is the **measured** width
// of its frame (§14 — the old fixed 360 produced a 384 px element inside a 328 px content box on a
// 360 px phone, so the page scrolled sideways) and a height that leaves the rest of the viewport
// for the bottom sheet. Beyond these there is nothing to gain: a stole rendered larger than this on
// a desktop is just a bigger picture of the same platen.
const MAX_DISPLAY_WIDTH = 360;
const MAX_DISPLAY_HEIGHT = 640;
// The share of the window the canvas may claim in height, so the §14 bottom sheet always has room
// beneath it and the customer can see the design and the control they are dragging at once.
const DISPLAY_HEIGHT_FRACTION = 0.6;
// Below this the canvas stops shrinking and starts scrolling with the page — a landscape phone has
// almost no vertical room, and a 100 px stole is not something anyone can design on.
const MIN_DISPLAY_HEIGHT = 260;
// Screen-px padding around the print area so the dashed border is fully visible (viewport-only —
// does not affect object coordinates).
const VIEWPORT_PAD_PX = 12;
// The §5.4 print-area guides, in **screen** px: divided by the live zoom when they are stroked, so
// the dashed platen border stays the same thickness however far the customer has pinched in.
const GUIDE_STROKE_PX = 1.5;
const GUIDE_DASH_PX = 8;
const GUIDE_GAP_PX = 6;
// Selection handles, in screen px (§14 — "larger hit targets"). Fabric already swaps in a bigger
// touch target than it draws; both go up here, because a rotate handle on a 10 mm run is a 13 px
// speck at the fit scale and a fingertip covers about 45 px.
const TOUCH_CORNER_SIZE = 36;
const TOUCH_CORNER_DRAW_SIZE = 18;
// How far outside an object a touch still counts as hitting it.
const TOUCH_FIND_TOLERANCE = 6;
const SYNC_DEBOUNCE_MS = 300;
// Default height (mm) of a new text object. Sized for the 250 mm-wide platen the seeded stoles use:
// 30 mm read as small once the T2 bounds stopped over-estimating, so a new object now starts at a
// size that looks like stole lettering rather than a caption. The user can still scale it freely.
const DEFAULT_FONT_SIZE_MM = 50;
const PRINT_GUIDE_STROKE = "#64748b";
// The §7 personalisation-field badge: a dashed frame and a key chip drawn over a marked text object
// (phase-6 T10). Editor chrome — nothing a shop would ever want to configure, which is why these are
// constants and not `Setting` rows (Rule 4). The hue is deliberately not one the print guides or the
// §5.4 warning flash use, so "this box is filled in per graduate" cannot be read as "this box is out
// of bounds".
const FIELD_BADGE_FILL = "#4f46e5";
const FIELD_BADGE_LABEL = "#ffffff";
const FIELD_BADGE_DASH = [4, 3];
// The custom Fabric property carrying a clip-art object's `ClipArt` row reference (phase-5 Q3).
// `canvas.toJSON()` drops unknown props, so the sync serialises with `toObject([CLIP_ART_ID_KEY])`
// to carry it to the server, where the validator/renderer re-resolve the geometry from the row.
const CLIP_ART_ID_KEY = "clipArtId";
// Custom Fabric prop: whether a text box still hugs its content. A new box does; dragging the ml/mr
// (width) handle is the deliberate "I want this width" gesture and turns it off for good. Serialized
// alongside `clipArtId` so the flag survives a save/resume and a stole change.
const AUTO_FIT_KEY = "autoFitWidth";
// Custom Fabric prop: which panel role this object was placed on (`lib/canvas/panels`). An
// **editor hint, never a source of truth** — the server derives an object's panel from its measured
// ink and would be wrong to trust a client-supplied label (Rule 3). It exists so a style switch can
// match LEFT to LEFT without re-deriving geometry, and so that match survives a save and resume.
// A design saved before this prop existed simply has none, and the switch falls back to geometry.
const PANEL_ROLE_KEY = "panelRole";
// Custom Fabric prop: the §5.7 curve, a signed percentage (0 = straight). **This, and not the arc,
// is the design datum** — Fabric also serializes the `Path` it draws the letters along, and the
// server ignores it and re-derives the arc from this number plus the box width
// (`lib/canvas/curve`, `app/services/render/curve`). Same shape as `clipArtId`: the canvas carries
// a parameter, never geometry, so a customer cannot inject path data into a print file (Rule 3).
const CURVATURE_KEY = "curvature";
// Custom Fabric prop: the `UploadedAsset` an image object draws (§5.7, phase-5 T10). **This, and
// not `src`, is the design datum** — Fabric also serializes the URL it fetched the bitmap from, and
// both server tiers ignore it, resolving the row by this id and reading the pixels back through the
// row's storage key. Same shape as `clipArtId`: the canvas carries a reference, never content, so a
// customer cannot point a print file at an address of their choosing (Rule 3).
const ASSET_ID_KEY = "assetId";
// The custom props `toObject()` must carry — Fabric drops anything it does not know about.
//
// `PERSONALIZATION_FIELD_KEY` (§7, phase-6 Q1) rides here for the same reason as the rest, and its
// presence in this one list is what makes a marked field survive **every** path a design takes: the
// snapshot below is serialized once and handed to the store's quote payload, to the §5.3 history
// stack and — through `DesignActions` — to the save. Undo, resume, a style switch and the server's
// view of the master are all the same bytes. Leaving it out would lose the mark silently on the
// first undo, which is the failure mode this list exists to prevent.
const CUSTOM_PROPS = [
  CLIP_ART_ID_KEY,
  AUTO_FIT_KEY,
  PANEL_ROLE_KEY,
  CURVATURE_KEY,
  ASSET_ID_KEY,
  PERSONALIZATION_FIELD_KEY,
];
// The middle top/bottom handles are the only controls that distort: fabric@6.9.1 gives them
// `scalingYOrSkewingX` (vertical-only scale), while corners are `scalingEqually` (and
// `Canvas.uniformScaling` defaults to true) and a Textbox's ml/mr are overridden to `changeWidth`,
// which reflows rather than stretches. Hiding these two makes squashing text or a mark impossible
// while leaving "drag a corner to make it bigger" and "drag a side to set the width" intact.
const DISTORTING_CONTROLS = { mt: false, mb: false } as const;

// Everything an editable object's handles need, in one place so the four creation paths (new text,
// clip art, image, and a whole design arriving through `loadFromJSON`) cannot drift apart. The
// touch sizes are §14's "larger hit targets": Fabric's corner hit area is separate from the square
// it paints, so the handles can be reachable by thumb without becoming ornaments on a desktop.
function applyEditorControls(object: FabricObject): void {
  object.setControlsVisibility(DISTORTING_CONTROLS);
  object.cornerSize = TOUCH_CORNER_DRAW_SIZE;
  object.touchCornerSize = TOUCH_CORNER_SIZE;
}
// Transient stroke flashed on the print-area rect when an object is snapped back (§5.4).
const WARNING_STROKE = "#dc2626";
const WARNING_FLASH_MS = 600;

function readObjectId(object: FabricObject | undefined | null): string | null {
  const id = (object as { id?: unknown } | undefined | null)?.id;
  return typeof id === "string" ? id : null;
}

// Paint the §5.6 silhouette in the stole's colour, leaf by leaf.
//
// Recursive because the asset is arbitrary artwork: the placeholder is one shape, but a real
// silhouette may be a group of them, and setting `fill` on a `Group` does nothing — Fabric renders a
// group by rendering its children, each with its own fill. Whatever the shop supplies, every drawn
// part of it ends up the one colour the row carries (Rule 4).
function tintSilhouette(object: FabricObject, hex: string): void {
  if (object instanceof Group) {
    for (const child of object.getObjects()) tintSilhouette(child, hex);
    return;
  }
  object.set("fill", hex);
}

export default function StoleCanvas({ style, stoleHex, label }: StoleCanvasProps) {
  const t = useTranslations("Configurator");
  const canvasElementRef = useRef<HTMLCanvasElement | null>(null);
  // The box the page gives the canvas. Measured rather than assumed, so the element can never be
  // wider than the column it sits in (§14).
  const frameRef = useRef<HTMLDivElement | null>(null);
  const controllerRef = useCanvasController();
  const queryClient = useQueryClient();
  // Whether the customer has pinched away from the fit view — the only thing the reset control
  // needs to know. Written *from* the gesture handler, canvas → React, the same one-way direction
  // as every other sync in this component (Rule 6); nothing here is ever read back into Fabric.
  const [zoomed, setZoomed] = useState(false);
  // The imperative handle the reset button calls, set by the effect below alongside the controller.
  const resetViewRef = useRef<(() => void) | null>(null);
  // Re-measure every text object on the real design faces. Set by the build effect (it needs that
  // run's canvas, panels and fitters) and called by the font effect, which is the one that knows
  // when the faces have settled.
  const remeasureOnRealFacesRef = useRef<(() => void) | null>(null);
  // Handles the recolour effect below needs. Held in refs, not state: they are Fabric instances, and
  // putting a Fabric object in React state is exactly what Rule 6 forbids.
  //
  // Two of them because the stole's colour has two possible carriers and only ever one at a time:
  // the flat placeholder rects until the §5.6 assets decode, the silhouettes after. Whichever is
  // live is the one the effect tints.
  const fabricRef = useRef<Canvas | null>(null);
  const backdropsRef = useRef<Rect[]>([]);
  const silhouettesRef = useRef<Group[]>([]);
  // The colour the *next* thing to need one should use. The asset load below resolves long after the
  // effect that started it closed over `stoleHex`, and a customer can click a swatch in that window;
  // without this the silhouette would arrive tinted with the mount-time colour and stay wrong until
  // the next click.
  const stoleHexRef = useRef(stoleHex);

  useEffect(() => {
    const element = canvasElementRef.current;
    if (!element) return;
    const store = useConfiguratorStore;
    let disposed = false;

    // The stole's print areas in canvas mm — one per panel, laid out side by side (§5.4). The
    // *canvas* is what they span; a panel is what an object has to fit inside.
    const panels = panelLayout(style);
    const surface = canvasSize(panels);

    // The room the page has actually given the canvas, capped by the display ceilings (§14). Read
    // fresh on every re-fit, because a rotation changes both terms.
    const availableSpace = () => ({
      width: Math.min(MAX_DISPLAY_WIDTH, frameRef.current?.clientWidth || MAX_DISPLAY_WIDTH),
      height: Math.min(
        MAX_DISPLAY_HEIGHT,
        Math.max(MIN_DISPLAY_HEIGHT, window.innerHeight * DISPLAY_HEIGHT_FRACTION),
      ),
    });

    // mm → px display scale, over the whole surface so both panels are visible at once.
    let fit = fitCanvas(surface, availableSpace(), VIEWPORT_PAD_PX);
    // `scale` is the *fit* scale — the display scale at mount and the floor a pinch may not go
    // below. The live scale is `canvas.getZoom()`; the two are equal until the customer pinches.
    const scale = fit.scale;

    const canvas = new Canvas(element, {
      width: fit.width,
      height: fit.height,
      preserveObjectStacking: true,
      selection: true,
      // §14 larger hit targets. Fabric sizes the touch area of a control independently of the
      // square it draws, so the handles stay visually restrained while being reachable by thumb.
      targetFindTolerance: TOUCH_FIND_TOLERANCE,
    });
    // Scale for display + pad by screen px; object coordinates stay in print-area-relative mm.
    canvas.setViewportTransform(fitTransform(fit.scale, surface, fit, VIEWPORT_PAD_PX));

    // Scene scaffolding (Rule 1 — not design content): the §5.6 stole composite + a dashed
    // print-area rect **per panel**, non-interactive and excludeFromExport so they never enter
    // usedColors or toJSON(). Two hanging panels is what the customer is looking at, and each dashed
    // rect is a separate platen limit — not two halves of one. Stroke widths/dashes are in mm
    // (scaled by the viewport), divided by scale for a constant on-screen thickness.
    //
    // The flat fill §5.6 rules out, kept for the two moments the composite cannot cover: the frames
    // before the assets have decoded, and a shop that has dropped in a silhouette that will not
    // parse. It is removed the instant the real silhouette is in, and left in place if the load
    // fails — degrading to the old look rather than to an empty canvas.
    const backdrops = panels.map(
      (panel) =>
        new Rect({
          left: panel.left,
          top: panel.top,
          width: panel.width,
          height: panel.height,
          fill: stoleHex,
          selectable: false,
          evented: false,
          excludeFromExport: true,
          hoverCursor: "default",
        }),
    );
    const printAreas = panels.map(
      (panel) =>
        new Rect({
          left: panel.left,
          top: panel.top,
          width: panel.width,
          height: panel.height,
          fill: "transparent",
          stroke: PRINT_GUIDE_STROKE,
          strokeWidth: GUIDE_STROKE_PX / scale,
          strokeDashArray: [GUIDE_DASH_PX / scale, GUIDE_GAP_PX / scale],
          strokeUniform: true,
          selectable: false,
          evented: false,
          excludeFromExport: true,
        }),
    );

    // The guides are stroked in **mm** and the viewport scales them, so the divisor has to follow
    // the live zoom rather than the mount-time fit scale. Without this the dashed platen border
    // thickens as the customer pinches in — at 4× it is a 6 px band sitting over the ink it exists
    // to bound, which is the opposite of what zooming in is for.
    const restrokeGuides = () => {
      const zoom = canvas.getZoom();
      for (const rect of printAreas) {
        rect.set({
          strokeWidth: GUIDE_STROKE_PX / zoom,
          strokeDashArray: [GUIDE_DASH_PX / zoom, GUIDE_GAP_PX / zoom],
        });
      }
    };
    // The §5.6 composite, filled in asynchronously below. Held per layer because each one is
    // restacked to a different place, and mutable because `loadFromJSON` clears the canvas and the
    // same instances are re-seated behind the reloaded design.
    const preview: {
      silhouettes: Group[];
      folds: FabricImage[];
      contacts: FabricImage[];
    } = { silhouettes: [], folds: [], contacts: [] };
    const previewObjects = () => [...preview.silhouettes, ...preview.folds, ...preview.contacts];
    // Whether the flat placeholder rects are still part of the scene. Flipped once — the moment the
    // composite replaces them — and read by `addScaffold`, which runs again after every design load.
    let placeholderLive = true;

    // Z-order, stated rather than inherited from add order — the assets resolve at an arbitrary
    // moment, possibly after a design has already been loaded, so "whatever was added last is on
    // top" is not a usable rule here. Back to front: placeholder, silhouette, folds, print guide,
    // design, contact pass.
    //
    // The ordering itself, and the containment checks that make it safe against Fabric's
    // unconditional stacking calls, live in `lib/canvas/scene-stack` — see that module for what
    // those calls do to an object the canvas no longer holds, and what it cost (2026-08-29).
    //
    // Neither `sendObjectToBack` nor `bringObjectToFront` fires `object:added`, so the `object:added`
    // handler calling this cannot recurse.
    const restack = () => {
      restackScene(
        canvas,
        [placeholderLive ? backdrops : [], preview.silhouettes, preview.folds, printAreas],
        // Layer 3 (§5.6): the fabric-contact pass stays above every design object, including ones
        // added after the assets arrived.
        preview.contacts,
      );
    };
    // Re-seats the whole scene behind a design, and is called again after every `loadFromJSON` —
    // which `clear()`s the canvas — so it must add exactly what is currently *supposed* to be there,
    // and only what is not there already. Once the composite is live the placeholder rects are not:
    // re-adding them would put a hard rectangle back behind a shaped silhouette.
    const addScaffold = () => {
      addMissing(canvas, [
        ...(placeholderLive ? backdrops : []),
        ...previewObjects(),
        ...printAreas,
      ]);
      restack();
    };
    addScaffold();
    canvas.renderAll();
    fabricRef.current = canvas;
    backdropsRef.current = backdrops;

    // --- Undo / redo (§5.3) -----------------------------------------------------------------
    // A bounded stack of **serialised canvas states**, cap 30 — not mutation replay (§5.3, and see
    // `lib/canvas/history` for why replay is not available to this editor). It lives here, per
    // canvas instance, which is what makes a **style** change clear the history for free: that is
    // the change that remounts this component, and the stack goes with it (phase-5 Q13).
    //
    // Nothing about it is a store→Fabric path: the canvas captures its own snapshots and pushes
    // two booleans out (Rule 6, canvas → store, like `usedColors`).
    const history = createDesignHistory<unknown>();
    // Publish `canUndo`/`canRedo` so the toolbar can enable its buttons. Guarded on a real change
    // because zustand hands out a fresh object on every `set`, and this runs on every sync tick —
    // an unguarded push would re-render the toolbar 3× a second while the customer types.
    const pushHistoryFlags = () => {
      const next = history.flags();
      const current = store.getState().history;
      if (current.canUndo !== next.canUndo || current.canRedo !== next.canRedo) {
        store.getState().setHistory(next);
      }
    };
    // Seed the stack at the canvas as it opens, so the customer's *first* edit is undoable back to
    // an empty stole rather than being the floor. A resume/carry-across load re-seeds it below,
    // once the design is actually in.
    history.reset(canvas.toObject(CUSTOM_PROPS));
    pushHistoryFlags();

    // Tell the toolbar what angle a new object will actually get, so its rotation control is not
    // showing 0 while `addText` creates text at 90. `addText` always lands on the first panel, so
    // that panel's own default is the honest answer. Only while the customer has made no choice —
    // once they set an angle it is theirs, and a later style change must not quietly reset it.
    //
    // Canvas → store, the one direction Rule 6 allows: the canvas derives this from panel geometry
    // it owns and pushes it out. Nothing reads it back to set a Fabric property.
    if (store.getState().textAngle === null) {
      store.getState().setTextAngle(defaultTextAngle(panels[0]));
    }

    // --- The §5.6 three-layer stole composite ----------------------------------------------
    // §5.6 refuses a flat fill outright ("it looks synthetic and undersells the product"). Per
    // panel: a silhouette tinted from the row's own `hex` (Rule 4), the fold overlay multiplied over
    // it, and — above the design — a weaker second pass of the same overlay so the print reads as
    // sitting *on* cloth. Phase-5 Q10: the assets are generated placeholders and real artwork is a
    // shop deliverable; `public/stole/README.md` states what replacing them requires.
    //
    // **Every object built here is `excludeFromExport: true`** (Rule 1). The sync loop, the remount
    // staging (`canvas.toObject`) and `deriveUsedColors` all skip those, so no part of the preview
    // can reach `canvas.toJSON()`, the quote or a production artefact.
    //
    // Loaded async and merged into whatever the canvas holds by then, rather than blocking the
    // initial render: the editor has to be usable immediately (§14), and the flat rects above are
    // what the customer sees for the handful of frames this takes.
    const buildPreview = async () => {
      const [parsedSvgs, folds, contacts] = await Promise.all([
        Promise.all(panels.map(() => loadSVGFromURL(STOLE_SILHOUETTE_SRC))),
        Promise.all(panels.map(() => FabricImage.fromURL(STOLE_FOLD_OVERLAY_SRC))),
        Promise.all(panels.map(() => FabricImage.fromURL(STOLE_FOLD_OVERLAY_SRC))),
      ]);
      if (disposed) return;

      // Layer 1, one per panel. Always wrapped in a `Group`, even when the asset is a single shape:
      // it makes the placement one calculation instead of two cases, and the group's bounding box is
      // the artwork's true extent — which is what `fitToPanel` has to stretch onto the panel.
      const silhouettes = panels.map((panel, index) => {
        const parts = parsedSvgs[index].objects.filter(
          (object): object is FabricObject => object !== null,
        );
        if (parts.length === 0) throw new Error("stole silhouette parsed to no drawable objects");
        const silhouette = new Group(parts);
        silhouette.set({
          ...fitToPanel({ width: silhouette.width, height: silhouette.height }, panel),
          selectable: false,
          evented: false,
          excludeFromExport: true,
          hoverCursor: "default",
        });
        // The tint is the stole row's own `hex` (Rule 4) — the asset's committed fill is a
        // placeholder that is always overwritten, never a colour anyone sees. Read through the ref
        // because the customer may have clicked a different swatch while these assets were decoding.
        tintSilhouette(silhouette, stoleHexRef.current);
        return silhouette;
      });

      // Both overlay passes are clipped to the silhouette's own shape. Without it, `multiply` against
      // the transparent canvas outside the silhouette paints the overlay's bare grey — an artefact
      // the rectangular placeholder happens to hide and shaped artwork would not. Clipping is what
      // keeps Q10's "replacing the two files is the whole change" true for a real outline.
      //
      // Cloned from the placed silhouette (`absolutePositioned`, so the clip is read in canvas
      // coordinates) rather than re-parsed: the parsed elements have already been consumed as the
      // group's children and an object cannot be in two parents.
      const clips = await Promise.all(silhouettes.flatMap((s) => [s.clone(), s.clone()]));
      if (disposed) return;
      for (const clip of clips) clip.absolutePositioned = true;

      const placeOverlay = (image: FabricImage, panel: Panel, opacity: number, clip: Group) => {
        image.set({
          ...fitToPanel({ width: image.width, height: image.height }, panel),
          opacity,
          // §5.6 layer 2: one near-white asset multiplied over any stole colour. Multiply against
          // white is a no-op, so it darkens where a fold is and leaves the tint alone elsewhere —
          // which is what lets a single asset serve every colour, light and dark alike.
          globalCompositeOperation: "multiply",
          clipPath: clip,
          selectable: false,
          evented: false,
          excludeFromExport: true,
          hoverCursor: "default",
        });
      };
      panels.forEach((panel, index) => {
        placeOverlay(folds[index], panel, FOLD_OVERLAY_OPACITY, clips[index * 2]);
        placeOverlay(contacts[index], panel, FABRIC_CONTACT_OPACITY, clips[index * 2 + 1]);
      });

      preview.silhouettes = silhouettes;
      preview.folds = folds;
      preview.contacts = contacts;

      // Add only the preview objects — never the whole scaffold. A `loadFromJSON` may not have run
      // yet, in which case the print-area rects are still in the canvas and re-adding them would
      // leave two of each.
      canvas.add(...previewObjects());
      // The composite is in: the flat placeholder has done its job and would otherwise show through
      // a shaped silhouette's transparent corners as a hard rectangle (§5.6).
      placeholderLive = false;
      canvas.remove(...backdrops);
      backdropsRef.current = [];
      silhouettesRef.current = preview.silhouettes;
      restack();
      canvas.requestRenderAll();
    };
    // A failure here is not fatal: the flat rects stay, which is the pre-§5.6 look rather than a
    // blank canvas, and the customer can still design. Reported so a broken replacement asset is
    // diagnosable instead of silently degrading.
    void buildPreview().catch((error) => {
      if (!disposed) console.error("stole preview assets failed to load", error);
    });

    // Re-measure everything on the faces that have just arrived.
    //
    // The canvas is built and drawn synchronously above rather than waiting on the fonts, so the
    // editor appears immediately; anything measured in that window was measured against a
    // substitute face. Both measurement caches must therefore be dropped once the real faces land —
    // Fabric's per-character `charWidthsCache` and `ShapedTextbox`'s whole-run memo — or a stale
    // substitute metric outlives the font it came from and every later fit inherits it.
    //
    // Held in a ref because *which* faces to wait for is not known here: the shop's families come
    // from the API, and re-running this effect to learn them would rebuild the canvas (see the
    // dependency note below). The effect that owns the fonts calls this when they are settled.
    remeasureOnRealFacesRef.current = () => {
      if (disposed) return;
      cache.clearFontCache();
      invalidateShapedRuns();
      for (const object of canvas.getObjects()) {
        if (object instanceof Textbox) {
          // `initDimensions` re-runs `_clearCache()` + the wrap, so the object re-measures on the
          // real face; `autoFitWidth` then re-sizes the box around the corrected line width.
          object.initDimensions();
          autoFitWidth(object);
          constrain(object);
        }
      }
      canvas.requestRenderAll();
    };

    // The panel an object is on — the one it is already inside, else the nearest (`lib/canvas/
    // panels`). This is what the object is clamped into, what bounds its run length, and where its
    // text behaviour comes from, because a panel is one pressing: the server refuses anything not
    // wholly inside a *single* panel.
    const panelFor = (box: Box) => nearestPanel(box, panels);

    // A panel's logical alignment as the physical one Fabric takes. `start`/`end` resolve against
    // the run's direction, which is what keeps Arabic and Latin both landing where a reader expects
    // without the panel knowing which script it holds (Rule 5, §5.8).
    const physicalAlign = (align: Panel["defaultAlign"], direction: "rtl" | "ltr") => {
      if (align === "center") return "center";
      const atStart = align === "start";
      return (atStart ? direction === "rtl" : direction === "ltr") ? "right" : "left";
    };

    // Stamp a panel's text behaviour onto an object (§5.4, step 3). Called on insert, and again
    // whenever an object lands on a different panel, so a run dragged from a side strip to the back
    // yoke stops being a rotated single line and becomes centred, horizontal, wrapping text.
    //
    // `splitByGrapheme` is the wrap-granularity switch and it is what makes the back panel break at
    // **word boundaries**: with it off, Fabric (and `render/scene._wrap` server-side) tokenises on
    // spaces and measures each candidate line as a whole shaped run. A side panel keeps it on,
    // where it only ever matters for a single word longer than the whole platen.
    // `preserveAngle`: keep the rotation the object already carries instead of re-stamping it.
    // Used on the load path, where the angle is *design data* the payload brought with it — a
    // customer's saved rotation, or the angle a template was authored at. Re-stamping there threw
    // both away and replaced them with a toolbar preference.
    const applyPanelDefaults = (textbox: Textbox, panel: Panel, preserveAngle = false) => {
      const wraps = panelWraps(panel);
      (textbox as { panelRole?: string }).panelRole = panel.role;
      textbox.set({
        // A side print runs along the strip; the back yoke is ordinary horizontal text. The panel
        // decides, and the toolbar preference only overrides it once the customer has actually set
        // one — `textAngle` starts null for exactly that reason. A horizontal panel is not a
        // preference at all: text on the yoke is always upright.
        angle: panel.orientation === "HORIZONTAL"
          ? 0
          : preserveAngle
            ? textbox.angle
            : (store.getState().textAngle ?? defaultTextAngle(panel)),
        splitByGrapheme: !wraps,
      });
      const direction = isArabic(textbox.text ?? "") ? "rtl" : "ltr";
      textbox.set("textAlign", physicalAlign(panel.defaultAlign, direction));
    };

    // canvas → store, debounced (§5.3). Actions read via getState() so they stay out of the effect
    // deps (they are stable); the effect re-runs only when the stole dimensions/colour change.
    let syncTimer: ReturnType<typeof setTimeout> | null = null;
    const scheduleSync = () => {
      if (syncTimer) clearTimeout(syncTimer);
      syncTimer = setTimeout(() => {
        // toObject (not toJSON) so the custom `clipArtId` reference is serialized for the server.
        // Serialized **once** and handed to both consumers: the store's quote-feeding snapshot and
        // the §5.3 history. They want the same bytes on the same cadence, and this is the debounce
        // §5.3 asks undo to coalesce — a burst of typing is one entry, not one per keystroke.
        const snapshot = canvas.toObject(CUSTOM_PROPS);
        store.getState().syncDesign(deriveUsedColors(canvas), deriveFieldKeys(canvas), snapshot);
        // Swallowed when this sync is the tail of a restore, and when the design has not actually
        // changed (the §5.6 preview assets add themselves on their own schedule, and every add
        // syncs) — both live in `lib/canvas/history`.
        history.capture(snapshot);
        pushHistoryFlags();
      }, SYNC_DEBOUNCE_MS);
    };

    // §5.8 (items 1–3): keep a text object inside Fabric's single-`fillText` fast path so the browser
    // shapes Arabic correctly, and hold the constraints `ShapedTextbox` measures under. Never writes
    // `styles`. `charSpacing`, per-character styles and text-on-path all break shaping, so
    // `ShapedTextbox` refuses to shape when it sees one; this is what keeps it from ever seeing one.
    //
    // Direction and alignment are derived from the content, not chosen by the user: an Arabic string
    // is rtl and right-aligned, a Latin one ltr and left-aligned. That is also what makes a field
    // *switch* correctly — typing over Arabic with Latin flips both, and the `_clearCache()` inside
    // `initDimensions` (which `autoFitWidth` always calls next) drops `__lineWidths`/`__charBounds`
    // so the new script is re-measured rather than laid out on the old script's cached width.
    const enforceArabic = (textbox: Textbox) => {
      const arabic = isArabic(textbox.text ?? "");
      const direction = arabic ? "rtl" : "ltr";
      const flipped = textbox.direction !== direction;
      textbox.set("direction", direction);
      if (arabic && textbox.charSpacing !== 0) textbox.set("charSpacing", 0);
      // §5.8-4: curved text is Latin-only, and the constraint is enforced **on the canvas**, not
      // only in the tool — typing Arabic into a curved box straightens it. Without this the box
      // would keep a path Fabric measures grapheme by grapheme, which is precisely what drops
      // `ShapedTextbox` out of its shaped-run measurement and paints disconnected letterforms
      // (ADR-001). The server refuses the same combination outright (`design.arabic_curved`).
      if (arabic && curvatureOf(textbox) !== 0) {
        (textbox as { curvature?: number }).curvature = 0;
        applyCurve(textbox);
      }
      // Alignment is the **panel's** call, resolved against the run's own direction (Rule 5): a
      // side print sits at the start edge, the back yoke is centred. Re-applied on a script flip so
      // a box that was Latin-left does not keep a left alignment its new Arabic content did not ask
      // for, and always when `justify` appears — §5.8-3 forbids it on Arabic.
      if (flipped || textbox.textAlign === "justify") {
        textbox.set("textAlign", physicalAlign(panelFor(boxOf(textbox)).defaultAlign, direction));
      }
    };

    // The run length (mm) **this object's panel** offers it at its own angle — the box's ceiling.
    //
    // **Not the canvas width.** A side panel is a tall strip (250 x 1600 mm) and a side print is
    // text turned 90°, where the run has the panel's *1600 mm* to fill. Capping every box at the
    // panel width wrapped rotated text at 250 mm — six times too early. `platenRunLength` takes the
    // angle and returns the axis that actually bounds the run; the object's own cross-axis height is
    // fed in so a tall line of type is not promised length it would have to leave the panel to use.
    //
    // The panel matters now that they are not all the same size: a back panel offers 450 mm of
    // horizontal run where a side panel offers 1600 mm of vertical run.
    const runLengthFor = (textbox: Textbox) => {
      const panel = panelFor(boxOf(textbox));
      return (
        platenRunLength(panel.width, panel.height, textbox.angle ?? 0, inkHeight(textbox)) /
        (textbox.scaleX || 1)
      );
    };

    // Size a text box for its panel's **line policy** (§5.4, step 3).
    //
    // *Side panels and the American band* (`SINGLE_LINE_AUTOFIT`): wrapping is a failure, so the box
    // hugs the run's own width and the text stays on one line. Fabric's Textbox holds a fixed width
    // and wraps into it, so a box at some arbitrary fraction of the panel leaves a short word in a
    // huge selection rectangle; the line is measured with the box opened to the full run length so
    // nothing soft-wraps, making `textLines` the *logical* lines. `getLineWidth` is
    // `ShapedTextbox`'s, so for Arabic that is the whole-run advance the browser will paint.
    //
    // *The back panel* (`MULTI_LINE_WRAP`): wrapping is the point. The box is pinned to the panel's
    // full run so Fabric breaks the text where the ink actually runs out — and because
    // `splitByGrapheme` is off there, it breaks at **word boundaries** rather than mid-word.
    // Hugging it would defeat the wrap by shrinking the box to one line's width.
    //
    // A no-op once the user has set a width by hand (the ml/mr drag).
    const autoFitWidth = (textbox: Textbox) => {
      if ((textbox as { autoFitWidth?: unknown }).autoFitWidth === false) return;
      const maxLocal = runLengthFor(textbox);

      if (panelWraps(panelFor(boxOf(textbox)))) {
        textbox.set("width", Math.max(maxLocal, MIN_TEXT_BOX_MM));
        textbox.initDimensions();
        textbox.setCoords();
        applyCurve(textbox);
        return;
      }

      textbox.set("width", maxLocal);
      textbox.initDimensions();
      const lines = textbox.textLines ?? [];
      const lineWidth = lines.length
        ? Math.max(...lines.map((_, i) => textbox.getLineWidth(i)))
        : 0;

      textbox.set(
        "width",
        fitBoxWidth({
          lineWidth,
          maxWidth: maxLocal,
          minWidth: MIN_TEXT_BOX_MM,
          slack: CARET_SLACK_MM,
        }),
      );
      textbox.initDimensions();
      textbox.setCoords();
      // The arc's length *is* the box width (`lib/canvas/curve`), so a re-fit re-draws it.
      applyCurve(textbox);
    };

    // The `ClipArt` row a clip-art object references, or null for text/other/no selection. Read from
    // the live object's custom `clipArtId` prop (a positive integer); the picker's recolour reads it.
    const readClipArtId = (object: FabricObject | null): number | null => {
      const value = (object as { clipArtId?: unknown } | null)?.clipArtId;
      return typeof value === "number" && Number.isInteger(value) && value > 0 ? value : null;
    };

    // The selected image's asset reference and the size it is actually placed at, in mm. Read off
    // the live object (Rule 6 — the canvas owns geometry), so the DPI badge tracks a drag handle
    // rather than whatever the tool inserted with.
    const readActiveImage = (object: FabricObject | null) => {
      if (!(object instanceof FabricImage)) return null;
      const assetId = (object as { assetId?: unknown }).assetId;
      if (typeof assetId !== "string" || assetId === "") return null;
      return {
        assetId,
        placedWidthMm: object.getScaledWidth(),
        placedHeightMm: object.getScaledHeight(),
      };
    };

    const pushActiveText = () => {
      const active = canvas.getActiveObject();
      store.getState().setActiveImage(readActiveImage(active ?? null));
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
          curvature: curvatureOf(active),
          personalizationField: fieldKeyOf(active),
        });
        store.getState().setActiveClipArt(null);
      } else {
        store.getState().setActiveText(null);
        store.getState().setActiveClipArt(readClipArtId(active ?? null));
      }
      store.getState().setActiveObjectId(readObjectId(active));
    };

    // Where a line of this text really inks **across** its run, in the object's local units,
    // relative to its own `left`/`top` pivot (§5.4, phase-7 T1).
    //
    // Fabric derives a text box's height from `fontSize` alone (`fontSize * 1.13 * lineHeight`),
    // which is an em-box estimate, not a measurement. Arabic needs more room than Latin at the same
    // size: descenders drop further and tashkeel sit above the cap height, so ink escapes the box
    // Fabric reports — and since that box is what the §5.4 clamp checks, the clamp would happily
    // leave real ink off the platen. `fontBoundingBoxAscent/Descent` are the *face's* own maximum
    // extents, so the reserved band has room for marks the current string happens not to contain
    // yet.
    //
    // **This used to return a height, and that is what lost six graduates' stoles.** A height
    // implies the ink starts at the pivot, and the server's does not: the renderer puts the first
    // baseline at `fontSize * 1.13` and inks from `baseline - ascent` to `baseline + descent`
    // (`render/scene.py`), so the band is the same size and **offset** by `fontSize * 1.13 - ascent`
    // — +0.30 mm for the seeded Amiri at 50 mm, -8.65 mm for Cairo. On a side print that offset is
    // canvas *x*, and 0.30 mm of it was enough to put a graduate's deepest glyph off the platen,
    // where `panel_of` answered null and the renderer emitted no cut file. `crossAxisBand` is the
    // twin of `app/core/textfit.cross_axis_band`, so both tiers now reserve the same band.
    //
    // Floored by Fabric's own box height, never shrunk below it: for most Latin faces the font box
    // is the smaller of the two, and a smaller band would loosen a clamp that is supposed to make an
    // out-of-bounds design impossible to submit. The floor is added downward, where a text object's
    // unused room actually is.
    const inkBand = (textbox: Textbox): CrossAxisBand => {
      const metrics = measureRunMetrics(
        textbox.text ?? "",
        {
          family: textbox.fontFamily || "sans-serif",
          sizePx: textbox.fontSize ?? 0,
          weight: textbox.fontWeight,
          style: textbox.fontStyle,
        },
        textbox.direction === "rtl" ? "rtl" : "ltr",
      );
      const band = crossAxisBand({
        fontSizeMm: textbox.fontSize ?? 0,
        lineHeight: textbox.lineHeight ?? undefined,
        lineCount: Math.max(1, textbox.textLines?.length ?? 1),
        ascentMm: metrics.ascent,
        descentMm: metrics.descent,
      });
      return { top: band.top, bottom: Math.max(band.bottom, band.top + (textbox.height ?? 0)) };
    };

    // The band's own height — what `platenRunLength` charges the cross axis, and what a caller that
    // only needs a size (rather than a position) asks for.
    const inkHeight = (textbox: Textbox): number => {
      const band = inkBand(textbox);
      return (band.bottom - band.top) * Math.abs(textbox.scaleY || 1);
    };

    // The §7 field an object stands in for, or null for ordinary text (phase-6 Q1). Read through the
    // shared twin `lib/canvas/fields` — the same module `app/core/fabric.py` is pinned against — so
    // the editor cannot reach a different conclusion from the validator about what is a field.
    // A claim the key syntax refuses reads as *not a field* here: it is a design the server will
    // reject, and drawing a badge on it would tell the customer it is ready to personalise.
    const fieldKeyOf = (object: FabricObject): string | null => {
      const key = personalizationField(object as unknown as Record<string, unknown>);
      return key !== null && isFieldKey(key) ? key : null;
    };

    // A text object's `curvature` — the §5.7 curve as a signed percentage, 0 when straight.
    const curvatureOf = (object: FabricObject): number => {
      const value = (object as { curvature?: unknown }).curvature;
      return typeof value === "number" && Number.isFinite(value) ? value : 0;
    };

    // Rebuild (or clear) the arc Fabric draws a curved box's letters along (§5.7).
    //
    // **The arc's length is the box's width**, so this has to re-run whenever that width moves —
    // after every auto-fit, not just when the slider does. Set through `set()` rather than by
    // assignment because Fabric's setter is what calls `setPathInfo()`, which builds the segment
    // table `_setGraphemeOnPath` walks; assigning would leave the letters on the previous arc.
    // The path itself carries no paint (`fill`/`stroke` null) — it positions text, it is not part
    // of the design, and it never reaches the server, which re-derives it from `curvature`.
    const applyCurve = (textbox: Textbox) => {
      const curvature = curvatureOf(textbox);
      const width = textbox.width ?? 0;
      const d = isCurved(width, curvature) ? arcPathD(width, curvature) : null;
      // A no-op for straight text, which is most text: this runs on every keystroke (via the
      // auto-fit) and `set("path", …)` re-runs `initDimensions()`, so an unconditional write would
      // charge every uncurved design for a feature it does not use.
      if (d === null && !textbox.path) return;
      textbox.set("path", d ? new Path(d, { fill: null, stroke: null }) : undefined);
      textbox.setCoords();
    };

    // The ink a curved text object occupies, in the object's local space **relative to its
    // left/top pivot** — or null when it is not curved.
    //
    // Fabric sizes a text object from the flat text and never accounts for the path
    // (`initDimensions` ignores it), so `getScaledWidth()`/`getScaledHeight()` describe a box the
    // curved letters have long since left, and clamping by it would leave real ink off the platen —
    // the §5.4 "impossible to submit an out-of-bounds design" rule, broken by exactly the feature
    // that moves ink furthest. The placement comes from Fabric's own `__charBounds`, which
    // `_setGraphemeOnPath` has already filled with each grapheme's anchor and tangent, so this
    // measures what is on screen rather than re-deriving it.
    const curvedBox = (textbox: Textbox): Box | null => {
      if (!textbox.path) return null;
      const placed: PlacedGrapheme[] = [];
      for (const line of (textbox as unknown as { __charBounds?: PlacedGrapheme[][] })
        .__charBounds ?? []) {
        for (const grapheme of line) {
          if (typeof grapheme?.angle === "number") placed.push(grapheme);
        }
      }
      const metrics = measureRunMetrics(
        textbox.text ?? "",
        {
          family: textbox.fontFamily ?? "",
          sizePx: textbox.fontSize ?? 0,
          weight: textbox.fontWeight,
          style: textbox.fontStyle,
        },
        "ltr",
      );
      const ink = curvedInkBox(placed, metrics.ascent, metrics.descent);
      if (!ink) return null;

      // `__charBounds` is centre-relative; the pivot is the object's top-left, and the scale is
      // applied about the same origin `render/scene._placement` uses.
      const scaleX = Math.abs(textbox.scaleX || 1);
      const scaleY = Math.abs(textbox.scaleY || 1);
      return {
        left: ((textbox.width ?? 0) / 2 + ink.left) * scaleX,
        top: ((textbox.height ?? 0) / 2 + ink.top) * scaleY,
        width: ink.width * scaleX,
        height: ink.height * scaleY,
      };
    };

    // The object's axis-aligned box in mm (Fabric's default top-left origin).
    //
    // Width comes straight from Fabric now: `ShapedTextbox` measures Arabic as a whole run, so
    // `getScaledWidth()` is the painted advance and no longer over-reports ligatures (§5.8-5). The
    // whole-string re-measure that used to live here was compensating for a bug that has moved
    // upstream into the measurement itself.
    //
    // `getScaledWidth()`/`getScaledHeight()` are the object's **unrotated** scaled size — Fabric's
    // `_getTransformedDimensions()` applies scale/skew/strokeWidth but never `angle` — so the local
    // box is turned about the object's `left`/`top` pivot before it is measured. Without that a
    // rotated object reports the same extent at every angle, and since stole prints are usually
    // rotated (side prints) the clamp would fight the drag and still let real ink off the platen.
    // `rotatedBounds` mirrors `render/scene._placement`, so the editor and the server agree.
    const boxOf = (object: FabricObject): Box => {
      if (object instanceof Textbox) {
        // A curved object's ink is a box offset from its pivot, not one starting at it, so it
        // rotates about the pivot rather than about its own corner.
        const curved = curvedBox(object);
        if (curved) return rotatedBoundsAbout(
          { x: object.left ?? 0, y: object.top ?? 0 },
          curved,
          object.angle ?? 0,
        );
      }
      const width = object.getScaledWidth();
      if (object instanceof Textbox) {
        // A text object's ink is a band offset from its pivot (`inkBand`), not a box starting at
        // it, so it rotates about the pivot the way curved ink does — the same
        // `translate(left, top) · rotate(angle)` the server's `_placement` applies (phase-7 T1).
        const band = inkBand(object);
        const scaleY = Math.abs(object.scaleY || 1);
        return rotatedBoundsAbout(
          { x: object.left ?? 0, y: object.top ?? 0 },
          { left: 0, top: band.top * scaleY, width, height: (band.bottom - band.top) * scaleY },
          object.angle ?? 0,
        );
      }
      return rotatedBounds(
        { left: object.left ?? 0, top: object.top ?? 0, width, height: object.getScaledHeight() },
        object.angle ?? 0,
      );
    };

    // Snap an object back inside its panel's print area (§5.4). Returns whether it had to move.
    //
    // The panel is resolved from where the object currently is, so dragging one from the left panel
    // to the right one works: as soon as its centre crosses, the right panel becomes the box it is
    // held inside. An object released over the gap is pulled into whichever panel it mostly covers,
    // which is what keeps "impossible to submit an out-of-bounds design" true now that being
    // *between* two print areas is a way to be out of bounds.
    const constrain = (object: FabricObject): boolean => {
      const box = boxOf(object);
      const { dx, dy } = clampDelta(box, panelBounds(panelFor(box)));
      if (dx === 0 && dy === 0) return false;
      object.set({ left: (object.left ?? 0) + dx, top: (object.top ?? 0) + dy });
      object.setCoords();
      return true;
    };

    let flashTimer: ReturnType<typeof setTimeout> | null = null;
    const flashWarning = () => {
      for (const rect of printAreas) rect.set("stroke", WARNING_STROKE);
      canvas.requestRenderAll();
      if (flashTimer) clearTimeout(flashTimer);
      flashTimer = setTimeout(() => {
        for (const rect of printAreas) rect.set("stroke", PRINT_GUIDE_STROKE);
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
          // Dragging a run from a side strip onto the back yoke changes what it *is* — horizontal,
          // centred, wrapping at words — so the panel's behaviour is re-stamped on every drop.
          const panel = panelFor(boxOf(event.target));
          if (panel.role !== (event.target as { panelRole?: string }).panelRole) {
            applyPanelDefaults(event.target, panel);
          }
          enforceArabic(event.target);
          autoFitWidth(event.target);
        }
        if (constrain(event.target)) flashWarning();
        (event.target as { panelRole?: string }).panelRole = panelFor(boxOf(event.target)).role;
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

    // A design object added after the preview assets arrived would otherwise sit on top of the §5.6
    // fabric-contact pass, and the print would stop looking printed onto cloth. Scaffold adds are
    // skipped — they already restack themselves, and restacking per object during a `loadFromJSON`
    // would be quadratic for nothing.
    const onObjectAdded = (event: { target?: FabricObject }) => {
      if (!(event.target as { excludeFromExport?: boolean } | undefined)?.excludeFromExport) {
        restack();
      }
      scheduleSync();
    };

    // The badge that makes a marked field visible (§7 item 1). A personalised box looks exactly like
    // ordinary text — same glyphs, same colour — so without this the customer has no way to tell the
    // box the class list overwrites from the box that prints as typed.
    //
    // **Drawn at render time, never added to the canvas.** A Fabric badge object would be one more
    // thing to keep positioned under every drag, to mark `excludeFromExport`, to hide from
    // `deriveUsedColors` and to skip in the scene restack — four separate ways for editor chrome to
    // leak into a design (Rule 1). This owns no object and so cannot leak one.
    //
    // **Only on the live lower context.** Fabric fires `after:render` for the selection overlay and
    // again for the off-screen element `toDataURL()` renders into, so without the guard the saved
    // thumbnail would show badges that are not part of the design (Rule 1 again — a thumbnail is a
    // preview of the design, not of the editor).
    //
    // The frame is `boxOf`, so it is the same rotation-aware ink extent the §5.4 clamp holds inside
    // the platen: what the badge outlines is what the print area has to fit.
    const drawFieldBadges = ({ ctx }: { ctx: CanvasRenderingContext2D }) => {
      if (ctx !== canvas.getContext()) return;
      const marked = canvas.getObjects().filter((object) => fieldKeyOf(object) !== null);
      if (marked.length === 0) return;

      const viewport = { width: canvas.getWidth(), height: canvas.getHeight() };
      ctx.save();
      // A field key is lowercase ASCII by construction (`FIELD_KEY_PATTERN`), so the chip needs no
      // Arabic shaping and none of the §5.8 machinery the design text goes through.
      ctx.font = `${BADGE_FONT_PX}px sans-serif`;
      ctx.textBaseline = "middle";
      for (const object of marked) {
        const key = fieldKeyOf(object) as string;
        const { outline, chip, label } = badgeLayout(
          boxOf(object),
          canvas.viewportTransform,
          viewport,
          ctx.measureText(key).width,
        );
        ctx.strokeStyle = FIELD_BADGE_FILL;
        ctx.lineWidth = 1;
        ctx.setLineDash(FIELD_BADGE_DASH);
        ctx.strokeRect(outline.x, outline.y, outline.width, outline.height);
        ctx.setLineDash([]);
        ctx.fillStyle = FIELD_BADGE_FILL;
        ctx.fillRect(chip.x, chip.y, chip.width, chip.height);
        ctx.fillStyle = FIELD_BADGE_LABEL;
        ctx.fillText(key, label.x, label.y);
      }
      ctx.restore();
    };

    canvas.on("after:render", drawFieldBadges);
    canvas.on("object:added", onObjectAdded);
    canvas.on("object:removed", scheduleSync);
    canvas.on("object:modified", onModified);
    canvas.on("object:moving", onMoving);
    canvas.on("object:scaling", onMoving);
    canvas.on("text:changed", onTextChanged);
    canvas.on("selection:created", pushActiveText);
    canvas.on("selection:updated", pushActiveText);
    canvas.on("selection:cleared", pushActiveText);

    // --- §14 mobile: pinch-zoom, two-finger pan, and re-fitting on rotation ----------------
    //
    // **Viewport only, and that is the whole design (Rule 6).** Every gesture below ends in one
    // `setViewportTransform` with a `[z, 0, 0, z, tx, ty]` matrix from `lib/canvas/viewport`; no
    // object's `left`, `top`, `scaleX` or `angle` is touched, so `canvas.toJSON()` comes back
    // byte-identical across a zoom and the server sees the design it would have seen at fit scale
    // (§5.4).
    // Single-finger touches are left entirely to Fabric, which already maps them to drag / scale /
    // rotate — §14's "drag" needed nothing new, only the bigger handles above.

    const frameSize = () => ({ width: canvas.getWidth(), height: canvas.getHeight() });

    // The three things applying a viewport always means: paint it, re-thicken the guides for the
    // new zoom, and tell React whether a reset is worth offering (canvas → React, one way).
    const applyViewport = (vt: ViewportTransform) => {
      canvas.setViewportTransform(vt);
      restrokeGuides();
      setZoomed(!isFitted(vt, fit.scale));
      canvas.requestRenderAll();
    };

    const resetView = () =>
      applyViewport(fitTransform(fit.scale, surface, frameSize(), VIEWPORT_PAD_PX));
    resetViewRef.current = resetView;

    // Re-fit when the frame changes size — a rotation, a resized window, the sheet opening. The
    // zoom is deliberately reset rather than preserved: the new frame shows a different amount of
    // stole, so keeping the old magnification would mean guessing which part of the design the
    // customer was looking at. Dimensions and viewport only; no remount, no object touched.
    const refit = () => {
      const next = fitCanvas(surface, availableSpace(), VIEWPORT_PAD_PX);
      if (
        Math.abs(next.width - canvas.getWidth()) < 0.5 &&
        Math.abs(next.height - canvas.getHeight()) < 0.5
      ) {
        return;
      }
      fit = next;
      canvas.setDimensions({ width: next.width, height: next.height });
      resetView();
    };
    const frameObserver = new ResizeObserver(refit);
    if (frameRef.current) frameObserver.observe(frameRef.current);
    // A phone can change the window's *height* without changing the frame's width — the URL bar
    // collapsing, the on-screen keyboard — which no ResizeObserver on the frame would report.
    window.addEventListener("resize", refit);

    // The listeners sit on Fabric's own wrapper div in the **capture** phase, which is the only
    // place a two-finger gesture can be intercepted cleanly. Fabric binds `touchstart` on the inner
    // upper canvas and, from the first touch onwards, `touchmove`/`touchend` on the *document*;
    // capturing on an element between the two runs before both, so `stopPropagation()` here keeps
    // a pinch out of Fabric's hands entirely rather than racing it.
    const container = canvas.elements.container;

    const touchPoint = (touch: Touch): ScreenPoint => {
      const box = canvas.upperCanvasEl.getBoundingClientRect();
      return { x: touch.clientX - box.x, y: touch.clientY - box.y };
    };
    const spanOf = (touches: TouchList) =>
      touchSpan(touchPoint(touches[0]), touchPoint(touches[1]));

    let gesture: Gesture | null = null;
    // Once a pinch has begun, every touch is swallowed until the last finger lifts. A finger left
    // behind by a half-released pinch would otherwise hand Fabric a drag whose start it never saw,
    // and the object under it would jump by the whole gesture's travel.
    let swallowing = false;
    let selectionWasEnabled = canvas.selection;

    // Fabric's `endCurrentTransform()` is public but dereferences `_currentTransform` without a
    // null check, and offers no public way to ask whether a drag is in flight — hence the one
    // protected read. **Committing** finger one's drag rather than dropping it is deliberate: it
    // may genuinely have moved the object before finger two landed, and `object:modified` is what
    // records that in the §5.3 history and re-quotes it.
    const endTransformInFlight = () => {
      if ((canvas as unknown as { _currentTransform?: unknown })._currentTransform) {
        canvas.endCurrentTransform();
      }
    };

    const onTouchStart = (event: TouchEvent) => {
      if (event.touches.length < 2) return;
      event.preventDefault();
      event.stopPropagation();
      swallowing = true;
      endTransformInFlight();
      selectionWasEnabled = canvas.selection;
      canvas.selection = false;
      // Fabric enters text editing when a tap *ends* on an already-selected textbox, and the
      // release that finishes a pinch is such a tap as far as it can tell (it never saw the moves
      // we swallowed, so its click flag is still set). Clearing the flag Fabric keys that off makes
      // the release re-select instead of opening the keyboard; the next real tap still edits.
      const active = canvas.getActiveObject() as { selected?: boolean } | null;
      if (active && "selected" in active) active.selected = false;
      const span = spanOf(event.touches);
      gesture = {
        start: [...canvas.viewportTransform] as ViewportTransform,
        startDistance: span.distance,
        distance: span.distance,
        startCentre: span.centre,
        centre: span.centre,
      };
    };

    const onTouchMove = (event: TouchEvent) => {
      if (!swallowing) return;
      event.preventDefault();
      event.stopPropagation();
      if (!gesture || event.touches.length < 2) return;
      const span = spanOf(event.touches);
      applyViewport(
        gestureTransform(
          { ...gesture, distance: span.distance, centre: span.centre },
          {
            fitScale: fit.scale,
            surfaceMm: surface,
            canvasPx: frameSize(),
            padPx: VIEWPORT_PAD_PX,
          },
        ),
      );
    };

    // The **final** release is deliberately allowed through. Fabric's own `_onTouchEnd` is what
    // removes the document listeners it added and clears `mainTouchId`; swallow it and that id
    // stays stale, every later single touch fails Fabric's "is this the main touch" test, and
    // dragging an object stops working for the rest of the session.
    const onTouchEnd = (event: TouchEvent) => {
      if (!swallowing) return;
      if (event.touches.length > 0) {
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      swallowing = false;
      gesture = null;
      canvas.selection = selectionWasEnabled;
    };

    const touchOptions = { capture: true, passive: false } as const;
    container.addEventListener("touchstart", onTouchStart, touchOptions);
    container.addEventListener("touchmove", onTouchMove, touchOptions);
    container.addEventListener("touchend", onTouchEnd, touchOptions);
    container.addEventListener("touchcancel", onTouchEnd, touchOptions);

    // --- Loading a whole design into this canvas -----------------------------------------
    // Three callers, one mechanism: resuming a saved design on mount, carrying the live design
    // across a stole-style remount, and loading a shop template from the toolbar (§5.7, T11). All
    // three are `loadFromJSON`; none of them is a store→Fabric effect (Rule 6).

    // Everything that must happen the moment a design's objects are in the canvas. Kept as one
    // function because the mount path and the template path must not drift: `loadFromJSON` clears
    // the canvas, so the scaffold is re-seated behind the design; control visibility, the panel
    // defaults and the soft-wrap bypass are *runtime* state that cannot be serialized and would
    // otherwise come back missing; and the platen may be smaller than the one the design was drawn
    // on, so everything is re-clamped — which is what keeps "impossible to submit out of bounds"
    // true across a template load and a style switch alike (§5.4).
    const applyLoadedDesign = () => {
      addScaffold();
      let moved = false;
      for (const object of canvas.getObjects()) {
        if ((object as { excludeFromExport?: boolean }).excludeFromExport) continue;
        applyEditorControls(object);
        // A carried-across or template run belongs to a panel that may lay text out differently —
        // the yoke is horizontal, centred and wrapping where a side strip is none of those — so
        // the panel's defaults are stamped before it is fitted.
        //
        // **Except the angle**, which the payload owns: a resumed design keeps the rotation the
        // customer saved it with, and a template keeps the one it was authored at. Re-stamping it
        // here overwrote both with whatever the toolbar happened to be set to — so a design saved
        // at 45° came back straightened, and a template could not express a rotation at all. A
        // horizontal panel is still forced upright, because that is the panel's rule, not a
        // preference.
        if (object instanceof Textbox) {
          applyPanelDefaults(object, panelFor(boxOf(object)), true);
          enforceArabic(object);
          autoFitWidth(object);
        }
        if (constrain(object)) moved = true;
      }
      if (moved) flashWarning();
      canvas.requestRenderAll();
      // The load replaced everything, so whatever was selected is gone; say so, or the toolbar
      // keeps offering controls for an object that no longer exists (canvas → store, as always).
      pushActiveText();
      scheduleSync();
    };

    // Fabric's own cancellation path. `enlivenObjects` subscribes to this signal and *rejects* on
    // abort, so the internal `.then` — the one that calls `clear()` → `clearContext` — never runs.
    // That is what makes it safe to dispose immediately in the cleanup below, which in turn is what
    // the *next* mount needs: `createLowerCanvas` refuses an element that still carries the
    // `data-fabric` attribute, and only `dispose()` removes it. Deferring dispose until the load
    // settled fixed the first crash and caused the second ("already been initialized"), because
    // React's dev double-invoke re-runs the effect on the same element straight after the cleanup.
    const loadAbort = new AbortController();
    // The payload the most recent load was given. Held so the cleanup can hand back a design whose
    // enliven never finished, rather than staging an empty canvas over it.
    let loadPayload: unknown = null;
    // Held so the cleanup can tell a load that never finished from one that did.
    let loadInFlight: Promise<unknown> | null = null;
    // Distinct from `loadInFlight !== null`: the promise handle stays around after it settles, but
    // once the objects are in the canvas the canvas — not the payload — is the source of truth again.
    let loaded = false;

    // What the load means for the §5.3 history:
    //   "replace" — a *different* design arrives (resume, a carry-across remount, a §5.7 template).
    //               The stack restarts there. Stepping back across one of these is not meaningful:
    //               a template also switches the print method under the design, and a carry-across
    //               brings coordinates that were re-homed for a different panel set (phase-5 Q13).
    //   "restore" — undo/redo replaying a state this stack already holds. The stack is already at
    //               the right place; re-seeding it here would destroy the redo branch.
    type LoadMode = "replace" | "restore";

    const enliven = (payload: unknown, mode: LoadMode) =>
      canvas
        // Fabric takes the serialized canvas as a record (or a JSON string). The payload arrives
        // as `unknown` — from the store, or straight off the server — and `enlivenObjects` is what
        // decides whether it is a canvas, so there is nothing useful to assert here first.
        .loadFromJSON(payload as Record<string, unknown>, undefined, { signal: loadAbort.signal })
        .then(() => {
          // Set before the disposed check: `loadFromJSON` resolves *after* clear() + add(), so by here
          // the objects really are in the canvas even if this component is on its way out.
          loaded = true;
          if (disposed) return;
          applyLoadedDesign();
          // After `applyLoadedDesign`, not before: it re-clamps to this platen and re-stamps the
          // panel defaults, so the state worth recording is the one the customer can actually see.
          if (mode === "replace") {
            history.reset(canvas.toObject(CUSTOM_PROPS));
            pushHistoryFlags();
          }
        });

    // Tolerating an image address that has outlived its signature (§13.5, phase-7 T10).
    //
    // `assets/` is a signed storage prefix, so the URL Fabric draws a customer's photo from is a
    // credential with a deadline. A canvas that arrives **from the server** always carries fresh
    // ones — `_to_out` re-mints them on the way out — so resume is never the problem. The exposed
    // payloads are the ones that never left the browser: a §5.3 history snapshot replayed by undo,
    // and the design carried across a stole-style remount. Both were captured from the live canvas,
    // so their `src` is as old as the session.
    //
    // When one of those fails to enliven, the canvas is left **untouched** (Fabric enlivens before
    // it clears), so the visible symptom is an undo that silently does nothing. Rather than accept
    // that, re-ask the server for each referenced asset — one `GET /assets/{id}` mints a live URL —
    // and load again. Once: a second failure is not about the signature.
    //
    // The long `immutable` cache header on the prefix means the common case never gets here at all,
    // because the browser redraws from bytes it already holds.
    const retryWithFreshImageSources = async (
      payload: unknown,
      mode: LoadMode,
      cause: unknown,
    ) => {
      const assetIds = imageAssetIds(payload as CanvasDocument);
      if (assetIds.length === 0 || loadAbort.signal.aborted || disposed) throw cause;
      const resolved = await Promise.all(
        assetIds.map(async (assetId) => {
          try {
            return [assetId, (await getAsset(assetId)).stored_url] as const;
          } catch {
            // An asset that is gone, or belongs to another session, is not this retry's problem.
            return null;
          }
        }),
      );
      const urls = new Map(resolved.filter((entry) => entry !== null));
      if (urls.size === 0 || loadAbort.signal.aborted || disposed) throw cause;
      const refreshed = withImageSources(payload as CanvasDocument, urls);
      loadPayload = refreshed;
      await enliven(refreshed, mode);
    };

    const loadCanvasJson = (payload: unknown, mode: LoadMode = "replace") => {
      loadPayload = payload;
      loaded = false;
      loadInFlight = enliven(payload, mode).catch((error: unknown) => {
        // An abort is the normal cancellation path — the cleanup below fires it — and a disposed
        // canvas has nothing left to load into. Neither is a stale address.
        if (loadAbort.signal.aborted || disposed) throw error;
        return retryWithFreshImageSources(payload, mode, error);
      });
      // A failed *or aborted* load must not take the editor down with it: an abort rejects this
      // promise by design, so swallowing it here is the normal path, not just the error path.
      void loadInFlight.catch(() => undefined);
    };

    // Replay one step of the §5.3 stack. The restore goes through the **same** `loadFromJSON` +
    // `applyLoadedDesign` a resume does, which is what re-seats the §5.6 scene behind the design,
    // restores the runtime state a snapshot cannot carry (control visibility, the soft-wrap bypass)
    // and re-clamps to the platen. Its trailing `scheduleSync` is also what re-syncs `usedColors`
    // and re-quotes — and the capture `history` swallows as the tail of a restore.
    //
    // Refused while an enliven is still in flight — checked **before the stack is touched**, since
    // popping it and then dropping the load would leave the history describing a canvas state that
    // never arrived, and two overlapping `loadFromJSON` calls would race on the same canvas anyway.
    const stepHistory = (step: () => unknown) => {
      if (loadInFlight && !loaded) return;
      const snapshot = step();
      if (snapshot === null) return;
      pushHistoryFlags();
      loadCanvasJson(snapshot, "restore");
    };

    // The imperative bridge the toolbar drives (Rule 6 — user actions, not reactive sync).
    const controller: CanvasController = {
      addText: ({ fontFamily, fill, text }) => {
        // New objects land on the **first** panel; the customer drags them to another, and
        // `constrain` + `onModified` re-home them the moment their centre crosses (`panelFor`).
        const home = panels[0];
        const textbox = new ShapedTextbox(text, {
          left: home.left + home.width * 0.1,
          top: home.top + home.height * 0.4,
          // Provisional only: `autoFitWidth` below sizes the box to the placeholder before the
          // object is ever drawn, so it never reserves a fixed slab of the platen.
          width: MIN_TEXT_BOX_MM,
          // Angle, alignment and wrap granularity are stamped by `applyPanelDefaults` below, from
          // the panel this lands on — a side print is turned, the back yoke is not.
          direction: "rtl",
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
        });
        (textbox as { id?: string }).id = crypto.randomUUID();
        (textbox as { autoFitWidth?: boolean }).autoFitWidth = true;
        applyEditorControls(textbox);
        canvas.add(textbox);
        // Size the box to the placeholder before it is shown, so it never appears as an oversized
        // empty rectangle, and re-centre on the fitted width rather than the starting guess.
        applyPanelDefaults(textbox, home);
        enforceArabic(textbox);
        autoFitWidth(textbox);
        // Centred by the box the object actually **occupies on the canvas**, not by
        // `getScaledWidth()` — which is the object's *unrotated* width and describes nothing about
        // where a side print sits, since `applyPanelDefaults` has just turned this one 90°
        // (phase-7 T1). `boxOf` is the same measure `constrain` clamps with, so the placement and
        // the clamp can no longer disagree; `constrain` below stays as the backstop, and is what
        // pushes the object clear when a panel is narrower than the type is tall.
        const placed = boxOf(textbox);
        textbox.set(
          "left",
          (textbox.left ?? 0) + home.left + Math.max(0, (home.width - placed.width) / 2) - placed.left,
        );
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
        // A font/size/family change re-wraps the text but leaves the box at whatever width it had,
        // so bigger type wraps inside a box sized for smaller type. Fabric will not re-fit on its
        // own — `initDimensions` re-flows *into* `width`, it never reconsiders it — so the box has
        // to be re-fitted here, on the same terms as a keystroke.
        autoFitWidth(active);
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
        applyEditorControls(path);
        // Centre the mark in the first panel's print area (clamped so a mark larger than the platen
        // starts at the panel's own origin — constrain then snaps it fully inside and flashes the
        // warning, exactly like a dragged-out object).
        const home = panels[0];
        (path as { panelRole?: string }).panelRole = home.role;
        path.set({
          left: home.left + Math.max(0, (home.width - (path.width ?? 0)) / 2),
          top: home.top + Math.max(0, (home.height - (path.height ?? 0)) / 2),
        });
        path.setCoords();
        canvas.add(path);
        canvas.setActiveObject(path);
        if (constrain(path)) flashWarning();
        canvas.requestRenderAll();
        pushActiveText();
        scheduleSync();
      },
      addImage: async ({ assetId, src, placedWidthMm, placedHeightMm }) => {
        // `crossOrigin: "anonymous"` because the asset is served from the storage origin, not the
        // app's: without it the canvas is tainted and `toDataURL` throws, which would silently cost
        // the design its saved thumbnail.
        const image = await FabricImage.fromURL(src, { crossOrigin: "anonymous" });
        const intrinsicWidth = image.width || 1;
        const intrinsicHeight = image.height || 1;
        (image as { assetId?: string }).assetId = assetId;
        (image as { id?: string }).id = crypto.randomUUID();
        applyEditorControls(image);

        const home = panels[0];
        (image as { panelRole?: string }).panelRole = home.role;
        // Fabric holds a raster's intrinsic pixel count in width/height, so the scale factors are
        // what set the physical size (§5.4 — 1 unit = 1 mm). The requested size comes from the
        // asset's preflight (the widest placement free of the §5.7 warning), capped to the platen
        // so a large image starts fully visible rather than being snapped back on insert.
        const width = Math.min(placedWidthMm, home.width);
        const height = Math.min(placedHeightMm, home.height);
        image.set({
          scaleX: width / intrinsicWidth,
          scaleY: height / intrinsicHeight,
          left: home.left + Math.max(0, (home.width - width) / 2),
          top: home.top + Math.max(0, (home.height - height) / 2),
        });
        image.setCoords();
        canvas.add(image);
        canvas.setActiveObject(image);
        if (constrain(image)) flashWarning();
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
      // The live colour count the §5.1 cap is decided against — the same derivation `scheduleSync`
      // pushes to the store, read at the moment of the gesture instead of one debounce later.
      usedColors: () => deriveUsedColors(canvas),
      setCurve: (curvature) => {
        const active = canvas.getActiveObject();
        if (!(active instanceof Textbox)) return;
        // §5.8-4: never on Arabic. The tool disables the control, but the canvas is the surface
        // that owns geometry (Rule 6) and it does not take the tool's word for it.
        if (isArabic(active.text ?? "")) return;
        (active as { curvature?: number }).curvature = curvature;
        applyCurve(active);
        // Bending a run moves its ink well outside the box Fabric reports, so the same §5.4
        // snap-back a drag gets applies here — the curve is the gesture most able to push ink off
        // the platen without the object appearing to move at all.
        if (constrain(active)) flashWarning();
        canvas.requestRenderAll();
        pushActiveText();
        scheduleSync();
      },
      setPersonalizationField: (key) => {
        const active = canvas.getActiveObject();
        // §7 item 1 marks *text*. A clip-art mark or a photograph has nowhere for a name to go, and
        // the validator refuses the combination outright (`design.field_on_non_text`).
        if (!(active instanceof Textbox)) return;
        // The tool disables its button for a key the syntax refuses; this is the canvas refusing it
        // as well, for the same reason `setCurve` re-checks §5.8-4 for itself — the toolbar is a
        // convenience, and the thing that owns the design does not take its word (Rule 3).
        if (key !== null && !isFieldKey(key)) return;
        const claim = active as unknown as Record<string, unknown>;
        if (key === null) {
          // **Deleted, not blanked.** An unmarked object has to serialize exactly like one that was
          // never marked; an empty string is still a *claim* to both readers, and would reach the
          // validator as `design.field_key_invalid` on a design the customer thinks is plain text.
          delete claim[PERSONALIZATION_FIELD_KEY];
        } else {
          claim[PERSONALIZATION_FIELD_KEY] = key;
        }
        canvas.requestRenderAll();
        pushActiveText();
        scheduleSync();
      },
      rotateActive: (angle) => {
        const active = canvas.getActiveObject();
        if (!active || (active as { excludeFromExport?: boolean }).excludeFromExport) return;
        active.set("angle", angle);
        active.setCoords();
        // Turning text changes **how much run length the platen offers it** — 250 mm across the
        // stole, 1600 mm along it — so the box's ceiling moves with the angle and it has to be
        // re-fitted. This is what lets a side print use the stole's full length instead of wrapping
        // at the width, which was the second half of the premature-wrap report.
        if (active instanceof Textbox) autoFitWidth(active);
        // A turn also moves the object's real extent (see `rotatedBounds`), so it can push ink off
        // the platen exactly like a drag can — re-clamp and warn on the same terms (§5.4).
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
      loadDesign: (canvasJson) => {
        // §5.7 templates: the shop's design replaces whatever is on the canvas, through the same
        // `loadFromJSON` a resume uses. Called from a click handler, never an effect (Rule 6), and
        // deliberately imperative: the canvas is only rebuilt when the *platen* changes, so a
        // template drawn for the cut the customer is already on would otherwise never be loaded.
        loadCanvasJson(canvasJson);
      },
      undo: () => {
        stepHistory(() => history.undo());
      },
      redo: () => {
        stepHistory(() => history.redo());
      },
      clearHistory: () => {
        history.clear(canvas.toObject(CUSTOM_PROPS));
        pushHistoryFlags();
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
    const staged = store.getState().consumePendingResume();
    // A design staged against a *different* panel set is carried across by role before it is
    // loaded: content survives, placement is re-run for the new geometry, and anything whose panel
    // this style does not have was already confirmed away by the picker (`lib/canvas/style-switch`).
    const pending = staged
      ? (() => {
          if (!staged.layout || sameLayout(staged.layout, panels)) return staged.canvasJson;
          const design = staged.canvasJson as { objects?: DesignObject[] };
          const { kept } = migrateDesign(design.objects ?? [], staged.layout, panels);
          return { ...design, objects: kept };
        })()
      : null;
    if (pending) loadCanvasJson(pending);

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
      frameObserver.disconnect();
      window.removeEventListener("resize", refit);
      container.removeEventListener("touchstart", onTouchStart, touchOptions);
      container.removeEventListener("touchmove", onTouchMove, touchOptions);
      container.removeEventListener("touchend", onTouchEnd, touchOptions);
      container.removeEventListener("touchcancel", onTouchEnd, touchOptions);
      resetViewRef.current = null;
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
      // The layout is staged with it, so a remount onto a *different* style can carry the design
      // over by role rather than loading coordinates that now mean somewhere else (step 6).
      if (loadInFlight && !loaded) {
        // The payload has already been carried across into *this* layout, so that is what it is
        // staged against — the next mount must not migrate the same design twice.
        store.getState().stageDesignForRemount(loadPayload, panels);
      } else {
        const design = canvas.toObject(CUSTOM_PROPS) as { objects?: unknown[] };
        if (design.objects?.length) store.getState().stageDesignForRemount(design, panels);
      }
      fabricRef.current = null;
      backdropsRef.current = [];
      silhouettesRef.current = [];
      // Dispose **synchronously**: `createLowerCanvas` refuses an element that still carries the
      // `data-fabric` attribute, and only `dispose()` removes it. Deferring this until the load
      // settled is what caused "Trying to initialize a canvas that has already been initialized" —
      // React's dev double-invoke re-runs the effect on the same element straight after the cleanup.
      canvas.dispose();
    };
    // `stoleHex` is deliberately **not** a dependency: it is read for the initial tint and then
    // maintained by the effect below. Rebuilding the whole canvas for a swatch change is what made a
    // stole-colour click tear down and reload the design (two disposal races, and a serialise/reload
    // round-trip on every click). The platen dimensions genuinely do require a rebuild, so they stay.
  }, [style, controllerRef]);

  // Register the design faces the *shop* offers, not just the four this app ships with
  // (SPEC §5.8-6, ADR-001; phase-7 T14c).
  //
  // `TextTool` has always listed every active `DesignFont`, while this canvas registered only
  // `BUNDLED_DESIGN_FONTS` — so a family the shop uploaded was selectable and never in
  // `document.fonts`, and Fabric measured and drew it with a fallback while the server quoted,
  // validated and printed the real binary. A customer positioning text against metrics the press
  // will not have is exactly the divergence §5.8-6 exists to prevent, one tier down.
  //
  // **Its own effect, deliberately.** Adding the font list to the build effect's dependencies would
  // rebuild the whole canvas when the query resolves, which is the tear-down-and-reload the
  // stole-colour prop was moved out of that effect to avoid. Fetching through the query client
  // rather than `useQuery` also keeps this off the render path: the rows are read once, cache or
  // network, and a failure falls back to the bundled four rather than leaving the editor fontless.
  useEffect(() => {
    let cancelled = false;
    void queryClient
      .fetchQuery(fontsQuery())
      .catch(() => [])
      .then((rows) => designFontsReady(designFontAssets(rows)))
      .then(() => {
        if (!cancelled) remeasureOnRealFacesRef.current?.();
      });
    return () => {
      cancelled = true;
    };
  }, [queryClient]);

  // Recolour the stole in place (SPEC §5.1/§5.6 — the swatch is data-driven, from the row's own
  // `hex`). **A considered exception to Hard Rule 6**, taken with the product owner 2026-08-27.
  //
  // Rule 6's subject is design geometry and configuration: Fabric owns the geometry, Zustand owns the
  // config, and the sync runs canvas → store so a store→Fabric effect cannot start a render loop.
  // The stole is neither. It is scene scaffolding — `excludeFromExport: true`, so it never enters
  // `toObject()`, `deriveUsedColors`, the quote or any production artefact (Rule 1) — and its colour
  // arrives as a *prop from TanStack server data*, not from the store, so there is no store→Fabric
  // path here and nothing this writes can ever be read back into the store.
  //
  // It stays a Fabric object rather than a CSS background because `toThumbnailDataUrl` renders the
  // canvas, and the saved thumbnail has to show the stole the design sits on.
  //
  // Both carriers are tinted, because which one is live depends on a race this effect cannot see: a
  // colour click landing before the §5.6 assets have decoded finds only the placeholder rects, and
  // one landing after finds only the silhouettes. A click landing *during* the load is covered by
  // `stoleHexRef`, which the silhouette reads as it is built. The overlays are colour-agnostic on
  // purpose — one asset serves every stole (§5.6).
  useEffect(() => {
    stoleHexRef.current = stoleHex;
    const canvas = fabricRef.current;
    if (!canvas) return;
    for (const backdrop of backdropsRef.current) backdrop.set("fill", stoleHex);
    for (const silhouette of silhouettesRef.current) tintSilhouette(silhouette, stoleHex);
    canvas.requestRenderAll();
  }, [stoleHex]);

  // The canvas element is not mirrored under RTL — canvas geometry never flips (§12); only the
  // toolbar mirrors. The wrapper uses logical centring only.
  //
  // `frameRef` is the box the effect measures to size the canvas (§14): it must be a plain
  // full-width block, so what it reports is the room the page has, not the size of what is already
  // inside it.
  return (
    <div ref={frameRef} className="w-full">
      <div className="flex justify-center">
        <canvas ref={canvasElementRef} aria-label={label} />
      </div>
      {/* The way back from a pinch. Rendered only once there is something to reset — a permanent
          control would cost a row of a screen that has little to spare — and driven imperatively,
          because it acts on the canvas rather than on any store state (Rule 6). */}
      {zoomed && (
        <div className="mt-2 flex justify-center">
          <button
            type="button"
            onClick={() => resetViewRef.current?.()}
            className="rounded-md border border-neutral-300 px-3 py-2 text-sm"
          >
            {t("canvasView.reset")}
          </button>
        </div>
      )}
      {/* Touch layouts only: on a pointer device there is no gesture to explain. */}
      <p className="mt-2 text-center text-xs text-neutral-500 md:hidden">
        {t("canvasView.zoomHint")}
      </p>
    </div>
  );
}
