# Phase 5 — Rich Design Tools

Planning document. **No implementation code is written in this session.**

Scope reference: SPEC §15 "Phase 5 — Rich Design Tools". Supporting sections: §5.7 (design assets —
clip art, customer image upload, curve/arc, **text stroke**, templates), §5.6 (layered stole preview
with the multiply texture overlay), §5.3 (undo/redo as a bounded serialised stack; the Fabric/Zustand
boundary), §5.4 (mm units, print-area enforcement, **minimum text height and minimum vinyl stroke
width**), §5.8 + ADR-001 (curve is Latin-only; the constraints are validator rules, not just UI), §6
(every new object type must render server-side to **glyph outlines** at true size — the pipeline has to
be able to *manufacture* whatever the editor can now draw), §13.1/§13.6 (re-validation of every new
payload shape; magic-byte upload validation), §11 (configurator inventory CRUD for clip art and
templates), §14 (interactive in 3 s on a mid-range Android over 4G; lazy-load Fabric and the clip-art
library; mobile-first), §12 (bilingual, RTL, logical properties), §4 (`printed_area_cost`).

> **Two senses of "outline", disambiguated in SPEC on 2026-08-24 — do not conflate them.**
> **Glyph outlines (§6)** = text converted to vector paths. Mandatory, server-side, on every
> production artefact, whatever the customer chose; already built in Phase 4.
> **Text stroke (§5.7)** = an optional decorative stroke colour and width the customer sets on a text
> object. A Phase-5 feature (**T6**). A design with no stroke still gets glyph outlines; a stroked
> design gets its stroke converted to glyph-outline geometry like everything else.

Governing decision record: **`docs/decisions/ADR-001-arabic-text.md`** — its Phase-5 open item
("confirm with the shop whether customers actually request curved Arabic … this ADR is revisited
**before** Phase 5, not after") was **answered by the product owner on 2026-08-24: curved Arabic is
not demanded.** Latin-only stands as specified, the ADR is not re-opened, and T7 carries no
conditional branch. See Q1.

**The shape of this phase, stated once.** Phases 1–4 built a pipeline that can manufacture exactly one
thing: a flat text object. Phase 5 adds four new kinds of design object (clip art, raster images,
curved text, stroked text) and each one is a **vertical slice through three tiers** — the editor that
creates it, the validator that accepts it (Rule 3), and the renderer that turns it into a cut file or a
transfer (Rule 1). A task that builds the editor half without the other two produces an order the shop
cannot fulfil. That is not hypothetical: it is a live defect today (§1, finding 4). The task order below
is therefore **guard-rails first, then one object type at a time, backend before editor**.

---

## 1. Verification of the previous phase (Phase 4)

SPEC §15 Phase-4 acceptance. Re-run live this session against the working tree at `abb2b48`:
`make lint` **green** (ruff + `ruff format --check` 150 files + eslint), `make test` **407 passed**,
`make build` **green** (`/[locale]/proof/[token]` routed).

### The two acceptance clauses

| §15 Phase-4 acceptance clause | State | Evidence |
|---|---|---|
| An order placed in Phase 3 produces a **downloadable ZIP** whose files **measure correctly** in vector software | **PASS** | `services/production.py` `generate_for_order` → `api/admin/production.py` `production-files.zip`. Measured, not eyeballed: `tests/test_admin_production_api.py:195` re-opens the ZIP and re-parses a member's media box; `tests/test_sublimation.py:119` asserts the media box is print area + bleed; `tests/test_vinyl.py:105`,`:113` assert per-colour separation and containment. T13's live scratch run measured **256.00 × 1606.00 mm** for a 250 × 1600 area at 3 mm bleed (BUILD_STATE T13). |
| …with the **sublimation transfer mirrored** | **PASS** | `services/render/sublimation.py` `sublimation_scene` bakes `x → bleed + width − x` into the path coordinates; `tests/test_sublimation.py:129` asserts mirrored on X **and only** on X; T13 measured it out of the downloaded ZIP. |
| …and **vinyl separated one file per colour** | **PASS** | `services/render/vinyl.py` `render_vinyl_cut_files` + `Scene.subset_by_color`; `tests/test_vinyl.py:105`/`:113`; T13 measured two cut SVGs at `250mm × 1600mm`, each carrying only its own fill. |
| **Production files cannot be generated before proof approval** | **PASS** | Enforced twice: `api/admin/production.py` (409 `production.proof_not_approved`) **and** `services/production.py` `generate_for_order` (re-checked at render time, because approval can be revoked while the job is queued). `tests/test_admin_production_api.py:129`, `:252`, `:262`. |

**Both §15 Phase-4 acceptance clauses pass.** The pipeline is real and the gate holds.

### What does not actually pass

Nine items. The first four are code-level debt that Phase 5 inherits and must clear; 4 is a live defect.

1. **§13.1 harfbuzz bounds recomputation is still not done.** §13.1: *"the validator re-measures the
   shaped text with harfbuzz metrics"*. `services/design_validation.py:84` `_estimate_extent` is a
   character-count heuristic (`_ADVANCE_FACTOR = 0.7`, `_ARABIC_WIDTH_MARGIN = 1.3`) with a comment
   saying the exact metrics *"land with the Phase-4 production pipeline"*. They landed —
   `services/render/shaping.py` has had exact HarfBuzz extents since Phase-4 T5 — but the validator was
   never switched over. Deferred at Phase-3 Q3 **to Phase 4**; Phase 4 did not close it. **→ T2.**
2. **§5.4 minimum text height and minimum vinyl stroke width do not exist.** §5.4: *"Enforce a minimum
   text height and minimum vinyl stroke width … Reject designs below the threshold with a specific
   message."* `grep -rn 'min_text_height\|min_vinyl_stroke' backend frontend` returns **nothing**. This
   was deferred out of Phase 3 (BUILD_STATE "Deviations"), then **adopted as Phase-4 decision Q6**
   (`docs/BUILD_STATE.md:2870-2873`, "Setting-backed `design_validation` rules … on the cart-add and
   checkout paths") — and never built. Worse, `docs/CONVENTIONS.md` §7 now lists *"the §5.4 minimum
   thresholds"* among the `Setting` rows that exist, so the documentation asserts a control that is not
   there. **→ T2** (plus the CONVENTIONS correction).
3. **§4 `printed_area_cost` does not exist.** §4's configured-stole formula names it explicitly.
   `services/pricing.py:182` `_price_design_line` computes `base + method_surcharge + press_pass` and a
   one-off `setup_fee` — no area term. Adopted as Phase-4 decision Q4 (`docs/BUILD_STATE.md:2864`);
   never built. The input is already computed and thrown away: `ScenePath.area_mm2` in
   `services/render/scene.py`. This matters more in Phase 5 than it did in Phase 4, because clip art and
   photographs make inked area vary by an order of magnitude between two designs that price identically
   today. **→ T2, extended by T4 and T10.**
4. **The validator accepts object types the renderer refuses — an order can be taken that cannot be
   manufactured.** Confirmed by probe this session against `nibras_test`: a design carrying
   `{"type": "image", "src": "http://…", "left": 10, "top": 10, "width": 50, "height": 50}` is
   **accepted** by `services/design_validation.py` `validate_design` (there is no object-type
   allowlist; `_estimate_extent` falls back to the client-declared box at line 111, the Arabic and font
   checks skip non-text, and for sublimation no fill check applies) and is then **refused** by
   `services/render/scene.py:378` `_object_paths` with `SceneError("unsupported type …")`. The order is
   quoted, added to cart, checked out and frozen; the failure surfaces at `send_proof`, so the order
   jams at `proof_sent` with nothing the shop can do but cancel. Today the exposure is limited (the
   editor only makes text), but Phase 5's whole job is to add object types — this must be closed
   **before** the first one lands. **→ T1.**
5. **§11's print-method filter on the order queue is not built.** §11: *"filterable by method (so the
   vinyl operator sees only vinyl jobs)"*. `services/admin_orders.py:133` `list_orders` filters by
   `status` and `payment_method`; `components/admin/orders/AdminOrderQueue.tsx:66` exposes those two.
   Print method (`sublimation`/`vinyl`) is not a filter anywhere. Also unbuilt from §11: the
   production-day view and the low-stock alerting UI (the inventory *movement* is built —
   `services/inventory.py`). Not a Phase-4 acceptance clause and not in §15 Phase 5 either; see **Q16**.
6. **The sublimation colour-correction table ships as identity and is uncalibrated.** `§6` requires
   calibration against a physical test print. `services/render/sublimation.py` documents this honestly
   and defaults to identity. Needs a printer, not code — a shop task before launch.
7. **Vinyl length consumption is an estimate, not a measurement** (Phase-4 Q7,
   `services/inventory.py`). A stock count is the cure, not a better formula. Documented.
8. **ADR-001's Safari desktop + Safari iOS shaping gate is still open** — a **Phase-3** acceptance
   clause that has never been closed (no Apple hardware in this environment). It stops being a
   background risk in this phase: §15's Phase-5 acceptance is *"a customer designs a complete stole on
   a phone"*, and on iOS every browser is WebKit. See **Q2**.
9. **Configured-stole lines are not quantity-tiered.** §4: `line_total = apply_quantity_tier(unit_price,
   quantity)`. `services/pricing.py:182` prices `unit_price × quantity + setup_fee`; `PriceTier` rows
   hang off `Product`, and a configured stole has no product row. Correctly parked for Phase 6 (§7
   item 5 needs it for class orders) — recorded here so it is not lost.

**Conclusion.** Phase 4 passes its acceptance. Nothing blocks starting Phase 5. Items 1–3 are decided-
but-unbuilt debt that Phase 5 absorbs in T2; item 4 is a live correctness defect that T1 closes before
any new object type exists; items 6–8 are handed to the shop; 5 and 9 are scope questions (Q16, noted).

---

## 2. Hard Rules this phase touches

All six, and this is the phase where the *canvas* rules get stress-tested — Phase 3 only had to make
one object type behave.

- **Rule 1 — `canvas.toJSON()` is never a print file.** Four new design capabilities must each become a
  server-rendered artefact at true physical size: clip-art paths colour-separated for the cutter, curved
  text shaped and placed along the path **server-side** (never the browser's placement), a customer's
  **text stroke** converted to closed glyph-outline geometry for vinyl, and raster images embedded at
  true mm in the sublimation transfer. **Nothing the editor draws may be shipped as the artefact**, and
  the editor must not be able to draw something the renderer cannot build (T1 makes that an enforced
  invariant, not a convention). A server-side background-processed image is a *source asset* and is
  fine as an input; a browser-composited preview of it is not.
- **Rule 2 — prices recomputed server-side.** `printed_area_cost` lands (T2) and grows as clip art (T4)
  and images (T10) add inked area; every clip-art insert and recolour changes the press-pass count.
  The picker never computes a price — it re-quotes. One formula, in `PricingService`.
- **Rule 3 — never trust the design payload.** The largest surface expansion of the project so far.
  Every new object type gets a validator rule of its own: an image `src` must reference an asset **this
  server issued** (an arbitrary URL in `src` would turn the renderer into an SSRF probe), a clip-art
  object must resolve to a real active `ClipArt` row rather than carrying arbitrary client path data
  (**Q3**), a stroke colour is a vinyl colour and must be in stock and inside the colour cap like any
  fill, an image is sublimation-only (§5.7), and a curved object must be bounds-checked **against its
  path**, not its box. Plus the two long-deferred §5.4 thresholds (T2).
- **Rule 4 — rules come from database rows.** Clip art is a table, not a folder of hardcoded names.
  Templates are rows. Every new threshold is a `Setting`: the DPI floor and warn level, the max upload
  bytes, the min text height, the min vinyl stroke, the max curve, the area rate, the undo depth. No
  clip-art category enum in TypeScript, no `if (name === "graduation-cap")`.
- **Rule 5 — Arabic/RTL is built in.** §15 names one control's copy explicitly: the curve/arc control
  *"renders disabled with a bilingual explanation on any text object containing Arabic"*. The clip-art
  search must search `name_ar` as well as `name_en`. The bottom-sheet toolbar is the first genuinely
  new layout since Phase 1 and must use logical properties only — while the canvas inside it does
  **not** mirror (§12: canvas coordinates do not flip with `dir`, the toolbar around it does; this
  mismatch is the known bug source and mobile is where it will bite).
- **Rule 6 — Fabric owns geometry, Zustand owns configuration.** Undo/redo is the rule's hardest test:
  it must be a bounded stack of **serialised canvas states** owned by the canvas layer (§5.3 caps it at
  30), restored through `loadFromJSON` like the existing resume path — never a store→Fabric effect, and
  never mutation replay. `history.canUndo/canRedo` are already stubbed in
  `lib/store/configurator.ts` as *derived facts pushed one-way*; they stay that. Template loading is the
  same `loadFromJSON` shape. Pinch-zoom writes the **viewport transform**, never object coordinates.

**Not touched:** none.

---

## 3. Task breakdown

Fifteen tasks. Guard-rails first (T1–T2), then one object type at a time as a backend→editor slice
(T3–T10), then the remaining editor features (T11–T14), closing with verification (T15). Each is
~200–400 lines of code + tests + messages.

Dependency graph:
```
T1 (capability parity: validator allowlist ⇄ renderer registry)
T2 (harfbuzz-exact bounds + §5.4 thresholds + printed_area_cost)
T1,T2 ─ T3 (ClipArt model + admin CRUD + SVG sanitise/normalise)
        T3 ─ T4 (clip art: validator rules + scene renderer + area/press passes)
             T4 ─ T5 (public clip-art API + picker UI + insert/recolour/vinyl snap)
        T2 ─ T6 (text stroke: editor + validator + sublimation + vinyl stroke-to-geometry)
        T2 ─ T7 (curved Latin text: editor control + Arabic gating + path-aware bounds)
             T7 ─ T8 (curved text server render: glyphs along the path)
T1 ─ T9 (UploadedAsset + customer image upload API + DPI report)                          [needs Q7]
     T9,T4 ─ T10 (image objects: validator + sublimation scene embedding
                  + the cheap white-background threshold removal)
        T5 ─ T11 (templates: model + admin CRUD + customer load)                          [needs Q9]
T12 (layered stole preview §5.6)   [independent, frontend]                                [needs Q10]
T13 (undo/redo bounded stack)      [independent, frontend]
T5,T6,T7,T10,T12,T13 ─ T14 (mobile touch + bottom-sheet toolbar + §14 perf budget)
T15 (verification + docs + BUILD_STATE) depends on all.
```

### T1 — Design-capability parity: validator allowlist ⇄ renderer registry (backend)
Closes §1 finding 4 before any new object type exists.
- **Files:** `app/core/fabric.py` (a single `SUPPORTED_OBJECT_TYPES` registry — the one place both tiers
  read what the platform can manufacture; type tags for `path`/`group`/`image` added as later tasks
  enable them), `app/services/design_validation.py` (reject an unsupported type with a new
  `design.unsupported_object` code, before any other check), `app/services/render/scene.py` (read the
  same registry instead of its local `is_text` gate, so the two cannot drift),
  `tests/test_design_validation.py`, `tests/test_scene.py`.
- **Spec:** §13.1 (reject with a specific error, never silently correct), §6, Rule 1/3.
- **Depends on:** —
- **Verify:** the probe from §1 finding 4 inverts — an `image` object is rejected at quote/cart/checkout
  with `design.unsupported_object` and never reaches the renderer. A test asserts **registry equality**:
  every type the validator accepts, `build_scene` can build, and vice versa — the guard that makes every
  later task in this phase safe. Existing 407 tests stay green.

### T2 — Harfbuzz-exact bounds, the §5.4 minimum thresholds, and `printed_area_cost` (backend)
Clears §1 findings 1–3 in one pass, because they share an input: exact server-side metrics.
- **Files:** new `app/services/design_metrics.py` (the seam: exact extent + inked area per object,
  wrapping `services/render/shaping.py`, so the validator does not import the render stack directly —
  see **Q5**), `app/services/design_validation.py` (`_estimate_extent` → exact metrics; new
  `design.text_too_small` / `design.vinyl_stroke_too_thin` codes backed by
  `configurator.min_text_height_mm` and `configurator.min_vinyl_stroke_mm` `Setting` rows),
  `app/services/pricing.py` (a `printed_area_cost` component from mm² × `pricing.printed_area_rate`),
  `app/schemas/pricing.py` (component code), `scripts/seed.py` (three `Setting` rows),
  `frontend/messages/{ar,en}.json` (the new error + component labels), `docs/CONVENTIONS.md` (§7's claim
  that the thresholds exist becomes true), `tests/test_design_validation.py`, `tests/test_pricing.py`.
- **Spec:** §13.1 (harfbuzz recomputation), §5.4 (min text height / min vinyl stroke), §4
  (`printed_area_cost`), §5.8-5, Rule 2/3/4.
- **Depends on:** — (independent of T1; sequential because both edit the validator).
- **Verify:** an Arabic string's validated extent equals the HarfBuzz advance, not the +30 % estimate
  (the Phase-3 conservative margin disappears and a design that was falsely rejected now passes); a
  4 mm text object is rejected with `design.text_too_small` on **both** the cart-add and checkout paths;
  a hairline vinyl stroke is rejected with `design.vinyl_stroke_too_thin`; the same design quotes
  higher after the area rate is raised in a `Setting` row, with `printed_area_cost` itemised in the
  breakdown; `test_pricing.py` tier-boundary tests stay green.

### T3 — `ClipArt` model, admin CRUD, SVG sanitisation and normalisation (backend)
- **Files:** `app/models/configurator.py` (`ClipArt` per §3: `name_ar/en`, `svg_path`, `category`,
  `is_active`, plus normalised `view_width_mm`/`view_height_mm` and a content hash), a hand-written
  additive migration, `app/core/svgclipart.py` (**the sanitiser/normaliser**: XML-sniff the upload,
  reject anything carrying `<script>`, `<foreignObject>`, event attributes, external `href`/`image`
  references or entities; flatten transforms and reduce the artwork to a normalised closed-path `d`
  string in a known viewBox — the form both the browser and `svgwrite`/`cairosvg` consume),
  `app/services/admin_configurator.py`, `app/api/admin/configurator.py` (CRUD + upload, mirroring the
  existing font-upload route at line 194), `app/schemas/admin_configurator.py`, `scripts/seed.py`
  (a handful of graduation-appropriate marks), `tests/test_admin_configurator.py`, new
  `tests/test_svgclipart.py`.
- **Spec:** §3 (`ClipArt`), §11 (configurator inventory CRUD), §13.6 (validate by content, not
  extension), §5.7, Rule 4.
- **Depends on:** T1, T2.
- **Verify:** migration `upgrade head` / `downgrade base` clean; an SVG carrying a `<script>` element or
  a remote `<image href>` is rejected with a specific code; a legitimate multi-path mark normalises to
  closed paths with a stable viewBox and re-parses through `fontTools.svgLib.path.parse_path`
  (CONVENTIONS §7); admin CRUD round-trips bilingual names; a new row appears with **no code change**
  (Rule 4).

### T4 — Clip art through the validator and the production scene (backend)
The manufacturing half — written **before** the editor can insert one.
- **Files:** `app/core/fabric.py` (enable the clip-art type in the T1 registry),
  `app/services/design_validation.py` (a clip-art object must resolve to an active `ClipArt` row —
  **Q3**; its fill participates in the vinyl colour set, stock check and colour cap; path-aware bounds),
  `app/services/design_metrics.py` (inked area of a path, feeding T2's `printed_area_cost`),
  `app/services/render/scene.py` (reconstruct clip art at true mm: resolve the row's normalised path,
  apply `left/top/scale/angle` exactly as text objects are placed, emit as a `ScenePath` so
  `subset_by_color` separates it per colour for free), `tests/test_design_validation.py`,
  `tests/test_scene.py`, `tests/test_vinyl.py`, `tests/test_sublimation.py`.
- **Spec:** §6 (both output families), §5.7, §13.1, Rule 1/3.
- **Depends on:** T3.
- **Verify:** by re-parsing the emitted vector (never by eye): a design with one text object and one
  clip-art mark in two colours emits **two** cut SVGs, each containing the right subset of paths at the
  expected mm coordinates; the mark's extents in the artefact match its placed size to <0.05 mm; the
  sublimation transfer mirrors the mark with the text; a clip-art object naming a deactivated row is
  rejected; the artefact still contains zero `<text>` elements.

### T5 — Public clip-art API + searchable picker + insert / recolour / vinyl snapping (backend + frontend)
- **Files:** `app/api/configurator.py` + `app/services/configurator.py` + `app/schemas/configurator.py`
  (`GET /configurator/clip-art` — bilingual search across `name_ar`/`name_en`, category filter,
  pagination, active-only), `frontend/lib/api/configurator.ts` + `lib/api/queries.ts` (Zod mirror +
  query), `frontend/components/configurator/ClipArtPicker.tsx` (**lazy-loaded**, §14),
  `frontend/lib/canvas/controller.ts` + `components/configurator/StoleCanvas.tsx` (`addClipArt` /
  `recolourActive` on the imperative controller — Rule 6), `frontend/messages/{ar,en}.json`,
  `tests/test_configurator_api.py`.
- **Spec:** §5.7 (searchable library, recolourable, **snapping to the vinyl palette when vinyl is
  active**), §5.1, §12, §14 (lazy-load the clip-art library), Rule 4/5/6.
- **Depends on:** T4.
- **Verify:** searching an Arabic term finds a mark whose `name_ar` matches; inserting a mark puts it in
  the print area in mm and it snaps back at the edge like any object; with vinyl active the recolour
  control offers **only** in-stock `VinylColor` swatches and the used-colour counter and the live quote
  both move; with sublimation active the hex picker applies; the picker chunk is not in the initial
  `/configure` bundle (`make build` output).

### T6 — Text stroke: editor, validator, and both output families (backend + frontend)
The optional §5.7 decorative stroke — **not** §6 glyph outlining, which Phase 4 already applies to every
artefact whether or not a customer ever touches this control.
- **Files:** `app/services/render/scene.py` (stop refusing `stroke` at line 388; for sublimation emit
  the stroked geometry, for vinyl **convert the stroke into closed glyph-outline paths** so the cutter
  gets geometry, not a stroke attribute — **Q6**), `app/services/design_validation.py` (a stroke colour
  is a vinyl colour: stock, cap and the T2 `min_vinyl_stroke_mm` threshold apply),
  `app/services/design_metrics.py` (stroke area), `frontend/components/configurator/TextTool.tsx` +
  `lib/canvas/controller.ts` (stroke colour + width controls), `frontend/messages/{ar,en}.json`,
  `tests/test_scene.py`, `tests/test_vinyl.py`, `tests/test_design_validation.py`.
- **Spec:** §5.7 (text stroke), §6 (closed vector contours — "a cutter cannot interpret text objects"),
  §5.4 (thin vinyl cannot be weeded), §13.1.
- **Depends on:** T2.
- **Verify:** a stroked letter in two colours produces **two** cut layers whose paths are closed and
  re-parse to the expected extents; the stroke layer's narrowest dimension is above the threshold or the
  design is rejected with `design.vinyl_stroke_too_thin`; the sublimation transfer shows the stroke
  mirrored with its glyph; the press-pass count and the quote both rise by one colour; an **unstroked**
  design renders byte-identically to the Phase-4 baseline.

### T7 — Curved/arc text, Latin only: editor control, Arabic gating, path-aware bounds (frontend + backend)
Curved Arabic is **not** in scope and needs no flag: the product owner confirmed on 2026-08-24 that it
is not demanded (Q1), so ADR-001 stands unchanged and the existing `design.arabic_curved` rejection is
the whole story.
- **Files:** `frontend/components/configurator/TextTool.tsx` (a curve slider that writes a generated arc
  `path` onto the Textbox through the controller; **disabled with a bilingual explanation whenever the
  content contains Arabic**, via the shared `lib/arabic.ts isArabic` — never an inline regex, §5.8-7),
  `frontend/lib/canvas/curve.ts` (curvature → arc path in mm), `lib/canvas/controller.ts`,
  `app/services/design_validation.py` (bounds computed **along the path**, not from the box; the
  existing `design.arabic_curved` rejection stays exactly as it is),
  `app/services/design_metrics.py`, `frontend/messages/{ar,en}.json`, `tests/test_design_validation.py`.
- **Spec:** §5.7, §5.8 item 4, §15 Phase-5 acceptance (the bilingual disabled explanation is named
  explicitly), ADR-001, §13.1.
- **Depends on:** T2.
- **Verify:** the curve control is live on a Latin textbox and disabled with an Arabic **and** English
  explanation the moment an Arabic character is typed into it (the §15 acceptance clause, checked in
  both locales); a curved Latin object that arcs past the platen edge is rejected
  `design.object_out_of_bounds` where the flat-box check would have passed it; forcing `path` onto an
  Arabic object still returns `design.arabic_curved`.

### T8 — Curved text in the production render: glyphs along the path (backend)
- **Files:** `app/services/render/shaping.py` (place shaped glyph outlines along an arc — advance-based
  arc-length parameterisation, per-glyph rotation), `app/services/render/scene.py` (route a text object
  carrying a `path` through it), `tests/test_shaping.py`, `tests/test_scene.py`,
  `tests/test_sublimation.py`.
- **Spec:** §6 (the server render is the authority; text is outlined before it reaches any file), §5.5,
  Rule 1.
- **Depends on:** T7.
- **Verify:** a curved Latin string's glyph outlines lie on the arc within a stated tolerance and in the
  correct order, measured by re-parsing the emitted path data; the artefact contains no `<text>` and no
  `textPath`; a straight object renders byte-identically to before (no regression on the 407 baseline);
  the curved design's proof PDF and cut file agree.

### T9 — `UploadedAsset` + customer image upload with a DPI report (backend)
- **Files:** new `app/models/asset.py` (`UploadedAsset` per §3: `user_id`, `original_filename`,
  `stored_url`, `mime`, `size_bytes`, `preflight_result` JSONB, `virus_scan_status`), migration,
  `app/services/assets.py` (magic-byte sniff via the existing `app/core/imagetype.py`, a
  `configurator.max_image_bytes` `Setting` cap, intrinsic pixel dimensions, and the **DPI report** at a
  given placed size — 150 floor / 300 warn as `Setting` rows, §5.7), `app/api/designs.py` or a new
  `app/api/assets.py` (upload + owner-scoped read, rate-limited per §13.4),
  `app/schemas/design.py`, `tests/test_assets.py`.
- **Spec:** §5.7 (150 DPI minimum, warn below 300), §3 (`UploadedAsset`), §13.3/§13.4/§13.6, Rule 4.
- **Depends on:** T1; **Q7**, **Q11**.
- **Verify:** a PNG renamed `.pdf` is accepted on its magic bytes and a text file renamed `.png` is
  rejected; an oversized upload is refused by the `Setting` cap; the DPI report returns *fail* below
  150 and *warn* between 150 and 300 at the placed size; the asset is readable only by its owner;
  `virus_scan_status` is recorded as pending (ClamAV is Phase 7, §9).

### T10 — Image objects: validator rules, sublimation scene embedding, threshold background removal (backend + frontend)
- **Files:** `app/core/fabric.py` (enable the image type in the T1 registry),
  `app/services/design_validation.py` (**sublimation only** per §5.7 — reject on a vinyl design with
  `design.image_not_allowed_for_vinyl`; the `src` must resolve to an `UploadedAsset` **this server
  issued**, never an arbitrary URL; re-check the DPI floor at the *placed* size, since the customer can
  scale the object up after upload), `app/services/design_metrics.py` (placed area),
  `app/services/render/scene.py` (embed the raster at true mm, read through the `StorageBackend`),
  `app/services/assets.py` (**the cheap background removal, ~20 lines**: a Pillow white-background
  threshold to alpha, behind a `configurator.background_removal` `Setting` flag — this covers the logos
  and marks customers actually upload to stoles; model-based removal is Phase 7, Q8),
  `frontend/components/configurator/ImageTool.tsx` + `lib/canvas/controller.ts` + messages,
  `tests/test_design_validation.py`, `tests/test_scene.py`, `tests/test_sublimation.py`,
  `tests/test_assets.py`.
- **Spec:** §5.7, §6, §13.1, Rule 1/3/4.
- **Depends on:** T9, T4.
- **Verify:** an image object on a **vinyl** design is rejected with its own code; an `src` pointing at
  `http://169.254.169.254/…` or at another customer's asset is rejected (the SSRF/IDOR case from §1
  finding 4, now closed by rule rather than by accident); scaling a 150-DPI image to twice its placed
  size is rejected at re-validation; the sublimation transfer carries the raster mirrored at true mm and
  the proof shows it. Threshold removal: a logo on a white field returns a new asset with alpha, the
  original is retained, and a photograph with a busy background is left visibly unimproved — which is
  the honest limit of the cheap method and the trigger for revisiting Q8, not a defect to paper over.

### T11 — Templates: model, admin CRUD, and customer load (backend + frontend)
- **Files:** new `app/models/template.py` (`DesignTemplate` — **Q9**; `name_ar/en`, `stole_base_id`,
  `method`, `canvas_json`, `thumbnail_url`, `category`, `sort_order`, `is_active`), migration,
  `app/services/admin_configurator.py` + `app/api/admin/configurator.py` (CRUD, §11),
  `app/api/configurator.py` (public list), `app/services/design.py` (create a `Design` **from** a
  template — server-side copy, re-validated on save like any design),
  `frontend/components/configurator/TemplatePicker.tsx` (load into the canvas via `loadFromJSON`, the
  same shape as the existing resume path — Rule 6), `frontend/lib/api/*`, messages, `scripts/seed.py`
  (two or three demo templates), `tests/test_admin_configurator.py`, `tests/test_designs.py`.
- **Spec:** §5.7 (templates), §11 (configurator inventory CRUD includes templates), §13.1, Rule 3/4/6.
- **Depends on:** T5; **Q9**.
- **Verify:** an admin creates a template from an existing design; a customer loads it, edits the text
  and saves — producing a **new** `Design` row, leaving the template untouched; a template whose stole
  has since been deactivated is not offered; loading a template does not bypass validation (a template
  carrying an out-of-bounds object is rejected on save, not silently corrected).

### T12 — Layered stole preview with the multiply texture overlay (frontend)
- **Files:** `frontend/components/configurator/StoleCanvas.tsx` (replace the flat backdrop `Rect` with
  the §5.6 three-layer composite: an SVG silhouette whose `fill` is bound to `stole_base.hex`, a fixed
  PNG shadow/fold overlay composited with `globalCompositeOperation = 'multiply'`, and the design on
  top with a subtle opacity treatment — all `excludeFromExport`, so nothing about the preview can reach
  `canvas.toJSON()` or the artefacts, Rule 1), `frontend/public/stole/` (silhouette + overlay assets,
  **Q10**), `frontend/components/configurator/ConfiguratorCanvas.tsx`.
- **Spec:** §5.6 ("Do not render a flat SVG fill — it looks synthetic and undersells the product"; one
  overlay asset serves every stole colour), Rule 1/6.
- **Depends on:** — ; **Q10**.
- **Verify:** the same overlay renders correctly over a light and a dark stole; `canvas.toJSON()`
  contains **only** design objects (the existing resume/save round-trip is unchanged, which is the
  regression that matters); no measurable frame-rate cost while dragging on a throttled mobile profile.

### T13 — Undo / redo: a bounded serialised stack (frontend)
- **Files:** new `frontend/lib/canvas/history.ts` (a **bounded stack of serialised canvas states**,
  cap 30 per §5.3 — not mutation replay; suppress capture while restoring, coalesce the 300 ms sync
  window), `frontend/components/configurator/StoleCanvas.tsx` (capture on the same events that drive
  the sync; restore via `loadFromJSON`, then re-seat the scaffold exactly as the resume path does),
  `frontend/lib/canvas/controller.ts` (`undo`/`redo`), `frontend/lib/store/configurator.ts` (the
  already-stubbed `history.canUndo/canRedo` become real derived facts, pushed one-way),
  `frontend/components/configurator/` toolbar buttons + keyboard shortcuts, messages.
- **Spec:** §5.3 (bounded at 30, serialised states, not replay), Rule 6.
- **Depends on:** —
- **Verify:** 35 edits then repeated undo stops at 30 and never throws; undo after a text edit, a move,
  a delete and a clip-art insert each restore correctly; redo is invalidated by a new edit; the restored
  canvas re-syncs `usedColors` and re-quotes; a stole change clears the history (the canvas remounts);
  no store→Fabric effect is introduced (the Rule-6 review point).

### T14 — Mobile: touch handling, bottom-sheet toolbar, and the §14 budget (frontend)
- **Files:** `frontend/components/configurator/StoleCanvas.tsx` (pinch-zoom and pan written to the
  **viewport transform** only, touch drag/scale on objects, larger hit targets),
  `frontend/components/configurator/ToolPanel.tsx` (**one** control set rendered as a side column ≥ md
  and a bottom sheet below it — **Q12**, so there is no second copy of every control to keep in sync),
  `ConfiguratorView.tsx` restructure, `tailwind.config.ts` if needed, messages, and the §14 loading
  work (lazy chunks for Fabric, the clip-art picker and the template picker; a documented bundle budget
  for `/configure`).
- **Spec:** §14 (mobile-first; interactive in 3 s on a mid-range Android over 4G; bottom sheet rather
  than a desktop side panel; lazy-load Fabric and the clip-art library), §12 (**the toolbar mirrors
  under RTL, the canvas does not** — the known bug source, and mobile is where it bites), §5.3.
- **Depends on:** T5, T6, T7, T10, T12, T13; **Q13**, **Q14**.
- **Verify:** the §15 acceptance walkthrough, driven **entirely by touch** at a phone viewport in both
  `/ar` and `/en`: pick a stole, insert clip art, add rotated Arabic text, price it, save it, add it to
  the cart. Pinch-zoom changes no object coordinate (assert `canvas.toJSON()` is unchanged across a
  zoom). The `/configure` route meets the documented bundle budget in `make build`, and a
  mobile-throttled Lighthouse run stands in for the 3 s device claim (**Q14**), with the real-device
  check handed to the shop.

### T15 — Phase-5 verification + docs + BUILD_STATE
- **Files:** append Phase 5 to `docs/BUILD_STATE.md`; extend `docs/ARCHITECTURE.md` (the four new object
  types end-to-end; the capability-registry invariant from T1); add `docs/CONVENTIONS.md` §8 "Rich design
  tools — realised patterns"; close ADR-001's curved-Arabic open item in
  `docs/decisions/ADR-001-arabic-text.md` (answered: not demanded — Q1); `.env.example` / `SETUP.md`
  for any new key. **No feature code.**
- **Spec:** §15 Phase-5 acceptance, §16.
- **Depends on:** all.
- **Verify — live §15 Phase-5 acceptance** on `nibras_scratch` (`make scratch-reset`, mutations through
  `make dev-api-scratch`, renders through `make dev-worker-scratch` — CONVENTIONS §7): a complete stole
  designed **on a phone-sized touch viewport with no desktop assistance**, using clip art and rotated
  Arabic text, ordered, proof-approved, and **manufactured** — because the artefacts are the real proof
  that Phase 5 did not outrun its pipeline. The curve control available on Latin text and disabled with
  a bilingual explanation on Arabic. `make test` + `make lint` + `make build` green.

---

## 4. Open ambiguities (questions + recommended answers)

Recommended answer first. Q7 before T9, Q9 before T11, Q10 before T12. The rest are scope confirmations
at their task.

> **Q1, Q8 and Q15 RESOLVED by the product owner, 2026-08-24.** Net effect: **curved Arabic is not
> demanded**, so ADR-001 is not re-opened and T7 is Latin-only with no conditional branch [Q1];
> **model-based background removal is deferred to Phase 7** and T10 ships a plain white-background
> threshold removal instead — the ML task is gone, so the phase is **fifteen tasks, not sixteen** [Q8];
> and SPEC's two senses of "outline" were **disambiguated in the spec itself** — §6 now reads "glyph
> outlines (text converted to vector paths)", §5.7 reads "text stroke" — which settles what T6 builds
> [Q15]. The questions stand below as the rationale of record.

**Q1 — ADR-001's standing open item: has the shop confirmed genuine customer demand for curved
*Arabic* text?** §15 Phase 5 and ADR-001 both say this is revisited **before** this phase if the answer
is yes. **RESOLVED — no. Curved Arabic is not demanded** (product owner, 2026-08-24), so the spec's
Latin-only curve ships as written, ADR-001 stands unchanged, and T7 carries no flag or fallback path.
Rotation of a flat textbox covers the real stole layouts; had the answer been yes, curved Arabic would
have been its own phase-sized piece of work (editor escalation to `HarfbuzzShaper` plus a bespoke
shaped-run-along-path implementation on both tiers), not a T7 option.

**Q2 — the Safari desktop + iOS shaping gate is still unverified. Does Phase 5 proceed?**
*Recommended:* **yes, proceed** — but note that this phase changes the stakes: §15's acceptance is
designing on a phone, and on iOS every browser engine is WebKit. If any Apple hardware becomes available
during the phase, run `spike/arabic-canvas.html` plus the shipped `/configure` editor during **T14**,
where mobile is already the subject. Otherwise it stays exactly what it is today: a pre-launch gate held
by the shop, with `HarfbuzzShaper` ready at the `TextShaper` seam.

**Q3 — does a clip-art object carry the artwork, or a reference to it?** *Recommended:* **a reference**
— the canvas object stores `clipArtId` plus placement and fill, and the **server re-resolves the path
data from the `ClipArt` row** at validation and at render. The customer therefore cannot inject
arbitrary geometry into a design (Rule 3), the artwork cannot drift from the library, and the sanitiser
runs once at admin-upload time rather than on every quote. Cost: a design referencing a deleted row
cannot be rendered — so clip art is **deactivated, never hard-deleted** (the same rule the stole and
vinyl CRUD already follow).

**Q4 — is a clip-art mark one colour or many?** *Recommended:* **multi-path artwork, one fill per
placed instance** (recolourable as a unit). This keeps the §5.1 press-pass model honest — distinct fills
on the canvas = distinct cuts — and matches §5.7's "recolourable, snapping to the vinyl palette".
Multi-colour marks would need per-path colour slots and a colour-count rule of their own; defer until
the shop asks.

**Q5 — may the validator depend on the render stack?** The exact metrics §13.1 demands live in
`services/render/shaping.py`, which needs the font binaries on disk. *Recommended:* **yes, through a
thin `services/design_metrics.py` seam** rather than importing the renderer into the validator directly.
One module owns "how big is this object, exactly", both tiers call it, and the API keeps working if the
font directory is misconfigured only in the sense that it fails **loudly** — which is correct: a server
that cannot measure text must not accept designs.

**Q6 — for vinyl, what is a stroked letter?** *Recommended:* **two cut layers** — the fill colour and
the stroke colour, each its own SVG, each subject to the stock check, the colour cap and the T2 minimum
stroke width. A stroke attribute in a cut file is meaningless to a cutter, so the stroke is converted to
closed glyph-outline paths at render (§6). For sublimation a stroke is simply paint.

**Q7 — image DPI: is 150 a block or a warning?** §5.7 says "Enforce minimum 150 DPI at placed size; warn
below 300", while §9 says preflight results are warnings — but §9 governs *upload products*, not the
configurator. *Recommended:* **block below 150, warn between 150 and 300**, both thresholds as `Setting`
rows. A photograph printed below 150 DPI on a stole is a reprint, and the §5.4 principle ("it must be
impossible to submit") applies to manufacturing limits. Re-checked at the **placed** size, so scaling up
after upload re-triggers it.

**Q8 — which background-removal implementation?** **RESOLVED — model-based removal is deferred to
Phase 7** (product owner, 2026-08-24), and the reasoning is worth recording because it is not the one
I offered. I framed this as a deployment-weight question (a ~180 MB u2net model and `onnxruntime` on a
container-less VPS); the owner's point is that the weight is manageable and **the real problem is
unvalidated demand**. Background removal is only useful for sublimation **photo** uploads, and whether
customers put photographs on stoles at all is the least certain assumption in the product. Building an
ML dependency into the deployment to serve a feature nobody has asked for yet is exactly the thing to
defer — and Phase 7 is the right place, once upload volume has said whether photos are real.
**What Phase 5 ships instead:** a plain **white-background threshold removal** — roughly twenty lines
of Pillow, no new dependency — folded into **T10**. That covers logos and clip-art-like marks, which
is what customers actually upload to a stole, and it gets most of the value for none of the commitment.
Its limits are the signal: if customers start uploading photographs the threshold cannot handle, that
is the evidence that justifies the model, and Phase 7 adds it then.

**Q9 — where do templates live?** §3 lists no template table. *Recommended:* **a new
`DesignTemplate` table** (recorded as a deviation from §3, like `Payment` and `OrderNumberCounter`
before it). Templates are bilingual, categorised, sortable catalogue content owned by the shop;
flagging `Design` rows would put shop content in the customer-designs table and force `user_id`
nullability and share-token semantics to mean two different things.

**Q10 — where do the §5.6 preview assets come from?** The stole silhouette SVG and the fabric
shadow/fold PNG are artwork nobody has produced, and §5.6 is explicit that a flat fill "undersells the
product". *Recommended:* **ship a plain silhouette plus a subtle procedurally-generated fold overlay as
placeholders**, structured so replacing the two files is the entire change, and flag real artwork as a
shop deliverable before launch. Building the compositing against placeholders is correct; pretending the
placeholders are the product is not.

**Q11 — does the configurator image upload use `UploadedAsset` (§3) now?** *Recommended:* **yes** — §3
names the model and Phase 7 only adds preflight and ClamAV on top of it. `preflight_result` holds the
DPI report from T9; `virus_scan_status` stays `pending` until Phase 7 wires the scanner. One asset
table, not two.

**Q12 — bottom sheet: one responsive component set or a separate mobile tree?** *Recommended:* **one
set** — a `ToolPanel` shell that renders as a side column at ≥ md and a bottom sheet below it. Two trees
means every future control is written twice and drifts once.

**Q13 — what does undo cover?** *Recommended:* **canvas state only** (objects, geometry, text, colour),
capped at 30 per §5.3. Stole and method changes are configuration, they remount the canvas, and they
clear the history — undoing "I switched to vinyl" through a canvas snapshot would resurrect objects in
colours the current method forbids.

**Q14 — how is §14's "interactive within 3 seconds on a mid-range Android over 4G" verified here?**
*Recommended:* a **documented bundle budget** for the `/configure` route plus a mobile-throttled
Lighthouse run as the machine-checkable proxy, with the real-device measurement handed to the shop
alongside the Safari/iOS gate. There is no device lab in this environment and a claim measured on a
desktop over localhost would be worth nothing.

**Q15 — does §15's "outlines" mean text stroke, or converting text to paths?** **RESOLVED — the
ambiguity was in SPEC, and SPEC was fixed** (2026-08-24) rather than answered around. §6 now reads
**"glyph outlines (text converted to vector paths)"** — a mandatory production property of every
artefact — and §5.7 and the §15 Phase-5 scope line now read **"text stroke"** — an optional decorative
property the customer controls. `docs/ARCHITECTURE.md`, `docs/phases/phase-3.md` and
`docs/phases/phase-4.md` were updated to match. **T6 builds the text stroke**; glyph outlining already
exists from Phase 4 and is untouched by it.

**Q16 — do §11's remaining admin gaps ride along in Phase 5?** The order queue's **print-method** filter
("so the vinyl operator sees only vinyl jobs"), the production-day view, and low-stock alerting are §11
requirements assigned to no phase in §15. *Recommended:* **the method filter, yes** — it is roughly 60
lines across `services/admin_orders.py` and `AdminOrderQueue.tsx`, and Phase 5 is the phase that makes
method mix real. Fold it into T15's verification pass rather than giving it a task. **Production-day
view and low-stock alerting: defer to Phase 7** with the rest of the admin reporting.

---

## 5. Deferred out of Phase 5 (do not build now)
- **Bulk personalisation** (Phase 6, §7) — master designs with personalised fields, CSV/XLSX import,
  N-design generation, `PersonalizationSet`, quantity tiers on configured lines (§1 finding 9), the
  `personalization_fee` pricing component, the nested `order/NB-…/{index}_{name}/` production output,
  the shareable class name-entry link. Clip art and images become *personalisable* in Phase 6, not here.
- **Upload orders, preflight and hardening** (Phase 7, §9/§14) — `type = upload` products, the
  `PreflightService`, **ClamAV** (T9 records `virus_scan_status` and leaves it pending), signed and
  expiring asset URLs, the reporting dashboard including abandoned configurator sessions, Sentry, the
  remaining deploy set (`Caddyfile`, `nibras-api`/`nibras-web` units, `backup_db.sh`), the load check.
- **Curved Arabic text** — Latin-only per §5.8 item 4 and ADR-001. **Settled, not pending:** the product
  owner confirmed on 2026-08-24 that curved Arabic is not demanded, so there is no branch to keep open
  and no ADR revisit.
- **Model-based background removal** (Phase 7, Q8) — deferred because sublimation photo upload is
  unvalidated demand, not because of deployment weight. T10's twenty-line white-background threshold
  removal covers the logos and marks customers actually upload; the model follows only if photo uploads
  prove real.
- **Multi-colour clip art** (Q4), **proof revision history** (Phase-4 Q3), **the Bruno/Postman
  collection** (Phase-4 Q11), and **`font_licensing_surcharge` / `rush_fee`** (§4, both usually zero and
  neither requested).
- **Calibrating the sublimation colour table** and **closing the Safari/iOS shaping gate** — both need
  physical hardware and remain with the shop.
