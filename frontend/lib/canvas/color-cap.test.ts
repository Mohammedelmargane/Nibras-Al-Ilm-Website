import { describe, expect, it } from "vitest";

import { isColorBlockedByCap } from "./color-cap";

// §5.1: "Enforce a configurable maximum distinct vinyl colours per design (default 4). **Block**
// adding a fifth with an explanatory message." The editor used to render the message and let the
// fifth colour through; the server refused it one debounced quote later with
// `design.too_many_colors`. This is the rule that makes the palette agree with the validator.

const FOUR = ["#000000", "#ffffff", "#c9a227", "#8b1e3f"];

describe("isColorBlockedByCap", () => {
  it("blocks a new colour once the design is at the cap", () => {
    expect(isColorBlockedByCap(FOUR, "#123456", 4)).toBe(true);
  });

  it("allows a new colour while the design is under the cap", () => {
    expect(isColorBlockedByCap(FOUR.slice(0, 3), "#123456", 4)).toBe(false);
  });

  it("never blocks a colour the design already carries, even at the cap", () => {
    // Repainting inside the palette the design already uses changes no count. Blocking it would
    // strand a customer at the cap with no way to rearrange what they have.
    expect(isColorBlockedByCap(FOUR, "#c9a227", 4)).toBe(false);
  });

  it("matches an already-used colour case-insensitively, like the server", () => {
    // `deriveUsedColors` lowercases and `_check_vinyl_colors` matches case-insensitively; a swatch
    // whose row spells the hex in caps is the same colour, not a fifth one.
    expect(isColorBlockedByCap(["#abcdef"], "#ABCDEF", 1)).toBe(false);
    expect(isColorBlockedByCap(["#ABCDEF"], "#abcdef", 1)).toBe(false);
  });

  it("blocks a would-be second colour when the cap is 1", () => {
    expect(isColorBlockedByCap(["#000000"], "#ffffff", 1)).toBe(true);
  });

  it("blocks nothing before the cap has loaded", () => {
    // `max` is 0 only while the config query is in flight. Refusing colours because a query has not
    // answered would be a worse failure than allowing one the server will reject by name.
    expect(isColorBlockedByCap(FOUR, "#123456", 0)).toBe(false);
    expect(isColorBlockedByCap(FOUR, "#123456", -1)).toBe(false);
  });

  it("blocks nothing on an empty design", () => {
    expect(isColorBlockedByCap([], "#000000", 4)).toBe(false);
  });
});
