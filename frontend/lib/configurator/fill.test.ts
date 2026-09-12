import { describe, expect, it } from "vitest";

import { SUBLIMATION_START_FILL, newObjectFill } from "./fill";

// The rule these pin is a Hard Rule 4 one with a functional edge: a vinyl fill that is not a
// `VinylColor` row is refused by the server (`design.vinyl_color_not_found`), so "pick a default"
// and "pick a colour the shop stocks" are the same question on vinyl and different questions on
// sublimation.

describe("newObjectFill", () => {
  it("uses the chosen colour whatever the method", () => {
    expect(newObjectFill("vinyl", "#C9A227")).toBe("#C9A227");
    expect(newObjectFill("sublimation", "#C9A227")).toBe("#C9A227");
  });

  it("refuses to invent a colour on vinyl", () => {
    // The whole point: not a fallback hex, but "the customer has to choose first". The caller
    // disables the control rather than creating an object the quote will reject.
    expect(newObjectFill("vinyl", null)).toBeNull();
  });

  it("starts sublimation at the picker's own initial value", () => {
    // §5.1 gives sublimation a free hex picker, so a starting value is a UI default, not a rule.
    expect(newObjectFill("sublimation", null)).toBe(SUBLIMATION_START_FILL);
  });

  it("treats an unchosen method as free-colour rather than palette-constrained", () => {
    // Only the vinyl branch is palette-constrained; with no method selected there is no palette to
    // be constrained by, and the creation tools are not reachable yet in any case.
    expect(newObjectFill(null, null)).toBe(SUBLIMATION_START_FILL);
  });

  it("treats an empty string as no colour, not as a colour", () => {
    expect(newObjectFill("vinyl", "")).toBeNull();
  });
});
