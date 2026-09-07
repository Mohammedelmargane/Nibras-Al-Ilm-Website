// Loader that registers the pinned `DesignFont` binaries for **canvas** use (SPEC §5.8 item 6,
// ADR-001). These are shipped under `public/fonts/` and are the same bytes the server shapes from
// in Phase 4 — never CDN-loaded at runtime. This is deliberately NOT `next/font`: that self-hosts
// the DOM-chrome fonts (`frontend/app/fonts.ts`), whereas Fabric shapes on a `<canvas>`, which
// only sees a family once its `FontFace` is added to `document.fonts`. Registering the family here
// is what lets the editor's `fillText` fast path shape Arabic correctly (§5.5).

export type DesignFontAsset = {
  // The family string Fabric uses as `fontFamily`; matches the seeded `DesignFont.family_name`.
  family: string;
  // Public path (or a `DesignFont.file_path`) to the woff2 binary — the same pinned file on both
  // tiers.
  url: string;
};

// The four families shipped in `public/fonts/`, the twin of the seeded `DesignFont` rows. This is
// a deployment manifest of bundled assets — like the hardcoded families in `app/fonts.ts` — not
// rule-engine data (Rule 4 governs colours/methods/prices). It is no longer the whole set: since
// phase-7 T14c the callers build their list with `designFontAssets` from the
// `GET /configurator/fonts` rows, and this is the floor that list starts from.
export const BUNDLED_DESIGN_FONTS: readonly DesignFontAsset[] = [
  { family: "Cairo", url: "/fonts/cairo.woff2" },
  { family: "Amiri", url: "/fonts/amiri.woff2" },
  { family: "Tajawal", url: "/fonts/tajawal.woff2" },
  { family: "Roboto", url: "/fonts/roboto.woff2" },
];

// CSS `format()` keywords for the containers `core/fonttype` accepts on upload. The bundled four
// are all woff2, so this only began to matter when the shop could upload its own: declaring
// `format("woff2")` over a TTF makes the browser discard the source unread, and the customer would
// then design against a substitute face — the §5.8-6 divergence, arriving through a file picker.
const FORMAT_BY_EXTENSION: Record<string, string> = {
  woff2: "woff2",
  woff: "woff",
  ttf: "truetype",
  otf: "opentype",
};

/**
 * The `src` descriptor for a `FontFace`, carrying a `format()` hint only for a container we
 * recognise.
 *
 * Omitting it otherwise is deliberate, and the asymmetry is the point: a *wrong* `format()` is
 * fatal — the browser discards the source unread — while *no* `format()` only means it sniffs the
 * bytes, which the server has already judged by magic number before storing them (§13.6). The
 * extension is read from the path alone, so a query string (a signed URL, a cache buster) cannot
 * hide it.
 */
export function fontFaceSource(url: string): string {
  const path = url.split(/[?#]/)[0];
  const extension = path.slice(path.lastIndexOf(".") + 1).toLowerCase();
  const format = FORMAT_BY_EXTENSION[extension];
  return format ? `url(${url}) format("${format}")` : `url(${url})`;
}

/**
 * The faces a canvas should register: the bundled floor, plus every family the shop has added.
 *
 * **Bundled first, and a bundled family wins.** Those four binaries are the same pinned bytes the
 * seeded rows point at — the seed writes them into storage and refuses to seed on a hash mismatch
 * (phase-7 T12) — so preferring `public/fonts/` for them costs nothing and saves a round trip
 * through the storage mount. A family name is unique on the row (`admin.font_family_taken`), so a
 * shop font can never be a second face for a bundled family: the de-duplication keeps a guarantee
 * rather than resolving a conflict.
 *
 * A row with no `file_path` is skipped rather than registered as a face that cannot load.
 */
export function designFontAssets(
  rows: readonly { family_name: string; file_path: string }[],
): DesignFontAsset[] {
  const assets = [...BUNDLED_DESIGN_FONTS];
  const seen = new Set(assets.map((asset) => asset.family));
  for (const row of rows) {
    if (!row.file_path || seen.has(row.family_name)) continue;
    seen.add(row.family_name);
    assets.push({ family: row.family_name, url: row.file_path });
  }
  return assets;
}

// One in-flight/settled load per family+url, so repeat calls (re-renders, re-mounts) never fetch
// or re-register a face twice.
const loads = new Map<string, Promise<void>>();

// Registers one font as a canvas `FontFace`. SSR-safe: with no `document` (server render) it
// resolves immediately — the canvas only exists in the browser. Idempotent per family+url.
export function loadDesignFont({ family, url }: DesignFontAsset): Promise<void> {
  if (typeof document === "undefined") return Promise.resolve();
  // NUL as the separator, written as an escape rather than as the raw byte it was until phase-7
  // T14c: a literal control character made this file *binary* to git and to `grep -I`, so every
  // change to it since Phase-5 T7 was invisible in a diff and the file never turned up in a search.
  // The character itself is the right choice and is kept — it cannot occur in a family name or a
  // URL, so no two (family, url) pairs can collide on one key.
  const key = `${family}\u0000${url}`;
  let load = loads.get(key);
  if (!load) {
    load = new FontFace(family, fontFaceSource(url)).load().then((face) => {
      document.fonts.add(face);
    });
    loads.set(key, load);
  }
  return load;
}

// Registers every asset (default: the bundled four). T8 awaits this before initialising Fabric so
// the first render already shapes with the design fonts rather than a fallback.
export function loadDesignFonts(
  assets: readonly DesignFontAsset[] = BUNDLED_DESIGN_FONTS,
): Promise<void> {
  return Promise.all(assets.map(loadDesignFont)).then(() => undefined);
}

// A probe string for `document.fonts.load`, written as escapes so this source carries no literal
// glyphs (the same convention `lib/arabic.ts` follows for its block table). Covers an Arabic letter
// that takes four contextual forms, one that ligates, two combining tashkeel marks, and a Latin
// letter and a digit — so a "loaded" answer means the face really can shape what the editor will
// ask it to, not just that some subset arrived.
const COVERAGE_PROBE = "اللهَّAa1";

// The font sizes a shorthand is actually built at. `fabric.Text.CACHE_FONT_SIZE` is the size every
// measurement is taken at (400 in v6.9.1), and rendering uses the object's own size — and
// `document.fonts.load` keys on the whole shorthand, so a face loaded at one size is not reported
// as loaded at another. 50 is `DEFAULT_FONT_SIZE_MM`, the size a new text object is created at.
const PROBE_SIZES_PX = [400, 50] as const;

// Register the pinned faces **and wait until the browser will actually shape with them**.
//
// `loadDesignFonts` alone is not enough. It resolves when each `FontFace` binary has decoded, but
// the font set is what a `<canvas>` consults, and a measurement taken between `add()` and the set
// settling is taken against a substitute face — which is exactly the kind of wrong number §5.8-6
// exists to prevent, since the shipped binary *is* the metric. So: register, then ask the font set
// to resolve every shorthand the editor will use, then wait for the set as a whole.
//
// SSR-safe: with no `document` this is the plain registration promise, which itself resolves
// immediately on the server.
export function designFontsReady(
  assets: readonly DesignFontAsset[] = BUNDLED_DESIGN_FONTS,
): Promise<void> {
  const registered = loadDesignFonts(assets);
  if (typeof document === "undefined") return registered;
  return registered
    .then(() =>
      Promise.all(
        assets.flatMap((asset) =>
          PROBE_SIZES_PX.map((size) =>
            // A family the browser cannot resolve rejects rather than resolving empty, and one
            // missing face must not stop the others from being awaited.
            document.fonts.load(`${size}px "${asset.family}"`, COVERAGE_PROBE).catch(() => []),
          ),
        ),
      ),
    )
    .then(() => document.fonts.ready)
    .then(() => undefined);
}
