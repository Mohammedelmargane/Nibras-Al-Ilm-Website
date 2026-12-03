# Phase 6 — Bulk Personalisation (Class Orders)

Planning document. **No implementation code is written in this session.**

Scope reference: SPEC §15 "Phase 6 — Bulk Personalisation". Supporting sections: **§7** (the whole
flow — master design with personalised fields, CSV/XLSX import and inline table, per-row validation
and preview, N-design generation, the cart line and its pricing, the nested production output, the
shareable class link, the group status page), §4 (`apply_quantity_tier` and `personalization_fee` —
**the two §4 terms that have never been built**), §3 (`CartItem.personalization_set_id`, dormant
since Phase 2), §6 (every derived unit is an artefact set rendered server-side at true size; the
proof's per-unit personalisation list), §11 (the order detail's personalisation table), §13.1/§13.4
(re-validation of every derived design; rate-limiting the shared-link name-entry form), §12
(Arabic names are the payload, not a label — RTL tables, CSV encodings, locale numerals), §14
(mobile; and the **Playwright coverage that still does not exist**), §5.4/§5.8-5 (a name that will
not fit is a manufacturing fact, measured with harfbuzz, never with `len()`).

**The shape of this phase, stated once.** Phases 1–5 built a pipeline that manufactures *one design
per order line*. Phase 6 breaks that assumption in three places at once: the **cart line** stops
being one design and becomes a set of N, the **pricing formula** finally needs its two missing
terms, and the **production pipeline** stops emitting one folder per order item and starts emitting
one per graduate. None of those three survive being built independently — a set that prices without
tiers is the wrong money, a set that checks out without materialising its designs is an order the
shop cannot fulfil, and a set whose rows were never measured is sixty stoles with three names
running off the edge. The task order is therefore **the substitution primitive first, then the row
verdicts, then one horizontal cut at a time: data → price → order → artefact**, with the editor and
the table built on top of a backend that is already correct.

**The unit of trust is the row, not the table.** A class link is a URL a hundred strangers hold.
Every row that arrives through it is an untrusted string that will end up on fabric, so the
server — not the table UI — decides whether it fits, whether the font can draw it, and whether it
becomes a `Design` at all (Rule 3).

---

## 1. Verification of the previous phase (Phase 5)

SPEC §15 Phase-5 acceptance. Re-run live this session against the working tree at `cf62704`:
`make test` **743 backend + 190 frontend passed**, `make lint` **green** (ruff + `ruff format
--check` 168 files + eslint + `tsc --noEmit`), `make build` **green** with the §14 bundle budget
**PASS** (`/[locale]/configure` route JS 14.9/22.0 kB, first load 165.0/180.0 kB, shared 103.0/115.0 kB).

### The acceptance clauses

| §15 Phase-5 acceptance clause | State | Evidence |
|---|---|---|
| A customer **designs a complete stole on a phone**, using clip art and rotated Arabic text, **without desktop assistance** | **PASS** | Run live at T15 on `nibras_scratch`: 20/20 checks at a 393 × 727 `dir=rtl` viewport, touch events only, **zero mouse presses** asserted (BUILD_STATE T15). Code: the bottom-sheet toolbar in `components/configurator/ToolPanel.tsx` + `ConfiguratorView.tsx`, pinch/pan in `lib/canvas/viewport.ts` (one gesture writing the **viewport matrix**, never object coordinates). |
| The **curve/arc control is available for Latin text** | **PASS** | `components/configurator/TextTool.tsx:304-336` renders the slider; `lib/canvas/curve.ts` + `services/render/curve.py` place glyphs along the arc on both tiers (Phase-5 T7/T8). |
| …and **renders disabled with a bilingual explanation** on any text object containing Arabic | **PASS** | `TextTool.tsx:324,333`; the message is **one string carrying both languages**, Arabic-first on `/ar` and English-first on `/en` — re-read this session from `messages/ar.json` and `messages/en.json` (`Configurator.textTool.curveDisabledArabic`). Enforced server-side too: `design.arabic_curved` in `services/design_validation.py:99`. |
| ADR-001's curved-Arabic open item **revisited before this phase** | **PASS** | Answered by the product owner 2026-08-24: not demanded. Latin-only stands, the ADR was not re-opened, `phase-5.md` Q1. |
| **Background removal**: model-based deferred to Phase 7; a plain white threshold may ship | **PASS** | `services/assets.py:337` `remove_white_background`, gated on the `configurator.background_removal` Setting (off unless the shop turns it on). No ML dependency in the deployment. |

The phase's own feature list is complete: clip art (`models/configurator.ClipArt`, `core/svgclipart.py`,
`components/configurator/ClipArtPicker.tsx`), image upload with DPI validation (`services/assets.py`,
`components/configurator/ImageTool.tsx`), curved text, text stroke (`services/render/stroke.py`),
templates (`models/template.py`, `TemplatePicker.tsx`), the §5.6 layered preview with the multiply
overlay (`lib/canvas/stole-preview.ts:5`), undo/redo as a bounded serialised stack
(`lib/canvas/history.ts`), and mobile touch + bottom sheet.

**Phase 5 passes its §15 acceptance.** Nothing blocks starting Phase 6.

### What does not actually pass

Ten items. Items 1–2 are debt **this phase must clear** because bulk pricing is built on them;
items 3–4 are launch gates the shop holds; the rest are carried forward with a home already named.

1. **§4's `apply_quantity_tier` does not exist for configured stoles.** §4:
   `line_total = apply_quantity_tier(unit_price, quantity) + setup_fee`. `services/pricing.py:237`
   computes `unit_price * line.quantity + setup_fee` — no tier lookup at all on the design path.
   `PriceTier` rows hang off `Product` (`models/catalogue.py:154-169`) and a configured stole has
   no product row, so there is nothing to look tiers up *by*. Recorded as parked-for-Phase-6 at
   phase-5 §1 item 9. **§7 item 5 requires it explicitly** ("with quantity-tier discounts applied"),
   and the §15 acceptance is sixty units. **→ T6, and Q2/Q3 must be answered first.**
   Note the seed already carries the intended numbers and nothing reads them:
   `scripts/seed.py:1243-1247` gives the `custom-graduation-stole` product tiers `1–9 → 120`,
   `10–49 → 105`, `50+ → 90`.
2. **§4's `personalization_fee` does not exist.** §4 names it as a per-unit term
   ("per-unit fee when names differ (see §7)"). `grep -rn 'personalization' backend/app` returns
   one hit: the dormant column comment in `models/cart.py`. **→ T6.**
3. **ADR-001's Safari desktop + Safari iOS shaping gate is still open** — a **Phase-3** acceptance
   clause (`docs/decisions/ADR-001-arabic-text.md:107`, results table lines 130–131) that has never
   been closed, because no Apple hardware has been available in any session. Phase 5 sharpened it
   rather than closing it: §15's Phase-5 acceptance is designing on a phone, the T15 run was
   **Chromium-on-Linux**, and on iOS every browser engine is WebKit. It is a launch gate, and
   Phase 6 makes it worse in one specific way — a class link is opened on *sixty* phones, most of
   them not the shop's. See **Q18**.
4. **§14's Playwright coverage does not exist.** §14 lists *"Playwright for the checkout and
   configurator happy paths"* among the non-negotiable tests. There is no harness anywhere: no dev
   dependency, no `e2e/` directory, nothing in `make test` (the only `playwright` strings in the
   repo are transitive entries in `frontend/package-lock.json`). This is not academic — the Phase-5
   T15 run found that adding a configured stole to the cart showed the customer an error and then
   bricked the cart page (`frontend/lib/api/cart.ts`, a Phase-3-era contract break that survived two
   whole phases). BUILD_STATE already says it "should be one of the first things Phase 6 or 7 picks
   up". Phase 6's acceptance is a sixty-row browser flow, which is the strongest argument yet.
   **→ T11**, subject to **Q17**.
5. **Nothing verifies the frontend↔backend wire contract.** Same root cause as item 4: the Zod
   mirrors in `frontend/lib/api/*.ts` are hand-maintained copies of the Pydantic schemas. Phase 6
   adds a whole new API surface (`lib/api/personalization.ts`), so the class of defect grows.
   A contract test generated from the exposed OpenAPI schema would close it at once; not scoped
   here — see §5 Deferred.
6. **Admin-uploaded design fonts are not resolvable by the render/measure tier** (a Phase-4 T4 gap,
   found at Phase-5 T2). `api/admin/configurator.py:243` stores an uploaded font at
   `fonts/<uuid>.<ext>` through the `StorageBackend`, while `services/render/fonts.py:87-88`
   resolves `<render_fonts_dir>/<family lowercased>.woff2`. A font the shop adds through the admin
   UI resolves for **no** server tier and now fails loudly at the quote (`design.font_unavailable`).
   Unchanged this session. It does not block Phase 6 — the seeded families work — but note the
   coincidence: a class order is exactly when a school asks for its own font. Carried.
7. **The sublimation colour-correction table ships as identity and is uncalibrated** (§6). Seeded
   as `production.sublimation.correction.*` with gain 1.0 / offset 0 and an empty swatch map
   (`scripts/seed.py:300`, `:350-364`). Needs a physical test print, not code.
8. **§14's "interactive within 3 seconds on a mid-range Android over 4G" has never been measured on
   a device.** The bundle budget (`frontend/bundle-budget.json`, enforced by `make build`) and
   `make lighthouse-configure` are proxies; the device claim needs hardware.
9. **§11's production-day view and low-stock alerting UI are not built.** The print-method filter
   landed at Phase-5 T15 and the inventory *movement* exists (`services/inventory.py`), but the two
   admin surfaces do not. Not a §15 clause for any phase; carried to Phase 7.
10. **Guest uploaded assets are never reclaimed, and nothing scans an upload for viruses**
    (Phase-5 T9). `virus_scan_status` is recorded `pending` and never advances. Both belong to
    Phase 7's asset hardening alongside §13.5 signed URLs and §13.6 attachment serving.

**Conclusion.** Both halves of the §15 Phase-5 acceptance pass, verified live at T15 and re-checked
green this session. Items 1 and 2 are §4 debt Phase 6 must clear because §7 item 5 is built on
them. Items 3 and 4 are the two things standing between this codebase and a launch, and item 4 is
where this phase should spend a task.

---

## 2. Hard Rules this phase touches

All six. Rules 2 and 3 take the heaviest load of any phase so far, because for the first time an
**anonymous third party** contributes content that ends up on fabric.

- **Rule 1 — `canvas.toJSON()` is never a print file.** Sixty derived canvases are still sixty
  re-editing records. Every unit's artefact set is rendered server-side at true physical size from
  the **frozen** `OrderItem.design_json` by the existing §6 pipeline (T8). The per-row preview in
  the class table (T13) is a screen affordance drawn from the substituted JSON and is never an
  input to anything printed; the proof the customer approves is the server render, as it has been
  since Phase 4.
- **Rule 2 — prices recomputed server-side.** The two missing §4 terms land here (T6), which makes
  this the first phase where the *quantity* of a configured line is itself derived from server
  state: the line's quantity is the set's row count, not a number the client sends (T7, Q5). The
  class table shows a total; it computes none. Sixty units crossing a tier boundary must move the
  price through `PricingService` and nowhere else, and checkout's existing 409-and-re-confirm path
  covers a set whose rows changed between quote and payment.
- **Rule 3 — never trust the design payload.** The largest *input surface* expansion of the project:
  a public, unauthenticated, rate-limited form (§13.4) that appends rows to a set (T9). Every
  defence is server-side — the substitution itself happens on the server from the master's canvas
  and the row's values (T1), so a client cannot inject a sixty-first design or a design whose text
  came from somewhere other than a validated row; each derived design is re-validated through the
  existing `validate_design` before it can be priced or ordered (T7); the row cap, the per-cell
  length cap and the field-key allowlist are enforced at every entry point (import, inline, public
  form); and the fit verdict is measured with harfbuzz through `services/design_metrics.py`, never
  from a client-supplied width (§5.8-5, §13.1).
- **Rule 4 — rules come from database rows.** Every number this phase introduces is a `Setting` or
  a catalogue row: the personalisation fee, the row cap, the per-cell length cap, the public form's
  rate limit, and — the important one — the **quantity tiers, which must come from `PriceTier`
  rows** (§4 is explicit), never a percentage baked into the pricing service. No field-key enum in
  TypeScript, no `if (key === "name")`.
- **Rule 5 — Arabic/RTL is built in.** This phase's payload *is* Arabic text. The class table and
  the public form are RTL with logical properties only; row indices render in the locale's numerals
  (§12, per the post-Phase-5 numeral fix); the CSV importer must read what Excel on an Arabic
  Windows actually writes (UTF-8 with BOM, and cp1256); the overflow verdict is a shaped-advance
  measurement, so a lam-alef ligature is not counted as two glyphs' width; and every warning is a
  message key with an Arabic and an English string, including the ones the public form shows to
  someone who never opened the shop.
- **Rule 6 — Fabric owns geometry, Zustand owns configuration.** The field-marking control (T10)
  writes the key through the imperative canvas controller and reads it back off the debounced
  one-way push, exactly like the Phase-5 stroke and curve controls — no store→Fabric effect. The
  per-row preview (T13) renders **off the editor canvas** on its own surface; it must never load a
  substituted canvas into the live Fabric instance, which would make the customer's editor show a
  classmate's name and would put a store-driven write on the geometry path.

**Not touched:** none.

---

## 3. Task breakdown

Sixteen tasks. The substitution primitive and the row verdicts first (T1–T4), then the horizontal
cut — data, price, order, artefact (T5–T9) — then the editor and the table on top of a backend that
is already right (T10–T15), closing with verification (T16). Each is ~200–400 lines of code + tests
+ messages.

Dependency graph:
```
T1 (personalised fields: shared reader + server-side substitution + validator rules)
T2 (PersonalizationSet / PersonalizationEntry models + migration + the cart FK)
T3 (row verdicts: fit, font coverage, empties)                 ← T1
T4 (CSV / XLSX parsing)                          [independent, pure]      [needs Q7]
T5 (set API: create, replace rows, per-row verdicts)           ← T2,T3,T4
T6 (bulk pricing: quantity tiers + personalization_fee)        ← T2,T5    [needs Q2,Q3,Q4]
T7 (cart + checkout: N designs materialised and frozen)        ← T6       [needs Q5,Q6]
T8 (nested production output + the master index PDF)           ← T7       [needs Q14,Q15]
T9 (the class link: self-service name entry, public)           ← T5       [needs Q11,Q12,Q13]
T10 (editor: mark a text object as a personalised field)       ← T1
T11 (Playwright harness + the existing happy paths)  [independent]        [needs Q17]
T12 (the class table: inline entry, import, per-row warnings)  ← T5,T10   [needs Q16]
T13 (per-row preview)                                          ← T12
T14 (class link page + cart / checkout / group-status display) ← T9,T12
T15 (admin: the §11 personalisation table + per-unit files)    ← T8
T16 (verification + docs + BUILD_STATE) depends on all.
```

### T1 — Personalised fields: the shared reader, server-side substitution, validator rules (backend)
The primitive everything else in the phase stands on. A **field is a marked text object**, and the
canvas carries a *key*, never the substituted text — the same Rule-3 shape as `clipArtId` and
`curvature`.
- **Files:** `app/core/fabric.py` (`PERSONALIZATION_FIELD_KEY`, `personalization_field(obj)`, the
  key syntax, beside the existing `clip_art_id`/`curvature` readers), new
  `app/services/personalization.py` (`fields_in(canvas_json) -> list[str]`,
  `substitute(canvas_json, values) -> dict` — pure, no DB), `app/services/design_validation.py`
  (new codes: `design.field_key_invalid`, `design.field_on_non_text`, `design.too_many_fields`),
  `frontend/lib/canvas/fields.ts` + `fields.test.ts` (the twin, asserted equal to the backend the
  way `MAX_CURVATURE` and `core/arabic` ⇄ `lib/arabic.ts` already are),
  `tests/test_personalization.py`, `tests/test_design_validation.py`.
- **Spec:** §7 items 1/4, §13.1, §5.8-1 (a field is still a uniformly styled text object), Rule 3/4/6.
- **Depends on:** —
- **Verify:** substituting `{"name": "سارة المبروك"}` into a master with one marked textbox yields a
  canvas identical to the master except that object's `text` — asserted by diffing the two JSON
  documents, not by eyeballing the string; **two objects sharing a key are both substituted** (a
  stole has two side panels and the same name usually belongs on each — see Q1), and that is a
  test, not an accident; a field key on a `Path` or `Image` is rejected with
  `design.field_on_non_text`; a key outside the allowlisted syntax is rejected; a master with no
  fields still validates exactly as it does today (the whole Phase-5 suite stays green).

### T2 — `PersonalizationSet` + `PersonalizationEntry` + migration + the cart FK (backend)
- **Files:** new `app/models/personalization.py`, a hand-written additive migration,
  `app/models/cart.py` (activate the FK on the dormant `personalization_set_id` and add the
  relationship), `app/models/__init__.py`, `tests/test_models.py`.
- **Shape:** `PersonalizationSet` — UUID PK, `master_design_id` FK `design` **RESTRICT** (a master
  outlives the set that references it, like `Design.stole_base_id`), the same `user_id` /
  `session_id` guest-owner pair `Design` and `Cart` already use, a **`share_token`** unique column
  (its own, not the master's — Q11), `entries_open` bool, timestamps.
  `PersonalizationEntry` — UUID PK, `set_id` FK CASCADE, `row_index` int (unique with `set_id`),
  `values` JSONB (field key → string), `source` (`import` | `inline` | `self_service`), `design_id`
  FK `design` SET NULL (null until checkout materialises it — Q6), timestamps.
- **The cart XOR is untouched:** a personalised line carries `design_id` = the **master** *and*
  `personalization_set_id` = the set, so `ck_cart_item_variant_xor_design` holds as written.
- **Spec:** §3 (`personalization_set_id`), §7 items 4/5, Rule 3/4.
- **Depends on:** —
- **Verify:** `alembic upgrade head` / `downgrade base` clean on a fresh database; a set cannot be
  created against a missing master; deleting a set removes its entries and leaves the master and
  the derived designs alone; the existing cart constraint tests stay green with a set attached.

### T3 — Row verdicts: fit, font coverage, empty cells (backend)
§7 item 3's four checks, each with its own code, measured through the renderer rather than estimated.
- **Files:** new `app/services/personalization_rows.py` (one verdict per row: `ok` | warnings |
  errors, plus the **fitted font size** the name needs), a font-coverage helper in
  `app/services/render/shaping.py` or `render/fonts.py` (the shaped run's `.notdef` glyphs — the
  honest expression of "characters unsupported by the chosen font", which a cmap lookup alone
  misses for a ligature), reuse of `app/services/design_metrics.py` `measure_design`,
  `tests/test_personalization_rows.py`.
- **Spec:** §7 item 3, §5.4 (minimum legible height — the existing `configurator.min_text_height_mm`
  Setting), §5.8-5, §13.1, Rule 3/4.
- **Depends on:** T1
- **Verify:** a long Arabic name in a 250 mm side panel is reported `overflow` **with the size it
  would need**, and the same name at 12 characters is reported `ok`; the boundary between a soft
  shrink warning and a hard block is exactly `configurator.min_text_height_mm` (Q9/Q10); a name
  containing a character the chosen family cannot draw is reported with **those characters named**,
  not a generic failure; an empty cell is `empty`; a lam-alef string measures narrower than its
  character count implies — the assertion that proves this is harfbuzz and not `len()`. Cost is
  measured and recorded: `measure_design` is ~17 ms warm, so a 60-row verdict pass is budgeted and
  asserted under a ceiling in the test.

### T4 — CSV / XLSX import: parsing only (backend)
Pure, DB-free, and separately testable — the file is the least trustworthy input in the phase.
- **Files:** new `app/core/tabular.py` (magic-byte sniff CSV-text vs XLSX-zip per §13.6, **never**
  the extension; decode UTF-8 / UTF-8-BOM / cp1256 in that order; header row → field keys; row cap
  and per-cell length cap enforced **while** reading, not after; `openpyxl` in `read_only=True`
  for XLSX), `backend/pyproject.toml` (+`openpyxl`), `tests/test_tabular.py`.
- **Spec:** §7 item 2, §13.6 (validate by content), §14 (bounded work), Rule 4 (`personalization.max_rows`).
- **Depends on:** — (needs **Q7** answered)
- **Verify:** a CSV exported by Excel on an Arabic Windows (UTF-8 BOM, CRLF) parses to the right
  strings with no BOM glyph leaking into row 1; a `.csv` whose bytes are a ZIP is read as XLSX or
  refused, never mis-parsed; a 10,000-row file is **refused at the cap** rather than parsed and
  truncated (the memory bound is the point); an XLSX formula cell yields its cached value and never
  an evaluation; a file with no header row, or with a header naming a field the master does not
  have, fails with its own code.

### T5 — The personalisation set API: create, replace rows, per-row verdicts (backend)
- **Files:** new `app/api/personalization.py`, new `app/schemas/personalization.py`,
  `app/services/personalization.py` (set CRUD with the owner scoping and the
  same-404-for-foreign-as-missing boundary `api/designs.py` already uses), `app/main.py` (router),
  the existing `RateLimiter` (§13.4), `tests/test_personalization_api.py`.
- **Routes:** `POST /personalization-sets` (from a master design id — the master's fields are read
  by T1, not declared by the client), `GET /personalization-sets/{id}`,
  `PUT /personalization-sets/{id}/rows` (replace the whole table — inline entry *and* import both
  land here, so there is one write path), `POST /personalization-sets/{id}/import` (multipart →
  parsed rows via T4, returned for review, not silently committed — Q16),
  `GET /personalization-sets/{id}/rows` (rows + T3 verdicts).
- **Spec:** §7 items 2/3, §13.1, §13.4, Rule 3.
- **Depends on:** T2, T3, T4
- **Verify:** sixty rows in, sixty verdicts out, **exactly three flagged** — the §15 acceptance's
  own shape, asserted at the API boundary; a set owned by another session returns 404, never 403
  (anti-enumeration, matching designs and assets); the rows endpoint is rate-limited and returns
  `personalization.rate_limited`; replacing rows never touches the master design; a row count above
  `personalization.max_rows` is refused with its own code.

### T6 — Bulk pricing: quantity tiers on configured lines + `personalization_fee` (backend)
Clears §1 findings 1–2. The first change to `PricingService`'s design path since Phase 3.
- **Files:** `app/services/pricing.py` (`_price_design_line`: resolve `PriceTier` rows for the
  configured line and apply them per **Q3**; add the per-unit personalisation fee), `app/schemas/pricing.py`
  (`personalization_set_id` on the design line request, two new component codes),
  `app/models/configurator.py` + migration (the tier source decided by **Q2**),
  `scripts/seed.py` (`pricing.personalization_fee`, `personalization.max_rows`, and wiring the
  seeded style to its catalogue product), `frontend/messages/{ar,en}.json`, `tests/test_pricing.py`.
- **Spec:** §4 (`apply_quantity_tier`, `personalization_fee`), §7 item 5, Rule 2/4.
- **Depends on:** T2, T5 (needs **Q2, Q3, Q4**)
- **Verify:** the same design prices at three different unit prices at quantities 9, 49 and 50, and
  the **tier boundary is asserted at 49/50** the way the Phase-2 tier tests already do; the
  personalisation fee is its own itemised component and is absent from a line carrying no set;
  raising `pricing.personalization_fee` in a `Setting` row moves the quote with no deploy (Rule 4);
  the press-pass and printed-area components are unchanged by the tier (Q3), asserted explicitly
  because that is the part a reader will doubt; every existing pricing test stays green.

### T7 — The set through cart and checkout: N designs materialised and frozen (backend)
- **Files:** `app/services/cart.py` (`add_personalization_item`; the line's quantity is **derived**
  from the row count, and `update_item` refuses to change it — Q5), `app/services/checkout.py`
  (inside the existing checkout transaction: re-validate every row, materialise one `Design` per
  entry, freeze the substituted canvases into `OrderItem.design_json` alongside the frozen panel
  geometry `stole_layout.freeze_style` already writes), `app/schemas/cart.py`, `app/api/cart.py`,
  `tests/test_cart.py`, `tests/test_checkout.py`.
- **Spec:** §7 items 4/5, §3 (OrderItem is a frozen snapshot and never dereferences live rows),
  §13.1, Rule 1/2/3.
- **Depends on:** T6 (needs **Q5, Q6**)
- **Verify:** adding a 60-row set produces **one** cart line of quantity 60; a row that fails its T3
  verdict **blocks checkout with that row's own code and index** and is never silently dropped —
  the §13.1 "reject, never silently correct" rule, tested by planting one overflowing row in an
  otherwise valid set; after checkout, 60 `Design` rows exist each linked to its entry, and
  `OrderItem.design_json` carries all 60 substituted canvases; **editing the master afterwards
  changes nothing** about the placed order (the Rule-3 assertion, tested by mutating the master and
  re-reading the snapshot).

### T8 — Nested production output + the master index PDF (backend)
§7 item 6, the artefact half of the acceptance.
- **Files:** `app/models/production.py` (+ nullable `unit_index` and `unit_label`, so the ZIP
  layout is derived from data rather than parsed back out of a storage key) + migration,
  `app/services/production.py` (a per-unit render loop; nested storage keys; regeneration still
  replaces), new `app/services/render/index_sheet.py` (the master index PDF: order facts plus one
  row per unit — folder name, field values, method — bilingual, built on the existing
  `render/document.py` primitives), `app/api/admin/production.py` (ZIP member paths; stream the
  archive rather than building it whole in memory, which is where 60 units stops fitting),
  `tests/test_production.py`, new `tests/test_index_sheet.py`.
- **Spec:** §7 item 6, §6 (every artefact still glyph outlines at true size; the proof's per-unit
  personalisation list), §11 (one-click ZIP), Rule 1.
- **Depends on:** T7 (needs **Q14, Q15**)
- **Verify:** by **re-opening and re-parsing the ZIP**, never by eye (CONVENTIONS §7): a 60-unit
  order yields 60 subfolders named `{index}_{name}`, each carrying that unit's full artefact set at
  the right physical dimensions, plus one `master_index.pdf`, one proof and one job sheet; a name
  that sanitises to nothing falls back to its index alone; two graduates with the same name get two
  distinct folders (the index prefix is what guarantees it); the index PDF's row count equals the
  unit count, read out of the PDF; every cut SVG still contains zero `<text>` elements.

### T9 — The class link: self-service name entry (backend)
- **Files:** `app/api/personalization.py` (public `GET /class/{share_token}` → the field list, the
  stole name and the master's thumbnail, and **never the other rows** (Q12);
  `POST /class/{share_token}/entries`), `app/services/personalization.py`, the existing
  `RateLimiter` with its own bucket (§13.4 names this form explicitly),
  `tests/test_personalization_public.py`.
- **Spec:** §7 supporting ("shareable design link"), §13.4, §13.8 (no login), Rule 3/5.
- **Depends on:** T5 (needs **Q11, Q12, Q13**)
- **Verify:** a submission from a session that owns nothing appends exactly one row and returns
  only that person's own verdict and preview data — the response is asserted to contain **no other
  entry**, which is the privacy claim, not a comment; the rate limiter 429s after the configured
  burst; a set with `entries_open = false` refuses with its own code; an unknown or malformed token
  is 404; a submitted value longer than the per-cell cap is refused, not truncated; the public
  routes require no session cookie and no CSRF token, and that is asserted rather than assumed.

### T10 — Editor: marking a text object as a personalised field (frontend)
- **Files:** `components/configurator/TextTool.tsx` (the control, beside the Phase-5 stroke and
  curve controls), `lib/canvas/controller.ts` (imperative set/clear — Rule 6),
  `lib/canvas/fields.ts` (from T1), `lib/store/configurator.ts`
  (`activeText.personalizationField`, pushed one-way on the debounced canvas→store sync),
  `components/configurator/StoleCanvas.tsx` (a badge so a marked field is visible on the canvas),
  `messages/{ar,en}.json`.
- **Spec:** §7 item 1, §5.2/§5.3, §12, Rule 5/6.
- **Depends on:** T1
- **Verify:** marking the selected textbox writes through the controller and the store reflects it
  on the next debounced push, with **no `useEffect` writing a Fabric property from store state** —
  the Rule-6 check the Phase-3 and Phase-5 tasks already run; the control is bilingual and uses
  logical properties only; saving and resuming a master preserves its field keys; a marked field
  round-trips through undo/redo (it is part of the serialised canvas state, so this should be free
  — the test proves it is).

### T11 — Playwright harness + the existing happy paths (frontend, §14)
Closes §1 finding 4. Built **before** the phase's own frontend so every later task can add a spec.
- **Files:** `frontend/playwright.config.ts`, `frontend/e2e/checkout.spec.ts`,
  `frontend/e2e/configurator.spec.ts`, `frontend/e2e/fixtures/`, `frontend/package.json`,
  `Makefile` (`make test-e2e`, kept out of the default `make test` path — Q17), `SETUP.md`
  (what a clean machine needs to run it).
- **Spec:** §14 ("Playwright for the checkout and configurator happy paths" — non-negotiable).
- **Depends on:** — (needs **Q17**)
- **Verify:** both specs pass headless against `make dev-api-scratch` + a built frontend; and the
  proof that the harness is worth its maintenance — **reverting the Phase-5 T15 fix in
  `frontend/lib/api/cart.ts` makes the configurator spec fail**, which is the defect that survived
  two phases. Run once as part of the task and recorded in BUILD_STATE.

### T12 — The class table: inline entry, import, per-row warnings (frontend)
- **Files:** new `components/personalization/ClassTable.tsx`, `ImportDropzone.tsx`,
  `RowVerdicts.tsx`, new `lib/api/personalization.ts` (the Zod mirror), `lib/api/queries.ts`,
  the entry point decided by **Q16**, `messages/{ar,en}.json`, an `e2e/` spec.
- **Spec:** §7 items 2/3, §12 (RTL, locale numerals), §14 (mobile — a class rep may do this on a
  phone), Rule 2/5.
- **Depends on:** T5, T10
- **Verify:** sixty pasted or imported names produce sixty rows with exactly three flagged, and the
  flags carry the server's reason, not a client re-derivation; the table is RTL with logical
  properties only (the lint rule already forbids the rest); row indices render in the locale's
  numeral system; **nothing client-side computes a price or a fit verdict** — grep-level assertion
  plus the absence of any measurement code in the component; the table works at a 393 px viewport.

### T13 — Per-row preview (frontend)
- **Files:** new `components/personalization/RowPreview.tsx`, `lib/canvas/row-preview.ts` (a
  static render of a substituted canvas reusing the Phase-5 `lib/canvas/stole-preview.ts` layering)
  + test, `messages/{ar,en}.json`.
- **Spec:** §7 item 3 ("show a per-row preview with warnings"), §5.6, Rule 1/6.
- **Depends on:** T12
- **Verify:** selecting a row draws that row's name in the field at the **server-reported fitted
  size**, on its own surface — asserted to touch neither the live Fabric instance nor the editor
  store; an overflowing row's preview visibly reflects the size the server said it would need; the
  preview is not, and cannot be, an input to any order or artefact path.

### T14 — The class link page + cart / checkout / group-status display (frontend)
- **Files:** new `app/[locale]/class/[token]/page.tsx`, `components/personalization/NameEntryForm.tsx`,
  `components/cart/CartLineItem.tsx` (a set line reads "60 names", and its quantity is not a
  stepper — Q5), `components/orders/OrderDetail.tsx` + `OrderTrackView.tsx` (§7's group order
  status page is the existing order-number-plus-phone tracking page; it gains the unit list),
  `messages/{ar,en}.json`, an `e2e/` spec.
- **Spec:** §7 supporting (shareable link, group order status page), §12, §13.8, §14 mobile.
- **Depends on:** T9, T12
- **Verify:** the public page loads with no session, no login and no shop navigation on a 393 px
  RTL viewport; submitting a name returns a confirmation and that person's own preview and shows
  no one else's name; the cart line cannot have its quantity edited; the tracking page lists the
  units for a guest who supplies order number plus phone, and refuses without the phone.

### T15 — Admin: the §11 personalisation table and per-unit production files
- **Files:** `app/services/admin_orders.py`, `app/schemas/admin_order.py`,
  `app/api/admin/orders.py`, `components/admin/orders/AdminOrderDetail.tsx`,
  `components/admin/orders/ProductionPanel.tsx` (group the files by unit),
  `messages/{ar,en}.json`, `tests/test_admin_orders.py`.
- **Spec:** §11 ("Order detail: … personalisation table", one-click production file generation),
  Rule 5.
- **Depends on:** T8
- **Verify:** the order detail lists all sixty units with their folder names and field values, read
  from the **frozen** snapshot and not from live `PersonalizationEntry` rows; the production panel
  groups artefacts by unit and the one-click ZIP is unchanged; the Phase-5 print-method filter on
  the queue still works with a personalised order in the list.

### T16 — Phase-6 verification + docs + BUILD_STATE
- **Run the §15 acceptance live** on `nibras_scratch` (`make scratch-reset`, `make dev-api-scratch`
  + `make dev-worker-scratch`): a class representative uploads **sixty names**, sees warnings for
  **three that overflow the field**, corrects them, checks out as **one order**, and the production
  ZIP contains **sixty correctly named subfolders plus a master index** — the ZIP re-opened and
  re-parsed, never eyeballed. Extend the T11 harness with the class-order scenario so the
  acceptance is repeatable rather than a one-off script (the mistake T15 recorded).
- **Docs:** `docs/ARCHITECTURE.md` through Phase 6 (the set as the second kind of cart line; where
  substitution happens and why it is server-side; the nested artefact layout), `docs/CONVENTIONS.md`
  §9 "Bulk personalisation — realised patterns", `docs/BUILD_STATE.md`, `.env.example` checked key
  by key against `core/config.py`, `SETUP.md` for the Playwright prerequisites.
- **Depends on:** all.
- **Verify:** `make lint`, `make test`, `make test-e2e` and `make build` green, the bundle budget
  still inside §14, and every §15 Phase-6 acceptance clause with its own recorded check.

---

## 4. Open ambiguities (questions + recommended answers)

Recommended answer first. **Q2/Q3/Q4 must be answered before T6, Q7 before T4, Q5/Q6 before T7,
Q11–Q13 before T9, Q14/Q15 before T8, Q16 before T12, Q17 before T11.** The rest are scope
confirmations at their task.

> **Q1–Q20 ADOPTED AS RECOMMENDED by the product owner, 2026-08-30.** Every question below stands
> at its recommended answer; the text is kept as the rationale of record, exactly as phase-4.md and
> phase-5.md keep theirs. Consolidated in `docs/BUILD_STATE.md` → "Phase 6 decisions" so a decision
> can be looked up without reading a phase plan. Two consequences worth stating here rather than
> leaving inside a question:
>
> - **The phase is sixteen tasks, and T11 (the Playwright harness) is in scope** [Q17]. §14's
>   non-negotiable browser coverage stops being a known gap in this phase rather than in Phase 7.
> - **T6 carries a schema change** [Q2]: a nullable `StoleStyle.product_id`, which is what makes §4's
>   "quantity tiers come from `PriceTier` rows" literally true for a configured stole.
>
> **Cheap to revisit later, if the shop disagrees once it sees the thing running:** the fee *amount*
> and the row cap (both `Setting` values — Q4, Q8), whether XLSX is accepted at all (Q7), whether
> classmates can see the roster (Q12) or edit their own entry (Q13), and folder naming (Q14).
> **Expensive to reverse, so they are the ones to challenge now if at all:** where the field key
> lives (Q1), the tier's meaning for a computed unit price (Q3), quantity being server-derived (Q5),
> materialising the N designs at checkout (Q6), the two-tier overflow rule and auto-shrink (Q9/Q10),
> the set's own share token (Q11), and per-unit artefact sets (Q15).

**Q1 — how does a design object declare that it is a personalised field, and may two objects share
one key?** *Recommended:* a **`personalizationField` string key on the text object**, read by a
shared `core/fabric.personalization_field()` with a frontend twin — the canvas carries a *name*,
never the substituted text, which is the same Rule-3 shape as `clipArtId` and `curvature`. **Two
objects may share a key and are substituted together**, because a stole has two side panels and the
graduate's name usually belongs on both; a key is a *field*, not an object id. Keys are matched
against an allowlist syntax (lowercase ASCII, digits, underscore, ≤32 chars) so a key can be a
folder-name component and a CSV header without escaping.

**Q2 — where do quantity tiers for a configured stole come from?** §4 says tiers come from
`PriceTier` rows; `PriceTier` hangs off `Product`; a design references a `StoleBase`, which has no
product. *Recommended:* **a nullable `StoleStyle.product_id` FK to the catalogue `Product`**, so a
configured line's tiers are literally `PriceTier` rows (§4 satisfied as written), the shop edits
them in the catalogue CRUD it already has, the storefront page for "Custom Graduation Stole" and
the configurator quote can no longer disagree, and a shop selling two cuts can tier them
differently. Unset → no tiers, which is exactly today's behaviour. The seeded style points at the
existing `custom-graduation-stole` product, whose tiers are already seeded and currently unread.
*Alternative considered:* a `Setting` naming a product slug — no schema change, but one global tier
table for every cut and an indirection that reads as a workaround.

**Q3 — what does a quantity tier actually do to a configured stole's unit price?** `PriceTier.unit_price`
is an absolute price, while a configured unit price is `base + method_surcharge + printed_area_cost
+ press_pass_cost`. *Recommended:* **the tier replaces the `base` term only.** The volume break is
on the garment; the method surcharge, the inked area and the press passes are per-unit consumption
that does not fall because sixty were ordered — a vinyl colour is still cut, weeded and pressed
sixty times. So `unit_price = tier_price(quantity) + method_surcharge + printed_area_cost +
press_pass_cost`, with the tier price falling back to `stole_base.base_price` when no tier matches.
Record as a §4 refinement in BUILD_STATE: §4's `apply_quantity_tier(unit_price, quantity)` reads as
if the tier applies to the whole computed unit price, which would hand a customer a volume discount
on ink and press labour.

**Q4 — is `personalization_fee` per unit, and when is it charged?** §4 calls it a "per-unit fee when
names differ". *Recommended:* a `pricing.personalization_fee` **Setting** in dirham, added to the
unit price of **every line that carries a personalisation set**, itemised as its own component; 0
when the row is absent (Rule 4, like every other rate). It is not conditional on the values actually
differing — sixty rows means sixty distinct designs to derive, validate, render and file, whether or
not two graduates share a name.

**Q5 — is a personalised line's quantity the row count, always?** *Recommended:* **yes, and it is
server-derived, never client-supplied.** `update_item` refuses to change it, and the cart UI shows
"60 names" rather than a stepper. Reason: quantity and row count disagreeing is not a state with a
correct interpretation — sixty names at quantity 2 is either 120 stoles or a bug, and there is no
way to tell which from the payload.

**Q6 — when are the N `Design` rows generated?** §7 item 4 says the system generates them.
*Recommended:* **at checkout, inside the transaction that freezes the order.** Before that, a row is
values and a preview is substituted on demand; at checkout each entry becomes a `Design` row linked
back from `PersonalizationEntry.design_id`, and the substituted canvases are frozen into
`OrderItem.design_json` so production never dereferences a live row (§3, Rule 3). Generating earlier
would leave sixty rows per abandoned cart and a staleness problem every time the master or the table
changes — bookkeeping bought for nothing, since nothing between the table and checkout needs a
durable derived design.

**Q7 — is XLSX in scope, and with which parser?** §15 says "CSV/XLSX". *Recommended:* **both**;
CSV with the standard library, XLSX with **`openpyxl` in `read_only=True`** (a new backend
dependency). A class representative in Libya is likely to send whatever the phone's spreadsheet app
exports, and refusing the more common of the two formats would push the work back onto the shop.
The file is sniffed by magic bytes, capped while reading, and never trusted by extension (§13.6).

**Q8 — what is the row cap?** *Recommended:* a `personalization.max_rows` **Setting**, default
**200**, enforced at import, at inline replace, and at the public form. The acceptance needs 60; a
graduating class is rarely past 200; and each row costs a ~17 ms scene build (measured, Phase-5 T2),
so 200 rows is a ~3.5 s verdict pass — bounded, and the number to revisit if a university orders as
one set.

**Q9 — is a name that overflows the field a warning or a block?** §7 item 3 says "warnings"; §5.4
says a design below the minimum legible size must be impossible to submit; the §15 acceptance says
the rep "sees warnings for three that overflow the field, corrects them". *Recommended:* **two
tiers.** A name that fits only by shrinking, but stays at or above `configurator.min_text_height_mm`,
is a **soft warning** — it is printable, and the rep may accept it. A name that cannot fit even at
the minimum is a **row error that blocks checkout** for that row, with its own code and the shrink
size it would have needed. Both surface in the same warnings column, which is why §15 can call them
all warnings; only the second kind stops an order.

**Q10 — does a field auto-shrink to fit, or is its font size fixed?** *Recommended:* **auto-shrink,
never grow**, down to the §5.4 minimum, computed **server-side** and baked into the derived canvas
so the preview, the proof and the cut file all carry the same number. A fixed size would fail rows
the shop could easily print; growing would make a three-letter name enormous next to its neighbours,
which is worse than the problem it solves.

**Q11 — does the class link reuse the master design's `share_token`?** *Recommended:* **no — the
set gets its own token.** A design share token opens the *editor* on the full design; a class link
must open a **name form only**. They are different capabilities with different audiences, revoking
one must not revoke the other, and Phase 5's image-ownership rule already means a shared design
carrying a customer image cannot even be quoted by a recipient.

**Q12 — can a classmate see the other names?** *Recommended:* **no.** The public endpoint returns
the field list, the stole name and the master thumbnail; a submission returns only that person's own
row and verdict. A class list is personal data and the link is unauthenticated and freely
forwardable. The representative sees the whole table in their own session. §13 has no rule either
way, so this is a decision to record rather than a rule to cite.

**Q13 — can a classmate edit or delete their entry after submitting?** *Recommended:* **no**, and
duplicates are allowed. One-shot submission, IP rate-limited; the representative edits or removes
any row from their own table. An edit capability needs a per-entry credential, which is a second
token system for a case ("I typed my own name wrong and cannot ask the rep") that the rep can
already fix in seconds.

**Q14 — what exactly is `{index}_{name}`, and how is it made safe?** §7 item 6 gives
`order/NB-2026-0417/{index}_{name}/...`. *Recommended:* `index` is the 1-based row index **zero-padded
to the row count's width** (`001_`), so a directory listing sorts in order and two graduates with
the same name never collide; `name` is the **primary field's value, kept in Arabic** (the press
operator reads Arabic; transliterating would make the folder harder to match against the garment)
but sanitised — path separators, control characters, leading dots and Windows reserved names
stripped, capped at 40 characters — falling back to the index alone when nothing survives. The
authoritative mapping is the master index PDF, which carries the full unsanitised value. The
**storage key** keeps its existing `production/{order_number}/{item}/…` namespace; §7's shape is the
**ZIP member path**, which is what the acceptance opens.

**Q15 — does every unit get a full artefact set?** *Recommended:* **yes for the manufacturing
artefacts** (the sublimation transfer or the per-colour cut files and weeding guide, per panel),
because that is what the press operator consumes garment by garment, and **no for the documents** —
one proof and one job sheet **at the order level**, plus the master index. §6 already specifies the
proof as carrying a "per-unit personalisation list", which is precisely this shape: one approval
gates all sixty (§8). Cost is real — sixty units × two panels is the largest render job the pipeline
has faced — so T8 renders per unit and commits incrementally, and the ZIP download streams instead
of being assembled whole in memory.

**Q16 — where does the class table live in the UI?** *Recommended:* **its own route**
(`/[locale]/configure/class/[setId]`) reached from the configurator once a master has at least one
marked field, not a panel inside the editor. Sixty rows with previews and warnings is a full page of
work, the person doing it is often not the person who drew the design, and the editor's bottom-sheet
layout (Phase-5 T14) has no room for a table on a phone. The import step **shows the parsed rows for
review before committing** rather than replacing the table on drop.

**Q17 — does the Playwright harness belong in Phase 6, and does it run in `make test`?**
*Recommended:* **yes to the harness (T11), no to `make test`.** §14 names it non-negotiable, it has
never existed, and the one defect it would have caught cost the Phase-5 acceptance run a debugging
session. It needs a running API, a worker, a seeded database and a built frontend, so it belongs in
`make test-e2e` — with `make test` staying the fast, hermetic gate it is today. If the shop would
rather push it to Phase 7 hardening, T11 drops out and the phase is fifteen tasks; the argument
against that is that Phase 6's acceptance is the longest browser flow in the project and will
otherwise be verified by another throwaway script.

**Q18 — the Safari desktop + iOS shaping gate is still unverified. Does Phase 6 proceed?**
*Recommended:* **yes, proceed**, with the stake restated once in BUILD_STATE: the class link puts
the platform on dozens of phones the shop does not own, most of them, in this market, iPhones. If
any Apple hardware becomes available during the phase, run `spike/arabic-canvas.html` plus the
shipped `/configure` editor **and the new class-link page** during T14, where mobile and Arabic
input are already the subject. Otherwise it stays what it is: a pre-launch gate held by the shop,
with `HarfbuzzShaper` ready at the `TextShaper` seam. Note that the class-link page itself is
comparatively safe — it renders names in HTML, not on a canvas — so the exposure is unchanged in
kind, only in volume.

**Q19 — does a set's master design have to be personalisable to be ordered normally?**
*Recommended:* **a design with marked fields is still an ordinary design** and can be added to the
cart on its own, printing the field's placeholder text as drawn. The field marking is metadata the
bulk flow reads; it changes no existing path. Confirming this keeps T1 from needing a rule that
would break every Phase-3 through Phase-5 test.

**Q20 — inventory: does a 60-unit line decrement 60 stoles?** *Recommended:* **yes, unchanged** —
`services/inventory.py` already decrements by `OrderItem.quantity` at `in_production` and restocks
on cancellation, and Q5 makes that quantity the row count. Confirmed here rather than assumed,
because a class order is the first time that number is large enough for an off-by-one to empty a
shelf.

---

## 5. Deferred out of Phase 6 (do not build now)

- **Model-based background removal** (§5.7) — Phase 7, per §15, unchanged.
- **The frontend↔backend contract test generated from the OpenAPI schema** (§1 finding 5). T11's
  browser specs cover the same defect class end-to-end for the paths they exercise; a generated
  contract test covers all of it at once and belongs with Phase 7's hardening, where the OpenAPI
  surface has stopped moving.
- **The admin design-font resolution gap** (§1 finding 6) — it needs a decision about where design
  fonts live, not a fix, and Phase 6 introduces no new font.
- **§11's production-day view and low-stock alerting UI** (§1 finding 9) — Phase 7.
- **Signed expiring URLs, ClamAV, guest asset sweeping, separate-domain user content** (§13.5/§13.6,
  §9) — Phase 7 asset hardening, unchanged.
- **Per-entry edit credentials for the class link** (Q13) and **letting classmates see the roster**
  (Q12) — build only if the shop asks.
- **Multi-colour clip art, curved Arabic, per-character styling** — closed decisions, not re-opened.
