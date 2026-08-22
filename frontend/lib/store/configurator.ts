import { create } from "zustand";

import type { PrintMethod } from "../api/configurator";
import type { DesignQuote } from "../api/pricing";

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
  selectedStoleId: number | null;
  selectedMethod: PrintMethod | null;
  activeObjectId: string | null;
  // Distinct object fills derived from the canvas, kept for the §5.1 vinyl-colour rule checks.
  usedColors: string[];
  // The colour the picker selected — what T10's text tool will paint with. Not a design object yet.
  activeColor: string | null;
  // `canvas.toJSON()` snapshot for the server quote; bumped-count paired with `designRevision`.
  canvasJson: unknown | null;
  designRevision: number;
  isDirty: boolean;
  // The latest server quote (POST /pricing/quote) — a display hint only (Rule 2).
  lastQuote: DesignQuote | null;
  // Undo/redo availability flags. The bounded serialized stack itself is deferred to Phase 5 (Q13);
  // these stay false until then.
  history: { canUndo: boolean; canRedo: boolean };
}

// Minimal setters the canvas→store sync and the pickers call. No fetching, no Fabric refs.
export interface ConfiguratorActions {
  selectStole: (id: number) => void;
  selectMethod: (method: PrintMethod | null) => void;
  setDesignId: (id: string | null) => void;
  setActiveObjectId: (id: string | null) => void;
  setActiveColor: (color: string | null) => void;
  // The one-way canvas → store sync (§5.3): the derived colours + the serialized snapshot, marking
  // the design dirty and bumping the revision so the live quote re-fetches.
  syncDesign: (usedColors: string[], canvasJson: unknown) => void;
  setDirty: (dirty: boolean) => void;
  setQuote: (quote: DesignQuote | null) => void;
  reset: () => void;
}

const initialState: ConfiguratorState = {
  designId: null,
  selectedStoleId: null,
  selectedMethod: null,
  activeObjectId: null,
  usedColors: [],
  activeColor: null,
  canvasJson: null,
  designRevision: 0,
  isDirty: false,
  lastQuote: null,
  history: { canUndo: false, canRedo: false },
};

export const useConfiguratorStore = create<ConfiguratorState & ConfiguratorActions>((set) => ({
  ...initialState,

  // Selecting a stole starts a fresh design surface: geometry/colours belong to the previous stole's
  // canvas, so clear the derived facts. The method is left to the picker, which auto-selects the
  // first entry in the new stole's `allowed_methods` per §5.1.
  selectStole: (id) =>
    set({
      selectedStoleId: id,
      activeObjectId: null,
      activeColor: null,
      usedColors: [],
      canvasJson: null,
      isDirty: true,
    }),

  selectMethod: (method) => set({ selectedMethod: method, isDirty: true }),
  setDesignId: (id) => set({ designId: id }),
  setActiveObjectId: (id) => set({ activeObjectId: id }),
  setActiveColor: (color) => set({ activeColor: color }),
  syncDesign: (usedColors, canvasJson) =>
    set((state) => ({
      usedColors,
      canvasJson,
      isDirty: true,
      designRevision: state.designRevision + 1,
    })),
  setDirty: (dirty) => set({ isDirty: dirty }),
  setQuote: (quote) => set({ lastQuote: quote }),
  reset: () => set(initialState),
}));
