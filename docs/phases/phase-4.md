# Phase 4 — Production Pipeline

Planning document. **No implementation code is written in this session.**

Scope reference: SPEC §15 "Phase 4 — Production Pipeline". Supporting sections: §6 (production output —
the whole manufacturing pipeline: sublimation PDF, vinyl cut SVGs, weeding guide, proof PDF, job sheet,
server-side harfbuzz shaping → outlines), §8 (order lifecycle — the full status pipeline + the
`proof_approved` hard gate + tokenised approval + 24 h reminder + notifications), §3 (domain model —
`ProductionFile`, `OrderEvent`), §10 (notifications on transitions), §11 (admin — one-click generation +
ZIP, inventory decrement on `in_production` / restock on cancellation), §5.5/§5.8 (Arabic: the server
render is the **authority**; text is harfbuzz-shaped and outlined), §13 (security — production renders
only from re-validated frozen snapshots; tokenised proof link), §14 (background worker; non-functional),
§16 (deliverables — worker systemd unit, `ARCHITECTURE.md` production section, OpenAPI).
Governing decision record: **`docs/decisions/ADR-001-arabic-text.md`** — Phase 4 builds **Tier 2**, the
server-side harfbuzz shaper the `TextShaper` seam anticipates; the **Node-vs-Python renderer** choice is
that ADR's standing Phase-4 open item (see Q1). The proof-approval gate is what makes the two-tier split
safe: the proof PDF comes from *this* pipeline, so any editor/server shaping divergence is visible to the
customer before material is consumed.

---

## 1. Verification of the previous phase (Phase 3)

SPEC §15 Phase-3 acceptance + the three ADR-001 additions. **All server-verifiable clauses pass** —
re-run live this session in the T11 acceptance walkthrough (freshly `scratch-reset` `nibras_scratch`,
mutations via `dev-api-scratch`): `make lint` green, `make test` **270** green (incl. the
§14-non-negotiable `test_pricing.py` / `test_design_validation.py` / `test_configurator_api.py`), `make
build` green.

| §15 Phase-3 acceptance clause | State | Evidence |
|---|---|---|
| Selects a dark stole → sublimation disabled **with a reason** | **PASS** | `GET /configurator/stoles` → Black `allowed_methods:["vinyl"]`; `GET /configurator/config` → bilingual `method_disabled_reasons` (`services/configurator.py` `get_config`; `components/configurator/MethodSelector.tsx`). |
| Adds Arabic text that renders with correct joining | **PASS (Chromium/Firefox); OPEN on Safari/iOS** | `frontend/lib/{arabic,shaper,fonts}` + `components/configurator/{StoleCanvas,TextTool}.tsx` (RTL `Textbox`, pinned fonts, §5.8 fast-path enforced). Chromium 151/Firefox 153 verified (ADR-001); **Safari desktop + iOS untested — handed to the shop** (see below). |
| Price updates as colours are added | **PASS** | `POST /pricing/quote` design line: 0→1→2 vinyl colours = **125000→132000→137000** (press passes), live-proven. `services/pricing.py` `_price_design_line`; `components/configurator/PricePanel.tsx`. |
| Saves the design, reloads, adds it to the cart | **PASS** | `POST /designs` 201 → `GET /designs/{id}` resume → `POST /cart/items {design_id}` re-priced server-side (`api/designs.py`, `services/design.py`, `services/cart.py add_design_item`; `components/configurator/DesignActions.tsx`, `?design=` resume). |
| Adding a new stole colour to the DB changes the UI with **no code deploy** | **PASS** | admin `POST /admin/configurator/stoles {Emerald}` → appears in public `GET /configurator/stoles` (Rule 4; `services/admin_configurator.py`). |
| ADR-001: §5.8 violation **blocked in UI *and* rejected by API** | **PASS** | forced Arabic `charSpacing`/`justify`/`path`/`styles` → **422** `design.arabic_char_spacing`/`_justify`/`_curved`/`_per_char_styles` (`services/design_validation.py`; UI gates in `TextTool.tsx`). |
| ADR-001: four spike strings on Chromium/Firefox/Safari-desktop/Safari-iOS | **PARTIAL (open item)** | Chromium/Firefox pass 5/5 (ADR-001, 2026-08-13). **Safari/iOS open** — no Apple hardware in the build env. |
| ADR-001: `measureArabicText()`-centred design matches centre | **PASS (utility) / browser-visual OPEN** | `frontend/lib/arabic.ts measureArabicText`; visual-centre confirmation is part of the Safari/iOS browser pass. |

**Nothing in Phase 3 *fails* its acceptance.** Carry-over items that do **not** block starting Phase 4
but **do** shape it (all in `docs/BUILD_STATE.md` "Deviations from spec"):

- **Safari desktop + iOS ADR-001 gate — OPEN, handed to the shop.** Not a Phase-4 build blocker (Phase 4
  touches no editor code) but a **production-launch** gate; if either Safari engine fails the four spike
  strings, escalate to `HarfbuzzShaper` in the editor — the seam exists. Phase 4 actually *builds* the
  server harfbuzz shaper, so the drop-in becomes concrete.
- **Checkout cannot process a configured-design line — a hard Phase-4 prerequisite.**
  `services/checkout.py` does `priced_by_variant[item.product_variant_id]` and `item.variant.product`;
  a design cart line (`variant_id = None`) **KeyErrors**. Phase 3 correctly stopped at add-to-cart, but
  §15 Phase-4 ("an order placed in Phase 3 produces a ZIP") requires checkout to **price + freeze the
  design snapshot** onto `OrderItem.design_json`. This is **T1**.
- **`OrderItem.design_json` is a JSONB column that exists but is always `null`** (checkout sets it None,
  `models/order.py:189`). The frozen design snapshot Phase 4 renders from lands here — no migration
  needed for the column, only the checkout wiring (T1).
- **§5.4 min text-height / min vinyl-stroke thresholds deferred to Phase 4** (BUILD_STATE deviation).
  Now buildable — the harfbuzz shaper (T5) gives exact metrics. See Q6.
- **No server-side render stack.** No RQ worker is wired (`rq` is a stack dep but there is no worker
  module); the design fonts exist only in `frontend/public/fonts/` (Phase 4 needs the **byte-identical**
  binaries server-side, §5.8-6, sha256 already on `DesignFont`); no `ProductionFile`/proof models; no
  render libraries installed. All Phase-4 setup, called out below.

**Conclusion:** Phase 3 acceptance passes on a live run (Safari/iOS gate explicitly open). Nothing blocks
starting Phase 4; the checkout-design-line gap (T1) and the renderer-stack setup are handled inside it.

---

## 2. Hard Rules this phase touches

Phase 4 is where **Rule 1's output half finally wakes up** — the phase exists to render the manufacturing
artefacts Phases 1–3 were forbidden from producing.

- **Rule 1 — `canvas.toJSON()` is never a print file (OUTPUT half NEWLY LIVE).** The whole phase. The
  production artefact is **rendered server-side at true physical dimensions** from the frozen
  `OrderItem.design_json`; the editor's browser preview is a working view, never the contract. **Do not
  screenshot the browser and do not accept a client-generated file as the artefact** (§6). All text is
  harfbuzz-shaped and converted to **glyph outlines** — no output file contains a live text object.
- **Rule 3 — never trust the design payload (extended to production).** Production renders **only** from
  the re-validated frozen snapshot. Checkout re-validates the design one more time before freezing (T1);
  the pipeline never dereferences a live `Design` row or trusts client-supplied dimensions — bounds/area
  are recomputed with **harfbuzz metrics** (closing the Phase-3 conservative-estimate gap, §5.8-5).
- **Rule 4 — rules come from DB rows.** The **sublimation colour-correction table** is `Setting` rows
  (§6); the §5.4 min-size thresholds (Q6) are `Setting` rows; the vinyl press-pass separation is driven
  by `VinylColor` rows. No hardcoded colours/thresholds/correction values.
- **Rule 5 — Arabic/RTL built in.** The **proof PDF and job sheet are bilingual** and must render Arabic
  with correct joining — server-side, this is now the *authority*. The proof is what the customer
  approves, so Arabic correctness on the server is non-negotiable (§5.5/§6).
- **Rule 2 — prices recomputed server-side.** Production does not price. *If* Q4 adds `printed_area_cost`
  (now that exact area is computable), it plugs into the single `PricingService` as another breakdown
  component — never a second formula.
- **Rule 6 — Fabric owns geometry, Zustand owns configuration.** Not directly touched (no editor
  changes), but the **server render must match the editor within the proof-gate tolerance** — the
  reconciliation the ADR-001 two-tier split depends on.

**Not touched:** none are dormant. (Rule 6 is only touched indirectly, via the render/editor
reconciliation the proof gate manages.)

---

## 3. Task breakdown

Thirteen tasks, each ~200–400 lines of code + config. Backend-first: the checkout gap + data model, then
the worker + render stack bottom-up (fonts/deps → shaping → scene → the three output families → the
generation job), then the lifecycle/proof gate, then the admin+customer UI, closing with verification.
The **renderer** (T4–T10) is the §14-non-negotiable production-pipeline test surface and gets the
heaviest coverage — every geometric claim (true size, 3 mm bleed, mirroring, per-colour separation,
outlined text) is asserted by re-parsing the emitted vector, not by eye.

Dependency graph:
```
Phase-3 T6 ── T1 (checkout freezes the design snapshot)
T1 ── T2 (ProductionFile + proof model + migration)
        T3 (RQ worker + queue infra)                     [independent infra]
Q1 ── T4 (server-side fonts + Python render stack) ── T5 (harfbuzz shaping → outlines)
T5 ── T6 (canvas_json → SVG scene, text outlined)
T6 ──┬─ T7 (sublimation PDF: mirrored, bleed, colour-corrected)
     ├─ T8 (vinyl per-colour cut SVGs + weeding guide + reg marks)
     └─ T9 (proof PDF + job sheet, bilingual)
T2,T3,T7,T8,T9 ── T10 (generation job + admin endpoint + ZIP, proof-gated)
T2,T3,T10 ── T11 (configured-order lifecycle + proof gate + tokenised link + inventory + reminders)
T10,T11 ── T12 (admin production UI + customer proof-approval page, frontend)
T13 (verification + docs + BUILD_STATE) depends on all.
```

### T1 — Checkout prices + freezes the configured-design snapshot (backend)
- **Files:** `services/checkout.py` (handle `design_id` cart lines: route through the T5 design quote
  path for pricing, **re-validate** the design [Rule 3], and freeze `OrderItem.design_json =
  {canvas_json, stole_base_id, method}` + `design_id`, `product_snapshot` describing the configured
  stole), `schemas/checkout.py` if needed, `tests/test_checkout.py`.
- **Spec:** §6 (the artefact is rendered from this snapshot), §13.1 (re-validate before an order is
  accepted), §3 (`OrderItem` frozen snapshot).
- **Depends on:** Phase-3 T6 (design cart lines) + T5 (design quote path).
- **Verify:** a guest checks out a configured design line → `OrderItem.design_json` carries the frozen
  canvas + stole + method; a design invalid at checkout (e.g. a since-deactivated stole) → the same
  409/422 path as the cart boundary, **no order written**. Mixed variant+design cart checks out.

### T2 — `ProductionFile` + proof model + migration (backend)
- **Files:** `models/production.py` (`ProductionFile`: `id`, `order_item_id` FK, `kind`
  [`sublimation_transfer`|`vinyl_cut`|`weeding_guide`|`proof`|`job_sheet`], `color_hex` nullable [per
  cut file], `file_url`, `generated_at`), proof fields on `Order` (`proof_token` unique nullable,
  `proof_sent_at`, `proof_approved_at` — Q3), a hand-written additive migration, `models/__init__.py`,
  `tests/test_models.py`.
- **Spec:** §3 (`ProductionFile`), §8 (`proof_approved` gate + tokenised link).
- **Depends on:** T1.
- **Verify:** migration `upgrade head`/`downgrade base` clean on an empty DB; `ProductionFile` FK →
  `order_item`; `Order.proof_token` unique/indexed.

### T3 — RQ worker + queue infrastructure (backend + deploy)
- **Files:** `core/queue.py` (Redis-backed RQ `Queue` + an `enqueue` helper + job-status read),
  `app/worker.py` (worker entrypoint), move the Phase-2 notification dispatch behind the queue (Q8),
  `Makefile` (`dev-worker`), `deploy/nibras-worker.service` (systemd, §16), `.env.example` (queue keys),
  `tests/` (enqueue + a fakeredis-backed job).
- **Spec:** §1/§14 (background worker for render + notifications), §16 (worker systemd unit).
- **Depends on:** — (infra; parallel with T1/T2).
- **Verify:** `make dev-worker` runs; a smoke job enqueues + executes against fakeredis in tests; the
  systemd unit lints (`systemd-analyze verify` if available, else documented).

### T4 — Server-side design fonts + the Python render stack (backend)
- **Files:** ship the **byte-identical** design-font binaries server-side (`backend/assets/fonts/` or via
  `StorageBackend`), a font-resolver that verifies each against `DesignFont.file_sha256` (§5.8-6 —
  identical both tiers, fail loudly on mismatch), add render deps to `pyproject.toml`
  (**`uharfbuzz`, `fontTools`, `svgwrite`, `cairosvg`, `reportlab`** — per Q1/Q2), `tests/`.
- **Spec:** §5.5/§5.8-6 (identical pinned binaries), §6 (implementation note — Python route).
- **Depends on:** Q1 (renderer language), Q2 (PDF lib).
- **Verify:** the four seeded families resolve to on-disk binaries whose sha256 **equals the
  `DesignFont` rows** (the T7-Phase-3 hashes); a tampered/missing binary raises.

### T5 — Harfbuzz text shaping → glyph outlines (backend, the core primitive)
- **Files:** `services/render/shaping.py` — given a text run (string, family, size, position, direction)
  from `canvas_json`, shape with **uharfbuzz** and extract glyph **outline paths** via `fontTools`
  (`getGlyphSet`/pen) → vector contours at true mm; a `harfbuzz_extent()` for **exact** Arabic
  bounds/area (replaces the Phase-3 conservative estimate; enables Q6 min-size + Q4 area cost),
  `tests/test_shaping.py`.
- **Spec:** §6 (text shaped server-side with harfbuzz → outlines), §5.8-5 (exact metrics), §5.5
  (authority).
- **Depends on:** T4.
- **Verify:** `الله` outlines to connected contours whose extent matches the harfbuzz advance (not
  Fabric's +8.7%); a Latin + a mixed string outline correctly; no live text object in the output.

### T6 — `canvas_json` → SVG scene reconstruction (backend)
- **Files:** `services/render/scene.py` — reconstruct the design from the **frozen** `canvas_json` in
  Python (`svgwrite`): objects at true mm, text as **outlined paths** (from T5), fills from the design;
  the shared scene both output families consume; **never** dereferences a live row (Rule 3),
  `tests/test_scene.py`.
- **Spec:** §6 (reconstruct from canvas JSON; no browser screenshot), Rule 1/3.
- **Depends on:** T5.
- **Verify:** a two-text-object design → an SVG with two outlined-path groups at the expected mm
  coordinates; the scene contains **zero** `<text>` elements.

### T7 — Sublimation PDF output (backend)
- **Files:** `services/render/sublimation.py` — vector **PDF at true physical size** with **3 mm bleed**,
  **horizontally mirrored** (transfer pressed face-down), fonts→outlines (T6), colours through the
  **sublimation correction table** (`Setting` rows, seeded), `scripts/seed.py` (correction Settings +
  document calibration), `tests/`.
- **Spec:** §6 sublimation output.
- **Depends on:** T6.
- **Verify:** the emitted PDF's media box = physical size + 3 mm bleed; re-parsing shows the scene
  **mirrored** on X; a correction `Setting` change shifts output colour; no `<text>`/live glyphs.

### T8 — Vinyl cut SVGs + weeding guide (backend)
- **Files:** `services/render/vinyl.py` — **one SVG per distinct colour** (only that colour's closed
  outline paths, true size, a **registration-mark** set), plus `weeding_guide.pdf` (all colours
  composited + a layering order for the operator), `tests/`.
- **Spec:** §6 vinyl output.
- **Depends on:** T6.
- **Verify:** an N-colour design → **N** cut SVGs, each containing only its colour's paths + reg marks;
  the weeding guide lists all N in a stable layer order; paths are closed outlines (no `<text>`).

### T9 — Proof PDF + job sheet (backend)
- **Files:** `services/render/proof.py` (composed mockup + order number, customer name, stole colour,
  method, quantity, per-unit personalisation list — **bilingual**, RTL-correct) + `jobsheet.py` (one-page
  operator summary), `tests/`.
- **Spec:** §6 (proof PDF + job sheet), §5.5 (proof surfaces shaping divergence at the §8 gate), Rule 5.
- **Depends on:** T6.
- **Verify:** the proof renders the order metadata + the mockup with correctly-joined Arabic; the job
  sheet fits one page with all press-operator fields.

### T10 — Production-file generation job + admin endpoint + ZIP (backend)
- **Files:** `services/production.py` (the worker job orchestrating T7–T9, storing `ProductionFile` rows
  via `StorageBackend`, **gated on `proof_approved`** — §8 hard gate), `api/admin/production.py` (`POST
  /admin/orders/{id}/production-files` → enqueue + return job id, **409 if not `proof_approved`**; `GET
  …/production-files.zip` → the ZIP), `main.py`, `tests/`.
- **Spec:** §6 endpoint, §8 (no files before proof approval), §11 (one-click generation + ZIP).
- **Depends on:** T2, T3, T7, T8, T9.
- **Verify:** generation on a non-`proof_approved` order → **409**; on an approved order → a job id, then
  `ProductionFile` rows + a downloadable ZIP whose members measure correctly in vector software (the §15
  acceptance).

### T11 — Configured-order lifecycle + proof gate + tokenised link + inventory (backend)
- **Files:** `services/admin_orders.py` (a **configured-order** transition graph adding
  `payment_confirmed → proof_sent → proof_approved → in_production → quality_check → ready/shipped →
  completed`, alongside the Phase-2 standard graph), `services/proof.py` (`proof_sent` renders the proof
  [T9] + notifies with a **tokenised no-login link**; `approve`/`reject`), `api/proof.py` (`POST
  /proof/{token}/approve`|`/reject` — unauthenticated, capability by token), inventory decrement on
  `in_production` / restock on `cancelled` (§11), the 24 h unapproved-proof reminder (Q8/scheduler),
  notification templates, `OrderEvent` on every transition, `tests/`.
- **Spec:** §8 (full pipeline + hard gate + tokenised link + 24 h reminder + notifications), §11
  (inventory decrement/restock), §10.
- **Depends on:** T2, T3, T10.
- **Verify:** `proof_sent` mints a token + fires the notification; `POST /proof/{token}/approve` →
  `proof_approved` (wrong/absent token → 404); production is blocked until then; `in_production`
  decrements stole stock + vinyl length, `cancelled` restocks; every transition writes an `OrderEvent`.

### T12 — Admin production UI + customer proof-approval page (frontend)
- **Files:** extend `components/admin/orders/AdminOrderDetail` (rendered proof, one-click **Generate
  production files** + ZIP download, the proof-gate status controls), `app/[locale]/proof/[token]/page.tsx`
  + `components/proof/*` (the **tokenised, no-login** approve/reject page showing the proof), `lib/api/*`,
  `messages/{ar,en}.json`.
- **Spec:** §11 (admin order detail — proof, generation, ZIP), §8 (customer approval via tokenised link),
  §12 (RTL/i18n).
- **Depends on:** T10, T11.
- **Verify (live, scratch API for mutations):** admin opens a paid configured order → sends proof →
  customer opens `/proof/{token}` (no login) → approves → admin generates files → downloads the ZIP;
  generation is disabled/blocked before approval; `/ar` correct.

### T13 — Phase-4 verification + docs + BUILD_STATE
- **Files:** append Phase 4 to `docs/BUILD_STATE.md`; fill the **production-pipeline section of
  `docs/ARCHITECTURE.md`** (currently a Phase-4 stub); record any new convention (the render pipeline,
  the harfbuzz/outline rule, the proof gate); finalise `.env.example`/`Makefile`/`deploy` (worker unit).
  **No feature code.**
- **Spec:** §15 Phase-4 acceptance, §16.
- **Depends on:** all.
- **Verify — live §15 Phase-4 acceptance** on `nibras_scratch` (mutations via `dev-api-scratch`): an
  order placed from a Phase-3 design → proof approved → **a downloadable ZIP whose files measure
  correctly in vector software, sublimation transfer mirrored, vinyl separated one file per colour**;
  **production files cannot be generated before proof approval** (409). `make test` (incl. the
  non-negotiable render/pipeline tests) + `make lint` + `make build` green.

---

## 4. Open ambiguities (questions + recommended answers)

Recommended answer first. Resolve **Q1–Q2 before T4** (they choose the render stack); Q3 before T2;
Q4/Q6 before T5; the rest before their task.

> **Q1, Q3, Q4, Q6 RESOLVED (2026-08-23) — the recommended answer for each was adopted.** Net effect:
> the production renderer is **Python** (`uharfbuzz` + `fontTools` + `svgwrite` + `cairosvg`/ReportLab in
> the RQ worker — no Node service) [Q1]; the pricing engine gains a **`printed_area_cost`** breakdown
> component (mm² × a `Setting` rate, computed from the T5 harfbuzz area) [Q4]; the proof credential is a
> **`proof_token` column on `Order`** (+ `proof_sent_at`/`proof_approved_at`), one active proof per order
> [Q3]; and the **§5.4 min text-height / min vinyl-stroke thresholds are added** as `Setting`-backed
> `design_validation` rules (`configurator.min_text_height_mm` / `configurator.min_vinyl_stroke_mm`, own
> `design.*` codes) on the cart-add + checkout paths [Q6]. **Q2, Q5, Q7–Q11 stand at their recommended
> defaults** below, to be confirmed at their task (scope confirmations). The questions stand as the
> rationale of record.

**Q1 — Renderer language: Node headless-Fabric service vs Python (uharfbuzz + fontTools + svgwrite +
cairosvg/ReportLab)?** SPEC §6's implementation note allows either; ADR-001's Phase-4 open item says
"prefer whichever keeps the pipeline in one language."
*Recommended:* **Python.** The backend + worker are already Python; a Python renderer means no second
runtime/service to deploy, monitor, or keep font-synced, and `uharfbuzz` + `fontTools` give
harfbuzz-exact shaping + glyph-outline extraction natively. A Node headless-Fabric service reuses the
editor's exact renderer (tighter proof-gate parity) but adds a Node deployment surface and a second
place fonts can drift. Accept the small editor/server parity risk — the proof gate exists precisely to
catch it. **Confirm before T4.**

**Q2 — Vector/PDF library split.** *Recommended:* build the scene as **SVG** (`svgwrite`) and rasterise/
convert to **PDF via `cairosvg`** for the true-size vector artefacts (sublimation, weeding guide);
use **ReportLab** for the text-heavy, multi-field **proof PDF + job sheet** (easier page layout +
bilingual text blocks). Vinyl cut files stay **SVG** (a cutter consumes SVG directly). Keep one scene
builder (T6) feeding both.

**Q3 — Proof-approval token storage.** *Recommended:* a **`proof_token` column on `Order`** (+
`proof_sent_at`/`proof_approved_at`), mirroring the `Design.share_token` precedent — one active proof per
order in Phase 4; a re-proof after an admin edit mints a new token and clears `proof_approved_at`. A
separate `Proof` history table (multiple versions) is deferred until the shop needs proof revisions.

**Q4 — Does Phase 4 add `printed_area_cost` to pricing?** Phase-3 Q4 explicitly deferred it "to Phase 4"
because it needs the exact printed area, which T5 now computes. *Recommended:* **yes — add
`printed_area_cost` as one more `PricingService` breakdown component** (mm² of ink/vinyl coverage × a
`Setting` rate, Rule 4), since the harfbuzz area is now available and Phase-3 parked it here. Keep
`font_licensing`/`rush` deferred (usually zero / no demand) and `personalization_fee` → Phase 6. If the
shop does not want area-based pricing, this is a one-line opt-out (rate = 0).

**Q5 — Sublimation colour-correction table shape + calibration.** *Recommended:* a small set of
`Setting` rows (a per-channel or per-swatch mapping, identity by default) applied at render; **document
that it must be calibrated against a physical test print** (§6) and ship an identity default so output
is correct-by-construction until calibrated. Not a blocker.

**Q6 — §5.4 min text-height / min vinyl-stroke thresholds (deferred from Phase 3).** *Recommended:*
**add them now** as `design_validation` rules backed by `Setting` rows
(`configurator.min_text_height_mm`, `configurator.min_vinyl_stroke_mm`), using the T5 harfbuzz metrics,
each with its own `design.*` code — closing the §5.4 gap ("impossible to submit below threshold") on both
the cart-add and checkout re-validation paths (Rule 3/4).

**Q7 — Inventory decrement mechanics (§11).** *Recommended:* on the `in_production` transition, decrement
`StoleBase.stock_qty` by the order line quantity and `VinylColor.stock_length_mm` by an **estimated
consumption** derived from the design's bounds × quantity (per distinct colour); restock the same on
`cancelled`. Do it transactionally inside the transition. Flag the vinyl-length estimate as approximate
(a calibration refinement, like Q5); low-stock alerts are §11 but the *alerting* UI can be minimal in
Phase 4 (the decrement is the acceptance-relevant part).

**Q8 — Notifications + the 24 h reminder: sync vs worker + scheduler.** *Recommended:* move notification
dispatch **onto the RQ worker** (the §1 stack lists the worker for "notification dispatch"), keeping the
Phase-2 channel abstraction; implement the 24 h unapproved-proof reminder with a **scheduled job**
(`rq-scheduler` or a systemd timer, whichever is lighter — document the choice). Keep both minimal;
providers remain stubs until real integrations (§10).

**Q9 — Re-proof after change / proof rejection.** *Recommended:* a proof **reject** records an
`OrderEvent` + notifies the shop and returns the order to a pre-proof state; a re-render mints a new
token and clears approval (Q3). No customer-side design editing of a placed order in Phase 4 (that is a
support action); out of scope beyond mint-new-token.

**Q10 — Registration marks + true-size fidelity check.** *Recommended:* ship a standard corner
registration-mark set on every vinyl cut file (fixed mm offsets); the acceptance "measures correctly in
vector software" is asserted in tests by **re-parsing the emitted SVG/PDF geometry** (media box, path
extents, mirror transform), never by eye — this is the §14-non-negotiable coverage for the pipeline.

**Q11 — Bruno/Postman collection (§16 deferred).** *Recommended:* keep deferred — FastAPI already exposes
OpenAPI at `/docs`/`/openapi.json`; a Bruno collection lands with Phase-7 hardening unless the shop needs
it sooner. Not a Phase-4 acceptance item.

---

## 5. Deferred out of Phase 4 (do not build now)
- **Bulk personalisation** (Phase 6, §7) — master design, CSV/XLSX, N-design generation,
  `PersonalizationSet`, the nested `order/NB-…/{index}_{name}/` output + master index, the shareable
  class name-entry form. Phase-4 proof/job-sheet render a **single** design's personalisation list; the
  N-design fan-out is Phase 6.
- **Rich design tools** (Phase 5, §5.6/§5.7) — clip art, image upload + DPI, curved/arc Latin text,
  **text stroke** (the optional §5.7 decorative stroke — *not* the §6 glyph outlining this phase
  builds, which is mandatory for every artefact), templates, layered multiply preview, undo/redo,
  mobile toolbar. Model-based **background removal** moved to Phase 7 (2026-08-24).
- **Upload orders + preflight + full hardening** (Phase 7, §9/§14) — `type=upload`, ClamAV, signed/
  expiring URLs, the reporting dashboard, Sentry, the full systemd/Caddy/backup deploy set (the **worker**
  unit lands in T3; the API/web units + Caddyfile + `backup_db.sh` stay Phase 7), load check on the
  configurator.
- **Closing the Safari/iOS ADR-001 gate** — needs Apple hardware; handed to the shop (a launch gate, not
  a Phase-4 task). Phase 4 makes the `HarfbuzzShaper` escalation concrete by building the server shaper.
