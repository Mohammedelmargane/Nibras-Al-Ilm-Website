# Phase 7 — Upload Orders and Hardening

Planning document. **No implementation code is written in this session.**

> **Revised 2026-09-04 at `8b066c2`.** The plan was written against `4f4304a`; six review-decision
> commits landed after it (`55dcaba`..`8b066c2`, `docs/decisions/phase-7-decisions.md` D1–D6). This
> revision re-verified every claim in §1 against the current tree and folded those decisions in.
> **What changed:** Q1 and Q3 are marked answered (they were open recommendations); T1 and T5 now
> say what `9268dae` and `a4cd438` already shipped, so neither is redone; §1 gained **two new
> findings** (items 10 and 11) and a note on two stale BUILD_STATE gap entries; **T23** is new (the
> class-roster resume lookup, which lost its owner when Phase-6 T14 did not close it) and the
> closing task is renumbered **T24**; **Q24** is new (does D2 bind `production_staff`?) and was
> **answered the same day as D7**, which unblocks T7. Nothing else in the plan was rewritten — the
> parts that were right are left as they were.

Scope reference: SPEC §15 "Phase 7 — Upload Orders and Hardening". Supporting sections: **§9**
(the whole upload-order flow — accepted types, the preflight checks, warnings-not-blocks with a
recorded acknowledgement, the raster preview, the ClamAV scan), **§11** (the reporting dashboard,
the inventory/low-stock surface, the configurator-inventory CRUD screens),
**§13.4/§13.5/§13.6** (rate limiting — already built; signed expiring URLs; magic-byte validation
and attachment serving), **§14** (Sentry, `/health`, SEO and static caching, the configurator load
check), **§16** (the deployment deliverables still outstanding), and §5.7 (model-based background
removal, deferred here from Phase 5 — **closed at the review, D5**, rather than carried a fourth
time).

**The shape of this phase, stated once.** Phases 1–6 built one coherent thing: a design pipeline
that turns customer intent into manufactured artefacts. Phase 7 does not extend it. It does three
unrelated jobs at once, and pretending they are one phase is how they get muddled:

1. **A second, parallel order path.** `type = upload` is not a variation on the configurator — the
   customer supplies a finished file, nothing is designed, nothing is validated against a stole,
   and the "design" is bytes the shop must inspect rather than geometry the server computed. It
   shares the cart, the pricing engine and the order lifecycle, and shares nothing else.
2. **The admin surfaces §11 named and six phases deferred.** Configurator inventory CRUD,
   variants, inventory/low-stock, reports. These are screens over routers that have stopped moving
   — except the one place where the router does not exist either (a new stole *colour* or *cut*).
3. **Hardening in the literal sense**: making the things already built safe to leave running —
   signed URLs, virus scanning, Sentry, backups, a contract test, a load check.

Beneath all three sits **one launch blocker inherited from Phase 6**, and it goes first, because it
is the only item in this phase where the shop currently presses the wrong thing (or presses nothing
and is not told).

**This is the last planned phase.** Everything still deferred either lands here, or is written down
with the condition that would revive it. "A later phase can add it" is not available any more.

---

## 1. Verification of the previous phase (Phase 6)

SPEC §15 Phase-6 acceptance. First verified against `4f4304a`; **re-verified 2026-09-04 against
`8b066c2` (clean)**, after the six review-decision commits `55dcaba`..`8b066c2` landed:
`make lint` **green** (ruff check + `ruff format --check` 188 files + eslint + `tsc --noEmit`),
`make test` **green** — **1074** backend passed (152 s, up from 1071: D1's two role tests and D4's
stale-placement tests) and **280** frontend passed across 19 files, unchanged.

**Why this section was re-run rather than trusted.** Six commits landed between the plan being
written and this verification, one of them breaking (`28efad8`, the `viewer` removal) and one of
them changing a refusal a customer sees (`9268dae`, `design.stale_placement`). Every claim below
was re-checked against the tree at `8b066c2`; where a line reference had drifted it is corrected
here, and **two findings are new** — items 10 and 11.

### The acceptance clauses

> *"a class representative uploads 60 names, sees warnings for three that overflow the field,
> corrects them, checks out as one order, and the production ZIP contains 60 correctly named
> subfolders plus a master index."*

| §15 Phase-6 acceptance clause | State | Evidence |
|---|---|---|
| A class representative **uploads 60 names** | **PASS** | `POST /personalization-sets/{id}/import` (`api/personalization.py`), parsing in `core/tabular.py` (CSV + XLSX, UTF-8-BOM and cp1256), table UI at `frontend/app/[locale]/(shop)/configure/class/[setId]/page.tsx`. Exercised end to end by `frontend/e2e/class-order.spec.ts`. |
| **sees warnings for three that overflow the field** | **PASS** | `services/personalization_rows.py` measures each row with harfbuzz through `services/design_metrics.measure_design` and returns a per-row verdict with the millimetres the name would be shrunk to; rendered per row in the class table. |
| **corrects them** | **PASS** | Inline row edit → `replace_rows` (`services/personalization.py:361`) → verdicts recomputed. |
| **checks out as one order** | **PASS** | `CartItem.personalization_set_id` carries the set; the line's quantity is the roster's row count, not client-supplied (`services/cart.py`, `services/checkout.py`); `NB-2026-0003` in the T16 run. |
| **the production ZIP contains 60 correctly named subfolders** | **PASS** | `services/production.py:220` `unit_folder` composes `{index}_{name}`, zero-padded by `folder_width`; Arabic is preserved (`:169`). Sixty folders confirmed on the T16 run by re-opening the ZIP with `zipfile`. |
| **plus a master index** | **PASS** | `ProductionFileKind.master_index`, rendered by `services/render/index_sheet.render_master_index_pdf`, emitted once per set at `services/production.py:570`. |

**The literal acceptance sentence passes.** Every clause in it is built, and the sixty-unit run was
performed live at T16 on `nibras_scratch`.

### What does not actually pass

**Eleven items. Item 1 is a launch blocker and this phase's first task.** Items 1–9 were found when
the plan was written and **all nine still hold at `8b066c2`**; items 10 and 11 were found by the
re-verification.

1. **Six of the sixty stoles have no cut file, and nothing anywhere says so.** This is the §15
   sentence being satisfied on its letter while the order it produces is unfulfillable. Confirmed
   statically this session at every link in the chain (line references re-checked at `8b066c2`):
   - **The row verdict measures the wrong axis.** `services/personalization_rows.field_slots`
     (`:185`) measures a name against the panel's *run* — `textfit.platen_run_length` capped by
     `_forward_headroom`. The cross axis appears only as `_cross_axis_mm(...)` *input* to that
     ceiling. Nothing re-asks whether the substituted ink still lands **on a panel**.
   - **So `materialise_units` cannot refuse it.** `services/personalization.py:539` documents its
     own contract — *"Never a silent drop: a name that cannot be pressed is the customer's to fix,
     and a class of sixty arriving fifty-nine strong is the failure this refusal exists to
     prevent"* — and then refuses on `verdict.issues`, i.e. on the run-length verdict above. It
     writes sixty `Design` rows and deliberately skips `validate_design` (`:567-571`, with a stated
     performance rationale), which is the one check that would have caught it via
     `design.object_out_of_bounds`.
   - **And the renderer drops it silently.** `services/render/scene.Scene.subset_by_panel:308` keeps
     only paths whose bounds lie inside the panel — its docstring asserts *"a design that was sold
     cannot lose geometry here"*, which is true for every path except a derived unit's, because a
     derived unit is the one design that was sold without passing `validate_design`.
     `services/production._pressed_panels:589` then finds every panel empty and falls back to
     `layout[0]`; `_manufacturing_artefacts:632` emits **no** `vinyl_cut` (there are no cuts to emit)
     but appends the `weeding_guide` **unconditionally** (`:669-681` — re-read at `8b066c2`: the
     append sits after the `for cut in render_vinyl_cut_files(...)` loop with no guard on whether
     that loop produced anything).
   - **Result, measured at T16 on sixty units:** 54 `vinyl_cut` files, 60 `weeding_guide`s — six of
     them orphans with nothing to weed — and no error, no warning, no admin flag. Reproducible on
     demand: `frontend/e2e/class-order.spec.ts`'s `NAME_POOL` carries «إبراهيم الشريف».
   - **Root cause is one tenth of a millimetre.** The editor places a text object by Fabric's box;
     the renderer inks by measured extent; an alef's ascender reaches 0.104 mm further across the
     cross axis than the default placement leaves room for, so `panels.panel_of` correctly answers
     `None`. It is not size-dependent — the narrowest string fails and the widest passes. Any name
     containing the glyph is affected wherever it sits in the line, because in a 90°-rotated run the
     tallest glyph anywhere sets `min_x`.
   - **What `9268dae` changed, and what it did not.** D4 (Q1) gave the *validated* path a better
     refusal: `design_validation._out_of_bounds_code` (`:327-345`) now returns
     `design.stale_placement` instead of `design.object_out_of_bounds` when the nearest panel is
     missed by less than `STALE_PLACEMENT_TOLERANCE_MM = 1.0` (`:126`), with a message telling the
     customer to re-open and save. **That improves the message and fixes nothing about this item.**
     The derived-unit path never reaches it — `materialise_units` skips `validate_design`
     deliberately (`services/personalization.py:565`) — so the six units are still lost silently.
     Two consequences for T1: its verification criterion (c) must now expect
     `design.stale_placement` as the *pre-fix* symptom, and once Half B lands the tolerance keeps
     earning its place for designs saved before the fix, so it stays.
   - **→ T1**, both halves in one task, per the BUILD_STATE disposition and the reasoning there
     (making the loss loud without fixing the placement blocks this very acceptance on seeded data;
     fixing the placement without making the loss loud leaves the next ink/box disagreement silent).
2. **ADR-001's Safari desktop + Safari iOS shaping gate is still open** — a **Phase-3** acceptance
   clause (`docs/decisions/ADR-001-arabic-text.md:107`, results table rows 130–131) never closed
   because no session has had Apple hardware. Chromium 151 and Firefox 153 pass 5/5 and reproduce
   all four §5.8 breakages identically. It is a **launch gate held by the shop**, not engineering
   work; the `HarfbuzzShaper` escalation seam (`frontend/lib/shaper/`) exists for the failure case.
   See **Q19**.
3. **§11's configurator-inventory admin UI does not exist, and for stole styles/colours the API does
   not either.** `frontend/app/[locale]/(shop)/admin/` holds `login`, `products/*`, `orders/*` and
   nothing else — verified this session. Backend: `api/admin/configurator.py` has full CRUD for
   vinyl colours, fonts, clip art and templates, and `POST /admin/configurator/stoles` creates one
   cell of the style × colour matrix requiring both parents to **already exist**. There is no
   `StoleStyle`, `StolePanel` or `StoleColour` route at all; `StoleColourCreate`/`StoleColourUpdate`
   sit unrouted in `schemas/admin_configurator.py`. The only creation path is `_upsert_style` /
   `_upsert_colour` in `backend/scripts/seed.py` — editing Python and deploying. **Launch-blocking**
   (it sits on the path of a routine weekly act, restocking). **→ T13, T14.**
4. **§11's inventory / low-stock surface does not exist.** The movement half is built and live
   (`services/inventory.py` — `consume_for_order:160`, `restock_for_order:169`) and
   `inventory.low_stock_threshold` is seeded and read. There is no screen showing remaining roll
   length and no alert when it is crossed. Not launch-blocking (observability, not operations).
   **→ T15.**
5. **The admin variant CRUD UI does not exist; the Phase-1 T6 API does.** §11 requires "Catalogue
   CRUD including price tiers" — the product editor covers bilingual fields, tiers and images, not
   variants (SKU, attributes, stock). Not launch-blocking for the configurator business; it bites
   the `standard` merchandise lines. **→ T16.**
6. ~~**§11's `viewer` role reaches nothing.**~~ **RESOLVED 2026-09-04 — the role was removed**
   (`docs/decisions/phase-7-decisions.md` D1, migration `c8e1b4d7f306`). As found: `UserRole.viewer`
   existed, no route accepted it, and `api/admin/orders.py:5` documented the exclusion deliberately
   — spec underspecification (§11 scopes `production_staff` in a parenthesis and leaves `viewer`
   bare), failing *closed*. Removed rather than scoped, because with no admin user-management router
   the account could only be created by hand-written SQL. **Note this is a deviation from SPEC §11**,
   which still names the role.
7. **§13.5 signed expiring URLs and §13.6 attachment serving do not exist.** `core/storage.py` has
   one backend (`LocalStorageBackend`) whose `url_for:119` returns a plain URL, and
   `app/main._mount_local_storage` serves five prefixes over unauthenticated HTTP. Production files
   are correctly excluded (narrowed at the 2026-09-01 audit fix), but **`receipts` is in the public
   list** (`core/storage.py:37`) — a bank-transfer receipt is a photograph of a customer's bank
   paperwork, reachable by anyone holding or guessing the URL. That is the sharpest case, not a
   theoretical one. **→ T10.** Paired with it: **a guest's uploaded assets are never reclaimed**
   (`uploaded_asset.session_id` gives ownership, nothing sweeps the rows or the bytes).
8. **Nothing verifies the frontend↔backend wire contract.** The Zod mirrors in
   `frontend/lib/api/*.ts` (23 files) are hand-maintained copies of the Pydantic schemas. Phase-6
   T11's browser specs catch the defect class end to end **for the paths they walk**, and only
   those. Assigned here deliberately, because the OpenAPI surface has stopped moving. **→ T20.**
9. **§16 and §14 deliverables outstanding.** Verified this session: `deploy/` holds
   `nibras-worker.service`, `nibras-proof-reminder.service` and `.timer` — **no `nibras-api` unit, no
   `nibras-web` unit, no `Caddyfile`**; `backend/scripts/` holds `seed.py` only — **no
   `backup_db.sh`**; no Bruno/Postman collection anywhere; **no Sentry** (`grep -i sentry` over
   `backend/app` returns zero hits, and `core/config.py` has no DSN field); **no `sitemap.ts`, no
   `robots.ts`, no `openGraph`, no JSON-LD** (`generateMetadata` sets title + description only,
   `frontend/app/[locale]/(shop)/product/[slug]/page.tsx:17-35`); no `Cache-Control` anywhere.
   **→ T18, T21, T22.**

10. **`production_staff` sees full customer PII, and D2 says no non-admin role may.** Found by D2's
    own schema audit on 2026-09-04 and **reported without being fixed** — correctly, because it is a
    product decision, not a lint fix. `AdminOrderDetailOut` (`schemas/admin_order.py:99`) carries
    `customer_name`, `customer_email`, `customer_phone` and `shipping_address`;
    `AdminOrderListItem` (`:33`) carries `customer_name`; `AdminUnitOut` (`:65`) carries
    `field_values`, i.e. sixty graduates' names — third parties' PII. All three sit behind
    `admin | production_staff`. It is **deliberate and documented in the schema itself**
    (`:71` — staff *"see the phone number the §13.7 tracking view redacts"*, because they match a
    row against a directory on the press-floor machine), and §11 is genuinely ambiguous: it scopes
    `production_staff` to "order queue and files only" without saying whether the queue includes the
    address needed to dispatch a parcel. It was **Q24**, and it is **ANSWERED — D7,
    2026-09-04**: D2 is scoped to future read-only roles and to every new surface, `production_staff`
    keeps the name, phone, address and graduates' names, and **`customer_email` becomes admin-only**.
    Applied in the same change (`build_detail` takes the caller's role and fails closed on `None`;
    three routes pass it; three tests pin it by field name). **T7 is unblocked**; T17/T18 still follow
    D2 unconditionally, because D2 was written for exactly those new surfaces.
11. **The class-roster duplicate-open gap was assigned to Phase-6 T14 and T14 did not close it.**
    BUILD_STATE records it as *"ASSIGNED to T14, which is where it closes without new API surface"*.
    T14 shipped on 2026-09-03 and the gap is intact at `8b066c2`: `POST /personalization-sets`
    always creates (`api/personalization.py:217`, `status_code=201`), there is still **no lookup by
    master design**, and the editor still resolves the set only from
    `useConfiguratorStore.personalizationSetId` (`lib/store/configurator.ts:63/219`, cleared whenever
    `designId` changes) via `DesignActions.tsx:133`. So after a full page reload, a second click
    opens a fresh empty roster beside the sixty names already entered. **It now has no owner** —
    that is the finding, more than the bug itself, which is the failure mode the working agreement's
    "a later task can add it" clause exists to prevent. Not launch-blocking (a confusing empty
    table, not lost data or a wrong order). **→ T23**, and its status line in BUILD_STATE is
    corrected in the same change.

**Two BUILD_STATE bookkeeping errors found alongside them**, both for T24 to dispose of rather than
tasks in their own right: the *"Curved text is shaped grapheme by grapheme until T8"* entry is
**stale** — Phase-5 T8 closed it and `scene._curved_line_paths` now shapes the line once and splits
it by harfbuzz cluster advances (`render/scene.py:845-847`, which says so in as many words) — and
item 11's entry names a closer that did not close it. Neither is a code defect; both make the gap
ledger untrustworthy, which is the thing T24 has to hand over.

**Carried, unchanged, not this phase's engineering work:** the sublimation colour-correction table
ships as identity and needs a physical test print; §14's "interactive within 3 seconds on a
mid-range Android over 4G" needs a device; `weight_based` shipping stays unbuilt until the shop
commits to weighing the catalogue (see Q17).

**Conclusion.** The §15 Phase-6 acceptance sentence passes clause by clause and was run live. Item 1
is the phase's first task and the only thing in this list that makes the shop press the wrong
material. Items 3 and 4 are §11 debt that this phase exists to close. **Nothing blocks starting
T1**, and since D7 answered Q24, **nothing blocks T7 either.**

---

## 2. Hard Rules this phase touches

All six, but the load is redistributed sharply from Phase 6: Rules 1, 2 and 6 mostly *retreat*
here (the upload path has no canvas and no configurator state at all), while Rules 3 and 4 take the
weight, and Rule 5 becomes a translation obligation across a large amount of new admin UI.

- **Rule 1 — `canvas.toJSON()` is never a print file.** The upload path has no canvas, so the rule
  is not directly exercised by §9 — but its *principle* is exactly what T1 is about: the print
  artefact is what the server renders at physical dimensions, and the six lost units are the case
  where the editor's box and the renderer's ink disagreed and the ink won. The §9 preflight
  thumbnail is a screen affordance (§9 "a raster preview thumbnail for the admin view") and is
  never an input to anything printed; the customer's own file is.
- **Rule 2 — prices recomputed server-side.** An upload line prices through the same
  `PricingService` as a standard line, from `PriceTier` rows on the upload product (seeded:
  `1–19 → 95`, `20+ → 80`, `scripts/seed.py:1325`). No new pricing path. The reporting dashboard
  (T17) *reads* frozen `OrderItem.price_breakdown` snapshots and computes no price — a report that
  recomputes revenue from live rules would disagree with what the customer paid.
- **Rule 3 — never trust the payload.** The heaviest surface in the phase, and it changes character:
  for the first time the untrusted input is an **opaque binary** rather than structured JSON. Every
  §9 defence is server-side — magic-byte sniffing (§13.6, never the extension), a size cap read from
  config, the ClamAV scan before staff can open it, and the preflight results computed from the file
  itself rather than from anything the client asserts about it. A client-supplied "acknowledged"
  flag is only ever a record that the customer clicked, never a reason to skip a check. And T1 is a
  Rule-3 correction: `materialise_units` skips `validate_design` for derived units, so the one
  design class that never faced the validator is the one that reaches the press broken.
- **Rule 4 — rules come from database rows.** Every number this phase introduces is a `Setting` or
  config: the upload size cap, the accepted-type list, the DPI warn/floor thresholds, the signed-URL
  TTL, the low-stock threshold (already seeded), the guest-asset retention window, the report period
  presets. **The accepted-type list is the trap** — §9 names seven formats, and hardcoding them in a
  TypeScript array beside a Python tuple is exactly the drift Rule 4 exists to prevent. One
  server-side source, exposed through the config endpoint the storefront already reads. No
  `if (ext === "pdf")` on either tier.
- **Rule 5 — Arabic/RTL is built in.** This phase adds more admin UI than any previous one (five
  configurator CRUD screens, variants, inventory, reports, preflight review). Every one is
  RTL-first with logical properties only, every string is a message key in both files, and
  `test_message_parity` stays green. Two specifics: report **numbers** render in the locale's
  numerals through `lib/format/numerals`, and the §9 preflight warnings are customer-facing text
  ("your file is 96 DPI at the size ordered") that must read naturally in Arabic, not as a
  translated engineering string.
- **Rule 6 — Fabric owns geometry, Zustand owns configuration.** Touched only by T1, and that is
  the point of the task's difficulty: the placement fix changes where **every new text object
  lands**. It must land as a *placement computed once when the object is created* — the imperative
  canvas controller's job — never as a React effect that writes coordinates onto a live Fabric
  object. The upload flow and every admin screen in this phase are ordinary React with no canvas.

**Not touched:** none.

---

## 3. Task breakdown

**Twenty-four tasks** — twenty-two feature tasks plus T8 and T24, which are harness and verification
work. T23 was added by the 2026-09-04 re-verification. The launch blocker first, then §9's upload
path as one vertical slice (sniff → preflight → scan → order → storefront → admin), then asset
hardening, then §11's admin backlog, then the operational deliverables, closing with verification.

Each is ~200–400 lines of code + tests + messages, **except T1**, which is at the top of that range
and is the one place the estimate may be wrong (see its note), and **T23**, which is deliberately
below the floor.

Dependency graph. **`[needs Qn]` means the question is still open**; questions answered at the
2026-09-04 review are marked `✔` with their decision reference.
```
T1  (cross-axis placement + the loud unit loss)      [launch blocker]  [Q1 ✔ D4]

--- §9 upload orders -------------------------------------------------
T2  (artwork type sniffing + the accepted-type/size config)       [Q2 ✔ D8] [Q4 ✔ D10]
T3  (PreflightService: the §9 checks + the raster preview)   ← T2      [Q5 ✔ D11]
T4  (VirusScanner interface + ClamAV + the gate)             ← T2   [Q6 ✔ D14] [Q7 ✔ D15]  BUILT
T5  (the upload order data path: cart line, pricing, freeze) ← T3 [Q3 ✔ D3] [Q4 ✔ D10]  BUILT
T6  (storefront: the upload widget + warning acknowledgement) ← T5     [Q5 ✔ D11]
T7  (admin preflight review + the artwork on order detail)   ← T5,T4   [Q24 ✔ D7]
T8  (e2e: the upload happy path in the T11 harness)          ← T6

--- asset + transport hardening --------------------------------------
T9  (signed expiring URLs: the interface + the local HMAC impl)        [needs Q11]
T10 (apply signing to every prefix; §13.6 attachment serving) ← T9     [needs Q12]
T11 (guest-asset retention sweep)                            ← T9      [needs Q13]
T12 (admin design fonts resolvable by the render tier)                 [needs Q18]

--- §11 admin backlog ------------------------------------------------
T13 (StoleStyle / StolePanel / StoleColour write API)                  [needs Q14]
T14 (admin UI: the five configurator-inventory screens)      ← T13
T15 (admin UI: inventory + low-stock alerting)                         [needs Q16]
T16 (admin UI: product variants)
T17 (reports: the aggregation service + API)              [Q9,Q10 ✔ D2,D1] [needs Q8]
T18 (admin UI: the reporting dashboard)                      ← T17

--- operations -------------------------------------------------------
T19 (Sentry + /health completion + structured-log review)              [needs Q20]
T20 (OpenAPI contract test: the Zod mirrors vs the schema)
T21 (§16 deployment: api/web units, Caddyfile, backup_db.sh, Bruno)    [needs Q12]
T22 (SEO + static caching, §14)                                        [needs Q21]
T23 (the class-roster resume lookup)                                   [small — see its note]

T24 (Phase-7 verification + docs + BUILD_STATE) depends on all.
```

**Answered at the review and therefore not blocking anything:** Q1 (D4), Q3 (D3), Q9 (D2), Q10 (D1),
Q19 (D6 — held open deliberately, by the shop, not by a task), Q22 (D5 — closed), and **Q24
(D7)**, plus **Q2 (D8)** and **Q4 (D10)** at the start of T2 on 2026-09-05, and **Q5 (D11)** at the
start of T3 the same day. T3 also took **D12** (the ordered size is variant data) and **D13** (the
§9 wording ships with the backend that emits it), neither of which the plan had asked.
**Still open and blocking the task that names them:** Q8, Q11, Q12, Q13,
Q14, Q16, Q18, Q20, Q21. **Open but attached to the closing task rather than a feature:** Q15 (the
load-check target) and Q23 (the npm advisories), both T24. **Open but resolved as out of scope:**
Q17 (weight-based shipping — §5, with its trigger). **No open question now sits in front of a task
that is otherwise ready to start** — T1 and T7 are both clear; the rest gate their own task and
nothing else.

### T1 — The cross-axis overshoot and the silent unit loss (backend + editor)
**The launch blocker.** Two halves, shipped together because either alone leaves the tree worse:
making the loss loud without fixing the placement blocks the §15 Phase-6 acceptance outright on
seeded data; fixing the placement without making the loss loud leaves the next ink/box disagreement
silent.
- **Half A — make the loss impossible to miss.** `services/personalization_rows.py`: the row verdict
  gains a cross-axis term — after substitution, does the measured ink still sit on a panel? Same
  `panels.panel_of` the validator uses, same harfbuzz metrics, its own error code
  (`design.row_off_panel` or similar) and its own bilingual message naming the graduate and the
  millimetres. `services/personalization.materialise_units` then refuses on it, which is what its
  docstring already promises. And `services/production._manufacturing_artefacts`: a vinyl unit that
  emits no cut file must not emit a weeding guide either — an orphan guide is the artefact that made
  this invisible. Raise `RenderFailed` rather than emitting nothing, so the render job fails loudly
  instead of producing a short ZIP.
- **Half B — fix the placement.** The default placement for a new text object must derive its inset
  from the **renderer's measured extent** rather than Fabric's `height`. Shared module, both tiers
  (`core/textfit.py` ⇄ `frontend/lib/canvas/`, asserted equal the way `MAX_CURVATURE` and
  `core/arabic` ⇄ `lib/arabic.ts` already are). Computed once at object creation through the
  imperative controller (Rule 6), never as a store→Fabric effect.
- **Files:** `app/services/personalization_rows.py`, `app/services/personalization.py`,
  `app/services/production.py`, `app/core/textfit.py`, `frontend/lib/canvas/` (the placement twin +
  its test), `frontend/components/configurator/TextTool.tsx` (or wherever the default placement is
  applied), `messages/ar.json` + `messages/en.json`, `backend/tests/test_personalization_rows.py`,
  `test_personalization.py`, `test_production.py`, `frontend/e2e/class-order.spec.ts` (drop the
  workaround comment in `class-table.spec.ts` once it is unnecessary).
- **Spec:** §5.4, §5.8-5, §6, §7 item 4, §13.1, Rules 1/3/6.
- **Depends on:** — · **Q1 is ANSWERED — D4: nothing migrates, but the refusal must be legible.**
  `9268dae` already shipped D4's *condition* (`design.stale_placement`, see §1 item 1); T1 ships the
  fix the condition was written to make safe. **Nothing gates this task.** It is the first work of
  the phase.
- **Verify:** (a) the T16 acceptance order re-run end to end on `nibras_scratch` at sixty units
  produces **60** `vinyl_cut` files and **60** weeding guides, zero orphans — the count is the test;
  (b) a roster row whose substituted ink lands off-panel is **refused at checkout** with its own
  code and its own message, verified by a test that constructs exactly the T16 case
  («إبراهيم الشريف» at the editor's default placement); (c) with Half B in place, a new text object
  typed `اسم` on the seeded stole's LEFT panel validates — **pre-fix it now returns
  `design.stale_placement`, not `design.object_out_of_bounds`** (`9268dae` changed the symptom, not
  the defect), so the assertion is on validity, and the four-row measurement table in BUILD_STATE
  becomes four passing assertions; (d) `e2e/class-order.spec.ts` passes **without** its `NAME_POOL`
  being changed; (e) **`STALE_PLACEMENT_TOLERANCE_MM` still has a test after the fix** — Half B stops
  *new* designs tripping it, and designs saved before the fix are exactly who it exists for, so it
  must not be deleted as newly-dead code.
- **Size note:** this is the phase's largest task and may exceed 400 lines. If it does, the honest
  split is Half A then Half B **in the same session**, not across two — the tree must not be left in
  the state where Half A alone fails the Phase-6 acceptance.

### T2 — Artwork type sniffing + the accepted-type and size configuration (backend)
§9's seven formats, by magic bytes (§13.6), not by extension.
- **Files:** new `app/core/artworktype.py` (`sniff_artwork(data) -> (content_type, extension) | None`
  for PDF, AI, EPS, PNG, JPG, SVG, TIFF — modelled exactly on the existing
  `core/imagetype._CHECKS` tuple), `app/core/config.py` (`upload_max_bytes`, default 50 MB per §9),
  `backend/scripts/seed.py` (the accepted-type list as a `Setting`, Rule 4),
  `app/api/configurator.py` or `app/api/meta.py` (expose the list so the storefront widget reads it
  rather than hardcoding it), `backend/tests/test_artworktype.py`.
- **Notes:** AI is a PDF internally and EPS is a PostScript text header — both need their own
  predicate and a documented ordering (AI must be checked before generic PDF, or accepted *as* PDF,
  see **Q2** — D8 chose accepted-*as*-PDF, so there is no AI predicate and no ordering to get
  wrong). SVG is XML, so the sniff is a well-formedness + root-element check, ~~and the file must
  be sanitised the way `core/svgclipart.py` already sanitises clip art before anything renders
  it~~ — **corrected by D9**: `sanitise_clip_art` refuses live `<text>`, gradients and `<image>`,
  which is right for a mark a cutter must cut and would refuse most real print files. T2 shares that
  module's *threat* predicates and none of its manufacturing ones.
- **Spec:** §9, §13.6, Rule 4. · **Depends on:** — · **Q2 ✔ D8, Q4 ✔ D10** (both answered
  2026-09-05, at the start of the task). D9 was taken during it: the SVG gate refuses active
  content only, **not** clip-art-grade sanitisation, which would refuse most real print files.
- **Verify:** one fixture per accepted format sniffs correctly; a `.pdf`-named ZIP is rejected; a
  PNG renamed `.eps` sniffs as PNG; an SVG carrying a `<script>` element is rejected; the
  accepted-type list appears in the API response and nowhere in TypeScript as a literal.

### T3 — `PreflightService`: the §9 checks and the raster preview (backend)
- **Files:** new `app/services/preflight.py`, `app/schemas/` (the structured result shape),
  `app/models/asset.py` (nothing new if `preflight_result` JSONB is reused — confirm),
  `backend/tests/test_preflight.py`.
- **Checks, per §9:** effective DPI at the ordered size; colour mode (warn on RGB for print); bleed
  presence; embedded vs missing fonts; transparency; page count vs expected. Each is a
  `{code, severity, detail}` record with a message key, **warning by default**; only a corrupt or
  unreadable file is a hard block (§9 is explicit). The existing
  `services/design_validation.py:566` already reasons about exactly this distinction for the §5.7
  DPI floor — follow it.
- **Also:** a raster preview thumbnail for the admin view (§9), stored through the `StorageBackend`
  like every other derived image, never base64 in the response (§13.3).
- **Spec:** §9, §13.3. · **Depends on:** T2. · **Needs Q5** (which checks are computable without a
  new dependency).
- **Verify:** a 96-DPI-at-size PDF produces a DPI warning naming the actual and required numbers; a
  CMYK PDF produces no colour warning and an RGB one does; a truncated PDF is the **only** case that
  blocks; a 3-page PDF against a 1-page expectation warns; the thumbnail is a stored URL.

### T4 — `VirusScanner` interface + ClamAV + the access gate (backend)
- **Files:** new `app/services/virusscan.py` (`VirusScanner` ABC, `ClamdScanner`, `NullScanner`),
  `app/core/config.py` (socket path, enable flag), `app/services/assets.py` (advance
  `virus_scan_status` instead of leaving `pending`), the queue job, `deploy/` notes,
  `backend/tests/test_virusscan.py`.
- **Shape:** abstracted behind an interface like `PaymentProvider` and `NotificationChannel` before
  it. Scanning runs in the existing RQ worker, not inline on the request. Three outcomes: `clean`,
  `infected` (quarantine the object, flag the order), `error` (stay `pending`, retryable).
- **The gate (§9: "before the file is accessible to staff"):** staff download refused while not
  `clean`; the order cannot advance to `in_production`; the customer is not blocked from checking
  out while `pending`. See **Q6**.
- **Spec:** §9, §13.6, Rule 4. · **Depends on:** T2. · **Q6 ✔ D14, Q7 ✔ D15** (both answered
  2026-09-05, at the start of the task; both recommendations adopted as written). Two more were
  taken during it: **D16** — an infected object is *moved* to a non-public `quarantine/` prefix, not
  deleted, because `assets/` is publicly served and marking the row alone would leave the file one
  anonymous GET away; and **D17** — every `UploadedAsset` is scanned, not only §9 artwork.
- **Verify:** the EICAR test string is detected and quarantined and the order flagged; with the
  scanner disabled the `NullScanner` leaves `pending` and staff download is refused with a specific
  code, not a 500; a `clean` asset downloads; `consume_for_order` cannot run on an order with an
  unscanned asset.
- **BUILT 2026-09-05.** All four verifications hold, with one honest amendment: *"and the order
  flagged"* did **not** ship. A scan runs seconds after upload, before any order exists to flag, and
  until T5 lands `uploaded_asset_id` there is no forward link from an asset to its orders. What
  ships is the **refusal** — both staff doors return 409 `virusscan.infected` — and the proactive
  order-side event is recorded in "Known gaps" with **T7** as its named owner. There is also no
  direct staff *download* of artwork to gate yet (T7 builds it); `virusscan.assert_clean` is written
  as a plain function over rows so that route inherits the rule. The clamd client speaks INSTREAM on
  the standard library — no new dependency — and the tests drive a real `AF_UNIX` fake clamd.

### T5 — The upload order data path: cart line, pricing, frozen snapshot (backend)
The parallel order path. An upload line is a **variant line plus an artwork reference**.
- **Files:** `app/models/cart.py` + `app/models/order.py` (a nullable `uploaded_asset_id` FK,
  mirroring `design_id`/`personalization_set_id`), a hand-written additive migration,
  `app/services/cart.py` (accept and re-validate an upload line), `app/services/checkout.py` (freeze
  the artwork reference + the preflight record + the acknowledgement into the item snapshot),
  `app/schemas/cart.py`, `app/schemas/order.py`, **`app/services/pricing.py:533`**, tests.
- **What `a4cd438` already did, and the one line it deliberately left.** D3 seeded the three size
  variants (`PRINT-UPLOAD-A4/A3/A2`, `scripts/seed.py:1331-1333`) — **that half is done, do not
  redo it.** The product is now correctly *modelled* and still not *purchasable*, because
  `pricing.py:533` raises `ItemNotPurchasable` for any product whose type is not `standard`. That
  gate is a deliberate Phase-2 decision (its Q7), and D3 left it standing on purpose: lifting it in
  the quote path alone would report a price for a line that cannot be added to a cart, and would
  price artwork-less upload lines. **T5 lifts it in the same change that gives an upload line its
  `uploaded_asset_id` and its cart-add and checkout re-validation.** One line of the three is in
  pricing; the other two are the point.
- **Rule 3 at cart-add and again at checkout:** the asset exists, is owned by this session/user, was
  sniffed to an accepted type, is not `infected`, and its acknowledged warnings match the warnings
  the server computed. Reject with a specific code, never silently correct.
- **Spec:** §3, §4, §9, §13.1, Rules 2/3. · **Depends on:** T3. · **Q3 ✔ D3, Q4 ✔ D10** (both
  already answered before the task started).
- **Verify:** an upload line prices through `PricingService` from `PriceTier` rows and crosses the
  seeded `20+ → 80` boundary correctly; a tampered client price is rejected; a line referencing
  another session's asset 404s the same way a foreign design does; the frozen `OrderItem` carries
  the artwork URL, the preflight record and the acknowledgement, and survives the asset row later
  changing.
- **BUILT 2026-09-05.** Every verification holds, live on `dev-api-scratch` and in 36 new tests.
  Three things the plan's file list did not name, each because the task could not be complete
  without it: **the upload route itself** (`POST`/`GET /uploads/artwork`, `app/api/uploads.py` +
  `services/artwork.create_artwork_asset` + `schemas/upload.py`) — T2 and T3 both wrote *"the T5
  upload route"* into their docstrings, nothing else creates a `kind="artwork"` asset, and T6 is
  frontend-only, so this task owned it or nobody did; **`api/cart.py` / `api/checkout.py`**, which
  map the six new refusals; and **`virusscan.assert_not_infected`**, the customer-safe half of the
  staff gate (D14 — `pending` must not block checkout, `infected` must). Three decisions taken
  with it, all with the product owner: `artwork_snapshot` is its own `OrderItem` column rather than a
  key inside `product_snapshot`; the Rule-3 gate runs at cart-add and checkout but **not** on a cart
  read (a cart a customer cannot empty or fix is worse than a late refusal); and an upload line is
  **not** gated by its variant's nominal `stock_qty` — a print service is made to order, its variant
  names a size rather than a shelf, and the check was refusing a 500-copy run with "insufficient
  stock". All three are in BUILD_STATE under "Phase 7 decisions … during T5", with the cost of the
  second stated. Two gaps recorded: an upload order produces no proof or production artefacts
  (**owner: T7**), and the §11 low-stock surface will list variants that cannot run out
  (**owner: T15**).

### T6 — Storefront: the upload widget and the warning acknowledgement (frontend)
- **Files:** `frontend/components/ProductDetailView.tsx` (the `product.type === "standard"` branch at
  `:47` gains an `upload` branch — the comment there already names this phase), new
  `frontend/components/upload/ArtworkUpload.tsx` + the preflight report display,
  `frontend/lib/api/uploads.ts` (+ Zod mirror), `messages/ar.json` + `en.json`, vitest for the pure
  parts.
- **The acknowledgement is the interaction that matters** (§9): warnings are shown per issue, in the
  customer's language, and the customer ticks each one before adding to cart. Print customers know
  their files are unconventional — the copy must read as informative, not obstructive.
- **Spec:** §9, §12, §14 (mobile-first), Rule 5. · **Depends on:** T5. · **Needs Q5.**
- **Verify:** the seeded `print-your-design` product becomes purchasable; a low-DPI PDF shows the
  warning with real numbers and cannot be added until acknowledged; a corrupt file is refused with a
  different message; RTL layout uses logical properties only; message parity green.

### T7 — Admin preflight review + the artwork on order detail (frontend + backend)
- **Files:** `frontend/app/[locale]/(shop)/admin/orders/[orderNumber]/page.tsx` (a preflight panel),
  new `frontend/components/admin/PreflightReport.tsx`, `app/api/admin/orders.py` (the artwork
  download route, guarded `admin | production_staff` and gated on the T4 scan status),
  `frontend/lib/api/admin-orders.ts`, messages, tests.
- **Spec:** §9, §11. · **Depends on:** T5, T4. · **Q24 ANSWERED (D7) — this task is unblocked and
  inherits a pattern rather than a question.** `AdminOrderDetailOut` stays one response model;
  `build_detail` already takes the caller's `role` and withholds `customer_email` from
  `production_staff`. **If the artwork panel or its download URL carries anything a non-admin should
  not see, it is redacted the same way — through `role`, failing closed on `None`** — rather than by
  adding a second response model. The artwork itself is not PII of this kind: staff must open the
  customer's file to print it, which is the whole job.
- **Verify:** an admin opens the order from the T6 flow and sees the report with every warning, the
  customer's acknowledgement, the thumbnail and a download link; the download is refused while the
  scan is not `clean`; and a `production_staff` session sees the same panel — asserted **by field
  name**, beside the three D7 tests in `tests/test_admin_orders.py`, so the next change to this
  response cannot widen the staff surface silently.

### T8 — The §15 Phase-7 acceptance as a browser spec (frontend, e2e)
The §15 acceptance sentence, in the T11 harness, so it is repeatable rather than a one-off run.
- **Files:** `frontend/e2e/upload-order.spec.ts`, `frontend/e2e/fixtures/` (a genuine low-DPI PDF).
- **Spec:** §14, §15. · **Depends on:** T6.
- **Verify:** it is the acceptance — *"a customer uploads a low-DPI PDF, sees the warning,
  acknowledges it, and completes the order; the admin sees the preflight report attached to the
  order"* — walked in `ar` on the desktop lane and the 393 px mobile lane.

### T9 — Signed, expiring URLs: the interface and the local implementation (backend)
- **Files:** `app/core/storage.py` (`url_for(key, *, expires_in=None)` on the ABC; HMAC query-string
  signing in `LocalStorageBackend`, keyed off `settings.secret_key`), `app/main.py` (the mount
  routes verify the signature), `app/core/config.py` (`signed_url_ttl_seconds`),
  `backend/tests/test_storage.py`, `test_media_mount.py`.
- **Spec:** §13.5. · **Depends on:** — · **Needs Q11.**
- **Verify:** an unsigned request to a signed prefix is refused; a signature past its expiry is
  refused; a tampered key with a valid signature for a different key is refused; the S3 seam is
  documented as presigning (not implemented — there is no S3 backend and inventing one is out of
  scope).

### T10 — Apply signing to every prefix; §13.6 attachment serving (backend + frontend)
- **Files:** `app/core/storage.py` (`PUBLIC_STORAGE_PREFIXES` becomes a policy per prefix, not a
  flat tuple), `app/api/assets.py`, `app/api/orders.py` (receipts), `app/api/designs.py`
  (thumbnails), `app/api/catalogue.py` (product images), `app/main.py`
  (`Content-Disposition: attachment` on user content), the frontend consumers that hold URLs,
  `frontend/lib/canvas/` (the Fabric image loader must tolerate an expiring URL), tests.
- **The one to get right:** `receipts` must stop being publicly reachable — it is the only prefix in
  today's list that is unambiguously customer PII. Product images are the opposite case: they are
  catalogue content, want to be cacheable and CDN-friendly, and must **not** be signed (see
  **Q12**).
- **Spec:** §13.5, §13.6. · **Depends on:** T9. · **Needs Q12.**
- **Verify:** a receipt URL from an order is unreachable without a signature and reachable with one;
  a design thumbnail still renders in the cart; the configurator still loads an uploaded image onto
  the canvas `crossOrigin="anonymous"` **without tainting it** (a tainted canvas cannot produce the
  design thumbnail — this is the regression to watch); product images are unsigned and cacheable.

### T11 — Guest-asset retention sweep (backend)
- **Files:** new sweep in `app/services/assets.py` + an RQ scheduled job (beside `app/reminders.py`,
  which is the existing pattern), `app/core/config.py` or a `Setting` for the window,
  `deploy/nibras-asset-sweep.{service,timer}`, tests.
- **Spec:** §13.5, Rule 4. · **Depends on:** T9. · **Needs Q13** (the retention window is a shop
  decision).
- **Verify:** an asset with no design and no order, older than the window, is deleted along with its
  bytes; an asset referenced by any saved design, cart line or order is **never** swept, including
  one referenced only by a frozen `OrderItem` snapshot; the sweep is idempotent.

### T12 — Admin-uploaded design fonts resolvable by the render/measure tier (backend)
The Phase-4 T4 gap found at Phase-5 T2: `POST /admin/configurator/fonts` writes
`fonts/<uuid>.<ext>` through the `StorageBackend`, while `services/render/fonts.resolve_font` reads
`<render_fonts_dir>/<family lowercased>.woff2`. A font the shop adds resolves for **no** server tier
and now fails loudly at the quote (`design.font_unavailable`).
- **Files:** `app/services/render/fonts.py` (resolve through the `StorageBackend` with a local
  cache keyed by the recorded sha256), `app/api/admin/configurator.py`, `backend/scripts/seed.py`
  (write the four seeded families into storage so both paths agree), tests.
- **Spec:** §5.8-6 (identical binaries on both tiers, hashes recorded in `DesignFont`).
- **Depends on:** — · **Needs Q18.**
- **Verify:** a font uploaded through the admin API is usable in a design, quotes without
  `design.font_unavailable`, and renders in a proof PDF; the sha256 recorded at upload matches the
  bytes the render tier loaded (this is the §5.8-6 check, and it is the test worth writing).

### T13 — `StoleStyle` / `StolePanel` / `StoleColour` write API (backend)
The missing half of §15's "adding a new stole colour changes the UI with no code deployment". Today
the only creation path is editing `STYLES` in `backend/scripts/seed.py:698` and deploying.
- **Files:** `app/api/admin/configurator.py` (three new route groups),
  `app/schemas/admin_configurator.py` (`StoleColourCreate`/`StoleColourUpdate` are already there,
  unrouted — wire them; add the style and panel schemas),
  `app/services/admin_configurator.py`, `backend/tests/test_admin_configurator.py`.
- **Panel geometry validation is the real work here** — panels must not overlap, must lie within the
  garment, and must carry the role/text-behaviour fields `core/panels` and `services/stole_layout`
  already assume. A style whose panels are wrong produces designs that cannot be pressed, which is
  the T1 failure arriving from a different direction.
- **Spec:** §3, §11, §15, Rule 4. · **Depends on:** — · **Needs Q14** (are styles editable after
  designs reference them, or create-and-retire only).
- **Verify:** a new colour and a new style are created through the API alone, a `StoleBase` cell is
  created for the pair, and the seeded editor offers it with **no code change and no seed re-run**;
  overlapping panels are rejected with a specific code; retiring a style that frozen orders
  reference does not break their production render (the snapshot is frozen —
  `stole_layout.freeze_style`).

### T14 — Admin UI: the five configurator-inventory screens (frontend)
§11's *"configurator inventory CRUD (stoles, vinyl colours, fonts, clip art, templates)"* —
**launch-blocking**, because restocking is a routine weekly act the shop cannot currently perform
without an engineer.
- **Files:** `frontend/app/[locale]/(shop)/admin/configurator/{stoles,vinyl,fonts,clip-art,templates}/`,
  shared table/form components, `frontend/components/admin/AdminNav.tsx` (it links no configurator
  page today), `frontend/lib/api/admin-configurator.ts` + Zod mirrors, messages both locales.
- **Spec:** §11, §12, §15, Rules 4/5. · **Depends on:** T13.
- **Verify:** the §15 Phase-3 promise, performed through the dashboard: add a vinyl colour, reload
  `/configure`, and it appears in the palette. Every screen RTL with logical properties only.
- **Size note:** five screens is more than one 400-line task. Expect to split at implementation
  time along the natural seam — **T14a** stoles/styles/colours (the T13 surface, the hardest forms),
  **T14b** vinyl + fonts, **T14c** clip art + templates (both are file-upload forms and share a
  component).

### T15 — Admin UI: inventory and low-stock alerting (frontend + backend)
- **Files:** `frontend/app/[locale]/(shop)/admin/inventory/page.tsx`,
  `app/api/admin/configurator.py` or a new `app/api/admin/inventory.py` (a roll-length + stole-stock
  read view), `app/services/inventory.py` (the alert emission), the notification template, messages,
  tests.
- **Spec:** §11 ("stole stock, vinyl roll remaining length with low-stock alerts"). The movement
  half is built (`consume_for_order:160`, `restock_for_order:169`); `inventory.low_stock_threshold`
  is seeded and read. · **Depends on:** — · **Needs Q16** (the alert channel).
- **Verify:** consuming a roll past the threshold raises the alert exactly once (not on every
  subsequent order) and the screen shows the remaining length in metres derived from
  `stock_length_mm`; restocking clears it.

### T16 — Admin UI: product variants (frontend)
Closes the Phase-1 T10 deferral that sat five phases without an owner.
- **Files:** `frontend/app/[locale]/(shop)/admin/products/[id]/` (a variants panel),
  `frontend/lib/api/admin.ts`, messages, tests. The API exists (Phase-1 T6).
- **Spec:** §11. · **Depends on:** — (T5 seeds upload-product variants; do that there, not here.)
- **Verify:** a variant is created, edited and stock-adjusted through the dashboard and appears on
  the storefront product page.

### T17 — Reports: the aggregation service and API (backend)
§11: *"revenue by period, top products, method mix, average order value, abandoned configurator
sessions"*.
- **Files:** new `app/services/reports.py`, `app/api/admin/reports.py`, `app/schemas/reports.py`,
  `backend/tests/test_reports.py`.
- **Rule 2 corollary:** reports read **frozen** `OrderItem.price_breakdown` snapshots. A report that
  recomputes revenue from live pricing rules would disagree with what the customer actually paid.
- **Spec:** §11, Rule 2. · **Depends on:** — · **Needs Q8.** (Q9, Q10 and Q24 are answered — see
  `docs/decisions/phase-7-decisions.md` D1/D2/D7: the `viewer` role is removed, and customer PII is
  never exposed to a non-admin role. **D7 scoped that rule for `production_staff` on the *existing*
  order surface and changes nothing here** — D2 binds this one unconditionally, because it was
  written precisely for the new surfaces, of which this is one. No identity field on a report.)
- **Verify:** each metric against a seeded fixture set with a hand-computed expected value; no
  report response carries a customer name, phone, email or address (D2); production-file downloads
  and the ZIP route stay `admin | production_staff`.

### T18 — Admin UI: the reporting dashboard (frontend)
- **Files:** `frontend/app/[locale]/(shop)/admin/reports/page.tsx`, chart/table components,
  `frontend/lib/api/reports.ts`, messages both locales.
- **Spec:** §11, §12 (locale numerals), Rule 5. · **Depends on:** T17.
- **Verify:** every figure renders in Arabic-Indic numerals on `/ar` and Western on `/en`; the
  period selector is RTL-correct; the page is readable at 393 px.

### T19 — Sentry, `/health` completion, structured-log review (backend + frontend)
- **Files:** `app/core/config.py` (`sentry_dsn`, `sentry_environment`, `sentry_traces_sample_rate`),
  `app/main.py`, `frontend/` (the browser SDK, behind the same DSN convention),
  `app/core/logging.py` (verify `redact_pii` covers the new §9 fields — a filename can be PII),
  `.env.example`, `docs/RUNBOOK.md`, tests.
- **Spec:** §14, §13.7. · **Depends on:** — · **Needs Q20** (is a hosted Sentry actually available,
  or is this self-hosted / disabled-by-default).
- **Verify:** with no DSN configured the app starts and logs normally (Sentry must be optional, not
  a hard dependency); with one, a deliberate exception reaches it with the request id and **no**
  customer phone number in the payload; `/health` already covers database, Redis and storage
  (`app/api/health.py`) — confirm and extend to the queue if Q20 says so.

### T20 — OpenAPI contract test: the Zod mirrors against the schema (frontend + backend)
Closes the gap named at Phase-6 §1 item 5 and deliberately deferred to here, where the API surface
has stopped moving.
- **Files:** a generation/check script (`scripts/check_api_contract.*`), a `make` target wired into
  `make test`, and whatever mirrors it finds wrong in `frontend/lib/api/*.ts` (23 files).
- **Spec:** §14, §16 (the OpenAPI schema is already exposed). · **Depends on:** —
- **Verify:** the check is **red** when a nullable field is added to a Pydantic schema and not to its
  Zod mirror — demonstrated by making that change, seeing it fail, and reverting (the same
  revert-proof discipline Phase-6 T11 used). Expect it to find real drift on its first run; fixing
  what it finds is part of this task.

### T21 — §16 deployment deliverables (ops)
- **Files:** `deploy/nibras-api.service`, `deploy/nibras-web.service`, `deploy/Caddyfile`,
  `backend/scripts/backup_db.sh`, a Bruno collection generated from `/openapi.json`,
  `docs/RUNBOOK.md`, `SETUP.md`.
- **Spec:** §16, §1 "Deployment (no containers)", §13.6 (the Caddyfile is where a separate
  user-content host or the attachment header lands at the edge). · **Depends on:** — · **Needs Q12.**
- **Verify:** `systemd-analyze verify` passes on both units; `caddy validate` passes;
  `backup_db.sh` produces a restorable dump against `nibras_scratch` and **the restore is
  performed**, not assumed — an unverified backup script is worse than none.

### T22 — SEO and static caching (§14) (frontend)
- **Files:** `frontend/app/sitemap.ts`, `frontend/app/robots.ts`, `openGraph` in
  `generateMetadata` (`app/[locale]/layout.tsx:24` and
  `app/[locale]/(shop)/product/[slug]/page.tsx:17` currently set title + description only), a JSON-LD
  `Product` component, `Cache-Control` / `revalidate` on the catalogue routes plus invalidation on
  admin edits (the deferral is already noted in `app/[locale]/(shop)/page.tsx:13`).
- **Spec:** §14. · **Depends on:** — · **Needs Q21** (is this in scope at all — §15's Phase-7 list
  does not name it, but no later phase exists).
- **Verify:** `/sitemap.xml` and `/robots.txt` render with both locales and correct `hreflang`; a
  product page's JSON-LD validates against schema.org `Product`; editing a product in the admin
  invalidates its cached page.

### T23 — The class-roster resume lookup (backend + frontend)
Closes §1 item 11 — the gap BUILD_STATE assigned to Phase-6 T14, which T14 did not close, and which
has had no owner since. **Small: ~80–120 lines.** It is under the phase's size floor and is written
as its own task anyway, because folding it into a neighbour is exactly how it lost its owner the
first time; a session with room may take it alongside another frontend task, but it keeps its number
and its verification either way.
- **Files:** `app/api/personalization.py` (`GET /personalization-sets?master_design_id=…`,
  owner-scoped, the same generic-404 boundary the sibling routes use),
  `app/services/personalization.py`, `app/schemas/personalization.py`,
  `frontend/components/configurator/DesignActions.tsx:125-134` (resolve before creating, instead of
  reading `useConfiguratorStore.personalizationSetId` alone),
  `frontend/lib/api/personalization.ts` + Zod mirror, `backend/tests/test_personalization_api.py`.
- **Spec:** §7 item 1, §13.1 (ownership), Rule 3. · **Depends on:** — · No open question.
- **Verify:** open a roster, enter names, **reload the page**, click through again — the same roster
  opens with the same rows, not an empty second one; a set belonging to another session 404s the way
  a foreign design does; the existing in-session path (store hit, no request) still short-circuits.

### T24 — Phase-7 verification + docs + BUILD_STATE
- Run the §15 Phase-7 acceptance live (T8 makes it repeatable), re-run the §15 **Phase-6**
  acceptance to prove T1 (60 cut files, zero orphans), `make test`, `make test-e2e`, `make lint`,
  `make build`, the load check (Q15), and the backup restore.
- Update `docs/ARCHITECTURE.md` (the upload path is a second order path and deserves its own
  section), `docs/CONVENTIONS.md`, `.env.example` key-by-key against `core/config.py`, and
  `docs/BUILD_STATE.md`. **Dispose of every remaining "Known gaps / deferred" entry**: closed, or
  carried with a named trigger — there is no Phase 8 to point at.
- **Two entries are already known to be mis-stated and must be corrected, not just dispositioned**
  (§1): the *"Curved text is shaped grapheme by grapheme until T8"* entry is **stale** (Phase-5 T8
  closed it — `render/scene.py:845-847` shapes the line once and splits it by cluster advance) and
  the class-roster entry **names T14 as its closer, which it was not** (T23 closes it). A gap ledger
  that carries a fixed item and a false owner is worse than a short one, and this is the last task
  that can fix it.
- **The disposal rule for this task, stated so it cannot be softened:** every entry ends as
  *closed with evidence*, *carried with a named trigger*, or *an accepted risk with a name against
  it*. **"Deferred" is not an available outcome** — there is no phase to defer to, and the working
  agreement already records three entries that sat unbuilt for five phases behind exactly that word.
  Q19 (the Safari gate) must land in one of the three, and its answer is a person's name or a dated
  launch risk, not a task. (Q24 already landed: D7, closed with evidence.)

---

## 4. Open ambiguities (questions + recommended answers)

**Twelve of these are answered.** Q1, Q3, Q9, Q10, Q19 and Q22 were decided at the 2026-09-04 review
(`docs/decisions/phase-7-decisions.md` D1–D6) and are marked in place rather than deleted, because
the reasoning is what a later reader needs. **Q24 was added by the 2026-09-04 re-verification and
answered the same day** (D7). **Q2 and Q4 were answered on 2026-09-05 at the start of T2, which the
plan gated on them** (D8, D10), along with a tenth decision the task surfaced rather than inherited:
**D9**, how hard to gate an uploaded SVG. **Q5 was answered the same day at the start of T3** (D11),
with two more the task surfaced: **D12** and **D13**. **Q6 and Q7 were answered on 2026-09-05 at the
start of T4, which the plan gated on both** (D14, D15), with two more that task surfaced: **D16**
(quarantine to a non-public prefix) and **D17** (everything in the asset table is scanned). That
leaves **nine open**.

**Q1 — T1's placement fix changes where every new text object lands. What happens to designs already
saved with the old placement? — ANSWERED 2026-09-04.**
**Nothing migrates** (`docs/decisions/phase-7-decisions.md` D4), **with a condition attached**: the
failure must be an explicit, catchable error naming the design and telling a non-technical person
what to do — re-open it in the editor and save it again. Not a traceback, not a silent wrong price,
not a generic 500. A migration that rewrote saved coordinates would move customers' artwork without
asking, and every design is already re-validated on every quote and at checkout (§13.1), so the
truth arrives on its own — it just has to arrive legibly. **The condition is already shipped**
(`9268dae`: `design.stale_placement`, `STALE_PLACEMENT_TOLERANCE_MM = 1.0`, bilingual message); the
fix it was written to make safe is T1.
**The count that was taken before deciding:** zero designs carrying text exist in `nibras_dev`,
`nibras_test` or `nibras_scratch`, and there is no production database — **but** `nibras_scratch`'s
zero is a `make scratch-reset` that destroyed the T16 acceptance data an hour earlier, not a
never-had-any. D4 was taken on the principle, and the count confirms there is no volume argument on
the other side either. Do not cite the scratch zero as evidence of anything.

**Q2 — AI and EPS: separate types, or aliases? — ANSWERED 2026-09-05.**
**Sniff AI as PDF and accept it under its own label; sniff EPS separately** — the recommendation
below, adopted as written (`docs/decisions/phase-7-decisions.md` D8) and **built in T2**. The one
consequence worth carrying forward: `upload.accepted_types` holds **six** format codes for §9's
seven names, because AI is not independently switchable. A
modern `.ai` file is a PDF with a private data block, so the PDF predicate matches it and the
preflight checks work unchanged; recording the customer's `.ai` extension as a display label costs
nothing and tells the operator what they are opening. EPS is a genuinely different container
(`%!PS-Adobe` header, optional binary DOS preview) and needs its own predicate and its own —
narrower — set of computable preflight checks.

**Q3 — Does an upload line reference a `ProductVariant`, or the `Product` directly? — ANSWERED
2026-09-04.**
**A `ProductVariant`, exactly like a standard line** (D3). `PricingService` resolves a unit base
through `VariantPricing` (`services/pricing.py:446`) and inventory hangs off variants; a
product-level line would need a second pricing path for no gain. **Half of it is already built:**
`a4cd438` seeded `PRINT-UPLOAD-A4/A3/A2` (`scripts/seed.py:1331-1333`) using the existing
`_replace_variants` and `price_delta` shapes, with no schema change and no second pricing
mechanism. **The remaining half is T5's**, and it is a line the review deliberately did not touch:
`pricing.py:533` still raises `ItemNotPurchasable` for any non-`standard` product type, so the
product is correctly modelled and not yet purchasable. Verified against `nibras_scratch` through
the real `pricing_service.quote` at qty 1 and qty 20 — both refused. See T5.

**Q4 — Where does the artwork attach, and where does the acknowledgement live? — ANSWERED
2026-09-05.**
**The recommendation below, adopted as written** (`docs/decisions/phase-7-decisions.md` D10).
Answered at T2 because the plan gated T2 on it; **the model change itself is T5's** — T2 adds none.
*Recommendation:* a new nullable `uploaded_asset_id` FK on `CartItem` and on `OrderItem`, mirroring
`design_id` and `personalization_set_id` — the shape the model already uses three times. The
**acknowledgement** lives on `UploadedAsset` (the codes acknowledged plus a timestamp) and is
**frozen into the `OrderItem` snapshot at checkout**, because §9 asks for a record of what the
customer accepted *at the time they ordered*, and the asset row can change afterwards.

**Q5 — Which §9 preflight checks are computable without adding a dependency, and which are we
prepared to add one for? — ANSWERED 2026-09-05.**
**The recommendation below held, and was better than it guessed** (`docs/decisions/phase-7-decisions.md`
D11). Audited rather than estimated: `pypdf`, `Pillow`, `cairosvg` and `fontTools` are already
carried by the render pipeline, and between them **every one of the six checks is computable for
PDF**, four for raster, four for SVG and three for EPS — including bleed and embedded fonts for PDF,
and effective DPI via a content-stream CTM walk, which the recommendation did not anticipate being
available. **The one thing that costs a dependency is the preview**: rasterising a PDF or an EPS
page needs Ghostscript, poppler or pdfium and none is installed, so PDF and EPS record
`{"status": "unavailable", "reason": "no_rasterizer_for_format"}` and T7 shows format · pages · page
size · colour mode instead. The cost is that PDF is the commonest upload format, so the admin view
is text-only for the common case; the trigger and the one-function owner are in "Known gaps".
`pypdfium2` (a pip wheel, not a system package) was offered and declined before launch.
**The `not_checked` rule was adopted as stated and is now structural**: every result carries exactly
one finding per check, and a check that cannot run says so with a reason.
*The recommendation as it stood:* the backend already carries `pypdf`-class and image tooling for the render
pipeline — audit before deciding, but plan on: **DPI at ordered size, page count, colour mode and
transparency computable for PDF and raster; bleed and embedded-font detection computable for PDF
only.** For a format where a check cannot run, emit an explicit `not_checked` record rather than
silence — a warning list that omits what it could not inspect reads as a clean bill of health, and
§9's whole posture is that the customer is told what is known. **No new heavyweight dependency**
(no Ghostscript, no ImageMagick) without a product-owner decision: this is a Libyan VPS deployment
with no containers, and each one is an install-and-maintain obligation.

**Q6 — Does an unfinished virus scan block checkout, or only staff access? — ANSWERED 2026-09-05.**
**The recommendation below, adopted as written** (`docs/decisions/phase-7-decisions.md` D14) and
**built in T4**. The one thing the task added that the recommendation did not anticipate: the
**customer's proof is also outside the gate**. `services/proof.render_proof` renders through
`production._item_artefacts`, so gating the shared image-resolution step would have blocked
`proof_sent` — a customer-facing step showing the customer their own file, which is this question's
rejected answer arriving through the side door. The gate therefore sits on `generate_for_order`, the
manufacturing artefacts staff actually download.
*Recommendation:* **only staff access.** §9's words are "before the file is accessible to staff".
The customer completes checkout while the scan is `pending`; the order **cannot advance to
`in_production`** until `clean`; staff download is refused until `clean`; an `infected` file
quarantines the object and flags the order for manual handling with its own status event. Blocking
checkout on an async scan would make a slow scanner into a lost sale.

**Q7 — Is ClamAV a hard deployment dependency? — ANSWERED 2026-09-05.**
**The recommendation below, adopted as written** (`docs/decisions/phase-7-decisions.md` D15) and
**built in T4**, including its fail-closed clause, which turned out to be the module's load-bearing
property rather than a detail. Two things the recommendation did not cover, both settled during the
task: the clamd client speaks INSTREAM on the **standard library** (no pip dependency, consistent
with D11), and clamd's `StreamMaxLength` default of **25 MB** sits below §9's **50 MB** upload cap —
so that answer is reported as its own *non-retryable* reason and `deploy/clamav.md` raises it to
64M. The accepted cost: with no scanner, no order carrying a customer image can reach production.
*Recommendation:* **required in production, optional in development.** A `VirusScanner` interface
with `ClamdScanner` (unix socket) and `NullScanner`, selected by config — the same shape as
`PaymentProvider` and `NotificationChannel`. `NullScanner` leaves status `pending`, which means the
staff gate stays closed, so a misconfigured production box **fails closed** rather than serving
unscanned bytes. Document `clamav-daemon` in `SETUP.md` and the freshclam cron in `RUNBOOK.md`.

**Q8 — What is an "abandoned configurator session" (§11's report line)?**
*Recommendation:* a `Design` with no cart line and no order, whose `updated_at` is older than a
threshold `Setting` (default 7 days). Report the count per period and the stole/method mix, since
the actionable question is *what were they trying to make when they gave up*. Session-level
telemetry (started-but-never-saved) does not exist and inventing it is a separate feature.

**Q9 — May a read-only role see customer PII? — ANSWERED 2026-09-04.**
**No.** Recorded as a standing rule in `docs/decisions/phase-7-decisions.md` D2: customer PII
(name, phone, email, delivery address) is never exposed to any non-admin role; a read-only role
gets order volumes, statuses, methods, quantities, line totals and production queues. Kept as a
rule even though Q10 removed the role that prompted it, because it governs the shape of the T17/T18
reporting surface, which is still unbuilt. **Pinned:** production-file downloads stay
`admin | production_staff`. An audit of the existing order and quote response schemas on the same
date found **no violations** — see the decisions file.

**Q10 — Keep the `viewer` role at all? — ANSWERED 2026-09-04.**
**No — removed** (`docs/decisions/phase-7-decisions.md` D1; enum, CHECK constraint via migration
`c8e1b4d7f306`, and two tests). Zero rows carried it in any database, no route accepted it, and
self-registration hardcodes `role=customer` (`services/auth.py:48`) — a role that can only be
created by hand-written SQL is not a role. **The consequence still stands and is now the trigger in
§5:** there is no admin user-management router, so if the shop ever wants a read-only account, that
router is the real work, not the enum line.

**Q11 — What signs a local storage URL?**
*Recommendation:* an HMAC over `key + expiry` using `settings.secret_key`, carried as
`?exp=…&sig=…` and verified by the mount route, with a TTL `Setting` (default 15 minutes). It needs
no new dependency, it is the same primitive the proof-token flow already relies on, and the
`StorageBackend.url_for` signature it forces is exactly what S3 presigning would need.

**Q12 — §13.6 says "a separate domain **or** `Content-Disposition: attachment`". Which?**
*Recommendation:* **the attachment header now, the separate host prepared in the `Caddyfile`.** A
second domain is a DNS and certificate obligation the shop takes on; the header is a one-line change
that closes the actual risk (a served HTML or SVG file executing in the app's origin). Ship the
header, write the Caddyfile so a `media.` host can be switched on without touching application code,
and record the choice. **Exception:** product images and design thumbnails are *meant* to render
inline in an `<img>` and must not get the header — the rule applies to customer-supplied artwork,
receipts and anything else a browser might be tricked into executing.

**Q13 — How long does a guest's uploaded asset live before the sweep reclaims it?**
*Recommendation:* **30 days from last reference**, as a `Setting`. Long enough that a customer who
uploads on Monday and returns the following week still has their file; short enough that abandoned
bytes do not accumulate indefinitely. Never sweep an asset referenced by a design, a cart line, or
any order — including a frozen `OrderItem` snapshot. Shop decision; the number is the only part that
is.

**Q14 — Once designs reference a `StoleStyle`, is the style editable?**
*Recommendation:* **panel geometry becomes immutable after the first design references the style;
labels, sort order and `is_active` stay editable.** Moving a panel under a saved design silently
changes where that design's ink lands relative to the print area — the T1 failure mode, arriving
from the admin side. The shop's real operation is "retire this cut, add the new one", which
soft-delete plus create already supports. Frozen orders are unaffected either way
(`stole_layout.freeze_style`).

**Q15 — What is the "load check on the configurator" (§15), and what target passes it?**
*Recommendation:* a small `scripts/loadcheck.py` (httpx + asyncio, **no new tooling**) hitting the
two hot endpoints — `GET /configurator/config` and `POST /pricing/quote` with a realistic design —
at a stated concurrency, reporting p50/p95/p99 and error rate. Proposed target: **p95 < 500 ms at 50
concurrent quote requests, zero errors**, on the deployment hardware. Note plainly what this does
*not* measure: §14's "interactive within 3 seconds on a mid-range Android over 4G" is a **device**
claim about bundle and paint, and stays open until someone runs it on a phone. Both numbers want the
product owner's confirmation, since they are about the hardware the shop is actually buying.

**Q16 — Where does a low-stock alert go?**
*Recommendation:* **both** — a persistent banner on the admin dashboard (the surface staff already
open daily) **and** one notification through the existing `NotificationChannel` on the
threshold-crossing transition, deduped so a busy day sends one message and not forty. WhatsApp is
the channel this market reads (§10), and the recipient is a shop setting, not a hardcoded number.

**Q17 — Does `weight_based` shipping enter scope now that this is the last phase?**
*Recommendation:* **no, and record it as closed-unless-triggered rather than deferred.** Nothing in
the catalogue carries a weight; the missing input is **shop data entry** (someone physically weighs
every product, forever, including every future one), not engineering. The seam is already correct —
`ShippingRateType` takes a fourth member and `services/shipping.py:82-90` branches per type, roughly
an hour's work *once the input exists*. The trigger is the shop asking for it **and** committing to
weigh the catalogue, in that order.

**Q18 — Where do design fonts live: storage, or `render_fonts_dir`?**
*Recommendation:* **storage is the source of truth; `render_fonts_dir` becomes a cache.**
`resolve_font` reads through the `StorageBackend` and caches locally by the recorded sha256, and the
seed writes the four bundled families into storage so both paths agree. This keeps §5.8-6's
"identical binaries on both tiers, hashes recorded in `DesignFont`" checkable rather than assumed,
and it survives a multi-host deployment where a local directory would not.

**Q19 — ADR-001's Safari desktop + iOS gate: still held by the shop?**
*Recommendation:* **yes, and it is the last call to close it.** It is a Phase-3 acceptance clause
that has been open since 2026-08-13 and is now the oldest unmet criterion in the project. It needs
Apple hardware, not a task: open `spike/arabic-canvas.html` (self-contained) **and** the shipped
`/configure` editor on a Mac and an iPhone; the four spike strings must join, ligate and order
correctly, and a `measureArabicText()`-centred design must look centred. If either fails, escalate
to `HarfbuzzShaper` through the existing `TextShaper` seam **before launch** — that seam exists for
exactly this. Phase 7 should not be declared complete with this still marked "untested"; either the
shop runs it, or it is recorded as an accepted launch risk with a name against it.

**Q20 — Is a Sentry instance actually available?**
*Recommendation:* build it **optional and DSN-gated** — no DSN, no Sentry, app starts normally —
so the answer does not block T19. If the shop has no Sentry account, the structured JSON logs
(`core/logging.py`, already redacting PII) plus journald are the fallback and `RUNBOOK.md` should
say so explicitly rather than implying an error tracker that does not exist.

**Q21 — Is §14's SEO work (sitemap, robots, Open Graph, JSON-LD) and static caching in scope?**
*Recommendation:* **yes.** §15's Phase-7 list does not name it, but §14 does name it as a
requirement and there is no later phase. It is also the single highest-leverage item in the phase
for a print shop — §14's own words are *"it is how a print shop is found"*, and the reference site
invests heavily in it. One task (T22). If the product owner would rather launch without it, that is
a legitimate call, but it should be a **decision recorded in BUILD_STATE**, not an omission.

**Q22 — Model-based background removal (§5.7, deferred from Phase 5): build it? — ANSWERED
2026-09-04.**
**No. CLOSED, not deferred a fourth time** — reason recorded as *"deferred three times; closed
rather than carried"* (`docs/decisions/phase-7-decisions.md` D5). Phase 5's condition was "build it
only if sublimation photo uploads have proven to be real demand by then"; there is no production
traffic, so no such proof exists and none can appear before launch. The white-background threshold
remover shipped at Phase 5 (`services/assets.remove_white_background:337`) covers the logos and
marks customers actually upload. Adding an ML dependency to a no-container VPS deployment for
unproven demand is the wrong trade, and was the wrong trade for the same reason a phase ago.

**Nothing was removed from the codebase, because nothing was ever built** — no stub, no dead
branch, no feature flag, no dependency (the backend carries no ML package of any kind). The
`configurator.background_removal` Setting and `remove_white_background` belong to the *threshold*
remover, which is a **working, shipped, §5.7-required feature** and was deliberately left alone.
Two docstrings in `services/assets.py` that pointed at "Phase 7" were corrected to point at this
closure. **Trigger that reopens it:** sublimation photo uploads appearing in real orders.

**Q23 — The npm advisories (`node-tar` critical, `postcss`/`sharp`/`fabric` high, `next-intl`
moderate) that Phase 1 parked "for Phase 7 hardening": bump them now?**
*Recommendation:* **yes, as part of T24's verification, not as its own task** — with the hard
constraint that the exact Fabric v6 pin and the framework majors do not move (`npm audit fix
--force` would break both, which is why this was parked). Re-check the Fabric advisories
specifically: they were dormant when recorded because nothing used Fabric yet, and the configurator
has been live since Phase 3, so "dormant" is no longer the right word. If a bump cannot be made
without breaking the pin, record the residual advisory and why, rather than leaving `npm audit`
noisy and unread.

**Q24 — Does D2's "no non-admin role sees customer PII" bind `production_staff`, or only future
read-only roles? — ANSWERED 2026-09-04 (D7).**
**D2 is scoped to future read-only roles and to every new surface; `production_staff` sits outside
it, except for `customer_email`, which is now admin-only.** Staff keep the name, phone, delivery
address and the graduates' names — dispatching a parcel and matching a press-floor row against a
directory are the work the role exists to do, and the graduates' names are what each stole is
pressed with. The email is the one contact detail no shop-floor task uses. **Applied, not just
recorded:** `build_detail` takes the caller's role and fails closed on `role=None`; three routes
pass it; three tests pin it by field name. **T7 is unblocked** and inherits the pattern rather than
the question. Full record, including the cost of a `null` that now means two things:
`docs/decisions/phase-7-decisions.md` D7.

*The question as it stood, kept because T17/T18 need the reasoning:* this is the finding D2's own
schema audit reported and deliberately did not fix. At the time,
`production_staff` — a non-admin role — sees `customer_name`, `customer_email`, `customer_phone`
and `shipping_address` on `AdminOrderDetailOut` (`schemas/admin_order.py:99`), a customer name on
the order queue (`:33`), and sixty graduates' names on `AdminUnitOut` (`:65`). Under D2 as written,
that is a violation; under D2's own second sentence ("a *future read-only role* gets order volumes,
statuses…"), read-only roles were the subject and `production_staff` sits outside it.

*Recommendation:* **`production_staff` keeps the delivery address and the customer name, and loses
the email; the phone is the product owner's call.** Reasoning, and the reason this is a question
rather than a decision: a shop floor that cannot read a delivery address cannot dispatch a parcel,
so a blanket application of D2 would stop the shop fulfilling orders — the redaction has to be drawn
where the work is, not where the rule reads most cleanly. The email is never used on the press floor
and is the cheapest thing to remove. The phone is genuinely contested: `schemas/admin_order.py:71`
documents staff using it to match a row against a directory on the press-floor machine, which is a
real workflow, and §13.7 redacts it from the *customer-facing* tracking view for a different reason.

**What is not in question either way:** D2 binds every **new** surface unconditionally — T17/T18's
reporting schemas carry no identity field regardless of this answer — and production-file downloads
stay `admin | production_staff`. **Answer this before T7 starts**, because T7 extends the exact
response in question. If the answer is "keep it as it is", say so explicitly and record it: the
current behaviour is deliberate and documented, and confirming it costs one line in BUILD_STATE,
whereas leaving it unanswered leaves a documented rule and a documented violation standing side by
side.

---

## 5. Deferred out of Phase 7 (do not build now)

There is no Phase 8, so each of these carries a trigger rather than an owner.

- **Weight-based shipping** — Q17. Trigger: the shop asks for it *and* commits to weighing the
  catalogue.
- **Model-based background removal** — **CLOSED 2026-09-04, not deferred** (Q22 /
  `docs/decisions/phase-7-decisions.md` D5). Reason: *deferred three times; closed rather than
  carried* — its condition (evidence that photo uploads are real demand) cannot be met before
  launch, and carrying it a fourth time would be pretending otherwise. No code was removed because
  none was ever written; the threshold remover beside it is a shipped §5.7 feature and stays.
  Trigger that reopens it: sublimation photo uploads appearing in real orders.
- **An admin user-management router** — surfaced by Q10, and now the only route back to a
  read-only role (D1 removed `viewer`; re-adding it is an enum line plus a constraint migration,
  and this router is the actual work). Trigger: the shop wanting a read-only or a second
  `production_staff` account without direct SQL. Small, and genuinely not needed until then.
- **An S3 `StorageBackend`** — T9 defines the interface so it drops in. Trigger: outgrowing one box.
- **Multi-currency, and the independent Arabic-Indic/Western numeral preference (§12)** — both have
  a single named insertion point (`lib/format/numerals.ts`) and neither has a requester.
- **A visual stole-panel editor** — T13/T14 give panel geometry numeric forms. Trigger: the shop
  finding the numeric form unusable in practice, which is a thing to observe rather than predict.
- **The sublimation colour-correction calibration** — a physical test print, not code. Trigger: the
  first production sublimation run.
