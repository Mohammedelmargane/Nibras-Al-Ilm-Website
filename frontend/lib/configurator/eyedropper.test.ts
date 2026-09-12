import { describe, expect, it } from "vitest";

import { eyeDropperSupported, pickColour, type EyeDropperHost } from "./eyedropper";

// §5.1's eyedropper is Chromium-only, so the two cases that matter are "absent" and "cancelled" —
// both of which have to be ordinary outcomes rather than errors. A host object stands in for the
// global, which is what lets these run without a DOM.

const withEyeDropper = (open: () => Promise<{ sRGBHex: string }>): EyeDropperHost => ({
  EyeDropper: class {
    open = open;
  },
});

describe("eyeDropperSupported", () => {
  it("is false where the browser has no EyeDropper", () => {
    // Firefox and Safari. The control must be absent, not present and broken.
    expect(eyeDropperSupported({})).toBe(false);
  });

  it("is true where it does", () => {
    expect(eyeDropperSupported(withEyeDropper(async () => ({ sRGBHex: "#123456" })))).toBe(true);
  });

  it("is not fooled by a non-callable property of the same name", () => {
    expect(eyeDropperSupported({ EyeDropper: undefined })).toBe(false);
  });
});

describe("pickColour", () => {
  it("returns the picked colour", async () => {
    const host = withEyeDropper(async () => ({ sRGBHex: "#C9A227" }));
    await expect(pickColour(host)).resolves.toBe("#C9A227");
  });

  it("returns null when the customer cancels", async () => {
    // `open()` rejects with AbortError on Escape or a click away — the ordinary path, so it must
    // not surface as an error or leave an unhandled rejection behind.
    const host = withEyeDropper(async () => {
      throw Object.assign(new Error("cancelled"), { name: "AbortError" });
    });
    await expect(pickColour(host)).resolves.toBeNull();
  });

  it("returns null rather than throwing where the API is absent", async () => {
    await expect(pickColour({})).resolves.toBeNull();
  });

  it("treats an empty result as no pick", async () => {
    const host = withEyeDropper(async () => ({ sRGBHex: "" }));
    await expect(pickColour(host)).resolves.toBeNull();
  });
});
