import { describe, expect, it } from "vitest";

import { BUNDLED_DESIGN_FONTS, designFontAssets, fontFaceSource } from "./design-fonts";

// The two pure decisions behind registering a shop-uploaded family with the canvas (phase-7 T14c).
//
// The gap these close: `TextTool` has always listed every active `DesignFont`, while the canvas
// registered only the four bundled binaries — so a family the shop uploaded was selectable and
// never in `document.fonts`, and Fabric measured it against a substitute while the server quoted,
// validated and printed the real one. That divergence is what §5.8-6 exists to prevent.

describe("fontFaceSource", () => {
  it("declares the format for a container the browser is told about", () => {
    expect(fontFaceSource("/fonts/cairo.woff2")).toBe('url(/fonts/cairo.woff2) format("woff2")');
    expect(fontFaceSource("/f/x.woff")).toBe('url(/f/x.woff) format("woff")');
    // The CSS keywords are not the extensions.
    expect(fontFaceSource("/f/x.ttf")).toBe('url(/f/x.ttf) format("truetype")');
    expect(fontFaceSource("/f/x.otf")).toBe('url(/f/x.otf) format("opentype")');
  });

  it("is case-insensitive about the extension", () => {
    expect(fontFaceSource("/f/X.WOFF2")).toBe('url(/f/X.WOFF2) format("woff2")');
  });

  it("omits the format rather than guessing one", () => {
    // A wrong `format()` is fatal — the browser discards the source unread — while no `format()`
    // only means it sniffs the bytes, which the server already judged by magic number (§13.6).
    expect(fontFaceSource("/f/mystery")).toBe("url(/f/mystery)");
    expect(fontFaceSource("/f/x.bin")).toBe("url(/f/x.bin)");
  });

  it("reads the extension from the path, not from a query string", () => {
    // A signed URL (§13.5) carries `?exp=…&sig=…`; a cache buster carries anything at all.
    expect(fontFaceSource("https://cdn.example/f/x.ttf?exp=1&sig=abc.woff2")).toBe(
      'url(https://cdn.example/f/x.ttf?exp=1&sig=abc.woff2) format("truetype")',
    );
    expect(fontFaceSource("/f/x.woff2#v2")).toBe('url(/f/x.woff2#v2) format("woff2")');
  });
});

describe("designFontAssets", () => {
  const shopFont = { family_name: "Harness Serif", file_path: "/media/fonts/abc.ttf" };

  it("starts from the bundled floor, so an empty or failed list still draws", () => {
    expect(designFontAssets([])).toEqual([...BUNDLED_DESIGN_FONTS]);
  });

  it("adds a family the shop uploaded", () => {
    const assets = designFontAssets([shopFont]);
    expect(assets).toHaveLength(BUNDLED_DESIGN_FONTS.length + 1);
    expect(assets.at(-1)).toEqual({ family: shopFont.family_name, url: shopFont.file_path });
  });

  it("keeps the bundled binary when a row names a bundled family", () => {
    // The seeded rows point at storage copies of these same pinned bytes, so `public/fonts/` is
    // the cheaper source for them and there must never be two faces for one family.
    const bundled = BUNDLED_DESIGN_FONTS[0];
    const assets = designFontAssets([
      { family_name: bundled.family, file_path: "/media/fonts/other.woff2" },
    ]);
    expect(assets).toEqual([...BUNDLED_DESIGN_FONTS]);
    expect(assets.filter((asset) => asset.family === bundled.family)).toHaveLength(1);
  });

  it("registers a repeated shop family once", () => {
    const assets = designFontAssets([shopFont, { ...shopFont, file_path: "/media/fonts/zzz.ttf" }]);
    expect(assets.filter((asset) => asset.family === shopFont.family_name)).toHaveLength(1);
  });

  it("skips a row with no file, rather than registering a face that cannot load", () => {
    expect(designFontAssets([{ family_name: "Nowhere", file_path: "" }])).toEqual([
      ...BUNDLED_DESIGN_FONTS,
    ]);
  });

  it("does not mutate the bundled manifest", () => {
    const before = BUNDLED_DESIGN_FONTS.length;
    designFontAssets([shopFont]);
    expect(BUNDLED_DESIGN_FONTS).toHaveLength(before);
  });
});
