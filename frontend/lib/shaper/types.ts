import type { TextFont } from "../arabic";

// The ADR-001 abstraction boundary. The configurator talks to text shaping through this interface
// only, so a `HarfbuzzShaper` can replace `NativeShaper` in the editor — if cross-browser testing
// or curved-Arabic demand forces it (ADR-001 open item) — without touching the rest of the
// configurator. In Phase 3 the editor tier needs *measurement* only: actual glyph shaping and
// outline extraction are the server pipeline's job (§6, Phase 4), and per Rule 1 nothing here
// produces a print artefact.
export interface TextShaper {
  // Stable identifier for the active implementation (telemetry / debugging which tier measured).
  readonly id: string;

  // Rendered ink width (px) of the whole string at `font` (SPEC §5.8 item 5) — the metric used for
  // centring, auto-fit and print-area bounds in the editor.
  measureWidth(text: string, font: TextFont): number;
}

export type { TextFont };
