# BUILD_STATE

## Current position
Phase: 0 — setup
Last completed task: none
Next task: environment scaffolding

## Completed tasks
(none yet)

## Decisions made
- No Docker. Native dev setup; systemd + Caddy in production.
- Database: PostgreSQL 16 local, database `nibras_dev`, role `nibras`.
- Arabic text rendering — two-tier architecture (ADR-001, supersedes SPEC §5.5):
  native browser shaping via `fabric.Textbox` in the editor, harfbuzz shaping →
  glyph outlines server-side for production artefacts. The proof PDF is generated
  by the production pipeline, so the existing proof-approval gate is the
  reconciliation point for any client/server shaping divergence. A `TextShaper`
  interface is defined in the frontend from the start, with `NativeShaper` as the
  only implementation, so `HarfbuzzShaper` can drop in if needed.
  Detail, guardrails and Phase 3 acceptance criteria: `docs/decisions/ADR-001-arabic-text.md`.

## Known gaps / deferred
- No curved/arc Arabic text at launch (text-on-path breaks shaping in Fabric.js).
- Cross-browser verification of Arabic shaping incomplete — 2 of 4 engines done as of
  2026-08-13. Chromium 151 and Firefox 153 pass every check, and the §5.8 guardrail
  breakages (per-char styles, charSpacing, justify, path) reproduce identically in both,
  so those guardrails are engine-independent rather than Chromium workarounds. Safari
  desktop and Safari on iOS are still untested and need Apple hardware — WebKit on Linux
  is not a substitute, it shapes with HarfBuzz like the other two rather than CoreText.
  Still blocks Phase 3 acceptance. To run it: open `spike/arabic-canvas.html` in the
  browser under test (self-contained, no server or network) and read the results table
  and user-agent banner it prints. Detail in `docs/decisions/ADR-001-arabic-text.md`.
- Server shaping stack not yet chosen (harfbuzzjs in Node vs `uharfbuzz` +
  `fontTools` in Python). Decided in Phase 4.

## Deviations from spec
(none yet)