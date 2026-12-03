// The image addresses inside a serialized canvas, and how to replace them (SPEC §5.7, §13.5).
//
// `assets/` is a **signed** storage prefix (phase-7 T10): the URL Fabric draws a customer's photo
// from is a bearer credential with a deadline, minted by the server at read time. Every canvas that
// arrives *from* the server therefore carries fresh addresses — `app.api.designs._to_out` re-mints
// them on the way out. The exposure is the canvas that never leaves the browser: a §5.3 history
// snapshot replayed by undo, and the design carried across a stole-style remount. Both were
// captured from the live canvas, so their `src` is as old as the session.
//
// This module is the pure half of tolerating that: read the `assetId`s out of a serialized canvas,
// and return a copy with the addresses swapped. Fetching the replacements is `lib/api/assets`'s
// job and applying them is `StoleCanvas`'s; keeping the walk itself Fabric-free is what makes it
// unit-checkable off-DOM (CONVENTIONS §8).
//
// **Rule 3 is why this is safe to do on the client at all.** Neither tier ever dereferences a `src`
// — the validator resolves `assetId` and the renderer reads the bytes through the asset row's
// storage key (`app/core/fabric.py`). An address rewritten here changes what this screen draws and
// nothing about what prints.

// A serialized canvas as Fabric writes it — the same shape `lib/canvas/row-preview.ts` reads.
export interface CanvasDocument {
  objects?: unknown;
  [key: string]: unknown;
}

type CanvasObject = Record<string, unknown>;

// The Fabric type tags that carry an `assetId`. The twin of `app.core.fabric.IMAGE_TYPES`,
// lowercased at the comparison exactly as `object_type` lowercases there.
export const IMAGE_TYPES: readonly string[] = ["image"];

function canvasObjects(canvas: CanvasDocument | null | undefined): CanvasObject[] {
  const raw = canvas?.objects;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (object): object is CanvasObject =>
      typeof object === "object" && object !== null && !Array.isArray(object),
  );
}

function isImageObject(object: CanvasObject): boolean {
  return IMAGE_TYPES.includes(String(object.type ?? "").toLowerCase());
}

function assetIdOf(object: CanvasObject): string | null {
  const value = object.assetId;
  return typeof value === "string" && value.length > 0 ? value : null;
}

// Every asset referenced by an image on this canvas, de-duplicated, in the order they appear.
// An image with no usable `assetId` contributes nothing: there is no id to re-fetch, and its `src`
// is the only thing it ever had.
export function imageAssetIds(canvas: CanvasDocument | null | undefined): string[] {
  const seen = new Set<string>();
  for (const object of canvasObjects(canvas)) {
    if (!isImageObject(object)) continue;
    const assetId = assetIdOf(object);
    if (assetId !== null) seen.add(assetId);
  }
  return [...seen];
}

// A copy of `canvas` with each image's `src` replaced by `urls.get(assetId)`.
//
// Shallow-copies only what it rewrites, so the caller's document is untouched. An image whose asset
// is absent from the map keeps the address it has — a missing entry means "no fresher URL was
// obtained", which is not a reason to blank a picture that may still load from the browser's cache.
export function withImageSources(
  canvas: CanvasDocument,
  urls: ReadonlyMap<string, string>,
): CanvasDocument {
  const objects = canvas?.objects;
  if (!Array.isArray(objects) || urls.size === 0) return canvas;
  return {
    ...canvas,
    objects: objects.map((object) => {
      if (typeof object !== "object" || object === null || Array.isArray(object)) return object;
      const candidate = object as CanvasObject;
      if (!isImageObject(candidate)) return object;
      const assetId = assetIdOf(candidate);
      const src = assetId === null ? undefined : urls.get(assetId);
      return src === undefined ? object : { ...candidate, src };
    }),
  };
}
