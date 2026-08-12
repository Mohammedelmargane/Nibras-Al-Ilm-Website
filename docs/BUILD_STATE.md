# BUILD_STATE

## Current position
Phase: 1 — Foundation and Catalogue (planned; see docs/phases/phase-1.md)
Last completed task: none
Next task: T1 — repo scaffolding, tooling, Makefile, env, SETUP skeleton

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

### Phase 1 decisions (2026-08-13, resolving docs/phases/phase-1.md §4)
- **Auth (Q1):** httpOnly, SameSite session cookies backed by a Redis session store,
  with CSRF tokens on session-cookie routes (SPEC §13.7). No JWT.
- **Schema scope (Q2):** the initial migration creates only the Phase-1 subset —
  Category, Product, ProductVariant, ProductImage, PriceTier, User, Address, Setting.
  Configurator/design/order/cart tables are added via additive Alembic migrations in
  their own phases. No placeholder tables for future phases.
- **Currency precision (Q3):** money stored as integers in dirham = 1/1000 LYD (scale
  factor 1000, 3 decimal places). Scale factor documented in a `Setting` row and in
  `.env.example`. No floats or Decimal-as-currency columns.
- **Guest scope (Q4):** Phase 1 delivers guest sessions (proceed without an account) and
  the User/Address plumbing only. Guest order lookup (order# + phone, §13.8) lands in
  Phase 2 with orders.
- **Variants/tiers (Q5):** ProductVariant and PriceTier tables and admin CRUD for their
  stored fields ship in Phase 1, but no pricing math — that is Phase 2 (Rule 2 / §4).
  Product pages display `base_price` as a hint only.
- **Product images (Q6):** build the `StorageBackend` interface + local-FS impl now;
  admin image upload persists the URL only, never base64 (§13.3).
- **Deploy artefacts (Q7):** systemd units, Caddyfile and backup script are deferred to
  Phase 7 hardening. Phase 1 ships a working dev environment + `SETUP.md` only.
- **SEO depth (Q8):** minimal per-page title/OG metadata in Phase 1; sitemap.xml,
  robots.txt and JSON-LD `Product` schema deferred to Phase 7.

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