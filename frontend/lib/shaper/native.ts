import { measureArabicText, type TextFont } from "../arabic";
import type { TextShaper } from "./types";

// The only `TextShaper` implementation in Phase 3 (ADR-001 Tier 1). It defers to the browser's
// native shaper: measurement goes through `measureArabicText` — the single whole-string
// `ctx.measureText` home (§5.8 item 5) — rather than re-deriving metrics here. Editor-side text is
// shaped by the browser when Fabric stays in its `fillText` fast path; this class does not shape,
// it measures, which is all the editor needs before the server pipeline takes over (§6).
export class NativeShaper implements TextShaper {
  readonly id = "native";

  measureWidth(text: string, font: TextFont): number {
    return measureArabicText(text, font);
  }
}

export const nativeShaper = new NativeShaper();
