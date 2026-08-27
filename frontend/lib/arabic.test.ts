import { describe, expect, it } from "vitest";

import { cssFont, isArabic, measureArabicText } from "./arabic";

// §5.8 item 7 makes Arabic detection **one shared function**, and this module is the frontend twin
// of `backend/app/core/arabic.py`. The two tiers gate on it independently — the editor hides the
// letter-spacing control and disables justify/curve, the validator rejects `design.arabic_*` — so a
// disagreement means the UI offers something the server refuses. These cases are the block
// boundaries both files declare, so a drift in either list fails here.

describe("isArabic", () => {
  it("detects Arabic text", () => {
    expect(isArabic("مبروك")).toBe(true);
    expect(isArabic("نجمة")).toBe(true);
  });

  it("detects Arabic mixed into Latin", () => {
    // Mixed strings are the common case on a stole (a name beside a year) and must gate as Arabic.
    expect(isArabic("Class of مبروك")).toBe(true);
  });

  it("does not fire on Latin, Western digits or punctuation", () => {
    expect(isArabic("Class of 2026")).toBe(false);
    expect(isArabic("")).toBe(false);
    expect(isArabic("!@#$%^&*()")).toBe(false);
  });

  it("matches every block the backend declares, at its boundaries", () => {
    // The exact inclusive ranges in `_ARABIC_BLOCKS`: Arabic, Supplement, Extended-A, and
    // Presentation Forms A/B. Boundary code points catch an off-by-one in either tier's list.
    const blocks: ReadonlyArray<readonly [number, number]> = [
      [0x0600, 0x06ff],
      [0x0750, 0x077f],
      [0x08a0, 0x08ff],
      [0xfb50, 0xfdff],
      [0xfe70, 0xfeff],
    ];
    for (const [lo, hi] of blocks) {
      expect(isArabic(String.fromCodePoint(lo))).toBe(true);
      expect(isArabic(String.fromCodePoint(hi))).toBe(true);
      // Just outside the block must not match, or the ranges have drifted wider than the backend's.
      expect(isArabic(String.fromCodePoint(lo - 1))).toBe(false);
    }
  });

  it("does not fire on Hebrew or other RTL scripts outside the declared blocks", () => {
    expect(isArabic("שלום")).toBe(false);
  });
});

describe("cssFont", () => {
  it("quotes the family so a multi-word DesignFont name resolves", () => {
    expect(cssFont({ family: "Noto Naskh Arabic", sizePx: 30 })).toBe(
      'normal normal 30px "Noto Naskh Arabic"',
    );
  });

  it("carries weight and style through", () => {
    expect(cssFont({ family: "Cairo", sizePx: 12, weight: 700, style: "italic" })).toBe(
      'italic 700 12px "Cairo"',
    );
  });
});

describe("measureArabicText", () => {
  it("returns 0 without a DOM instead of throwing", () => {
    // The server render imports this module; §5.8-5 measurement is browser-only, so the SSR path has
    // to degrade quietly rather than crash the page. (This suite runs in the `node` environment, so
    // `document` really is absent here.)
    expect(measureArabicText("مبروك", { family: "Cairo", sizePx: 30 })).toBe(0);
  });

  it("measures the whole string in one call when a context is supplied", () => {
    // The §5.8-5 rule: one `measureText` over the complete string, never a sum of per-glyph widths —
    // that difference is what makes Fabric's box wrong for ligatures. A stub context records what it
    // was asked to measure, so the contract is checked without a browser.
    const seen: string[] = [];
    const context = {
      font: "",
      measureText(text: string) {
        seen.push(text);
        return { width: text.length * 7 };
      },
    } as unknown as CanvasRenderingContext2D;

    const width = measureArabicText("مبروك", { family: "Cairo", sizePx: 30 }, context);

    expect(seen).toEqual(["مبروك"]);
    expect(width).toBe(5 * 7);
    expect(context.font).toBe('normal normal 30px "Cairo"');
  });
});
