# Stole preview assets — PLACEHOLDERS

**Both files in this directory are generated stand-ins, not final artwork.** Real stole artwork is a
**shop deliverable before launch** (phase-5 Q10, `docs/phases/phase-5.md`).

SPEC §5.6 is explicit that a flat fill "looks synthetic and undersells the product", so the
configurator composites three layers instead. That compositing is built and working; what it is
currently drawing is a plain rectangle and a procedural fold texture. Nobody has drawn the real
thing yet, and shipping to customers against these placeholders would be shipping the synthetic look
§5.6 rules out.

## The two files

| File | What it is | Consumed as |
| --- | --- | --- |
| `silhouette.svg` | The stole's outline. **Recoloured at runtime** — every leaf's `fill` is overwritten with the selected `stole_base.hex` (Rule 4), so the fill committed in the file is never seen. | Layer 1 |
| `fold-overlay.png` | Fabric shadows, folds and texture. **One asset serves every stole colour** (§5.6). | Layers 2 and 3 |

Regenerate the placeholders with `npm run gen:stole-assets` (`frontend/scripts/gen-stole-assets.mjs`).

## Replacing them with real artwork

**Dropping new files at these two paths is the entire change — no code moves.** The paths are the
only thing the code knows: `STOLE_SILHOUETTE_SRC` and `STOLE_FOLD_OVERLAY_SRC` in
`frontend/lib/canvas/stole-preview.ts`.

What a replacement has to satisfy:

1. **Both assets cover the same extent.** The overlay is clipped to the silhouette's shape, so it
   should be authored over the silhouette's full bounding box. Anything outside the silhouette is
   clipped away, not drawn.
2. **The overlay must be near-white.** It is composited with `globalCompositeOperation = "multiply"`,
   and multiply against white is a no-op. A near-white texture darkens only where a fold is, which is
   what lets one asset work over the lightest and the darkest stole alike. A mid-grey asset would
   wash every colour out and make the dark stoles unreadable. Greyscale is sufficient; the current
   placeholder sits between about 192 and 247.
3. **Both are stretched non-uniformly onto each panel.** One asset has to serve a 250 × 1600 side
   strip *and* a 450 × 450 back yoke — a 6.4:1 against a 1:1 — so no single asset preserves both
   aspects. Author shapes and textures that survive the stretch: soft gradients and simple outlines
   do, fixed-radius corners and lettering do not. (If the shop later wants per-panel-role artwork,
   that is a code change, not an asset swap.)
4. **The silhouette's fill is overwritten.** Use one solid fill; gradients, strokes and embedded
   raster fills will be flattened to the stole colour or lost.
5. **Keep them small.** They are static assets on the `/configure` route, which carries a §14
   interactive-within-3-seconds budget on a mid-range Android over 4G.

Nothing here reaches a print file. Every object the preview builds is `excludeFromExport: true`, so
it is excluded from `canvas.toJSON()`, from the §13.1 validator payload and from the §6 production
artefacts (Hard Rule 1).
