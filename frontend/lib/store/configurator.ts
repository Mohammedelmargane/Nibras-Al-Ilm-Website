import { create } from "zustand";

import type { PrintMethod } from "../api/configurator";
import type { HistoryFlags } from "../canvas/history";
import type { Panel } from "../canvas/panels";
import type { DesignQuote } from "../api/pricing";

// The editable text object currently selected on the canvas, pushed one-way by the canvas
// (selection/text:changed). The TextTool reads it to render the §5.8 gated controls; it never
// writes back through state — edits go through the imperative canvas controller (Rule 6).
export interface ActiveText {
  id: string | null;
  text: string;
  fontFamily: string;
  fontSize: number;
  fill: string;
  charSpacing: number;
  textAlign: string;
  // The §5.7 decorative stroke, mirrored off the live object so TextTool can render its controls.
  stroke: string;
  strokeWidth: number;
  // The object's rotation in degrees, so the tool's rotation control reflects the live object.
  angle: number;
  // The §5.7 curve as a signed percentage (0 = straight), so the tool's slider reflects the live
  // object. The arc itself lives on the Fabric object as a `Path`; only the number reaches here.
  curvature: number;
  // The §7 personalisation field this object stands in for, or null when it is ordinary text. The
  // key, never a substituted name — the server writes the name in from a validated row (Rule 3).
  personalizationField: string | null;
}

// The selected customer image, pushed one-way by the canvas alongside `activeText`. The ImageTool
// reads it to ask the server for a live §5.7 DPI verdict as the customer drags a scale handle —
// which is why the **placed size in mm** is what travels, not the object's pixel dimensions: §5.7's
// rule is stated at placed size, and that is the number that changes when a handle moves.
export interface ActiveImage {
  assetId: string;
  placedWidthMm: number;
  placedHeightMm: number;
}

// The configurator's **client session state** (SPEC §5.2). Server data — the stole/vinyl/font
// inventory — is fetched with TanStack Query and never duplicated here (§5.2). This store is the
// "configuration" half of Rule 6: the canvas pushes derived facts into it (one-way, debounced), and
// it never holds a Fabric object reference or sets Fabric properties.
//
// Design *geometry* lives in Fabric. `canvasJson` here is a **debounced serialized snapshot** the
// live quote (and, in T10, save/add-to-cart) sends to the server — not the reactive editing surface,
// so there is no per-frame render loop; `designRevision` is a cheap change signal the quote's query
// key reads instead of hashing the payload.

// The §5.2 shape (plus the quote-feeding snapshot + the active picker colour).
export interface ConfiguratorState {
  designId: string | null;
  // The §7 class roster opened against this design, once one has been (phase-6 T12). Session state
  // in the §5.2 sense and nothing more: the roster itself — its rows, its verdicts, its class link
  // — is server data living in TanStack Query on its own route, and none of it is duplicated here.
  //
  // What this remembers is only *which* set this editor session already created, so the class-list
  // button navigates to the rep's table a second time instead of opening a second, empty roster
  // beside it. `setDesignId` clears it whenever the design id changes, because a roster belongs to
  // one master design and inheriting another's would be worse than creating a new one.
  personalizationSetId: string | null;
  // The two product dimensions the customer picks independently (§5.1, 2026-08-28). `selectedStoleId`
  // is *derived* from the pair via `resolveStoleId` rather than stored: it is the matrix row, and
  // keeping it as a third piece of state is how it would drift out of step with the two halves.
  selectedStyleId: number | null;
  selectedColourId: number | null;
  selectedStoleId: number | null;
  selectedMethod: PrintMethod | null;
  activeObjectId: string | null;
  // The selected text object's editable props (null when nothing / a non-text object is selected).
  activeText: ActiveText | null;
  // The `ClipArt` row id of the selected clip-art object, or null when the selection isn't a mark.
  // Pushed one-way by the canvas alongside `activeText`; the picker reads it to enable recolour.
  activeClipArtId: number | null;
  // The selected customer image and its placed size in mm, or null when the selection isn't one.
  activeImage: ActiveImage | null;
  // A saved design's `canvas_json` staged for the canvas to load on mount (resume, §5.3). StoleCanvas
  // consumes and clears it; kept out of `canvasJson` so a resume can't be mistaken for a live edit.
  pendingResumeJson: unknown | null;
  // The panel layout `pendingResumeJson` was drawn against. Set when a design is staged across a
  // style change, so the remounting canvas can carry content over by role (`lib/canvas/style-switch`)
  // instead of loading coordinates that mean something else now. Null for an ordinary resume, where
  // the design already belongs to the style it is opening on.
  pendingResumeLayout: Panel[] | null;
  // Distinct object fills derived from the canvas, kept for the §5.1 vinyl-colour rule checks.
  usedColors: string[];
  // Distinct §7 field keys derived from the canvas, the same way and on the same push as
  // `usedColors`. The text tool offers them for reuse, so one gesture puts the graduate's name on
  // the second side panel under the key it already has (phase-6 Q1). A convenience over the
  // customer's own design — the master's field list that the class table and the order are built
  // from is read server-side from the saved canvas, never from this (Rule 3).
  fieldKeys: string[];
  // The colour the picker selected — what T10's text tool will paint with. Not a design object yet.
  activeColor: string | null;
  // The angle (degrees) new text is created at, or **null for "whatever this panel implies"**.
  // Stole prints run along the side, so the tool remembers the last rotation the user chose and
  // starts new objects there instead of making them rotate every object by hand after typing.
  //
  // Null is the initial state and it matters: before this existed the field started at 0, so every
  // new object on a side strip came out horizontal across a 250 mm panel — bounded by the cross
  // axis instead of the 1600 mm run, and shrunk further by SINGLE_LINE_AUTOFIT to avoid a wrap.
  // `defaultTextAngle` supplies the panel's own answer until the customer overrides it.
  //
  // A tool preference, not design geometry — the angle of an existing object lives on the Fabric
  // object, like every other geometric fact (Rule 6).
  textAngle: number | null;
  // `canvas.toJSON()` snapshot for the server quote; bumped-count paired with `designRevision`.
  canvasJson: unknown | null;
  designRevision: number;
  isDirty: boolean;
  // The latest server quote (POST /pricing/quote) — a display hint only (Rule 2).
  lastQuote: DesignQuote | null;
  // Undo/redo availability, derived from the §5.3 bounded stack of serialized canvas states that
  // `StoleCanvas` owns (`lib/canvas/history`). The stack itself deliberately lives with the canvas,
  // not here: its entries *are* canvas geometry, which is Fabric's to own (Rule 6), and it is
  // per-canvas-instance, so a style remount clears it without anything having to say so. Only these
  // two booleans travel, one-way, so the toolbar can enable its buttons.
  history: HistoryFlags;
}

// Minimal setters the canvas→store sync and the pickers call. No fetching, no Fabric refs.
export interface ConfiguratorActions {
  // Chosen before the canvas opens: style decides the panel set the design is built on.
  selectStyle: (id: number) => void;
  selectColour: (id: number) => void;
  // Resolves the (style, colour) pair to its matrix row — the `stole_base_id` a quote and a design
  // name. Called by the picker once the catalogue has loaded; null when the shop sells no such pair.
  resolveStole: (id: number | null) => void;
  selectMethod: (method: PrintMethod | null) => void;
  setDesignId: (id: string | null) => void;
  setPersonalizationSetId: (id: string | null) => void;
  setActiveObjectId: (id: string | null) => void;
  setActiveText: (activeText: ActiveText | null) => void;
  setActiveClipArt: (id: number | null) => void;
  setActiveImage: (image: ActiveImage | null) => void;
  setActiveColor: (color: string | null) => void;
  setTextAngle: (angle: number) => void;
  setPendingResume: (canvasJson: unknown) => void;
  // Hand the live canvas forward across a remount (a stole change), **without** overwriting a resume
  // someone staged deliberately. An explicit `setPendingResume` — restoring a saved design — always
  // wins: that call happens in the event handler, while this one happens later in the unmount
  // cleanup, so without the precedence rule the design being replaced would clobber the one being
  // restored and the customer would get back the wrong drawing.
  stageDesignForRemount: (canvasJson: unknown, layout: Panel[]) => void;
  // Returns the staged design *and* the layout it was drawn against, so the canvas knows
  // whether it is resuming a design of its own or carrying one across a style change.
  consumePendingResume: () => { canvasJson: unknown; layout: Panel[] | null } | null;
  // The one-way canvas → store sync (§5.3): the derived colours and field keys + the serialized
  // snapshot, marking the design dirty and bumping the revision so the live quote re-fetches.
  syncDesign: (usedColors: string[], fieldKeys: string[], canvasJson: unknown) => void;
  setDirty: (dirty: boolean) => void;
  setQuote: (quote: DesignQuote | null) => void;
  // Undo/redo availability, pushed by the canvas after every capture/restore (§5.3, canvas → store
  // like every other derived fact). Nothing reads it back to drive Fabric — the toolbar calls the
  // imperative controller (Rule 6).
  setHistory: (history: HistoryFlags) => void;
  reset: () => void;
}

const initialState: ConfiguratorState = {
  designId: null,
  personalizationSetId: null,
  selectedStyleId: null,
  selectedColourId: null,
  selectedStoleId: null,
  selectedMethod: null,
  activeObjectId: null,
  activeText: null,
  activeClipArtId: null,
  activeImage: null,
  pendingResumeJson: null,
  pendingResumeLayout: null,
  usedColors: [],
  fieldKeys: [],
  activeColor: null,
  textAngle: null,
  canvasJson: null,
  designRevision: 0,
  isDirty: false,
  lastQuote: null,
  history: { canUndo: false, canRedo: false },
};

export const useConfiguratorStore = create<ConfiguratorState & ConfiguratorActions>((set, get) => ({
  ...initialState,

  // Selecting a stole **keeps the design**. A stole change is a change of backdrop and platen, not a
  // new drawing: the customer's text and marks are their work, and discarding them on a colour click
  // destroyed real effort (reported 2026-08-27). `StoleCanvas` stages its objects into
  // `pendingResumeJson` as it unmounts and the remounted canvas consumes them, so the design (and
  // the colours derived from it) survives and is re-synced from the reloaded canvas.
  //
  // **Nothing else is cleared, including the selection.** A colour change no longer rebuilds the
  // canvas at all (ConfiguratorCanvas keys on the platen dimensions), so the selected object is
  // still selected and blanking `activeText` here would leave the toolbar saying "nothing selected"
  // while the canvas still draws handles around it. The canvas is the single source of truth for
  // what is selected and pushes it (Rule 6, canvas → store) — including on the remount a genuine
  // dimension change still causes, where `pushActiveText` reports the empty selection.
  //
  // The method is left to the picker, which auto-selects the first entry in the new stole's
  // `allowed_methods` per §5.1. (Resume sets `pendingResumeJson` *after* calling this, so it is
  // intentionally not cleared here.)
  // Style and colour are set independently; the resolved pair follows from the catalogue, which
  // only the picker has. A style change is the one that matters for geometry — the canvas is keyed
  // on it, so switching remounts onto the new panel set.
  selectStyle: (id) => set({ selectedStyleId: id, isDirty: true }),
  selectColour: (id) => set({ selectedColourId: id, isDirty: true }),
  resolveStole: (id) => set({ selectedStoleId: id }),

  selectMethod: (method) => set({ selectedMethod: method, isDirty: true }),
  // Changing the design drops the roster reference with it: a `PersonalizationSet` is opened
  // against one master, and carrying the previous design's set forward would send the customer
  // to a table of names belonging to a drawing they are no longer editing.
  setDesignId: (id) =>
    set((state) => ({
      designId: id,
      personalizationSetId: id === state.designId ? state.personalizationSetId : null,
    })),
  setPersonalizationSetId: (id) => set({ personalizationSetId: id }),
  setActiveObjectId: (id) => set({ activeObjectId: id }),
  setActiveText: (activeText) => set({ activeText }),
  setActiveClipArt: (id) => set({ activeClipArtId: id }),
  setActiveImage: (image) => set({ activeImage: image }),
  setActiveColor: (color) => set({ activeColor: color }),
  setTextAngle: (angle) => set({ textAngle: angle }),
  setPendingResume: (canvasJson) => set({ pendingResumeJson: canvasJson }),
  stageDesignForRemount: (canvasJson, layout) => {
    if (get().pendingResumeJson === null) {
      set({ pendingResumeJson: canvasJson, pendingResumeLayout: layout });
    }
  },
  consumePendingResume: () => {
    const { pendingResumeJson, pendingResumeLayout } = get();
    if (pendingResumeJson === null) return null;
    set({ pendingResumeJson: null, pendingResumeLayout: null });
    return { canvasJson: pendingResumeJson, layout: pendingResumeLayout };
  },
  syncDesign: (usedColors, fieldKeys, canvasJson) =>
    set((state) => ({
      usedColors,
      fieldKeys,
      canvasJson,
      isDirty: true,
      designRevision: state.designRevision + 1,
    })),
  setDirty: (dirty) => set({ isDirty: dirty }),
  setQuote: (quote) => set({ lastQuote: quote }),
  setHistory: (history) => set({ history }),
  reset: () => set(initialState),
}));
