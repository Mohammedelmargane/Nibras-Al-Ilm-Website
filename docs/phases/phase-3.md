# Phase 3 — Configurator MVP

Planning document. **No implementation code is written in this session.**

Scope reference: SPEC §15 "Phase 3 — Configurator MVP". Supporting sections: §3 (domain model —
Configurator inventory, Designs), §4 (pricing engine — the configured-stole formula), §5 (the whole
configurator: §5.1 rule engine, §5.2 state shape, §5.3 Fabric integration, §5.4 canvas/physical
units, §5.5 Arabic text, §5.7 design assets, §5.8 Arabic constraints), §6 (production output —
referenced only as the Phase-4 authority that Phase 3 must **not** pre-empt), §12 (i18n/RTL — the
configurator RTL rule), §13 (security — §13.1 never trust the design payload, §13.3 no base64,
§13.4 rate-limit saves/quotes), §14 (rule-engine tests non-negotiable), §16 (deliverables).
Governing decision record: **`docs/decisions/ADR-001-arabic-text.md`** — the two-tier shaping
architecture whose Tier-1 guardrails Phase 3 implements. **It is settled; do not re-open it.**

---

## 1. Verification of the previous phase (Phase 2)

SPEC §15 Phase-2 acceptance has four clauses. **All pass**, verified live this session (not just
trusted from BUILD_STATE): `make lint` green (ruff + `ruff format --check` [94 files] + eslint),
`make test` **200 passed** (incl. `tests/test_pricing.py`, 32 items), and the acceptance-critical
artefacts exist on disk on the current `phase-2-planning` branch.

| §15 Phase-2 acceptance clause | State | Evidence |
|---|---|---|
| A guest completes a purchase of a standard product end to end and receives an order number | **PASS** | `backend/app/services/checkout.py` + `api/checkout.py` (`POST /checkout` → `NB-YYYY-NNNN`); `frontend/app/[locale]/checkout/page.tsx` + `components/checkout/*`. `make test` `tests/test_checkout.py` 11 green; BUILD_STATE T15 live walkthrough → `NB-2026-0001`. |
| Tracks the order by number **plus** phone (§13.8) | **PASS** | `backend/app/services/orders.py` `lookup_order` (order_number + phone; wrong phone → generic `orders.not_found`, anti-enumeration); `api/orders.py` `POST /orders/lookup`; `frontend/app/[locale]/orders/track/page.tsx`. `tests/test_orders.py` 13 green. |
| A tampered client-side price is rejected server-side | **PASS** | `backend/app/services/checkout.py:61` `PriceChanged` → `api/checkout.py` returns **409** `checkout.price_changed` + the server's recomputed breakdown, no order written. `tests/test_checkout.py` covers the tamper case. |
| Pricing unit tests pass, including tier boundaries | **PASS** | `backend/tests/test_pricing.py` — **32 items green** this session (tier `min_qty`/`max_qty` edges, open-ended top tier, gaps; coupon percent/fixed/min-order/expired; banker's rounding; breakdown sums to grand_total). `PricingService` in `backend/app/services/pricing.py`. |

**Nothing in Phase 2 fails its acceptance criteria.** Carry-over items that do **not** block the
*start* of Phase 3 but **do** bear on its acceptance:

- **Safari desktop + Safari on iOS Arabic verification** — still **2 of 4 engines** (ADR-001 open
  item; Chromium + Firefox pass 5/5, both reproduce all four §5.8 breakages). Phase 1 and Phase 2
  touched no canvas code, so it never blocked them. **It is now live and is a Phase-3 acceptance
  gate** (SPEC §15 Phase-3 / ADR-001 "Required before Phase 3 is accepted"). See Q2 and T11.
- **Fabric.js version drift** — `frontend/package.json` pins **`fabric@6.5.4`**, but the ADR-001
  spike verified the `shortCut` fast-path on **6.9.1**. The two-tier editor's correctness depends on
  the exact Fabric build. Reconcile before writing canvas code — see **Q1**.
- **Design fonts are not yet shipped** — `frontend/app/fonts.ts` self-hosts *UI-chrome* fonts
  (Cairo/Inter) via `next/font/google`. The **design** fonts the canvas renders (and that §5.8 item 6
  / §13 require to be byte-identical in the bundle *and* on the server, with hashes in `DesignFont`)
  do not exist yet. See T1 and T7.
- **§16 deferred deliverables** — Bruno/Postman collection and `ARCHITECTURE.md` remain deferred.
  `ARCHITECTURE.md` is specifically meant to explain the **Fabric/Zustand boundary** (§16), which is
  born this phase; T11 is the natural place to seed it, but it stays optional per prior phases.

**Conclusion:** Phase 2 acceptance passes on a live run; nothing blocks starting Phase 3. Two setup
prerequisites (Fabric version, design-font binaries) and one acceptance gate (Safari/iOS) must be
handled *inside* Phase 3, called out below.

---

## 2. Hard Rules this phase touches

Phase 3 is the phase where **the three dormant rules wake up**. Rules 1, 3 and 6 have been
explicitly forbidden in code until now (CONVENTIONS §1: "dormant until Phases 3–4"). All six rules
are live this phase — this is the most rule-dense phase in the build.

- **Rule 1 — `canvas.toJSON()` is never a print file (NEWLY LIVE).** `Design.canvas_json` is a
  re-editing record only. **No Phase-3 code path may treat canvas JSON as a manufacturing artefact**
  — production files are rendered server-side at physical dimensions in **Phase 4** (§6). Phase 3
  stores, reloads and re-prices canvas JSON; it never renders an output file from it. The `Design`
  row carries a `thumbnail_url` (a stored URL, never base64 — Rule/§13.3), not an embedded raster.
- **Rule 3 — never trust the design payload (NEWLY LIVE).** The keystone security rule of the phase.
  On cart-add **and** independently server-side, re-validate every design against the DB (§13.1):
  the stole exists and is active; the method is in that stole's `allowed_methods`; every vinyl colour
  used exists in `VinylColor` and is in stock; every font is in `DesignFont`; every object lies
  within the print area; the distinct-colour count is within the configured max. Reject with a
  **specific error code**, never silently correct. The §5.8 Arabic constraints are **validator
  rules, not just UI**: reject any text object carrying per-character styles, non-zero `charSpacing`,
  justify alignment, or a `path` when its content contains Arabic (§13.1). See Q3 for the
  bounds-metric limitation in Phase 3 (harfbuzz metrics land with the Phase-4 pipeline).
- **Rule 6 — Fabric owns geometry, Zustand owns configuration (NEWLY LIVE).** **Zustand enters the
  codebase for the first time**, holding configurator *session* state only (§5.2 shape), never
  server data (which stays in TanStack Query). One-way sync **canvas → store**, debounced 300 ms
  (§5.3). **Never write a `useEffect` that sets Fabric object properties from Zustand/React state** —
  the single most common failure mode in this architecture (§5.3, CONVENTIONS §1.6). The canvas
  component loads via `dynamic(() => import('./StoleCanvas'), { ssr: false })` (Fabric touches
  `window` at import).
- **Rule 2 — prices recomputed server-side (extended).** The single `PricingService` gains the §4
  **configured-stole formula** as additional breakdown components (method surcharge, press-pass cost,
  …) — still the *only* pricing formula; the live quote in the editor calls `POST /pricing/quote`
  and the frontend holds no duplicate. Which §4 terms are in Phase-3 scope: see Q4/Q5.
- **Rule 4 — rules come from database rows.** The entire §5.1 rule engine: `availableMethods =
  stoleBase.allowed_methods` — **that is the whole rule**. Adding a navy/grey stole, or a new vinyl
  colour, must require **only a DB row** (the §15 acceptance clause). No hardcoded colour names,
  method names, surcharges, the max-distinct-colour cap, or the method `disabled_reason` copy — all
  from `StoleBase`/`VinylColor`/`DesignFont` rows and `Setting` rows (see Q6–Q9).
- **Rule 5 — Arabic/RTL built in.** Tailwind logical properties only. All configurator strings in
  message files. **The configurator-specific RTL rule (§12):** canvas coordinates do **not** flip
  with `dir`; the toolbar around the canvas does. Arabic detection is **one shared utility**, used by
  both the UI gating and the server validator (§5.8 item 7) — see T7.

**Not touched:** nothing. All six Hard Rules are active. (Rule 1's *output-generation* half stays
Phase 4 — Phase 3 must be careful to store-and-reprice canvas JSON without ever rendering an
artefact from it.)

---

## 3. Task breakdown

Eleven tasks, each ~200–400 lines of code + config. Backend-first (models → inventory API + seed →
admin CRUD → validator + pricing → design persistence), then the frontend configurator built up in
reviewable layers (fonts/shaper utils → Zustand + canvas → rule-engine UI → text tool + save/cart),
closing with the verification + cross-browser gate. The **rule engine and the design validator** are
the §14-non-negotiable test surface and get the heaviest coverage.

Dependency graph:
```
Phase-2 models ─ T1 (configurator inventory models) ─┬─ T2 (Design model + cart FK)
                                                      ├─ T3 (public inventory API + seed)
                                                      └─ T4 (admin CRUD)
T1, T2 ── T5 (design validator + configured-stole pricing) ── T6 (design save/resume + add-to-cart)

Frontend:
T7 (fonts + shared Arabic utils + TextShaper) ── T8 (Zustand + Fabric canvas)
T3 ── T8
T8, T5 ── T9 (rule-engine UI + live quote)
T9, T7 ── T10 (text tool + Arabic gating + save/resume + add-to-cart)
T6 ── T10
T11 (verification + cross-browser gate + docs) depends on all.
```

### T1 — Configurator inventory models + migration
- **Files:** `backend/app/models/configurator.py` (new) — `StoleBase` (id [int PK, internal lookup
  table like catalogue], `name_ar`/`name_en`, `hex`, `fabric_type`, `allowed_methods` [array],
  `print_area_width_mm`/`print_area_height_mm`, `base_price` [int dirham], `stock_qty`, `is_active`),
  `VinylColor` (`name_ar`/`name_en`, `hex`, `finish` [enum: standard/metallic/glitter/flock],
  `price_per_press` [int dirham], `stock_length_m`, `is_active`), `DesignFont` (`family_name`,
  `supports_arabic` [bool], `file_path`, `google_font_name`, `is_active`, **`file_sha256`** — the
  §5.8-item-6 / ADR-001 hash so the bundle/server binaries can be proven identical); `models/
  __init__.py` (register); additive Alembic migration (down_revision `a7b8c9d0e1f2`).
- **Spec:** §3 (Configurator inventory), §2 (integer money — `base_price`, `price_per_press`), §5.1
  (`allowed_methods` array is the rule-engine input), §5.8 item 6 (font hash).
- **Depends on:** Phase-2 head migration.
- **Verify:** `alembic upgrade head` then `downgrade base` round-trips clean on `nibras_dev`; money
  columns integer; `finish` and any method enum are non-native + CHECK-constrained (matching the
  established pattern); `tests/test_models.py` additions assert the new table set + enum values.
  **ClipArt is deliberately NOT created here** (Q11 — Phase 5; never scaffold a future-phase table).

### T2 — Design model + migration + cart-item FK
- **Files:** `backend/app/models/design.py` (new) — `Design` (UUID PK [customer-facing],
  `user_id` [nullable, guests], **`session_id`** [guest ownership, mirroring `Cart`; Q6],
  `stole_base_id` FK, `method`, `canvas_json` [JSONB — the re-editing record, **never a print file**,
  Rule 1], `thumbnail_url` [stored URL, never base64, §13.3], `share_token` [unique, resume/share
  credential], timestamps); a migration that (a) creates `design`, and (b) **adds the FK
  `cart_item.design_id → design.id`** that Phase-2 T1 deliberately left as a bare column (see
  `models/cart.py` — "the FKs are added by additive migrations in those phases"). `OrderItem.
  design_id` stays FK-less by design (snapshot authority — see `models/order.py`).
- **Spec:** §3 (Design is a first-class row, not a blob in the cart item; enables save/resume,
  shareable links, reorder), §13.3 (no base64 thumbnail), Rule 1 (canvas JSON is a record).
- **Depends on:** T1.
- **Verify:** migration round-trips; `cart_item.design_id` now has its FK and the T1 `ck_cart_item_
  variant_xor_design` CHECK still holds; `share_token` unique; `tests/test_models.py` asserts the
  table + the new FK. **`PersonalizationSet` FK on `cart_item` stays dormant** (Phase 6, §7).

### T3 — Configurator inventory public read API + seed data
- **Files:** `backend/app/api/configurator.py` (new, public) + `schemas/configurator.py` +
  `services/configurator.py` (read layer with bilingual `_pick` fallback like `services/catalogue`).
  Endpoints: `GET /configurator/stoles` (active stoles + their `allowed_methods`, print-area dims,
  hex, base_price), `GET /configurator/vinyl-colors` (active rows; each with `stock_length_m` so the
  UI greys out-of-stock swatches — §5.1), `GET /configurator/fonts` (active `DesignFont`s +
  `supports_arabic`). Extend `backend/scripts/seed.py` with **≥3 stoles including a dark one whose
  `allowed_methods` excludes sublimation** (the acceptance scenario), several `VinylColor` rows (at
  least one out-of-stock), the seeded `DesignFont` rows (matching T7's shipped binaries + hashes),
  and the Phase-3 `Setting` rows (Q4/Q8/Q9: pricing rates, `configurator.max_vinyl_colors`, per-method
  `disabled_reason` copy). Currency/money-scale read via the existing `resolve_currency`.
- **Spec:** §5.1 (data the rule engine consumes — the disabled-method reason, the vinyl stock grid),
  §5.7 (font list filtered by `supports_arabic`), §16 (seed produces a browsable demo), §15
  ("adding a new stole colour to the DB changes the UI with no code deployment" — proven by this
  API being pure DB reads).
- **Depends on:** T1.
- **Verify:** pytest — the dark stole returns `allowed_methods` **without** sublimation; vinyl
  endpoint returns stock so an out-of-stock colour is distinguishable; fonts filterable by
  `supports_arabic`; `ar`/`en` name fallback works. Seed runs idempotently (existing pattern) and a
  new stole row appears in the API response with no code change.

### T4 — Admin configurator-inventory CRUD
- **Files:** `backend/app/api/admin/configurator.py` (new; `require_role(admin)` + `require_csrf`,
  mirroring `api/admin/products.py`) + `services/admin_configurator.py` + `schemas/admin_
  configurator.py`. CRUD for **stoles, vinyl colours, and fonts** (create/list/get/update/deactivate;
  machine `{"code": …}` errors localized client-side). Font create accepts an uploaded binary →
  `StorageBackend` + records `file_sha256` (magic-byte sniff, §13.6; URL/path persisted, never
  base64). Stole/vinyl are JSON payloads (hex, dims, methods, stock).
- **Spec:** §11 (admin catalogue + configurator inventory CRUD), §13.3/§13.6 (font upload
  validation), Rule 4 (these rows *are* the rules).
- **Depends on:** T1.
- **Verify:** pytest — non-admin blocked (401/403), missing-CSRF 403; create/update/deactivate a
  stole and a vinyl colour; deactivating a stole removes it from the T3 public list; a bad font
  upload (wrong magic bytes) → 415. **ClipArt/template CRUD deferred to Phase 5.**

### T5 — Design validator + configured-stole pricing + design quote path
- **Files:** `backend/app/services/design_validation.py` (new — the Rule-3 server authority) +
  `backend/app/core/arabic.py` (new — the **one shared Arabic-detection utility**, §5.8 item 7,
  imported by the validator; its frontend twin is T7) + extend `services/pricing.py` and
  `schemas/pricing.py` for the **`design` line type**. Validator (§13.1): stole active; method ∈
  `allowed_methods`; every vinyl colour used exists + `stock_length_m > 0`; every font ∈ `DesignFont`;
  distinct-colour count ≤ `configurator.max_vinyl_colors`; every object within the print area; and
  the §5.8 structural rejections (per-character styles, non-zero `charSpacing`, justify, or a `path`
  on any Arabic text object). Each failure → a specific error code. Pricing: add the §4 configured
  terms as breakdown components — **scope per Q4/Q5** (base + method surcharge + press-pass cost as
  the Phase-3 core; see Q5 for printed-area). All rates from `Setting` rows (Rule 4); banker's
  rounding via the existing `_round_half_even`.
- **Spec:** §4 (configured-stole formula), §5.1 (max colours), §5.8 (validator constraints), §13.1
  (never trust the payload; server-recomputed bounds — Q3), §14 (**rule engine is non-negotiable to
  test**).
- **Depends on:** T1, T2.
- **Verify (non-negotiable — §14):** `tests/test_design_validation.py` — a dark-stole+sublimation
  design is **rejected** with the method code; an out-of-stock vinyl colour rejected; a 5th distinct
  colour past the cap rejected; an object outside the print area rejected; an Arabic textbox with
  non-zero `charSpacing` / justify / a `path` / per-char styles each **rejected with its specific
  code**; a valid design passes. `tests/test_pricing.py` — a configured line prices base + method +
  press-pass (N colours → N press passes), breakdown sums to grand_total, colours added raise the
  quote. Arabic-detection unit tests shared with T7's expectations.

### T6 — Design save/resume API + add-configured-item-to-cart
- **Files:** `backend/app/api/designs.py` (new) + `schemas/design.py` + `services/design.py`.
  Endpoints: `POST /designs` (create — validated by T5, thumbnail via StorageBackend), `PUT
  /designs/{id}` (autosave update of `canvas_json`; owner = session/user), `GET /designs/{id}` and
  `GET /designs/shared/{share_token}` (resume). Add-to-cart: extend `services/cart.py` +
  `api/cart.py` so `POST /cart/items` accepts a `design_id` line — **re-validates the design (T5) and
  re-prices via the T5 design path** before adding (Rule 3 + Rule 2). Design saves + the (future)
  share form are **rate-limited** via the existing `core/ratelimit` (§13.4). Autosave/beacon scope:
  Q7.
- **Spec:** §3 (Design save/resume/share), §5.3 (autosave cadence — Q7), §13.1 (re-validate on cart
  add), §13.4 (rate-limit saves), §15 (save → reload → add-to-cart acceptance clause).
- **Depends on:** T5.
- **Verify:** pytest — create → GET returns the same `canvas_json`; a guest resumes their design in
  the same session (and via `share_token`); PUT autosaves; adding a **dark-stole+sublimation** design
  to the cart is **rejected** (Rule 3 at the cart boundary, not only at design save); a valid design
  adds a cart line whose `unit_price` came from the PricingService, not the client; save spam trips
  the limiter (429).

### T7 — Design fonts + shared Arabic utilities + `TextShaper` interface (frontend)
- **Files:** ship the **design font binaries** under `frontend/public/fonts/` (or a bundled asset
  dir) — the **same binaries** referenced by the T3/T4 `DesignFont` rows and, in Phase 4, present on
  the server (§5.8 item 6 / ADR-001); a small loader that registers them for canvas use (not
  `next/font`, which is for DOM chrome). `frontend/lib/arabic.ts` — the **shared** `isArabic()` (twin
  of `backend/core/arabic.py`, §5.8 item 7) and `measureArabicText()` (native `ctx.measureText()` on
  the whole string — §5.8 item 5, because Fabric's bbox is wrong for ligatures). `frontend/lib/
  shaper/` — the **`TextShaper` interface with `NativeShaper` as the only implementation** (ADR-001
  abstraction boundary, so a `HarfbuzzShaper` can drop in without touching the rest).
- **Spec:** §5.5 / ADR-001 (two-tier; `TextShaper` seam), §5.8 items 1–7 (constraints + shared
  detection + shipped fonts + hashes), §14 (mobile budget — fonts light).
- **Depends on:** (independent — pairs with T1's `DesignFont` schema for the hash).
- **Verify:** `tsc --noEmit` clean; `next build` bundles the fonts; a unit test that `isArabic()`
  matches the backend utility on the same string set; `measureArabicText('الله')` returns the
  **rendered** ink width, not Fabric's +8.7% mis-measure (ADR-001). Font `file_sha256` in the seed
  matches the shipped binary's hash.

### T8 — Zustand configurator store + inventory queries + Fabric canvas (frontend)
- **Files:** `frontend/lib/store/configurator.ts` (new — the §5.2 Zustand shape: `designId`,
  `selectedStoleId`, `selectedMethod`, `activeObjectId`, `usedColors`, `isDirty`, `lastQuote`,
  `history`; **session state only**, no server data), `frontend/lib/api/configurator.ts` (Zod mirrors
  + TanStack fetchers for T3), `frontend/components/configurator/StoleCanvas.tsx` (the Fabric canvas,
  imported `dynamic(..., { ssr: false })`) + its host `ConfiguratorCanvas.tsx`. Canvas rules (§5.4):
  **1 canvas unit = 1 mm**, viewport scaled for display; the **print area drawn as a dashed rect**
  from `stole_base.print_area_*_mm`; subscribe to `object:modified/added/removed/text:changed` →
  **debounce 300 ms** → update `usedColors`/`isDirty` in Zustand + trigger a re-quote (Rule 6, §5.3).
  **No `useEffect` sets Fabric props from state.** RTL: canvas coordinates do not flip; only the
  toolbar mirrors (§12).
- **Spec:** §5.2 (state shape), §5.3 (Fabric integration rules — SSR, one-way sync, no render loop),
  §5.4 (mm units + print-area rect), §12 (RTL canvas/toolbar split).
- **Depends on:** T3 (inventory), T7 (fonts/shaper). Fabric version per Q1.
- **Verify:** `next build` compiles the SSR-safe dynamic canvas; live — the print-area dashed rect
  matches the seeded stole's mm dimensions; dragging an object updates `usedColors` in the store
  (debounced) with no render loop; `/ar` shows the toolbar mirrored while canvas geometry is
  unchanged. RTL toolbar/canvas split visually confirmed.

### T9 — Rule-engine UI + method/colour selection + live price quote (frontend)
- **Files:** `frontend/components/configurator/` — `StolePicker` (from the T3 stole list),
  `MethodSelector` (**`availableMethods = stole.allowed_methods`** — absent methods render **disabled
  with the bilingual `disabled_reason` tooltip**, Q9; if the current selection becomes invalid after a
  stole change, auto-select the first available + a non-blocking toast — §5.1), `SublimationColor`
  (full hex/RGB picker + the persistent "screen colours are approximate" note — §5.1) vs `VinylPalette`
  (**hex picker hidden**; swatch grid from `VinylColor` rows with `stock_length_m > 0`, out-of-stock
  greyed with a label; a live **"Colours used: N — each adds a press pass"** counter; block the
  `configurator.max_vinyl_colors`+1th with a message — §5.1), and `PricePanel` (the **itemised
  breakdown from `POST /pricing/quote`**, re-fetched on canvas/colour change — display only, Rule 2).
- **Spec:** §5.1 (the entire rule engine + method/colour UI behaviour), §4 (live itemised quote),
  §15 ("sees sublimation disabled with a reason"; "price update as colours are added"; "adding a new
  stole colour changes the UI with no code deployment").
- **Depends on:** T8, T5.
- **Verify:** live — selecting the **dark** stole renders sublimation **disabled with its reason**;
  switching to vinyl **hides the hex picker** and shows the stock swatch grid; adding colours bumps
  the counter and the **price rises** (press passes); the 5th colour is blocked; a stole row added to
  the DB (T4/seed) appears in the picker with **no code change**. RTL correct in `/ar`; all strings
  from message files.

### T10 — Text tool + Arabic gating + save/resume + add-to-cart (frontend)
- **Files:** `frontend/components/configurator/` — `TextTool` (add/edit a `fabric.Textbox` with
  `direction: 'rtl'`, operating strictly inside the ADR-001 `shortCut` fast path: **uniformly styled**
  — never write to `styles`; when `isArabic()` is true, **hide the letter-spacing control, disable
  justify, and render the curve/arc control disabled with a bilingual tooltip** — §5.8 items 1–4);
  **bounds enforcement** — objects dragged outside the print area snap back + flash a warning
  (`measureArabicText` for Arabic centring/bounds, §5.4/§5.8-5); the **save** control (autosave every
  30 s when dirty + `navigator.sendBeacon` on unload → T6, Q7), a **resume** path (load by id), and
  **Add to cart** (→ T6, which re-validates + re-prices server-side). `frontend/app/[locale]/
  configure/[stoleSlug]/page.tsx` (or similar) hosts the whole configurator.
- **Spec:** §5.7 (text assets), §5.8 (Arabic constraints in the UI — mirrored by the T5 validator),
  §5.4 (print-area snap-back), §5.3 (autosave/beacon), §15 (Arabic joining; save→reload→add-to-cart).
- **Depends on:** T9, T7, T6.
- **Verify:** live — Arabic text renders with **correct joining/ligatures/word order**; the
  letter-spacing control is **hidden** and curve/justify **disabled** for Arabic (and the API rejects
  them if forced — T5); an out-of-bounds drag snaps back; **save → reload the page → the design
  restores → add to cart** succeeds; RTL correct. This task drives the ADR-001 cross-browser gate
  executed in T11.

### T11 — Phase-3 verification + cross-browser Arabic gate + docs + BUILD_STATE
- **Files:** append Phase 3 to `docs/BUILD_STATE.md`; update `docs/CONVENTIONS.md` with any new
  convention (the Fabric/Zustand one-way-sync pattern, the shared Arabic utility, the configured-stole
  pricing components); record the ADR-001 cross-browser results (close or update the open item);
  optionally seed `ARCHITECTURE.md`'s Fabric/Zustand-boundary section (§16). Finalise any
  `.env.example`/`Makefile` additions (font paths, new Settings). **No feature code.**
- **Spec:** §15 Phase-3 acceptance (all clauses + the ADR-001 additions), §16.
- **Depends on:** all.
- **Verify — live §15 Phase-3 acceptance** on `nibras_scratch` (mutations via `make dev-api-scratch`,
  CONVENTIONS §3): a customer **selects a dark stole → sublimation disabled with a reason → adds
  Arabic text that renders with correct joining → price updates as colours are added → saves → reloads
  → adds to cart**; **adding a new stole colour to the DB changes the UI with no code deployment**.
  Plus the **ADR-001 gate**: the four spike strings render correctly in **Chromium, Firefox, Safari
  desktop, and Safari on iOS** (Q2 — if any engine fails, escalate to `HarfbuzzShaper` in the editor
  before continuing); per-char styling / non-zero `charSpacing` / justify / a `path` on an Arabic
  object is **blocked in the UI and rejected by the API**; a `measureArabicText()`-centred design
  visually matches centre. `make test` (incl. the non-negotiable rule-engine/validator tests) +
  `make lint` + `make build` green.

**Deferred out of Phase 3 (do not build now):**
- **Production pipeline** — mirrored sublimation PDF, per-colour vinyl cut SVGs, weeding guide, proof
  PDF, job sheet, `ProductionFile`, server-side harfbuzz shaping/outlines, the proof-approval gate,
  and the full status pipeline (Phase 4, §6/§8). Rule 1's *output* half stays here-forbidden.
- **Rich design tools** — clip art (`ClipArt` model + CRUD + UI), customer image upload + DPI check,
  **curved/arc text** (Latin), **text stroke** (the optional §5.7 decorative stroke — *not* the §6
  glyph outlining, which is mandatory for every artefact), templates, the **layered stole preview**
  with the multiply texture overlay, **undo/redo**, mobile bottom-sheet toolbar (Phase 5, §5.6/§5.7).
  Model-based **background removal** moved to Phase 7 (2026-08-24).
- **Bulk personalisation** — master designs, CSV/XLSX, N-design generation, `PersonalizationSet`,
  shareable class name-entry form (Phase 6, §7 — the `share_token` column exists; the self-service
  form does not).
- **Upload orders + preflight + hardening** — `UploadedAsset`, ClamAV, signed/expiring URLs, reports
  (Phase 7). Rate-limiting stays minimal (design saves + quotes only, §13.4).

---

## 4. Open ambiguities (questions + recommended answers)

Recommended answer first. Resolve **Q1–Q5 before T1/T5** (they shape the schema and the pricing/
validator surface); Q6–Q9 before their task; Q10–Q13 are scope confirmations.

> **Q1–Q13 RESOLVED (2026-08-20)** — the **recommended answer for each was adopted**. Net effect on
> the plan: bump `fabric` to **6.9.1** and re-run the spike before canvas code (Q1); Safari/iOS is a
> **T11 acceptance blocker**, escalate to `HarfbuzzShaper` if it fails (Q2); the Phase-3 validator is
> **structural §5.8 + conservative server-recomputed bounds**, harfbuzz-exact bounds land Phase 4 (Q3);
> configured pricing = **base + method_surcharge + press_pass_cost** (Setting rows), everything else
> deferred incl. **printed_area_cost → Phase 4** (Q4/Q5); guest designs are **`session_id`-keyed**
> like the guest cart, resumable by id + `share_token` (Q6); **30 s autosave + `sendBeacon` are
> in-scope**, minimal + rate-limited (Q7); **`configurator.max_vinyl_colors` Setting** (Q8);
> **per-method `disabled_reason` Setting rows** (Q9); **`sublimation`/`vinyl` are a structural enum**,
> `allowed_methods` is the data-driven gate (Q10); **`ClipArt` deferred entirely to Phase 5** — not
> scaffolded now (Q11); **simple hex-backdrop preview**, layered/multiply overlay → Phase 5 (Q12);
> **undo/redo deferred to Phase 5** (Q13). The questions below stand as the rationale of record.

**Q1 — Fabric.js version: reconcile the 6.5.4 pin against the 6.9.1 spike.** `frontend/package.json`
pins `fabric@6.5.4`; ADR-001 verified the Arabic `shortCut` fast path and the four §5.8 breakages on
**6.9.1**. The editor's correctness is defined by the exact Fabric build.
*Recommended:* **bump the pin to `6.9.1`** (the ADR-verified build) and re-run the `spike/arabic-
canvas.html` table on it in T7/T8 to confirm parity before writing production canvas code. If 6.9.1
introduces a regression, fall back to 6.5.4 **and** re-run the spike there — never ship canvas code on
an unverified Fabric version. Confirm the bump.

**Q2 — Safari desktop + Safari on iOS Arabic verification (the acceptance gate).** ADR-001's open item
still has 2 of 4 engines; SPEC §15 Phase-3 + ADR-001 make all four a hard acceptance criterion, "iOS
matters disproportionately." No Apple hardware was available in earlier phases.
*Recommended:* treat this as a **T11 acceptance blocker, not a build blocker** — build T7–T10 against
Chromium/Firefox (both verified), and before declaring Phase 3 done, run `spike/arabic-canvas.html`
(self-contained, runs off the filesystem) on **Safari desktop + Safari on iOS**. If either fails the
four strings, **escalate to `HarfbuzzShaper` in the editor** (the `TextShaper` seam from T7 exists for
exactly this) before continuing — do not ship a passing-looking editor that mis-shapes on iOS. Confirm
Apple hardware/device access will be available for T11; if it genuinely will not, decide explicitly
whether to (a) ship `HarfbuzzShaper` pre-emptively, or (b) accept a documented, time-boxed gap.

**Q3 — Server-side bounds validation without harfbuzz in Phase 3.** §13.1 + §5.8 item 5 require the
server bounds check to recompute text dimensions **with harfbuzz metrics** — but harfbuzz shaping is
the Phase-4 production pipeline (ADR-001 Tier 2, §6); it does not exist in Phase 3.
*Recommended:* Phase 3's validator enforces the **structural** §5.8 rejections in full (per-char
styles, `charSpacing`, justify, `path` on Arabic) **and** a print-area bounds check using a
**conservative server-side estimate** (recompute object geometry from `canvas_json` — never trust
client-supplied widths — and treat Arabic text with a safe over-estimate margin), explicitly
documenting that **harfbuzz-exact bounds arrive with the Phase-4 pipeline** and the **proof-approval
gate (Phase 4) is the reconciliation point** for any residual divergence (ADR-001). This keeps Rule 3
honest now without pulling Phase 4 forward. Confirm this is acceptable, or the alternative — pull a
minimal harfbuzz metric-only dependency into Phase 3 for bounds (larger scope, partial Phase-4 work).

**Q4 — Which §4 configured-stole pricing terms are in Phase-3 scope, and where do the rates live?**
§4's formula has `method_surcharge`, `printed_area_cost` (mm² × rate), `press_pass_cost` (vinyl
colour count × `VinylColor.price_per_press`), `font_licensing_surcharge`, `personalization_fee`,
`setup_fee`, `rush_fee`. Only `price_per_press` has a home today.
*Recommended:* Phase 3 implements **`stole_base.base_price` + `method_surcharge` + `press_pass_cost`**
(the acceptance-critical "price updates as colours are added" is the press-pass term), with
`method_surcharge` and any setup fee as **`Setting` rows** (Rule 4 — e.g. `pricing.method_surcharge.
sublimation` / `.vinyl`, `pricing.setup_fee`). **Defer** `font_licensing_surcharge` (spec says
"usually zero"), `personalization_fee` (Phase 6), and `rush_fee` (no rush UI in Phase 3) — architect
the breakdown so they slot in as components later, exactly as Phase 2 architected the configured terms
in. Confirm the Phase-3 term set.

**Q5 — `printed_area_cost` (mm² of coverage) in Phase 3.** True ink/vinyl coverage in mm² needs
rasterising the design — which is the Phase-4 server renderer's job; Phase 3 has no renderer.
*Recommended:* **defer the true-coverage `printed_area_cost` to Phase 4** (when the pipeline can
measure real coverage) and price Phase 3 on base + method + press-pass. If a coverage term is wanted
now, approximate it from the **bounding-box area of design objects within the print area**
(server-recomputed from `canvas_json`, never client-supplied) × a `Setting` rate — but flag that this
over-counts whitespace and will be replaced by the Phase-4 measurement. Recommend defer; confirm.

**Q6 — Guest design ownership + persistence.** `Design.user_id` is nullable for guests (§3); the
acceptance flow ("saves the design, reloads the page, adds it to the cart") is a guest flow.
*Recommended:* key a guest design to the **Redis `session_id`** exactly like the Phase-2 guest `Cart`
(a `Design.session_id` column), resumable within the session by id **and** by the `share_token` (the
shareable-link credential, whose self-service *form* is Phase 6 but whose *column + resume-by-token*
is cheap now). On login, adopt session-owned designs like the guest-cart adoption. Confirm the
session-id approach (vs share-token-only).

**Q7 — Autosave cadence + `sendBeacon` in Phase 3?** §5.3 specifies autosave every 30 s when dirty and
a `navigator.sendBeacon` on unload.
*Recommended:* **implement both in T6/T10** — save/resume is an explicit §15 acceptance clause and the
30 s timer + beacon are the mechanism that makes "reloads the page" reliable. Keep it minimal (a PUT
of `canvas_json`), rate-limited (§13.4). Confirm in-scope (recommended yes).

**Q8 — Max distinct vinyl colours: source.** §5.1 sets a configurable maximum (default 4).
*Recommended:* a **`Setting` row `configurator.max_vinyl_colors`** (default 4), read by both the UI
gate (T9) and the server validator (T5) — Rule 4, no hardcoded cap. Confirm.

**Q9 — The method `disabled_reason` copy: which "record"?** §5.1 says the disabled-method tooltip is
"sourced from a `disabled_reason` string on the record" — but a *method* is not a stored row (it is a
value in `allowed_methods`).
*Recommended:* store the bilingual reason as **`Setting` rows keyed by method** (e.g.
`configurator.method_disabled_reason.sublimation.ar` / `.en`), data-driven so the shop can reword it
without a deploy (Rule 4/5). The UI shows it whenever a method is absent from a stole's
`allowed_methods`. *Alternative:* a `disabled_reason_ar/en` pair per method on a small `PrintMethod`
lookup table — heavier, only worth it if methods become fully data-driven (see Q10). Confirm the
Settings approach.

**Q10 — Are print methods a structural enum or a data-driven table in Phase 3?** §5.1 says "adding a
new print method must require only a database row," but pricing and validation genuinely branch on
method (sublimation → hex picker + area cost; vinyl → swatch grid + press passes) — the two behave
differently in code, not just in data.
*Recommended:* Phase 3 treats **`sublimation` and `vinyl` as a structural enum** (like `ProductType`
/ `PaymentMethod` — structural, not a business rule), while the **data-driven gate** (`allowed_
methods`, surcharges, disabled reasons) satisfies the acceptance clause ("adding a new stole colour =
a DB row only"). A genuinely new *method* with new behaviour (e.g. embroidery) is a deliberate future
structural addition, not a row. This matches how §15's acceptance is actually phrased (new **colour**,
not new **method**). Confirm the two-method structural scope.

**Q11 — `ClipArt` in Phase 3 or Phase 5?** §3 lists `ClipArt` under configurator inventory, but §5.7
clip art and §15 Phase 5 ("Clip-art library") place its *use* in Phase 5; §15 Phase 3 says
"**text objects only**."
*Recommended:* **defer the `ClipArt` model, CRUD and UI entirely to Phase 5** — building the table now
would violate the working agreement ("never create tables for future phases"). Phase 3 configurator
inventory is `StoleBase`, `VinylColor`, `DesignFont` only. Confirm.

**Q12 — Stole preview fidelity in Phase 3.** §5.6 specifies a 3-layer preview (SVG silhouette +
multiply texture overlay + design), but §15 Phase 5 explicitly lists "layered stole preview with the
multiply texture overlay."
*Recommended:* Phase 3 renders a **simple stole backdrop** (a flat fill/area bound to
`stole_base.hex` behind the canvas) — enough design context to place text — and **defers the layered
silhouette + multiply overlay to Phase 5** per §15. Confirm.

**Q13 — Undo/redo in Phase 3?** §5.3 describes a bounded 30-entry serialised-state stack, but §15
Phase 5 lists "undo/redo."
*Recommended:* **defer to Phase 5** with the other rich-editor tooling; Phase 3's acceptance does not
require it. Confirm.

---

*Next step: resolve Q1–Q5 (and Q6–Q10 before their tasks), then implement in dependency order via
`/task`. No implementation was done in this session.*
