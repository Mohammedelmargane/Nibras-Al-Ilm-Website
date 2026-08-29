// Regenerates the §5.6 stole preview **placeholders** in `public/stole/`.
//
//   node scripts/gen-stole-assets.mjs        (or: npm run gen:stole-assets)
//
// Phase-5 Q10: nobody has produced stole artwork, and §5.6 is explicit that a flat fill undersells
// the product. So the compositing is built against generated stand-ins, and real artwork is a shop
// deliverable before launch. This script exists so that "these are placeholders" is a fact anyone
// can re-derive rather than a claim in a comment — and so a designer replacing the two files can see
// exactly what contract the code expects them to meet (`public/stole/README.md`).
//
// Pure Node: the PNG is encoded here with the built-in `zlib`, so generating a placeholder costs the
// project no dependency.

// `Buffer` and `console` are imported rather than taken as globals: eslint lints this directory with
// the browser-facing config the rest of the frontend uses, and naming the Node modules is cheaper
// than teaching that config about a one-file exception.
import { Buffer } from "node:buffer";
import console from "node:console";
import { deflateSync } from "node:zlib";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const OUT_DIR = join(dirname(fileURLToPath(import.meta.url)), "..", "public", "stole");

// --- The silhouette ------------------------------------------------------------------------
// A square viewBox, because `fitToPanel` stretches the asset onto each panel non-uniformly and a
// square is the neutral starting shape for both a 250 x 1600 side strip and a 450 x 450 yoke. The
// fill is a placeholder: `StoleCanvas` overwrites every leaf's `fill` with `stole_base.hex` (Rule 4),
// so the value committed here is never what the customer sees.
const SILHOUETTE = `<?xml version="1.0" encoding="UTF-8"?>
<!--
  PLACEHOLDER (phase-5 Q10) — not final artwork. See public/stole/README.md.
  One shape, one solid fill. The fill is replaced at runtime with the stole colour's own hex.
-->
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="100" height="100">
  <path d="M0 0 H100 V100 H0 Z" fill="#808080" stroke-width="0"/>
</svg>
`;

// --- The fold overlay ----------------------------------------------------------------------
// Portrait, matching the side strip that dominates every seeded style. Small on purpose: it is
// stretched to the panel and blurred by that stretch anyway, so pixels here buy nothing.
const WIDTH = 256;
const HEIGHT = 1024;

// The asset is authored **near-white**. `multiply` against white is a no-op, so a near-white texture
// darkens only where a fold is and leaves the stole's tint alone everywhere else — which is what
// lets one overlay serve every colour, light and dark alike (§5.6). Pushing the base down towards
// mid-grey would wash every stole out and make the darkest one unreadable.
const BASE = 252;
// How far the deepest fold and the outermost edge may darken, in 8-bit levels.
const FOLD_DEPTH = 34;
const EDGE_DEPTH = 26;
// Folds hang along the strip's length, so they vary across the width. Two overlaid frequencies keep
// the cloth from reading as corduroy.
const FOLD_CYCLES = 3.5;
const FOLD_DETAIL_CYCLES = 8;
const FOLD_DETAIL_WEIGHT = 0.3;
// A slow drift down the length, so the folds are not perfectly parallel lines.
const DRIFT_CYCLES = 1.5;
const DRIFT_AMPLITUDE = 0.08;

const clamp255 = (value) => Math.max(0, Math.min(255, Math.round(value)));

function foldOverlayPixels() {
  const pixels = new Uint8Array(WIDTH * HEIGHT);
  for (let y = 0; y < HEIGHT; y += 1) {
    const v = y / (HEIGHT - 1);
    const drift = Math.sin(v * Math.PI * 2 * DRIFT_CYCLES) * DRIFT_AMPLITUDE;
    for (let x = 0; x < WIDTH; x += 1) {
      const u = x / (WIDTH - 1) + drift;

      // Two cosine bands: the fold itself, plus a finer ripple at a third of the weight.
      const main = 0.5 - 0.5 * Math.cos(u * Math.PI * 2 * FOLD_CYCLES);
      const detail = 0.5 - 0.5 * Math.cos(u * Math.PI * 2 * FOLD_DETAIL_CYCLES);
      const fold = (main + detail * FOLD_DETAIL_WEIGHT) / (1 + FOLD_DETAIL_WEIGHT);

      // A soft vignette so the cloth turns away at its edges instead of ending flat. Squared, so
      // the darkening stays in the outer band rather than creeping into the middle of the panel.
      const across = Math.abs(x / (WIDTH - 1) - 0.5) * 2;
      const along = Math.abs(y / (HEIGHT - 1) - 0.5) * 2;
      const edge = Math.max(across, along) ** 2;

      pixels[y * WIDTH + x] = clamp255(BASE - fold * FOLD_DEPTH - edge * EDGE_DEPTH);
    }
  }
  return pixels;
}

// --- A minimal 8-bit greyscale PNG encoder --------------------------------------------------
// Colour type 0 (greyscale), one byte per pixel: a third the size of RGB, and the browser expands it
// for us. Scanlines after the first use filter 2 (Up), which stores each row as its difference from
// the row above. The folds run along the strip's length, so consecutive rows are nearly identical
// and almost every difference is zero — that one line takes the file from ~37 KB to a few.

const crcTable = (() => {
  const table = new Int32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c;
  }
  return table;
})();

function crc32(buffer) {
  let c = 0xffffffff;
  for (const byte of buffer) c = crcTable[(c ^ byte) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length, 0);
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body), 0);
  return Buffer.concat([length, body, crc]);
}

function encodeGreyscalePng(pixels, width, height) {
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr.writeUInt8(8, 8); // bit depth
  ihdr.writeUInt8(0, 9); // colour type 0 — greyscale
  ihdr.writeUInt8(0, 10); // compression: deflate
  ihdr.writeUInt8(0, 11); // filter method 0
  ihdr.writeUInt8(0, 12); // no interlace

  const raw = Buffer.alloc((width + 1) * height);
  for (let y = 0; y < height; y += 1) {
    const row = y * (width + 1);
    raw[row] = y === 0 ? 0 : 2; // scanline filter: None for the first row, Up thereafter
    for (let x = 0; x < width; x += 1) {
      const value = pixels[y * width + x];
      const above = y === 0 ? 0 : pixels[(y - 1) * width + x];
      raw[row + 1 + x] = (value - above) & 0xff;
    }
  }

  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(raw, { level: 9 })),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

// --- Emit ------------------------------------------------------------------------------------

mkdirSync(OUT_DIR, { recursive: true });

const svgPath = join(OUT_DIR, "silhouette.svg");
writeFileSync(svgPath, SILHOUETTE);

const pngPath = join(OUT_DIR, "fold-overlay.png");
const png = encodeGreyscalePng(foldOverlayPixels(), WIDTH, HEIGHT);
writeFileSync(pngPath, png);

console.log(`wrote ${svgPath}`);
console.log(`wrote ${pngPath} (${WIDTH}x${HEIGHT}, ${png.length} bytes)`);
