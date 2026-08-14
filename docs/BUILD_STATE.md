# BUILD_STATE

## Current position
Phase: 1 — Foundation and Catalogue (in progress; see docs/phases/phase-1.md)
Last completed task: T2 — backend app skeleton, settings, logging, health
Next task: T3 — catalogue + commerce-support models and initial migration

## Completed tasks
- **T2 — Backend app skeleton, settings, logging, health** (2026-08-14).
  Stood up the FastAPI backend under `backend/app/`: `main.py` (app + lifespan that
  configures logging, CORS from settings, health router included), `core/config.py`
  (Pydantic-settings `Settings` mapping every `.env.example` key — the sole `os.environ`
  boundary; dev defaults so `Settings()` loads without a `.env`; `cors_origins` property
  splits the comma list), `core/logging.py` (structlog JSON renderer + `redact_pii`
  processor masking password/secret/token/csrf/auth/cookie/session/email/phone keys,
  recursively — SPEC §13.7), `core/storage.py` (`StorageBackend` ABC +
  `LocalStorageBackend`; synchronous FS IO, URL-only returns never base64 §13.3, key
  traversal rejected, `get_storage()` factory errors on unknown backend), `db/base.py`
  (`Base` declarative + `target_metadata` anchor — no tables yet), `db/session.py` (async
  engine + `async_sessionmaker` + `get_session` dependency), `db/redis.py` (`get_redis`
  async client factory), `api/health.py` (`GET /health` probing DB/Redis/storage in
  isolation; each failure reported as `{status: down, detail}` rather than raised; 200/ok
  when all up, 503/degraded otherwise — SPEC §14). Alembic infra: `alembic.ini` (url blank,
  injected from settings), async `migrations/env.py` (offline + online via `run_sync`,
  `target_metadata` from `db/base`), `script.py.mako`, empty `versions/`. Tests (9, all
  green): config defaults/cors split, storage roundtrip + traversal guard + URL-not-base64,
  logging redaction incl. nested, and `/health` structure + status/summary agreement.
  `pyproject.toml` now discovers the `app` package via `packages.find`. No models, no auth,
  no upload endpoint, no pricing — those are T3/T4/T6. Verified: `make lint` and `make test`
  green; `alembic upgrade head --sql` runs; live `/health` returns 503 degraded when local
  Postgres is absent (Redis + storage up), demonstrating clean per-dependency failure.

- **T1 — Repo scaffolding, tooling, Makefile, env, SETUP skeleton** (2026-08-13).
  Added the dev-environment harness: `Makefile` (install/dev-api/dev-web/migrate/seed/
  test/lint/format/clean + best-effort `lint-changed` for the editor hook), `.env.example`
  (every key documented, incl. `CURRENCY_MINOR_UNIT_SCALE=1000`), `SETUP.md` (clean-machine,
  no-Docker), `README.md`, `.editorconfig`, `.nvmrc`, extended `.gitignore`.
  `backend/pyproject.toml` (runtime + `[dev]` deps, ruff + pytest config, empty package set
  so `pip install -e ".[dev]"` works before any app code) and `backend/.python-version`.
  `frontend/package.json` (Next 15 / React 19 / next-intl / TanStack Query / Zod / Tailwind
  3.4; Fabric v6 pinned exact `6.5.4`, unused until Phase 3), `tsconfig.json` (strict),
  minimal flat `eslint.config.mjs`, `.prettierrc.json`. Deleted the four tracked
  `:Zone.Identifier` cruft files. No application, model, component, or migration code — those
  belong to T2/T3/T8. Verified: `make install`, `make lint`, `make test` all green.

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

### Phase 1 decisions (2026-08-14, during T2)
- **`.env` location:** a single `.env` at the repo root (per SETUP.md / `.env.example`),
  shared by backend and frontend. `app/core/config.py` anchors `env_file` to an absolute
  path so it loads regardless of cwd (`make dev-api` runs uvicorn from `backend/`).
- **`/health` criticality model:** dependencies are classified **critical** vs
  **non-critical** — database is critical; Redis and storage are non-critical. Overall
  status: any critical down → `"unhealthy"`/HTTP 503; only non-critical down →
  `"degraded"`/HTTP 200; all up → `"healthy"`/HTTP 200. Each dependency reports its own
  `critical` flag. **Supersedes T2's original "503 if any dependency is down" behaviour.**
  New dependencies default to non-critical unless the app cannot serve without them.
  Recorded in `docs/CONVENTIONS.md` §3.

## Known gaps / deferred
- No curved/arc Arabic text at launch (text-on-path breaks shaping in Fabric.js).
- Cross-browser verification of Arabic shaping incomplete — 2 of 4 engines done as of
  2026-08-13. Chromium 151 and Firefox 153 pass every check, and the §5.8 guardrail
  breakages (per-char styles, charSpacing, justify, path) reproduce identically in both,
  so those guardrails are engine-independent rather than Chromium workarounds. Safari
  desktop and Safari on iOS are still untested and need Apple hardware — WebKit on Linux
  is not a substitute, it shapes with HarfBuzz like the other two rather than CoreText.
  Blocks Phase 3 acceptance only — not Phase 1 or Phase 2, neither of which touches the
  canvas editor. To run it: open `spike/arabic-canvas.html` in the
  browser under test (self-contained, no server or network) and read the results table
  and user-agent banner it prints. Detail in `docs/decisions/ADR-001-arabic-text.md`.
- Server shaping stack not yet chosen (harfbuzzjs in Node vs `uharfbuzz` +
  `fontTools` in Python). Decided in Phase 4.
- `npm install` reports advisories from transitive/pinned deps of the fresh frontend
  (as of 2026-08-13: 1 critical node-tar, high in postcss/sharp/fabric, moderate next-intl).
  Not fixed in T1 because `npm audit fix --force` would break the SPEC-required exact Fabric
  v6 pin and the framework majors. Fabric advisories are dormant (unused until Phase 3);
  revisit dep bumps during Phase 7 hardening and re-check Fabric before Phase 3.
- Local dev Python is 3.14; the project targets 3.12+ (`.python-version` pins `3.12`). All
  deps incl. `asyncpg` built cleanly on 3.14 here — no action needed, just noting the drift.

## Deviations from spec
(none yet)