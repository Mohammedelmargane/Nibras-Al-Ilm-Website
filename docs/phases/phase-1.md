# Phase 1 — Foundation and Catalogue

Planning document. No implementation code is written in this session.

Scope reference: SPEC §15 "Phase 1 — Foundation and Catalogue". Supporting sections
§1 (stack), §2 (business context), §3 (domain model), §11 (admin), §12 (i18n/RTL),
§13 (security), §14 (non-functional), §16 (deliverables).

---

## 1. Verification of the previous phase

The execution plan in SPEC §15 begins at Phase 1, so **there are no §15 acceptance
criteria for Phase 0.** Phase 0 was a research/setup phase. Verifying it against what it
was actually meant to produce (BUILD_STATE + ADR-001):

| Item | State | Evidence |
|---|---|---|
| Arabic-rendering decision resolved | **PASS** | `docs/decisions/ADR-001-arabic-text.md` — Status: Accepted. Two-tier architecture settled; supersedes SPEC §5.5. |
| Reproducible Arabic spike | **PASS** | `spike/arabic-canvas.html` (self-contained), `spike/FINDINGS.md`. Chromium 151 + Firefox 153 pass 5/5; §5.8 breakages reproduce in both, proving they are engine-independent. |
| Cross-browser Arabic verification | **PARTIAL — 2 of 4 engines** | ADR-001 open item. Safari desktop and Safari on iOS untested (need Apple hardware). **This blocks Phase 3 acceptance, not Phase 1.** |
| Environment scaffolding (BUILD_STATE "next task") | **NOT DONE** | No `package.json`, `pyproject.toml`, `Makefile`, `.env.example`, `SETUP.md`, and no `backend/`/`frontend/` trees exist. Verified by directory listing. |

### What does not pass / carried into Phase 1
- **No project scaffolding exists.** The repo currently holds only `docs/`, `spike/`,
  and `.claude/`. Every deliverable in SPEC §16 is still outstanding. This is expected:
  SPEC §15 folds "project scaffolding" into Phase 1 itself, so Phase 1 starts from a
  bare repo. Captured as Task 1.
- **`SETUP.md` does not exist.** `docs/` has `CLAUDE_CODE_SETUP.md` and `RUNBOOK.md`,
  which are not the SPEC §16 clean-machine `SETUP.md` deliverable. Phase 1 acceptance
  explicitly requires `make dev-api`/`make dev-web` to work "following SETUP.md", so this
  is a hard Phase-1 output (Task 1 / Task 11).
- **Safari + iOS Arabic verification still open.** Does **not** block starting or
  accepting Phase 1 (no canvas/configurator work here). It remains a Phase 3 gate and is
  tracked in ADR-001. No action required in Phase 1 beyond leaving the gate documented.

### Repo hygiene (minor, non-blocking)
- Windows `:Zone.Identifier` alternate-data-stream files are checked in beside several
  docs (`SPEC.md:Zone.Identifier`, etc.). Recommend deleting and adding a `.gitignore`
  rule during Task 1. Not a phase gate.

**Conclusion:** nothing blocks starting Phase 1. The only open Phase-0 item (Safari/iOS)
is a Phase-3 gate and is safely deferred.

---

## 2. Hard Rules this phase touches

From CLAUDE.md "Hard Rules" and SPEC §0. Phase 1 has no canvas or pricing engine, so
several rules are touched only in their data-modelling form — but the ones below must be
honoured now because retrofitting them later is expensive or forbidden.

- **Rule 5 — Arabic/RTL is built in, never retrofitted (primary rule this phase).**
  Locale routing, `<html dir>`, next-intl message files, and Tailwind **logical
  properties only** (`ms-/me-/ps-/pe-/start-/end-`) must be correct from the first
  component. No `ml-/mr-/left-/right-/text-left/text-right` anywhere. Arabic is the
  default locale.
- **"All user-facing strings in message files — no literals in components."** (CLAUDE.md
  stack rule.) Applies to every storefront and admin string built this phase, including
  error and validation messages.
- **Rule 4 — Rules come from database rows; no hardcoded colour/method/price names.**
  Phase 1 builds the catalogue tables that later rules read from. No `if (color === ...)`
  and no hardcoded price/method literals introduced in seed or CRUD code.
- **"Money as integers in minor units, never floats."** (CLAUDE.md stack rule / SPEC §2.)
  `base_price`, `price_delta`, `unit_price` on catalogue tables are integer minor units
  (dirham) from the first migration. No float or `Decimal`-as-currency columns.
- **Rule 2 — Prices are always recomputed server-side (touched, not implemented).** No
  `PricingService` in Phase 1, but catalogue prices displayed on the storefront are
  display hints. Do not build any client-side pricing formula; product pages render the
  stored `base_price` only as a display value.

**Not touched this phase** (no code should reference them yet): Rule 1 (canvas is not a
print file), Rule 3 (design-payload re-validation), Rule 6 (Fabric owns geometry / Zustand
owns config). No configurator, canvas, Fabric, or Zustand code belongs in Phase 1.

---

## 3. Task breakdown

Eleven tasks, each ~200–400 lines. Backend and frontend split so a task stays reviewable.
"Lines" is code + config, excluding generated lockfiles.

Dependency graph:
```
T1 ─┬─ T2 ── T3 ─┬─ T4 ─┬─ T6
    │            ├─ T5  │
    │            └─ T7 ─┘
    └─ T8 ─┬─ T9  (needs T5)
           └─ T10 (needs T4, T6)
T11 depends on all
```

### T1 — Repo scaffolding, tooling, Makefile, env, SETUP skeleton
- **Files:** `Makefile`, `.gitignore` (extend), `.env.example`, `SETUP.md`,
  root `README.md`, `backend/pyproject.toml` (or `requirements.txt` + venv),
  `frontend/package.json` (pin Next 15, React 19, TS strict, Tailwind, next-intl,
  TanStack Query, Zod; Fabric v6 pinned but unused until Phase 3), `backend/.python-version`,
  editorconfig/lint config stubs; delete `:Zone.Identifier` cruft.
- **Spec:** §1 (stack + no-Docker dev), §15 acceptance (`make dev-api`/`make dev-web`),
  §16 (SETUP.md, .env.example, Makefile).
- **Depends on:** none.
- **Verify:** `make dev-api` and `make dev-web` start on a clean checkout following
  `SETUP.md`; `.env.example` documents every key; no `:Zone.Identifier` files remain.

### T2 — Backend app skeleton, settings, logging, health
- **Files:** `backend/app/main.py` (FastAPI app, CORS), `app/core/config.py`
  (Pydantic `BaseSettings` reading `.env`), `app/core/logging.py` (structured JSON logs
  with PII redaction), `app/db/session.py` (SQLAlchemy 2.0 async engine + session),
  `app/core/storage.py` (`StorageBackend` interface + local-FS impl), `app/api/health.py`
  (`/health` covering DB, Redis, storage), Alembic init (`alembic.ini`, `migrations/env.py`).
- **Spec:** §1 (FastAPI/SQLAlchemy async/Pydantic v2/Alembic; storage abstraction),
  §13.7 (structured logging, .env secrets), §14 (`/health` DB+Redis+storage).
- **Depends on:** T1.
- **Verify:** `uvicorn` boots; `GET /health` returns per-dependency status; Redis and
  storage checks fail cleanly when unavailable; settings load from `.env` only.

### T3 — Catalogue + commerce-support models and initial migration
- **Files:** `app/models/` — `Category`, `Product`, `ProductVariant`, `ProductImage`,
  `PriceTier`, `User`, `Address`, `Setting` (base classes: UUID PK for customer-facing
  rows, timestamps, money as integer minor units); first Alembic migration.
- **Spec:** §3 (Catalogue + Commerce support subset), §2 (money as integer minor units;
  bilingual `*_ar`/`*_en`), §12 (bilingual at DB level).
- **Depends on:** T2.
- **Scope note:** only the tables Phase 1 needs (see Q2). Configurator/order/cart tables
  are added by additive migrations in their own phases.
- **Verify:** `alembic upgrade head` then `downgrade base` run clean on an empty DB;
  money columns are integer; customer-facing tables use UUID PKs; `*_ar`/`*_en` present.

### T4 — Auth: register / login / guest, roles, hashing
- **Files:** `app/api/auth.py`, `app/core/security.py` (argon2 hashing, session issue),
  `app/core/session.py` (Redis-backed server session + CSRF token), `app/models/user`
  role enum (`admin`|`production_staff`|`viewer`|`customer`), dependency guards
  (`require_role`).
- **Spec:** §13.1/§13.7 (argon2, CSRF on session-cookie routes), §13.8 (guest lookup by
  order# + phone — model/plumbing only; used in Phase 2), §11 (RBAC roles).
- **Depends on:** T3.
- **Verify:** pytest — register hashes with argon2; login sets httpOnly session cookie +
  CSRF; role guard rejects non-admin; guest path issues a session without an account.

### T5 — Catalogue read API
- **Files:** `app/api/catalogue.py` — category tree (`parent_id` self-referential,
  `sort_order`), product list by category, product detail; Pydantic v2 response schemas
  with bilingual fields + graceful missing-translation fallback.
- **Spec:** §3 (Category/Product/Image/Tier), §12 (bilingual fallback), §14 (server-render
  friendly, cacheable responses).
- **Depends on:** T3.
- **Verify:** pytest + httpie against seed data — category tree nests correctly;
  product detail returns images/tiers; requesting a locale with a missing translation
  falls back rather than 500s.

### T6 — Admin product CRUD API
- **Files:** `app/api/admin/products.py` — create/update/deactivate `Product`, manage
  `ProductImage` (via `StorageBackend`, URL persisted — never base64), `PriceTier` rows;
  role-guarded (`admin`). Validation via Pydantic; money in minor units.
- **Spec:** §11 (catalogue CRUD incl. price tiers, RBAC), §13.3 (no base64 in DB/responses),
  §4 (PriceTier rows exist; no pricing math yet).
- **Depends on:** T3, T4.
- **Verify:** pytest — non-admin blocked; create product appears in T5 list; image upload
  stores to storage and persists URL only; price-tier rows created with integer prices.

### T7 — Seed script
- **Files:** `backend/scripts/seed.py` (wired to `make seed`) — realistic Arabic-first
  demo: categories tree, products (`standard`/`upload`/`configurable` types) with
  bilingual content, images, price tiers, an `admin` user, and `Setting` rows
  (currency=LYD, tax rate, VAT number, shop hours).
- **Spec:** §16 (seed producing a browsable demo shop with realistic Arabic content), §2.
- **Depends on:** T3 (and T4 for the admin user).
- **Verify:** `make seed` on a fresh DB populates a browsable catalogue; storefront
  (T9) renders it; admin user can log in.

### T8 — Frontend foundation: i18n, RTL, Tailwind, providers, API client
- **Files:** `frontend/app/[locale]/layout.tsx` (`<html lang dir>` per locale),
  `middleware.ts` (`/` → locale by `Accept-Language`, `/ar`, `/en`), `i18n` config
  (next-intl), `messages/ar.json` + `messages/en.json`, Tailwind config with logical
  properties, `next/font` setup (Arabic + Latin), TanStack Query provider, typed API
  client, ESLint rule/CI check banning physical Tailwind classes.
- **Spec:** §1 (Tailwind logical props, next-intl, next/font, TanStack Query, Zod),
  §12 (Arabic default, `/ar`/`/en`, `dir`, strings in message files).
- **Depends on:** T1.
- **Verify:** `/` redirects by `Accept-Language`; `/ar` renders `dir="rtl"`, `/en`
  `dir="ltr"`; a deliberate `ml-`/`left-` fails lint; no hardcoded UI strings.

### T9 — Storefront pages: category, product list, product detail, language switch
- **Files:** `app/[locale]/page.tsx` (home/categories), category + product-list pages,
  product-detail page, a language-switch component preserving the current route; all data
  via TanStack Query against T5; server-rendered.
- **Spec:** §15 acceptance (browse categories in Arabic, open product, switch to English
  with mirrored layout), §14 (SSR, cacheable), §12 (bilingual, numerals utility).
- **Depends on:** T5, T8.
- **Verify:** browse categories in `/ar`, open a product, switch to `/en` — layout mirrors
  correctly and content swaps; prices shown as display-only (no client pricing math).

### T10 — Admin frontend: login + product CRUD UI
- **Files:** `app/[locale]/admin/` — login page (against T4), product list, product
  create/edit form (bilingual fields, price tiers, image upload), route guard by role.
- **Spec:** §11 (admin catalogue CRUD, RBAC), §12 (admin UI bilingual/RTL too).
- **Depends on:** T4, T6, T8.
- **Verify:** admin logs in, creates a product, and it appears on the T9 storefront
  (this is the core §15 acceptance loop).

### T11 — Clean-checkout verification + docs + BUILD_STATE
- **Files:** finalise `SETUP.md`, `.env.example`, `Makefile` targets (`dev-api`,
  `dev-web`, `migrate`, `seed`, `test`, `lint`); append Phase 1 to `docs/BUILD_STATE.md`.
- **Spec:** §15 acceptance (clean checkout), §16 deliverables.
- **Depends on:** all.
- **Verify:** on a fresh clone following `SETUP.md` only: `make dev-api` + `make dev-web`
  boot, seed loads, the acceptance walkthrough passes end to end; `make test` and
  `make lint` green.

**Deferred out of Phase 1 (do not build now):** `PricingService` and any pricing math
(Phase 2), cart/checkout/orders (Phase 2), full SEO — `sitemap.xml`/`robots.txt`/JSON-LD
(§14, Phase 7 hardening; minimal per-page metadata is fine now), rate limiting/Sentry/
backup script (§13.4/§14, Phase 7), configurator/canvas/Fabric/Zustand (Phase 3),
production pipeline (Phase 4), systemd units + Caddyfile (production deploy; can ship in
Phase 7 unless the user wants them now — see Q7).

---

## 4. Open ambiguities (questions + recommended answers)

The SPEC is silent or underspecified on the following for Phase 1. Recommended answer
first; these need a decision before the affected task starts.

**Q1 — Auth mechanism: session cookies or JWT?**
SPEC §13.7 names "CSRF protection on session-cookie routes" and §13.4 wants Redis-backed
rate limiting, implying server sessions.
*Recommended:* httpOnly, SameSite session cookies with a Redis-backed session store and
CSRF tokens. Aligns with §13.7 and reuses Redis (already required by `/health`). Avoid JWT
— it complicates logout/revocation and CSRF story for no Phase-1 benefit.

**Q2 — How much of the §3 schema goes in the initial migration?**
*Recommended:* only the Phase-1 subset (Category, Product, ProductVariant, ProductImage,
PriceTier, User, Address, Setting). Add configurator/design/order/cart tables via additive
Alembic migrations in their own phases. Alembic handles additive changes cleanly, and a
"never scaffold placeholder files for future phases" rule (working agreement) argues
against materialising unused tables now. *Alternative if you prefer one coherent schema:*
create all §3 tables up front — costs more review surface and risks premature modelling.

**Q3 — Currency minor unit and precision.**
SPEC §2 says LYD stored "in the smallest unit (dirham)". The Libyan dinar subdivides into
1000 dirham.
*Recommended:* store integers at 1/1000 LYD (dirham); document the scale factor (1000) in
a `Setting` and in `.env.example`. Confirm this 3-decimal convention now so seed prices and
display formatting agree from day one.

**Q4 — Guest scope in Phase 1.**
Cart/checkout/order lookup are Phase 2, but §15 lists "guest" under Phase 1 auth.
*Recommended:* Phase 1 delivers guest *sessions* (proceed without an account) and the
User/Address plumbing; the guest order-lookup flow (order# + phone, §13.8) lands in Phase 2
with orders. No throwaway order code in Phase 1.

**Q5 — ProductVariant / PriceTier in Phase 1 without a pricing engine?**
*Recommended:* create the tables and admin CRUD for their stored fields, but implement no
pricing math (Rule 2 / §4 belong to Phase 2). Product pages display `base_price` as a hint
only. This keeps Phase 2 free of schema migrations for pricing.

**Q6 — Product images: upload now, or URL-only?**
*Recommended:* build the `StorageBackend` interface + local-FS impl now (T2) and a real
admin image upload in T6 that persists the URL (never base64, §13.3). It is small, exercises
the storage abstraction early, and avoids a later retrofit. *Alternative:* URL-paste only in
Phase 1 and defer upload — cheaper but leaves the storage path untested until later.

**Q7 — Ship systemd units + Caddyfile in Phase 1?**
§16 lists them as deliverables; §15 Phase-1 acceptance only requires the dev commands.
*Recommended:* defer the production deploy artefacts (systemd/Caddyfile/backup script) to
Phase 7 hardening and keep Phase 1 focused on a working dev environment + `SETUP.md`. Bring
them forward only if you intend to deploy a demo before Phase 7.

**Q8 — SEO depth in Phase 1?**
§14 wants sitemap/robots/JSON-LD and full metadata.
*Recommended:* minimal per-page `<title>`/OG metadata now; defer `sitemap.xml`, `robots.txt`
and JSON-LD `Product` schema to Phase 7. They depend on stable catalogue URLs and are not in
the §15 Phase-1 acceptance criteria.

---

*Next step: resolve Q1–Q8 (at least Q1, Q2, Q3 before Task 1/Task 3), then implement tasks
in dependency order via `/task`. No implementation was done in this session.*
