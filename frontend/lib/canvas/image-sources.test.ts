// `lib/canvas/image-sources` — reading and replacing the image addresses in a serialized canvas.
//
// Why this exists: `assets/` is a signed storage prefix (SPEC §13.5, phase-7 T10), so a canvas the
// browser held on to — a §5.3 history snapshot, or the design carried across a stole-style remount
// — can carry an address whose signature has expired. These are the two pure halves of recovering
// from that: which assets to re-ask the server about, and how to put the answers back.

import { describe, expect, it } from "vitest";

import { imageAssetIds, withImageSources, type CanvasDocument } from "./image-sources";

const canvas = (...objects: unknown[]): CanvasDocument => ({ version: "6.0.0", objects });

const image = (assetId: unknown, src = "http://api.test/media/assets/a.png?exp=1&sig=old") => ({
  type: "Image",
  assetId,
  src,
  left: 10,
  top: 20,
});

describe("imageAssetIds", () => {
  it("reads every image's assetId, de-duplicated and in canvas order", () => {
    const doc = canvas(
      { type: "Textbox", text: "خريج" },
      image("a-1"),
      image("a-2"),
      image("a-1"),
    );
    expect(imageAssetIds(doc)).toEqual(["a-1", "a-2"]);
  });

  it("matches the type tag case-insensitively, as the backend's object_type does", () => {
    expect(imageAssetIds(canvas({ ...image("a-1"), type: "image" }))).toEqual(["a-1"]);
  });

  it("ignores an image with no usable assetId — there is nothing to re-ask about", () => {
    const doc = canvas(image(undefined), image(""), image(42), image(true));
    expect(imageAssetIds(doc)).toEqual([]);
  });

  it("tolerates a malformed document rather than throwing at it", () => {
    expect(imageAssetIds(null)).toEqual([]);
    expect(imageAssetIds(undefined)).toEqual([]);
    expect(imageAssetIds({ objects: "not a list" } as CanvasDocument)).toEqual([]);
    expect(imageAssetIds(canvas(null, "text", ["nested"]))).toEqual([]);
  });
});

describe("withImageSources", () => {
  it("replaces the src of each image whose asset is in the map", () => {
    const doc = canvas({ type: "Textbox", text: "خريج" }, image("a-1"), image("a-2"));
    const fresh = withImageSources(doc, new Map([["a-1", "http://api.test/fresh.png?sig=new"]]));

    const objects = fresh.objects as Record<string, unknown>[];
    expect(objects[1].src).toBe("http://api.test/fresh.png?sig=new");
    // No fresher URL was obtained for `a-2`, so its address is left alone: a picture that may
    // still load from the browser's cache must not be blanked.
    expect(objects[2].src).toBe("http://api.test/media/assets/a.png?exp=1&sig=old");
  });

  it("leaves everything but the src alone — placement is the canvas's, not this function's", () => {
    const doc = canvas(image("a-1"));
    const fresh = withImageSources(doc, new Map([["a-1", "http://api.test/fresh.png"]]));

    const object = (fresh.objects as Record<string, unknown>[])[0];
    expect(object).toMatchObject({ type: "Image", assetId: "a-1", left: 10, top: 20 });
    expect(fresh.version).toBe("6.0.0");
  });

  it("does not mutate the document it was given", () => {
    const doc = canvas(image("a-1"));
    const before = (doc.objects as Record<string, unknown>[])[0].src;

    withImageSources(doc, new Map([["a-1", "http://api.test/fresh.png"]]));

    expect((doc.objects as Record<string, unknown>[])[0].src).toBe(before);
  });

  it("returns the document itself when there is nothing to replace", () => {
    const doc = canvas(image("a-1"));
    expect(withImageSources(doc, new Map())).toBe(doc);
  });

  it("never touches a non-image object", () => {
    const doc = canvas({ type: "Textbox", assetId: "a-1", src: "keep-me" });
    const fresh = withImageSources(doc, new Map([["a-1", "http://api.test/fresh.png"]]));
    expect((fresh.objects as Record<string, unknown>[])[0].src).toBe("keep-me");
  });
});
