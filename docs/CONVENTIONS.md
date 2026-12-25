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

**All six rules are live as of Phase 4.** Rules 1, 3 and 6 — dormant through Phases 1–2 — became
enforceable with the configurator (Phase 3) and the render pipeline (Phase 4): Rule 1 now has a real
output path to be violated (§7), Rule 3 guards the checkout freeze *and* the render input, and
Rule 6 governs the live canvas. There is no longer any rule you can ignore as "not yet reached".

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
  `admin`, `production_staff`, `customer`; guard admin routes with a role
  dependency. Guest = a session without an account (SPEC §11, §13). SPEC §11 also names a
  `viewer` role — **removed** at the Phase-7 review, `docs/decisions/phase-7-decisions.md` D1,
  because no route accepted it and no path could create the account.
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
  database, Redis, storage and the job queue (SPEC §14).
  - **`core.logging.is_sensitive_key` is the single definition of "sensitive."** The Sentry event
    scrubber (`core/observability.py`) asks the same function, so the rule cannot drift between the
    two sinks. A new PII column on a model adds its field name there — not a second list.
  - **These logs are the error tracker.** No Sentry account exists (phase-7 D31), so a structured
    line is what an operator has when something breaks. Two consequences: over-redaction has a real
    cost (never add a substring so broad it eats structural labels like `queue_name`), and
    `exc_info=True` must keep producing a rendered traceback — `format_exc_info` is in the processor
    chain for that reason, and a test asserts it.
- **Request correlation:** `core/observability.RequestContextMiddleware` gives every request an
  `X-Request-ID` (adopting the client's when sane, minting one otherwise), binds it via
  `structlog.contextvars` so every line in that request carries it, returns it on the response, and
  writes one `request.failed` line with a traceback when a request raises. It is mounted outermost
  and the header is CORS-exposed, so a customer's report can be traced to a log line.
- **Error tracking:** Sentry is **DSN-gated and optional** — no `SENTRY_DSN`, no client, no
  behaviour change (SPEC §14, phase-7 D31). Never make it a hard dependency of a code path. Two
  options are load-bearing rather than defensive and must not be relaxed: `max_request_body_size=
  "never"` and `include_local_variables=False`. Both close a route by which a customer's request
  body reaches an event, and the second was found only by asserting against the envelope bytes.
  - **PII is scrubbed by key; capability tokens are scrubbed by shape.** `scrub_text` matches
    `/proof/<seg>`, `/class/<seg>` and `sig=`/`exp=`/`token=` **anywhere in any string**, because
    the fields that leaked were not URL-keyed — `request.query_string` is a bare query string and a
    breadcrumb's `message` is uvicorn's access line. Do not extend that regex to PII values: a
    phone number in an exception message is deliberately left alone, and the boundary is a test.
    **A new capability-in-the-URL route adds its path segment in two places and only two**:
    `_TOKEN_PATH_PARENTS` in `core/observability.py` and `TOKEN_PATH_PARENTS` in
    `frontend/lib/observability/scrub.ts`. Both regexes are *derived* from those sets, so neither
    tier needs a second edit — but the two tiers do send different URLs for the same failure, so a
    rule added on one side only is half a rule.
- **Health criticality:** `/health` classifies each dependency as **critical** or
  **non-critical** and reports the flag per dependency. Database is critical; Redis,
  storage and the job queue are non-critical. Overall status derives from that:
  - any **critical** dependency down → `"unhealthy"`, HTTP **503**;
  - only **non-critical** down → `"degraded"`, HTTP **200**;
  - all up → `"healthy"`, HTTP **200**.
  A probe failure is reported (`{"status": "down", "detail": …}`), never raised. When a new
  dependency is added, classify it here and in `app/api/health.py` — non-critical by default
  unless the app genuinely cannot serve requests without it.
  - **A probe for a dependency the deployment does not have is worse than no probe.** Two are
    conditional for that reason: `virus_scan` only when `VIRUS_SCAN_ENABLED`, and `queue` only when
    `QUEUE_IS_ASYNC` (with it false, jobs run inline and there is no worker to be down). A dead
    worker is the platform's one silent failure — notifications and production renders are
    accepted, queued and never run — and a reachable broker is not a listening worker, so `redis:
    up` does not cover it (phase-7 D32).
  - **Count workers with `Worker.all`, never `Worker.count`.** RQ leaves a dead worker's key in
    `rq:workers:<queue>` after its hash expires, and `Worker.count` counts set members — so it
    reports corpses as live workers, which is this probe's own failure mode reported as healthy.
    Caught live at T19 against a dev Redis holding two of them.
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
  - **A §13.4 rate limit is a per-IP budget, and the whole Playwright suite is one IP.** `workers:
    1` from `127.0.0.1`, and the desktop project finishes inside one 60-second window, so every
    spec touching the same router shares one counter. Measured at T23, the class specs sat at
    **exactly 20/20** of the personalisation budget; the next assertion anyone added surfaced as a
    90-second `waitForResponse` timeout in an unrelated `@mobile` spec, with no 429 named anywhere
    in the failure. `make test-e2e` raises that one budget for its own API
    (`PERSONALIZATION_RATE_LIMIT_MAX=200`, phase-7 D43). **If a browser spec hangs on a request that
    works by hand, suspect a 429 first** — and if a new limited route joins the suite, raise its
    budget in the same recipe rather than trimming the assertion. Limiter behaviour is asserted at
    the API (`test_rows_endpoint_is_rate_limited`), never in a browser.
- **Frontend tests:** vitest, `make test-web` (folded into `make test`). Scope is deliberately
  narrow — the **pure** modules under `frontend/lib`, run in vitest's `node` environment so the
  runner needs no jsdom and no browser. That covers the geometry and derivation helpers that must
  agree with the server: `lib/canvas/bounds.ts` (the §5.4 print-area clamp, which has to contain the
  ink `render/scene._placement` produces), `lib/canvas/used-colors.ts` (the §5.1 colour count, which
  must match `_check_vinyl_colors`), and `lib/arabic.ts` (the §5.8-7 shared detector, the twin of
  `backend/app/core/arabic.py`).
  - **Keep that maths in `lib/` as pure functions, not inside the Fabric component**, so it stays
    testable off-DOM. `bounds.ts` is the model: `StoleCanvas` reads Fabric, `bounds.ts` does the
    arithmetic. Component and canvas-integration tests would need a DOM and are not set up; anything
    that only reproduces in a real browser still needs the live walkthrough.
  - Tests are co-located as `lib/**/*.test.ts`.
  - **`canvas` is a dev dependency so the real pinned Fabric can be driven in Node.** It pulls
    `fabric/node`, which lets a test exercise actual Textbox layout (`lib/canvas/textbox-wrap.test.ts`)
    rather than reasoning about it from the dist. Requires the system headers once:
    `sudo apt-get install -y build-essential pkg-config libcairo2-dev libpango1.0-dev libjpeg-dev
    libgif-dev librsvg2-dev` (canvas 2.x cannot build on Node ≥ 24; the pinned dev dep is `^3`).
  - **node-canvas is NOT a proxy for browser text shaping.** It shapes through Pango/Cairo. Measured
    on the pinned faces, Fabric's per-character sum vs a whole-string `measureText` agree to 0.3 % for
    Cairo and differ by −15 % for Amiri, where a browser shows ~+8.7 % (ADR-001). So use it to test
    layout **mechanism** (does a narrow box wrap, does `dynamicMinWidth` push it back), never to
    predict how wide Arabic will render. Shaping fidelity remains an ADR-001 browser-spike question.
  - **A test that asserts on ink or advance pins its face; it never uses `sans-serif`,** which is a
    different font on every machine. `shaped-textbox.test.ts` is the model: it registers
    `lib/canvas/__fixtures__/cairo.ttf` (node-canvas takes sfnt, not woff2) **in the `canvas` copy
    Fabric resolves**, because Fabric nests its own `canvas@2` beside our `canvas@3` and a font
    registered in one is unknown to the other. `textbox-wrap.test.ts` tests wrapping mechanics only,
    so it may use the default face; `NIBRAS_TEST_FONT_DIR` points it at converted faces.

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
- **SEO and catalogue caching (§14) — realised at phase-7 T22.** The Phase-1 Q8 deferral is
  closed: `app/sitemap.ts`, `app/robots.ts`, full Open Graph / canonical / `hreflang` metadata and a
  JSON-LD `Product` document all exist. Four rules a change must not break:
  - **The shaping lives in `lib/seo/` as pure functions, tested off-DOM**, the same split as
    `lib/canvas/bounds.ts`: the route file fetches, the builder shapes. A sitemap entry or a
    robots rule assembled inside a route is untestable.
  - **Locales are expanded from `routing.locales`, never written out.** Every page route is
    locale-prefixed, so `Disallow: /admin/` matches nothing real — a third locale must not be able
    to ship with its admin panel crawlable.
  - **Only the three public catalogue reads may carry Next cache options** (`lib/api/catalogue.ts`).
    They are cookie-free and identical for every visitor. `next: { revalidate }` on anything
    session-scoped would let Next serve one customer's response to the next visitor.
  - **Three declarations are load-bearing and look like dead weight.** `localeCookie: false`
    (`i18n/routing.ts`), `setRequestLocale` in `app/[locale]/(shop)/layout.tsx`, and the empty
    `generateStaticParams` on the two `[slug]` routes. Remove any one and every catalogue page goes
    back to `Cache-Control: no-store` with its `revalidate` still sitting there looking correct —
    the build output reports the routes as cacheable either way. `lib/seo/revalidate-config.test.ts`
    pins two of them; the third is `i18n/routing.ts`'s own comment.
- **Cache invalidation is server-to-server, and it is awaited in the request.** An admin catalogue
  write posts the touched slugs to the site's `/api/revalidate`
  (`backend/app/services/revalidation.py`). Two decisions there are not free to revisit casually:
  it is **not** browser-initiated (the session cookie is host-only on the API origin, so the site
  could never authenticate the caller — phase-7 D40), and it is **not** on the worker (D32 already
  names a dead worker as the platform's one silent failure; the storefront's freshness must not
  become the fourth thing that stops without a sound). The API sends **slugs**; the tag vocabulary
  belongs to `frontend/lib/seo/tags.ts` alone.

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
- **Configured-stole pricing (§4).** `unit = base + method_surcharge + printed_area + press_pass`
  (one press pass per distinct vinyl colour; `printed_area` is measured mm² of ink × a per-mm² rate),
  every term a `Setting` row (Rule 4) — no formula on the client. The component codes
  `pricing.component.{base,method_surcharge,printed_area,press_pass}` reuse the `Cart.components`
  message labels. `POST /pricing/quote` is the only price source (Rule 2); the live quote re-fetches on the
  `designRevision` tick. The configurator's Rule-4 config (the vinyl-colour cap + the bilingual method
  `disabled_reason` tooltips) comes from `GET /configurator/config`, not hardcoded.
- **The validator measures, it does not estimate (§13.1, Phase-5 T2).** Bounds, the §5.4 minimum
  sizes and the §4 printed area all come from `services/design_metrics.measure_design`, which builds
  the design through the **production renderer** and reports the real inked extent. Never add a
  second way to size an object: a parallel estimate beside the renderer's layout is free to drift
  from what actually prints, and Arabic is where it drifts most (the Phase-3 heuristic over-measured
  a real string by more than 2×). The bounds question is *"does the ink fit the platen"*, not *"does
  the client's declared box fit"*.
- **Validator and renderer refuse the same designs, by construction.** Object types come from the
  shared `SUPPORTED_OBJECT_TYPES` registry (T1) and fills from the shared `normalise_hex_fill`
  (T2); properties the renderer cannot build (a stroke, a flip) are rejected with
  `design.unsupported_property`; and anything still unbuildable trips `design.unrenderable` when the
  measurement fails. If that last code appears in a log, the fix is a **new explicit check with a
  specific message**, not a looser backstop — a design that reaches an order and cannot be rendered
  jams at proof time with cancellation as the shop's only move.
- **Design save / resume / add-to-cart.** Saved through the CSRF-guarded `/designs` API (create is
  server-validated, autosave is not); resume by id restores the design into a fresh canvas. **Add to
  cart re-validates and re-prices the design server-side** (Rule 3/2). The unload autosave uses
  `fetch(keepalive: true)` — **not** `navigator.sendBeacon`, which cannot set the `X-CSRF-Token`
  header the endpoint requires.

---

## 7. Production pipeline (Phase 4) — realised patterns

The conventions the Phase-4 renderer established. A change to `backend/app/services/render/`,
`services/production.py`, `services/proof.py`, `services/inventory.py`, or the admin-production /
proof surfaces must follow these; the fuller picture is `docs/ARCHITECTURE.md`.

- **Nothing live reaches an artefact (Rule 1).** All text is HarfBuzz-shaped (`uharfbuzz`) and
  converted to closed glyph outlines (`fontTools`) *before* a `Scene` exists. No output file may
  contain a text object or an embedded font — not the cut SVGs, not the PDFs, not the proof. A
  cutter cannot interpret text, and a "live" glyph is a glyph the press can re-shape differently.
- **Render from the frozen snapshot only (Rule 3).** The input is `OrderItem.design_json` —
  `canvas_json`, stole, method **and the print-area dimensions**, all frozen at checkout. Never
  dereference the live `Design` row, never re-look-up the stole, never trust a client dimension.
  Re-rendering a year-old order must reproduce the same files.
- **Geometric claims are asserted by re-parsing the emitted vector, never by eye.** This is the
  §14-non-negotiable test convention for this surface: media boxes read back through `pypdf`,
  content-stream operators parsed, SVG fills and `width`/`height` re-read from the emitted string.
  A "looks right" screenshot is not evidence. When parsing glyph path data, use a real SVG path
  parser (`fontTools.svgLib.path.parse_path`) — outlines contain `V`/`H` commands with a single
  operand, so "the numbers alternate x, y" silently mis-measures them.
- **Profile values are `Setting` rows (Rule 4).** Bleed, vinyl mirroring, registration-mark size,
  the sublimation colour-correction table, the vinyl waste margin and the proof-reminder window —
  and, on the validator side, the §5.4 minimum text height / vinyl stroke width (`configurator.*`)
  and the §4 printed-area rate. A shop recalibrates without a deploy. A new tunable is a row, not a
  constant — and a malformed row falls back to the safe default rather than raising.
- **The proof gate is enforced twice, and only the customer opens it.** `proof_approved_at` is set
  *exclusively* by the tokenised customer endpoint; no admin transition reaches `proof_approved`.
  Generation checks the gate at the API boundary (fast, specific 409) **and** inside
  `generate_for_order` (the guarantee — approval can be revoked while a job is queued). Do not
  "simplify" either check away. The proof render itself is deliberately *not* gated: it is the
  gate's input.
- **Token endpoints answer one uniform 404.** Unknown, superseded and cleared proof tokens are
  indistinguishable in the response, so the endpoint cannot be used as an oracle. Do not add a
  friendlier "this link expired" — that is the leak.
- **Inventory moves in the same transaction as the status change**, so stock and status cannot
  disagree. Stock floors at zero rather than going negative.
- **Walkthroughs need the worker on the same database as the API.** The worker loads the order
  through its own connection, so a scratch render walkthrough is `make dev-api-scratch` **plus**
  `make dev-worker-scratch` — `make dev-worker` reads `.env` and would sit on `nibras_dev` while the
  API serves `nibras_scratch`, and every render job would fail to find the order. This is the §3
  three-database rule applied to the queue.

---

## 8. Rich design tools (Phase 5) — realised patterns

The conventions the four new design-object types established. A change to `core/fabric.py`,
`services/design_validation.py`, `services/render/`, `services/design_metrics.py`, the clip-art /
asset / template surfaces, or the configurator canvas must follow these; the fuller picture is
`docs/ARCHITECTURE.md`.

- **A new object type is a three-tier slice, and the registry is the last step.**
  `core/fabric.SUPPORTED_OBJECT_TYPES` is the one place naming what the platform can manufacture,
  read by the validator *and* the renderer, with `tests/test_capability_parity.py` asserting set
  equality both ways. Put a tag in it only once the validator has a rule for the type **and**
  `build_scene` has a builder. Adding it early does not enable a feature — it re-opens the gap where
  an order is quoted, paid and frozen for a design the shop cannot make.
- **The client sends an id; the server reads the artwork.** A clip-art object carries `clipArtId`,
  never path data — the server re-resolves the geometry from the row at validation and again at
  render. An image carries a `src` that must name an asset **this server issued**; an arbitrary URL
  would turn the renderer into an SSRF probe. Anything a customer could otherwise author into the
  payload is a lookup, not a value.
- **Library rows are deactivated, never hard-deleted.** A placed design references a `ClipArt` /
  `DesignTemplate` / `VinylColor` row by id, and a year-old order must still re-render. Same rule the
  stole and vinyl CRUD already follow.
- **Every threshold is a `Setting` row (Rule 4).** The §5.4 minimum text height and vinyl stroke
  width, the image DPI floor and warn level, the max upload bytes, the colour cap, the
  background-removal switch and threshold, the §4 printed-area rate. A new tunable is a row, not a
  constant, and a malformed row falls back to the safe default rather than raising. What stays in
  code is *structural* — the object-type registry, the curve range, Fabric layout constants — because
  none of it is a thing a shop would change.
- **A constant shared by both tiers is asserted equal, not copied carefully.** `MAX_CURVATURE` in
  `core/fabric.py` and in `lib/canvas/curve.ts` are pinned to each other by `tests/test_curve.py`,
  the discipline `app/core/arabic.py` / `lib/arabic.ts` already set. If a value has to exist twice,
  a test owns the equality.
- **Measurement has one home.** `services/design_metrics.py` is the seam through which the validator
  reaches HarfBuzz-exact extents (Q5). The validator does not import the renderer, and it never
  trusts a client-supplied width. A server that cannot measure text fails **loudly** rather than
  accepting a design it could not check.
- **Curve is bounds-checked against the path, not the box.** Fabric's `width`/`height` are computed
  from the flat text and do not move with a path, so clamping by them leaves real ink off the
  platen. The same applies to any future object whose ink and box disagree.
- **Canvas history is serialised state owned by the canvas layer.** A bounded stack of `toJSON()`
  snapshots restored through `loadFromJSON` (§5.3, cap 30) — never mutation replay, never a
  store→Fabric effect. Template loading and design resume take the identical path. What crosses into
  Zustand is only the derived `canUndo`/`canRedo`, pushed one way like every other sync.
- **A gesture writes the viewport transform and nothing else.** Pinch and pan go through
  `lib/canvas/viewport.ts`, whose every function returns `[z, 0, 0, z, tx, ty]` — a shape with
  nowhere to record a moved object, so `canvas.toJSON()` is unchanged across a zoom by construction.
  Anything that needs to move an object goes through the `CanvasController`, from an event handler.
- **Canvas maths lives in `lib/` as pure functions.** `bounds.ts`, `viewport.ts`, `curve.ts`,
  `used-colors.ts`, `panels.ts` are testable in vitest's node environment, off-DOM; `StoleCanvas`
  reads Fabric and calls them. This is the §3 frontend-test rule applied to every new geometry
  helper — a number that only reproduces in a browser is a number nothing guards.
- **One responsive control set, not a mobile tree (Q12).** `ToolPanel` renders `children` exactly
  once — a side column at ≥ `md`, a bottom sheet below it. Sheet affordances are `md:hidden` rather
  than conditionally rendered, so crossing the breakpoint does not remount the tools and lose their
  state. The toolbar mirrors under RTL through logical properties; the canvas inside it does not
  mirror, and that is intended (§12).
- **`/configure` has a bundle budget and `make build` enforces it.** `frontend/bundle-budget.json`
  carries the numbers and the reasoning; Fabric, the clip-art picker, the template picker and the
  image tool are each `dynamic()`. A change that pulls one of them into the initial download fails
  the build rather than quietly costing three seconds on a phone (§14, Q14).

---

## 9. Bulk personalisation (Phase 6) — realised patterns

The conventions the class-order flow established. A change to `services/personalization*.py`,
`models/personalization.py`, the personalisation API surface, the class table or the class link must
follow these; the fuller picture is `docs/ARCHITECTURE.md`.

- **The unit of trust is the row, not the table.** A class link is a URL a hundred strangers hold,
  so every value arriving through it is untrusted input that ends up on fabric. The row cap, the
  per-cell length cap, the field-key allowlist and the fit verdict are enforced at **every** entry
  point — import, inline edit, public form — because there are three doors into one roster and a
  check on two of them is a check on none.
- **Substitution happens server-side, or it has not happened.** The canvas carries a field *key*; the
  server turns a master plus a validated row into a graduate's canvas. A client never builds a
  derived design, which is what makes "a sixty-first design" and "text from somewhere other than a
  row" unrepresentable rather than merely rejected (Rule 3). The frontend twin
  (`lib/canvas/row-preview.ts`) exists only to put one on a screen; its output is never sent
  anywhere, and a test pins it to the backend's behaviour.
- **A derived quantity is never a client field.** A personalised line's quantity *is* its row count
  (Q5): derived on read, refused by `update_item`, shown as "60 names" and not as a stepper. Where
  two representations of one fact could disagree, only one of them is stored.
- **Fit is measured with harfbuzz, never with `len()`.** For Arabic, character count is not even
  monotonic in printed width. Every overflow verdict goes through
  `services/design_metrics` / `render/shaping`, at the size the text will actually be pressed at.
- **Room is a panel fact, not a box fact.** A field's Textbox hugs its own placeholder
  (`autoFitWidth`), so its `width` describes the sample text, not the field. The room is the panel's
  run at the object's angle (`core/textfit.platen_run_length`), bounded by the headroom the field
  has from where its ink sits *and* from where its box starts. Anything measuring a name against the
  master's `width` is measuring the placeholder.
- **The same solve that sizes the type sizes the box.** A verdict answers two questions per field —
  the font size (auto-shrink, never grow) and the box width — and `derive_canvas` bakes both in, so
  the preview, the proof and the cut file carry one number rather than three re-derived ones. Both
  are capped by the same room, which is what keeps a widened box from putting ink where the row was
  never measured to have space.
- **Ask the module that owns a rule what the rule is.** The box width is
  `render/scene.single_line_width_mm`, not a locally re-derived advance, because the renderer's wrap
  is greedy over *prefixes* and a shaped Arabic advance is not monotonic in prefix length — a box
  hugged to the whole run still breaks one letter from the end. A second copy of a rule is a second
  copy that drifts.
- **Two tokens, two capabilities.** A `Design.share_token` opens the editor on a design; a
  `PersonalizationSet.share_token` opens a name form (Q11). Revoking one must not revoke the other,
  and the public endpoint returns the field list and the stole — never the roster (Q12).
- **A refusal names the thing the person can change.** An import that cannot resolve a column says
  *which column*; a cell over the cap says which row and which column; a classmate who arrives after
  checkout is told the link is closed rather than that it does not exist. §13.1's "reject, never
  silently correct" applied to a person who is not the customer.
- **Browser specs address the UI by message key and read facts off the API's bytes.** `e2e/` never
  hardcodes copy (a reworded button would silently stop testing anything) and never scrapes a number
  it can await from a response. Fixtures name no stole, colour, method or field key — the shop's
  rows decide those, and a fixture that assumed one would assert a rule the code does not have.
- **A number a spec depends on is measured and recorded, not guessed.** `e2e/class-order.spec.ts`
  carries the millimetres its three overflowing names were measured at, and the margin that makes
  them robust, in the comment beside them. A threshold string chosen by eye passes for the wrong
  reason the day a font is replaced.

---

## 10. The API contract (Phase 7) — realised patterns

The convention T20 established. Any change to a route, a Pydantic response model, or a Zod mirror in
`frontend/lib/api/` must follow it.

- **`openapi.json` at the repo root is a committed artefact, and `make openapi` regenerates it.**
  A change to a route or a response model is not finished until it has been run: `make test` goes
  red otherwise (`backend/tests/test_openapi_contract.py`), naming the target. It is committed
  rather than generated at test time so a wire change **arrives as a diff in a reviewed file** — the
  drift this whole mechanism exists to catch is drift nobody was told about.
- **The Zod mirrors are checked against it, in both directions.**
  `frontend/lib/api/contract.test.ts` compares every place `lib/api` turns a response body into a
  typed value with the operation's declared 2xx shape. A field the server sends that the mirror does
  not declare is *stripped by `z.object` and unreachable*; a field the mirror declares that the
  server does not send throws in a customer's browser. Both fail, and so does a nullability
  disagreement either way.
- **A response type is as narrow as the truth.** If the request schema beside it uses an enum, the
  response schema uses that enum too — eight fields were `str` on the way out and typed on the way
  in, and the client was mirroring the closed set the schema had stopped declaring. Likewise a
  `dict` that is always the same two keys is a model (`OrderedSizeOut`), not a `dict`. **Structural
  classifications are not the business data Rule 4 governs** (`core/panels` states this; the same
  disposition was already recorded for `ProductType`) — colours, prices and stock stay rows.
- **A refusal body the client parses is declared in `responses=`.** The §4 409 was the only response
  shape the document did not carry, and it was the only mirror that was wrong. If the client
  branches on a body, the schema describes it — including FastAPI's `{"detail": …}` envelope, which
  is part of the wire and not something to strip before checking.
- **Every `.parse` in `lib/api` is accounted for in the source.** `apiFetch` call sites are found
  automatically. A bespoke fetcher carries `// contract: <METHOD> <path> [<status>]`; anything that
  parses something which is *not* a response body carries `// contract: internal — <why>`. There is
  no third option: an unaccounted parse fails the test. `z.unknown()` is accepted only where the
  operation declares no body.
- **The checker throws on what it does not understand, and its own count is pinned.** A contract
  check's failure mode is silence — passing green on the shapes it models least. So an unrecognised
  schema type is an error rather than a skip, the call-site count is asserted, and the comparator is
  unit-tested from both sides (`lib/contract/*.test.ts`): matching pairs produce nothing, and each
  specific drift produces exactly its own message. **Teaching it a new schema type is the fix; a
  broader wildcard is not.**
- **`make contract` is the fast loop** while fixing drift. Both halves also run inside `make test`.

---

## 11. Operations (Phase 7) — realised patterns

Four constraints T19/T21 established. Each fails **silently in production** if broken — no error,
no log line, just a platform that has quietly stopped doing something — which is why they are rules
here and not just comments in `deploy/`.

- **The edge proxies `/media/*`; it never serves it.** Putting a `file_server` at the Caddy layer is
  the obvious performance win and it would republish every customer photograph and every
  bank-transfer receipt to anyone holding a URL. `SignedStaticFiles` in the application is the only
  thing enforcing §13.5's signature and D21's per-prefix headers, and a request that never reaches
  the application is never checked. The reasoning is written at the line someone would edit
  (`deploy/Caddyfile`), not only in the decision log.
- **The API host and the site must share a registrable domain.** The session cookie is
  `SameSite=Lax`, which browsers judge on the registrable domain — `api.nibras.ly` beside
  `nibras.ly` works, `nibras-api.net` means every authenticated request silently stops carrying the
  session, with CORS configured perfectly and nothing logged anywhere. `credentials: "include"` does
  not override SameSite. Moving the API off the domain means making the cookie `SameSite=None;
  Secure` **first**.
- **With no `SENTRY_DSN`, the structured JSON logs *are* the error tracker** (D31) — not a
  degraded mode to apologise for, and `RUNBOOK.md` says so in as many words rather than implying an
  error tracker that does not exist. Which means a failure path without a structured log line is a
  failure nobody can see: log the failure branch, not only the success one, and pass `exc_info=True`
  through a chain that actually has `format_exc_info` in it.
- **A backup that has not been restored is not a backup.** `backup_db.sh --check` restores what it
  just wrote and compares it table by table, and the nightly timer runs that form. A dump job whose
  output has never been read back is the third of this platform's silent failures.

---

## 12. Working agreement (process)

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

## 13. Commands

- API dev: `make dev-api` (scratch: `make dev-api-scratch`)
- Worker: `make dev-worker` (scratch: `make dev-worker-scratch` — pair it with the scratch API)
- Web dev: `make dev-web`
- Migrate: `make migrate`
- Seed: `make seed`
- Tests: `make test`
- API contract: `make openapi` (regenerate `openapi.json`), `make contract` (check the mirrors)
- Lint: `make lint`
- Browser specs: `make test-e2e` — resets the scratch DB and starts its own API; **not** in
  `make test`, which stays the fast hermetic gate
- Production build: `make build` (`next build` plus the §14 bundle budget, which fails the build)
- Scratch DB: `make scratch-reset` — the throwaway database every data-mutating walkthrough runs
  against (§3). Destructive, and its name is fixed in the Makefile so it can only hit that one.
- Backup + restore drill: `make backup` (dump, rotate, then restore what it just wrote and compare)
- Measurements, on demand and never in `make test`: `make loadcheck` (the §15 load check — a p95
  and error-rate gate that exits non-zero) and `make lighthouse-configure` (the §14 mobile proxy).
  Both need a running server and neither is reproducible across machines, which is why they are
  run deliberately and their results recorded rather than asserted in CI.
