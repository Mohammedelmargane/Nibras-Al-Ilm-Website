import { create } from "zustand";

import type { PrintMethod } from "../api/configurator";
import type { PriceBreakdown } from "../api/checkout";

// The configurator's **client session state** (SPEC §5.2). Server data — the stole/vinyl/font
// inventory — is fetched with TanStack Query and never duplicated here (§5.2). Design *geometry*
// lives in Fabric, not here; it is persisted by calling `canvas.toJSON()` on save (T10). This
// store is the "configuration" half of Rule 6: the canvas pushes derived facts into it (one-way,
// debounced), and it never holds a Fabric object reference or sets Fabric properties.

// The §5.2 shape, verbatim.
export interface ConfiguratorState {
  designId: string | null;
  selectedStoleId: number | null;
  selectedMethod: PrintMethod | null;
  activeObjectId: string | null;
  // Distinct object fills derived from the canvas, kept for the §5.1 vinyl-colour rule checks.
  usedColors: string[];
  isDirty: boolean;
  // The latest server quote (POST /pricing/quote) — a display hint only (Rule 2); wired in T9.
  lastQuote: PriceBreakdown | null;
  // Undo/redo availability flags. The bounded serialized stack itself is deferred to Phase 5 (Q13);
  // these stay false until then.
  history: { canUndo: boolean; canRedo: boolean };
}

// Minimal setters the canvas→store sync (and, later, the pickers) call. No fetching, no Fabric refs.
export interface ConfiguratorActions {
  selectStole: (id: number) => void;
  selectMethod: (method: PrintMethod | null) => void;
  setDesignId: (id: string | null) => void;
  setActiveObjectId: (id: string | null) => void;
  setUsedColors: (colors: string[]) => void;
  setDirty: (dirty: boolean) => void;
  setQuote: (quote: PriceBreakdown | null) => void;
  reset: () => void;
}

const initialState: ConfiguratorState = {
  designId: null,
  selectedStoleId: null,
  selectedMethod: null,
  activeObjectId: null,
  usedColors: [],
  isDirty: false,
  lastQuote: null,
  history: { canUndo: false, canRedo: false },
};

export const useConfiguratorStore = create<ConfiguratorState & ConfiguratorActions>((set) => ({
  ...initialState,

  // Selecting a stole starts a fresh design surface: geometry/colours belong to the previous stole's
  // canvas, so clear the derived facts. The method is left to the picker (T9), which auto-selects the
  // first entry in the new stole's `allowed_methods` per §5.1.
  selectStole: (id) =>
    set({ selectedStoleId: id, activeObjectId: null, usedColors: [], isDirty: true }),

  selectMethod: (method) => set({ selectedMethod: method, isDirty: true }),
  setDesignId: (id) => set({ designId: id }),
  setActiveObjectId: (id) => set({ activeObjectId: id }),
  setUsedColors: (colors) => set({ usedColors: colors }),
  setDirty: (dirty) => set({ isDirty: dirty }),
  setQuote: (quote) => set({ lastQuote: quote }),
  reset: () => set(initialState),
}));
