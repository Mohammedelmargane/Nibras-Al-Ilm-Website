// The `TextShaper` seam (ADR-001). Import `shaper` for the active implementation and `TextShaper`
// for the type; the rest of the configurator depends on neither `NativeShaper` nor the browser
// canvas directly. Swapping in a `HarfbuzzShaper` is a one-line change to the binding below.
import { nativeShaper } from "./native";
import type { TextShaper } from "./types";

export type { TextShaper, TextFont } from "./types";
export { NativeShaper, nativeShaper } from "./native";

// The single active shaper for the editor tier.
export const shaper: TextShaper = nativeShaper;
