// The §5.1 eyedropper: "Sublimation selected: render a full hex/RGB picker **plus an eyedropper**."
//
// The browser's own `EyeDropper` API, wrapped so the component above it never touches a global.
// Two things make a wrapper worth having rather than four lines inline:
//
// * **It is not universally available.** `EyeDropper` is Chromium-only — Firefox and Safari have
//   neither, and Safari is already the engine ADR-001 cannot test on (D45). The control has to be
//   *absent* where the API is, not present and broken, so "is this supported" is a question with
//   one answer in one place.
// * **Cancelling is a rejection, not a value.** `open()` rejects with `AbortError` when the
//   customer presses Escape or clicks away, which is the ordinary path and not an error worth
//   surfacing. Unwrapped, every cancelled pick would be an unhandled rejection.
//
// The host is a parameter defaulting to `globalThis` — in a browser that *is* `window`, so the
// production call is unchanged, and it lets the rule be tested without a DOM (the runner is
// `environment: "node"`).

/** What `new EyeDropper().open()` resolves to: the picked pixel as an sRGB hex string. */
export type EyeDropperResult = { sRGBHex: string };

type EyeDropperInstance = { open: (options?: { signal?: AbortSignal }) => Promise<EyeDropperResult> };

/** The slice of the global object this module needs — all that makes it testable. */
export type EyeDropperHost = { EyeDropper?: new () => EyeDropperInstance };

// The API is not in TypeScript's DOM library, because it is not in every DOM. Declared here, beside
// the only code that touches it, so `globalThis.EyeDropper` is typed as what it is — a constructor
// that may not be there — rather than reached for through a cast.
declare global {
  var EyeDropper: (new () => EyeDropperInstance) | undefined;
}

/**
 * Whether this browser can pick a colour off the screen.
 *
 * Call it after mount, never during render: the server has no `EyeDropper` and the client may, so
 * branching on it while rendering would be a hydration mismatch.
 */
export function eyeDropperSupported(host: EyeDropperHost = globalThis): boolean {
  return typeof host.EyeDropper === "function";
}

/**
 * Open the eyedropper and resolve the picked colour, or `null` if the customer cancelled or the
 * API is unavailable.
 *
 * `null` rather than a throw for the cancel case, because backing out of a colour pick is a
 * decision and not a failure — the caller simply keeps the colour it had.
 */
export async function pickColour(host: EyeDropperHost = globalThis): Promise<string | null> {
  const Ctor = host.EyeDropper;
  if (typeof Ctor !== "function") return null;
  try {
    const { sRGBHex } = await new Ctor().open();
    return sRGBHex || null;
  } catch {
    // AbortError (Escape / click away) and anything else the browser raises. There is nothing
    // actionable to tell the customer: the picker closed and their colour is unchanged.
    return null;
  }
}
