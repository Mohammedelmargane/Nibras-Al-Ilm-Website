# Code Conventions — Nibras Al-Ilm

The rules a change must follow to be mergeable. These derive from `CLAUDE.md` Hard Rules,
SPEC §0–§14, and the Phase 1 decisions recorded in `docs/BUILD_STATE.md`. Where this file
and the SPEC disagree, the SPEC wins — fix this file.

Read `CLAUDE.md` for the Hard Rules and `docs/BUILD_STATE.md` for current position before
starting a task. This file is the *how*, not the *what*.

---

## 1. Non-negotiables (the Hard Rules, restated for code review)

1. `canvas.toJSON()` is never a print file. Production artefacts are rendered server-side
   at physical dimensions (SPEC §6). No code path may treat client canvas JSON as an output.
2. Prices are always recomputed server-side. Any price from the client is a display hint and
   is discarded. No pricing formula exists on the frontend (SPEC §4).
3. Client design payloads are re-validated against the database before an order is accepted
   (SPEC §13.1). Never silently correct — reject with a specific error.
4. Rules come from database rows. No hardcoded colour names, method names, or prices in code
   or seed logic. `if (color === "Black")` and its kin are review-blockers (SPEC §5.1).
5. Arabic/RTL is built in, never retrofitted. Tailwind logical properties only. See §5.
6. Fabric.js owns canvas geometry; Zustand owns configuration. One-way sync, canvas → store,
   debounced. Never set Fabric object properties from React state (SPEC §5.3).

Rules 1, 3, 6 are dormant until Phases 3–4 — do not write code that references canvas,
Fabric, Zustand, or design validation before then.

---

## 2. Money

- Stored and computed as **integers in minor units — never floats, never `Decimal` as a
  currency column.**
- Minor unit is **dirham = 1/1000 LYD** (scale factor 1000, three decimal places). The scale
  factor lives in a `Setting` row and in `.env.example`; do not hardcode `1000` in scattered
  places — read it from settings.
- Column names for money are plain integers (`base_price`, `price_delta`, `unit_price`,
  `line_total`, …). Format for display only at the view layer, using the locale's numeral
  system (§5).
- Arithmetic stays in integer minor units. Round once, at the end, using banker's rounding
  (SPEC §4). This applies when the pricing engine arrives in Phase 2 — no interim float math.
- **Rounding, as realised by the Phase-2 pricing engine:** each genuinely fractional step
  (the percent-coupon discount, and tax on the discounted subtotal) is quantised to a whole
  minor unit with **banker's rounding** via `_round_half_even` in
  `backend/app/services/pricing.py` — reuse that helper, never `round()`/float. Rounding
  per-step (not only on `grand_total`) is deliberate: it keeps the itemised breakdown fields
  (`subtotal`/`discount`/`tax`/`shipping`) each a standalone displayable integer that still
  satisfies `subtotal − discount + tax + shipping == grand_total`. This is a documented,
  reasoned nuance of §4's "round once, at the end" — see BUILD_STATE "Deviations from spec"
  (max divergence ≤ 1 dirham; all fixed/integer inputs stay exact).

---

## 3. Backend (Python / FastAPI)

- **Stack:** FastAPI, SQLAlchemy 2.0 **async**, Pydantic v2, Alembic, PostgreSQL 16, Redis,
  RQ. Python 3.12+. No Docker; native dev via virtualenv + `uvicorn --reload`.
- **Layout:** `backend/app/` with `api/` (routers), `models/` (SQLAlchemy), `schemas/`
  (Pydantic), `core/` (config, security, logging, storage, session), `services/` (business
  logic), `db/` (engine/session). Business logic lives in services, not in routers.
- **Config:** all configuration via Pydantic `BaseSettings` reading `.env`. No secrets in the
  repo. Every key is documented in `.env.example`. Never read `os.environ` directly outside
  `core/config.py`.
- **Database:**
  - UUID primary keys for anything customer-facing (Design, Order, User, …). Internal
    catalogue lookup tables may use integer PKs where SPEC §3 shows them.
  - Bilingual content is `*_ar` / `*_en` column pairs, with graceful fallback when a
    translation is missing (SPEC §12) — the fallback lives in the read layer, not the DB.
  - ORM queries only — no raw SQL string interpolation (SPEC §13.7).
  - Every migration must `upgrade head` **and** `downgrade base` cleanly on an empty DB.
  - Schema grows additively per phase. Do not create tables for future phases (Q2 decision);
    the Phase 1 subset is Category, Product, ProductVariant, ProductImage, PriceTier, User,
    Address, Setting.
- **Local databases + acceptance walkthroughs.** Three local Postgres databases, each with one
  job: `nibras_dev` (your working data), `nibras_test` (owned by the test suite — migrated and
  rolled back automatically), and `nibras_scratch` (a disposable target for manual acceptance
  checks). **Any task acceptance step that mutates data over HTTP** — creating/updating/deleting
  through the API during a walkthrough — **runs against the scratch API (`make dev-api-scratch`),
  never the dev API.** Read-only steps may use either server. This keeps demo cruft out of
  `nibras_dev`; reset the scratch DB to a clean seeded state any time with `make scratch-reset`.
  (Automated tests never touch `nibras_dev`/`nibras_scratch`: they use ASGI transport in-process
  against `nibras_test`, and a fixture aborts the session if the test DB name is not `*_test`.)
- **Storage:** all file persistence goes through the `StorageBackend` interface (local-FS in
  dev, S3-compatible in prod). Never write upload paths into business logic. Persist the
  stored URL; never store base64 in the DB or return it in an API response (SPEC §13.3).
- **Auth (Q1 decision):** httpOnly, SameSite session cookies backed by a Redis session store;
  CSRF tokens on session-cookie routes. No JWT. Passwords hashed with **argon2**. Roles:
  `admin`, `production_staff`, `viewer`, `customer`; guard admin routes with a role
  dependency. Guest = a session without an account (SPEC §11, §13).
- **Errors:** reject invalid input with a specific, translatable error code — never silently
  correct (SPEC §13.1). Validation messages are keys resolved to message files, not literals.
- **Backend user-facing strings (notifications):** bilingual notification templates live in
  `backend/app/services/notifications/templates/` as `ar.json` / `en.json`, keyed by template
  name, Arabic-primary with graceful fallback to `DEFAULT_LOCALE` (SPEC §10/§12, Phase-2 Q4).
  This is the server-side mirror of the frontend "strings in message files, no literals" rule —
  **no user-facing copy inline in Python.** It is deliberately **separate from next-intl**
  (`frontend/messages/*.json`): a different runtime renders it, so the two message stores are
  not shared. A new lifecycle notification adds a template key, never a Python string literal
  (Rule 4/5).
- **Logging:** structured JSON logs with PII redaction (SPEC §13.7). `/health` covers
  database, Redis, and storage (SPEC §14).
- **Health criticality:** `/health` classifies each dependency as **critical** or
  **non-critical** and reports the flag per dependency. Database is critical; Redis and
  storage are non-critical. Overall status derives from that:
  - any **critical** dependency down → `"unhealthy"`, HTTP **503**;
  - only **non-critical** down → `"degraded"`, HTTP **200**;
  - all up → `"healthy"`, HTTP **200**.
  A probe failure is reported (`{"status": "down", "detail": …}`), never raised. When a new
  dependency is added, classify it here and in `app/api/health.py` — non-critical by default
  unless the app genuinely cannot serve requests without it.
- **Tests:** pytest. The pricing engine, rule engine, and production pipeline are
  non-negotiable to test when they exist (SPEC §14). Test the auth flow and migrations in
  Phase 1.
  - **Database tests run against a real `nibras_test` database** (Postgres is a confirmed
    local prerequisite — SETUP.md). This **supersedes T3's "DB round-trips are manual"
    assumption.** A session-scoped fixture runs `alembic upgrade head` against
    `TEST_DATABASE_URL` (exercising the migration chain); each test runs inside a
    transaction rolled back on teardown (`AsyncSession(join_transaction_mode=
    "create_savepoint")`), so no data leaks and no truncation is needed.
  - Mark DB-touching tests `@pytest.mark.db`. `make test` runs everything; `make test-fast`
    runs `-m "not db"` (the pure units — security, session store, guards — need neither
    Postgres nor Redis). Redis is faked in-process with `fakeredis`.
  - If `TEST_DATABASE_URL` is unset or unreachable, the DB tests **fail with a clear
    message** rather than skipping — a green suite that silently ran nothing is worse than
    a red one.

---

## 4. Frontend (Next.js / TypeScript)

- **Stack:** Next.js 15+ App Router, React 19, TypeScript **strict**, Tailwind, next-intl,
  `next/font`, TanStack Query, Zod, Zustand (configurator only, Phase 3+), Fabric.js v6
  (pinned, unused until Phase 3).
- **Server vs session data:** all server data (catalogue, inventory, pricing quotes) flows
  through **TanStack Query**. Never duplicate server data into Zustand. Zustand holds
  configurator *session* state only and does not exist before Phase 3.
- **Strings:** every user-facing string — including errors, validation, and email/templates —
  lives in message files (`messages/ar.json`, `messages/en.json`). No string literals in
  components. This is a review-blocker.
- **Types:** TypeScript strict on. Client schemas use Zod, mirroring the Pydantic models
  (SPEC §1). Prefer typed API-client functions over ad-hoc `fetch`.
- **Fonts:** loaded via `next/font`; Arabic fonts are pinned and shipped, never CDN-loaded at
  runtime (SPEC §5.8 item 6). No deprecated Web Font Loader.
- **SEO (Q8 decision):** minimal per-page title/OG metadata in Phase 1; `sitemap.xml`,
  `robots.txt`, and JSON-LD `Product` schema are Phase 7.

---

## 5. Arabic and RTL (day-one, every component)

- **Tailwind logical properties only:** `ms-`, `me-`, `ps-`, `pe-`, `start-`, `end-`. The
  physical properties `ml-`, `mr-`, `left-`, `right-`, `text-left`, `text-right` are banned —
  enforced by lint and blocked in review (SPEC §1, §12).
- Arabic is the **default** locale. Routes are `/ar/...` and `/en/...`; `/` redirects by
  `Accept-Language`. `<html lang dir>` is set per locale.
- Content is bilingual at the DB and message-file level, with graceful fallback.
- Numerals: Arabic-Indic vs Western is a **display** preference; store canonically (Western
  integers) and format at the view layer.
- The configurator (Phase 3+) is tested specifically in RTL: **canvas coordinates do not flip
  with `dir`, the toolbar around it does** (SPEC §12) — a known bug source.
- Arabic text handling follows ADR-001 and SPEC §5.8 when the configurator is built. Arabic
  detection is one shared utility, never a repeated inline regex (§5.8 item 7). Do not reopen
  the two-tier shaping decision during implementation. The realised patterns are §6.

---

## 6. Configurator (Phase 3) — realised patterns

The conventions the Phase-3 configurator established. A change to `frontend/components/configurator/`,
`frontend/lib/store/configurator.ts`, `frontend/lib/canvas/`, or the design/pricing flow must follow
these; the fuller picture is `docs/ARCHITECTURE.md`.

- **Fabric ↔ Zustand one-way sync (Rule 6).** Fabric owns object geometry; the Zustand store holds
  *session configuration only* (never server data, never a Fabric ref). The canvas pushes derived
  facts into the store **one-way, debounced 300 ms** (`syncDesign` → `usedColors` + the serialized
  `canvas.toJSON()` snapshot + a `designRevision` tick). The toolbar edits objects through an
  **imperative canvas controller** (`lib/canvas/controller.ts`, shared via a context ref that
  `StoleCanvas` sets on mount) — called from event handlers, **never a `useEffect` that writes Fabric
  properties from store state** (the render-loop failure mode). A stole change **remounts** the canvas
  via a React `key`, not a sync effect. Scene scaffolding (backdrop, print-area rect) is
  `excludeFromExport` so it never enters `usedColors` or `toJSON()`.
- **Canvas coordinate space (§5.4).** 1 canvas unit = 1 mm, and **the print area is the origin
  `[0, widthMm] × [0, heightMm]`** — the exact space the T5 validator bounds-checks — so
  `canvas.toJSON()` coordinates are print-area-relative with no offset. Display scale + a small
  screen-px padding are applied via `setViewportTransform` (viewport only; it never moves object
  coordinates). Text objects use Fabric's default top-left origin so their serialized `left/top`
  match the validator's origin.
- **Shared Arabic detection + the shaper seam (§5.8 / ADR-001).** `frontend/lib/arabic.ts` `isArabic`
  is the exact twin of `backend/app/core/arabic.py` (one detection utility, item 7 — same code-point
  block list). `measureArabicText` (native `ctx.measureText` on the whole string, item 5) is the only
  bounds/centring width for Arabic — never Fabric's ligature-wrong bbox. All shaping goes through the
  `TextShaper` interface (`frontend/lib/shaper/`) with `NativeShaper` the only implementation; a
  `HarfbuzzShaper` drops in there without touching the rest of the configurator. The §5.8 constraints
  (uniform styling / no per-char `styles`, `charSpacing` 0, no justify, no curve) are enforced in the
  **UI, on the canvas, and in the T5 validator** — the client is never the authority (Rule 3).
- **Configured-stole pricing (§4).** `unit = base + method_surcharge + press_pass` (one press pass per
  distinct vinyl colour), every term a `Setting` row (Rule 4) — no formula on the client. The component
  codes `pricing.component.{base,method_surcharge,press_pass}` reuse the `Cart.components` message
  labels. `POST /pricing/quote` is the only price source (Rule 2); the live quote re-fetches on the
  `designRevision` tick. The configurator's Rule-4 config (the vinyl-colour cap + the bilingual method
  `disabled_reason` tooltips) comes from `GET /configurator/config`, not hardcoded.
- **Design save / resume / add-to-cart.** Saved through the CSRF-guarded `/designs` API (create is
  server-validated, autosave is not); resume by id restores the design into a fresh canvas. **Add to
  cart re-validates and re-prices the design server-side** (Rule 3/2). The unload autosave uses
  `fetch(keepalive: true)` — **not** `navigator.sendBeacon`, which cannot set the `X-CSRF-Token`
  header the endpoint requires.

---

## 7. Working agreement (process)

- **One task per session.** Do not start the next task unprompted (`CLAUDE.md`).
- Never scaffold placeholder files or tables for future phases.
- If the SPEC is silent or ambiguous on something you need, **ask** — do not decide silently.
  If you think the SPEC is wrong, say so before implementing it.
- After completing a task, append what changed to `docs/BUILD_STATE.md` and commit.
- Record any deviation from the SPEC in `docs/BUILD_STATE.md` under "Deviations from spec",
  with the reason.
- Commit messages and PRs follow the repo's Git conventions; branch off `main` before
  committing when the task changes code.

---

## 8. Commands

- API dev: `make dev-api`
- Web dev: `make dev-web`
- Migrate: `make migrate`
- Seed: `make seed`
- Tests: `make test`
- Lint: `make lint`
