# Architecture — Nibras Al-Ilm

For whoever maintains this next. This documents the parts of the system whose design is not obvious
from the code alone — chiefly the **stole configurator** (the Fabric/Zustand boundary and the two-tier
Arabic model) and the **production pipeline** (SPEC §16). It describes **what exists today**, which
as of Phase 7 is the whole system: all seven phases are built and §16's checklist is complete. The
full requirements are
`docs/SPEC.md`; the decision record for Arabic is `docs/decisions/ADR-001-arabic-text.md`; conventions a
change must follow are `docs/CONVENTIONS.md`; current build state is `docs/BUILD_STATE.md`.

## Stack (one line)
Next.js App Router + React 19 + TypeScript strict + Tailwind + next-intl + TanStack Query + Zustand +
Fabric.js 6.9.1 on the frontend; FastAPI + SQLAlchemy 2.0 async + Pydantic v2 + PostgreSQL + Redis + RQ
on the backend, with the production renderer in Python too (`uharfbuzz` shaping, `fontTools`
outlines, `svgwrite` scenes, `cairosvg` for vector PDF, ReportLab for the paginated documents). No
Docker. Money is always integer minor units (dirham = 1/1000 LYD).

## The configurator (Phase 3)

A customer picks a stole, a print method, colours, and text, sees a live price, and saves the design or
adds it to the cart. The subtle parts:

### Two-tier Arabic (ADR-001)
HTML canvas does not shape or reorder Arabic. The decision (settled — do not reopen) is **two tiers**:
- **Editor tier (this phase):** `fabric.Textbox` with `direction: 'rtl'`, using the *browser's* native
  shaper. Joining / ligatures / RTL word order are correct **only** while the text stays inside Fabric's
  single-`fillText` fast path — which requires uniform styling (no per-char `styles`), `charSpacing = 0`,
  no justify, and no path. Those §5.8 constraints are mandatory and enforced three times over: in the
  TextTool UI, on the canvas (`StoleCanvas` forces them on Arabic content), and in the server validator.
- **Production tier (Phase 4, built):** server-side HarfBuzz shaping → glyph outlines → PDF/SVG.
  This is the authority for anything printed (§6) — see *The production pipeline* below. The proof-PDF
  approval gate reconciles any divergence between browser and server shaping before material is
  consumed.
- **The seam:** `frontend/lib/shaper/` defines a `TextShaper` interface with `NativeShaper` the only
  implementation. If Safari/iOS shaping fails the cross-browser gate (ADR-001 open item), a
  `HarfbuzzShaper` drops in here without touching the rest of the configurator.
- **Fonts** are pinned + shipped, never CDN-loaded: the four `.woff2` binaries in
  `frontend/public/fonts/` are the same bytes the server shapes from (`RENDER_FONTS_DIR`); their sha256
  is recorded on each seeded `DesignFont` row and re-verified at render time. `frontend/lib/arabic.ts` `isArabic` is the exact twin of
  `backend/app/core/arabic.py` (one detection utility for both tiers).

### The Fabric / Zustand boundary (Hard Rule 6)
This is the single most common failure mode in a canvas editor, so the boundary is strict:
- **Fabric owns geometry.** Object position/scale/rotation/text live in the Fabric canvas
  (`components/configurator/StoleCanvas.tsx`), nowhere else. The design is persisted by calling
  `canvas.toJSON()`.
- **Zustand owns session configuration** (`lib/store/configurator.ts`): the selected stole/method,
  active colour, `usedColors` (derived), the latest quote, the serialized-snapshot + a `designRevision`
  tick, `designId`, `isDirty`. It holds **no server data** (that is TanStack Query) and **no Fabric
  reference**.
- **Sync is one-way, canvas → store, debounced 300 ms.** Fabric events (`object:*`, `text:changed`,
  `selection:*`) update the store; nothing reactive writes Fabric properties back. There is deliberately
  **no `useEffect` that sets Fabric props from store state** — that creates render loops.
- **The toolbar edits Fabric imperatively.** `lib/canvas/controller.ts` defines a `CanvasController`
  (add/update/delete text, thumbnail); `StoleCanvas` registers it into a context ref
  (`CanvasControllerContext`); the TextTool/DesignActions call it from **event handlers**. A stole change
  **remounts** the canvas via a React `key` rather than syncing state into it.
- **Coordinate space:** 1 canvas unit = 1 mm, and the **print area is the origin `[0,w]×[0,h]`** — the
  exact box the server validator checks — so `toJSON()` coordinates are print-area-relative. Display
  scale + padding are a viewport transform only (`setViewportTransform`), never applied to object
  coordinates. Out-of-bounds objects snap back (`lib/canvas/bounds.ts`; Arabic width via the shaper).

### Pricing (Hard Rule 2)
The frontend holds **no** pricing formula. `POST /pricing/quote` is the only source; the configurator
re-fetches it on every design change (keyed on `designRevision`) and displays the itemised breakdown.
A configured stole prices as `base + method_surcharge + press_pass + printed_area_cost` (one press
pass per distinct vinyl colour; the area term added in Phase-5 T2 from the *rendered* ink area, which
is what makes a photograph cost more than a word), every term a `Setting` row (Hard Rule 4). At the
cart boundary and at checkout the price is recomputed from scratch server-side.

### Data flow: design → cart (Hard Rule 3)
1. The canvas produces `canvas.toJSON()` → the store's snapshot.
2. **Save** (`POST /designs`, CSRF): the server-side T5 validator re-checks the design (stole active,
   method allowed, §5.8 constraints, bounds recomputed from the payload — client widths are never
   trusted) before the row is written. Autosave (`PUT`) is not re-validated (a draft may be mid-edit).
3. **Resume** (`GET /designs/{id}`, owner-scoped) restores the design into a fresh canvas.
4. **Add to cart** (`POST /cart/items {design_id}`) re-validates **and** re-prices the design
   server-side — the authoritative Rule-3 gate. Checkout re-prices again.

The `Design` is a first-class row (not a blob in a cart item), which is what enables save / resume /
shareable-link / reorder. Thumbnails are stored as a URL, never base64 (§13.3).

## The production pipeline (Phase 4)

Where the platform stops being a mockup generator and becomes a shop tool. An approved order turns
into the files a press operator actually uses. The subtle parts:

### Rule 1, concretely: what is and is not the print file
`canvas.toJSON()` is **never** an output artefact. The pipeline is one direction only:

```
OrderItem.design_json          (frozen at checkout: canvas_json + stole + method + print area)
  → build_scene()              (services/render/scene.py) — shape, outline, place at true mm
  → Scene                      paths only; every glyph is already a closed outline
  → sublimation | vinyl        (mirrored PDF) | (one cut SVG per colour + weeding guide)
  → proof + job sheet          both methods, bilingual
  → ProductionFile rows        bytes in StorageBackend, URL in the DB (§13.3)
  → ZIP                        GET /admin/orders/{n}/production-files.zip
```

The input is the **frozen snapshot**, never the live `Design` row (Rule 3). A customer editing their
design after checkout cannot change what gets manufactured, and re-rendering an old order a year
later reproduces the same files. `print_area_width_mm`/`height_mm` are frozen into the snapshot too
— the stole's dimensions are part of the contract, not looked up at render time.

### Everything is outlined before it reaches a file
This is the Phase-4 half of ADR-001's two-tier model. `services/render/` shapes text with
**`uharfbuzz`** (the same HarfBuzz the browser tier only approximates) and converts each shaped glyph
to a closed path with **`fontTools`**. By the time a scene exists there is no text left — which is
why no output artefact contains a live text object or an embedded font, and why a cutter can consume
the SVG directly (it cannot interpret text). The suite asserts this by re-parsing every emitted
artefact rather than trusting the renderer.

The fonts the server shapes from are the **byte-identical twins** of the ones the browser loads,
and the row's `sha256` is what proves it: the resolver verifies every candidate binary against
`DesignFont.file_sha256` before shaping with it. A silently swapped font is the failure mode this
prevents. **Storage is where a font lives** (phase-7 T12 / D23); the two local directories are
caches it is read through — `RENDER_FONTS_DIR` holds the shipped four (pre-warmed at build time,
byte-identical to `frontend/public/fonts/`) and `RENDER_FONT_CACHE_DIR` holds anything fetched back,
content-addressed as `<sha256>.font`. A family the shop uploads through the admin API has no bundle
copy and resolves from storage by `DesignFont.storage_key`, which is why the key is on the row: a
public URL cannot be reversed into an object.

### The proof gate is a state machine, not a checkbox
§8: "no production files are generated and no material is consumed until the customer has explicitly
approved a rendered proof." Three properties make that real:

- **Only the customer can open it.** `proof_approved_at` is set *exclusively* by
  `POST /proof/{token}/approve`. Staff have no transition to it —
  `admin_orders._CONFIGURED_TRANSITIONS` omits `proof_approved` entirely, the same way
  `payment_confirmed` is reachable only by verifying a payment. Staff clicking past the customer
  would make the gate a formality.
- **The token is the whole credential.** No session, no CSRF, no account (§8 "requiring no login").
  Unknown, superseded and cleared tokens all answer one flat 404 — a distinct "expired" reply would
  turn the endpoint into an oracle for guessing tokens — and the routes are IP rate-limited.
- **It is enforced twice.** The endpoint returns 409 immediately so staff get a specific error, and
  `services/production.generate_for_order` checks again, because approval can be revoked while a job
  is still sitting on the queue. The boundary check is a courtesy; the service check is the guarantee.

The proof render itself is deliberately **not** behind the gate — it is the gate's *input*. Gating it
would deadlock the pipeline: no proof → no approval → no proof.

### What lives in `Setting` rows, and why (Rule 4)
Anything a shop would need to change without a deploy: the sublimation **bleed**, the vinyl
**mirroring** flag and registration-mark size, the **colour-correction table**, the §5.4 minimum text
height / vinyl stroke thresholds (`configurator.min_text_height_mm`,
`configurator.min_vinyl_stroke_mm`), the Phase-5 image thresholds (`configurator.min_image_dpi`,
`configurator.warn_image_dpi`, `configurator.max_image_bytes`, the background-removal switch and its
threshold), the colour cap (`configurator.max_vinyl_colors`), the §4 printed-area rate
(`pricing.printed_area_rate`), the vinyl **waste margin**, and the proof-reminder window.

> ⚠ The colour-correction table ships as **identity** and is *uncalibrated*. That means "no
> correction has been measured yet", not "this printer needs none". §6 requires calibrating it
> against a physical test print before production output can be trusted to match the preview.

### The worker seam
Renders run on an **RQ** worker off the request path (`POST …/production-files` returns a job id, per
§6). `QUEUE_IS_ASYNC=false` runs jobs inline instead — the escape hatch dev and tests use. The worker
loads the order through its *own* database connection, so it must point at the same database as the
API (hence `make dev-worker-scratch` alongside `make dev-api-scratch`). Deployment is
`deploy/nibras-worker.service`; the §8 24-hour unapproved-proof reminder is a **systemd timer**
(`nibras-proof-reminder.{service,timer}`) rather than a second supervised scheduler process, which is
safe because the sweep is idempotent.

### Inventory (§11)
`in_production` decrements stock and `cancelled` restocks it, in the **same transaction** as the
status change so stock and status can never disagree. The stole count is exact; the vinyl length is
an **estimate** from the frozen design's bounds plus a `Setting` waste margin — a stock count, not a
better formula, is the cure for the drift that implies.

## Rich design tools (Phase 5)

Phases 1–4 built a pipeline that could manufacture exactly one thing: a flat text object. Phase 5
adds four more kinds of design object, and the shape of the phase is the thing to understand — each
one is a **vertical slice through three tiers**: the editor that creates it, the validator that
accepts it, and the renderer that turns it into a cut file or a transfer. A task that builds only
the editor half produces an order the shop cannot fulfil.

### The capability registry is an enforced invariant, not a convention
`app/core/fabric.py` `SUPPORTED_OBJECT_TYPES` is the single place that answers *"can this platform
manufacture this kind of object?"*, and **both** tiers read it: `services/design_validation.py`
rejects anything outside it with `design.unsupported_object`, and `services/render/scene.py` builds
from the same set. `tests/test_capability_parity.py` asserts the two agree **in both directions** —
every type the validator accepts, `build_scene` can build, and vice versa.

This exists because the gap was real, not hypothetical. Before Phase-5 T1 the validator had no
object-type allowlist at all: a design carrying an `image` object was accepted at quote, cart and
checkout, frozen onto the order — and then refused by the renderer with `unsupported type`. The
customer had paid, and the order jammed at `proof_sent` with nothing the shop could do but cancel.
**Adding a type to the registry is therefore the last step of a slice, never the first**: adding it
early does not enable a feature, it re-opens that gap.

### The four object types, each end to end

| Object | Editor | Validator (Rule 3) | Renderer (Rule 1) |
|---|---|---|---|
| **Clip art** | picker inserts a `Path` carrying `clipArtId` + placement + one fill | the id must resolve to an **active `ClipArt` row**; the path data on the payload is ignored | the server **re-resolves the artwork from the row** and places it at true mm |
| **Customer image** | `ImageTool`, sublimation only | `src` must name an asset **this server issued**; DPI re-checked at *placed* size; rejected on vinyl | embedded at true mm in the sublimation transfer |
| **Curved text** | a curvature slider writing a Fabric `path`; **disabled on Arabic** | bounds checked against the **arc**, not the box | re-shaped along the server's own arc — never the browser's placement |
| **Text stroke** | a stroke colour + width in mm | a stocked vinyl colour, inside the colour cap, above `configurator.min_vinyl_stroke_mm` | vinyl: a **second cut layer** in its own colour; sublimation: paint |

Two of these deserve the reasoning spelled out.

**Clip art is a reference, never artwork (Q3).** The canvas object stores an id, and the server reads
the geometry from the row at validation and again at render. So a customer cannot inject arbitrary
path data into a design, the artwork cannot drift from the library, and the SVG sanitiser runs once
at admin-upload time rather than on every quote. The cost is that a design referencing a deleted row
could not be rendered — which is why clip art is **deactivated, never hard-deleted**, the same rule
the stole and vinyl CRUD already follow.

**A stroke is a colour, so it costs a press pass (Q6).** A `stroke` attribute means nothing to a
cutter, so at render the stroke is converted to closed outline geometry and separated into its own
file. It is stock-checked, counted against the colour cap and priced exactly like a fill — because
on the shop floor it *is* one.

Curved text stays **Latin only** (§5.8 item 4, ADR-001). The product owner confirmed on 2026-08-24
that curved Arabic is not demanded, so there is no conditional branch: the control renders disabled,
with an explanation carrying **both languages in one string**, on any text object containing Arabic.

### Undo/redo and templates are the same mechanism (Rule 6 at its hardest)
§5.3 asks for "a bounded stack of serialised canvas states, not mutation replay", capped at 30. The
stack lives in the **canvas layer** and is restored through `loadFromJSON` — the identical path the
resume-a-saved-design and load-a-template flows take. What reaches Zustand is only
`history.canUndo/canRedo`, derived facts pushed one way. There is no store→Fabric effect anywhere in
it; a template load is not "set the store and let React apply it", it is one imperative call.

### The mobile viewport can only move the view
`lib/canvas/viewport.ts` is pure, off-DOM and unit-tested, and **every function in it returns
`[z, 0, 0, z, tx, ty]`** — a uniform scale plus a translation. A matrix of that shape has nowhere to
record a moved object, so `canvas.toJSON()` is byte-identical across a pinch by construction rather
than by discipline. The toolbar around the canvas is one responsive `ToolPanel` (Q12): a side column
from `md` up, a fixed bottom sheet below it, rendering `children` exactly once so no control is
written twice. It mirrors with `dir`; the canvas inside it does not — that asymmetry is §12's known
bug source, and a phone is where it bites.

## Bulk personalisation (Phase 6)

Phases 1–5 built a pipeline on one assumption nobody had to state: **one order line is one design**.
Phase 6 breaks it in three places at once — the cart line becomes a *set* of N, the §4 pricing
formula finally needs its two missing terms, and the production pipeline stops emitting one folder
per order item and starts emitting one per graduate.

### The set is the second kind of cart line
A `CartItem` now points at either a `design_id` (one stole) or a `personalization_set_id` (a class).
`PersonalizationSet` is a master `Design` plus N `PersonalizationEntry` rows, each holding one
graduate's `{field key: value}` map — **values, not designs**. The N derived designs do not exist
until checkout materialises them, once, inside the transaction that freezes the order (Q6):
generating them earlier would leave sixty rows behind every abandoned cart and a staleness problem
on every master edit, bought for nothing.

The consequence that matters most is a **quantity that is not a number the client sends**. A
personalised line's quantity *is* its row count (Q5), derived server-side on every read;
`update_item` refuses to change it, and the cart shows "60 names" rather than a stepper. A quantity
and a row count that disagree is not a state with a correct interpretation, so it is not
representable. §4's two never-built terms land here too: `apply_quantity_tier` resolves through a
new nullable `StoleStyle.product_id` so tiers stay `PriceTier` rows (Q2), and it moves the *garment*
term only — ink area, press passes and labour are per-unit consumption and are never discounted
(Q3). `personalization_fee` is a per-unit `Setting`.

### Substitution happens on the server, and that is the whole security story
A master's canvas carries a **field key** on a text object (`personalizationField`), never the
substituted text — the same Rule-3 shape as `clipArtId` and `curvature`. `services/personalization`
turns a master plus one row's values into that graduate's canvas, and it is the only thing that
does. A class link is a URL a hundred strangers hold (§7's shareable link), so every one of them is
an untrusted string that ends up on fabric: the client cannot inject a sixty-first design, or a
design whose text came from anywhere but a validated row, because the client never builds one. Each
derived design is then re-validated through the ordinary `validate_design` before it can be priced
or ordered.

`frontend/lib/canvas/row-preview.ts` performs the same substitution a second time for one purpose —
drawing a row on screen. Its output is never uploaded, quoted or printed (Rule 1). The parity
between the two is pinned by a test that reads the TypeScript source, because a preview that derives
a *different* canvas from the one the shop presses is worse than no preview: it is a picture the
customer approves of something else.

### A name that will not fit is a manufacturing fact, measured with harfbuzz
`services/personalization_rows` decides three of §7 item 3's four checks — empty cells, characters
the font cannot draw, and fit — never with `len()`, which for Arabic is not even monotonic in the
printed width. Fit has **two tiers** (Q9), which is what reconciles §7's "warnings" with §5.4's
*"impossible to submit"*: a name that fits only by shrinking, but stays at or above
`configurator.min_text_height_mm`, is a warning the representative may accept; one that cannot fit
even at that minimum is a row error that blocks checkout.

The room a field has is **not** its Textbox's `width`. The editor's `autoFitWidth` hugs a field's
box around its own *placeholder*, so that width is a consequence of the sample text; measuring
against it would flag every name longer than the placeholder. The room is the panel's run length at
the object's angle (`core/textfit.platen_run_length`, the twin of the editor's own cap — 1600 mm
down a side strip, 450 mm across a back yoke), bounded by how far the run can still travel before
it leaves the panel, and by where the box starts.

**And the same measurement sizes the derived box.** Not keeping the master's width was the other
half of the same fact, and it took the §15 acceptance run to see it: a derived canvas that inherited
the placeholder's width had the renderer wrap every longer name at it — mid-word, because side-panel
text carries `splitByGrapheme` — on rows the server had called `ok`. So a verdict answers two
questions per field, the size and the box, both solved with harfbuzz, both baked into the derived
canvas by `derive_canvas`, and both shipped to the client as numbers it only draws with. Capping the
box at the same room the *name* was judged against is what keeps a widened box from putting ink
anywhere the row was not already measured to have space for.

### One order, sixty artefact sets
Production output nests: `{index}_{name}/…` per graduate, plus one proof, one job sheet and one
master index at order level (Q14/Q15). The folder name is a zero-padded 1-based index plus the
primary field's value **kept in Arabic** and sanitised — the press operator reads Arabic, and
transliterating would make the folder harder to match against the garment; the master index PDF
carries the full unsanitised value and is the authoritative mapping. §6 already specified the proof
as carrying a per-unit personalisation list, so **one approval gates all sixty** (§8).

Sixty units across two panels each is the largest render job the pipeline has faced, which is why
generation commits incrementally and the ZIP download streams rather than being assembled whole in
memory. Storage keys keep their existing `production/{order_number}/…` namespace: §7's nested shape
is the **ZIP member path**, which is what the acceptance opens.

## Upload orders (Phase 7)

Every phase up to here rendered what the shop's own editor produced. §9 adds the opposite: the
**customer supplies the finished file**, and the platform's job stops being *make the artwork* and
becomes *tell them what is wrong with theirs, then print it anyway if they say so*. It is the second
order path, and almost every instinct carried over from the first one is wrong on it.

### Warnings are not gates, and that is the product decision
A print customer usually knows their file is unconventional and wants it printed regardless, so §9's
checks — effective DPI at the ordered size, colour mode, bleed, embedded fonts, transparency, page
count — are **warnings the customer acknowledges**, never refusals. The one hard block is a file
that cannot be read at all (`preflight.corrupt`). The shape that makes this honest is the
`not_checked` rule: every result carries **exactly one finding per check**, and a check that cannot
run on a given format says so with a reason. A warning list that silently omitted what it could not
inspect would read as a clean bill of health, which is the opposite of what §9 is for.

### The acknowledgement is frozen, because it is a record of what was agreed
`UploadedAsset` holds the codes the customer accepted and when, and checkout copies both into
`OrderItem.artwork_snapshot` alongside the storage key (Rule 3's freeze, one line over from
`design_json`). Both copies exist deliberately: the asset row can change afterwards — a customer can
re-acknowledge, a re-scan can land — and §9 asks what the customer accepted **at the time they
ordered**. The live row answers "what does this file look like now"; the snapshot answers "what was
agreed", and only one of those is evidence.

### The scan gate sits at the staff door, not at checkout
`VirusScanner` is the same interface shape as `PaymentProvider` and `NotificationChannel`
(`ClamdScanner` over a unix socket, `NullScanner` otherwise), and it **fails closed**: no scanner
means status stays `pending`, which means the gate stays shut. The gate itself is on
`generate_for_order` and the admin artwork route — the manufacturing artefacts staff download — and
*not* on checkout, because blocking a sale on an async scan turns a slow scanner into a lost order
(§9's words are "before the file is accessible to staff"). The customer's own proof is outside the
gate too, for the same reason it would otherwise arrive through the side door: showing customers
their own file is not staff access. An `infected` result quarantines the object to a non-public
prefix and appends a §8 event to every live order naming it — an event that **changes no status**,
because §8 has no "flagged" state and inventing a thirteenth one would strand orders in a state
neither transition table can leave.

### An upload order has no §6 artefact, and that is a shape rather than a gap
`_allowed_targets` picks the configured §8 graph only for a **design** line, so an upload order walks
the *standard* graph: it never reaches `proof_sent` or `in_production`, and the pipeline generates
nothing for it. This is correct and is the thing most likely to be misread as missing work. §6
renders configured stoles from canvas JSON; printing a customer-supplied file is a different
operation the spec does not describe. An upload order's "production file" **is the customer's own
file**, served by the admin artwork route once the scan is clean. What the checkout guarantees is
that everything a pipeline would need is frozen and reachable — `OrderItem.uploaded_asset_id` plus
the snapshot's `storage_key`.

The line itself is an ordinary `ProductVariant` line (the `PRINT-UPLOAD-*` sizes), so it prices
through `VariantPricing` with no second pricing path; the size is variant data and the artwork
changes no money. It is exempt from the stock check, because a print service is made to order and
the variant is a *size*, not a countable item.

## Backend shape (brief)
Routers (`api/`) stay thin; business logic lives in `services/`; Pydantic `schemas/` are the wire
contract; domain errors surface as machine `{"code": …}` keys the client localizes. Rules that gate the
configurator (which colours/methods/caps/reasons exist) are **database rows**, not code — adding a stole
colour or rewording a disabled-method reason is a row change with no deploy. Config is Pydantic
`BaseSettings` over `.env` (documented in `.env.example`); files go through the `StorageBackend`
interface.

## Not built, and why

Phase 7 was the last phase; §16's checklist is complete and every §15 acceptance passes. What
follows is therefore not a backlog — there is no phase to point at — but the short list of things a
reader will look for and not find, each with the condition that would bring it back. The full ledger,
with evidence and owners, is "Known gaps / deferred" in `docs/BUILD_STATE.md`.

- **Model-based background removal — closed, not deferred** (phase-7 D5). Its Phase-5 condition was
  *"build it only if sublimation photo uploads have proven to be real demand"*; there is no
  production traffic, so that proof cannot exist before launch, and it had already been deferred
  three times. The white-background threshold remover beside it (`services/assets.
  remove_white_background`) is a shipped §5.7 feature and covers the logos and marks customers
  actually upload. Reopens if photo uploads appear in real orders.
- **Weight-based shipping.** The seam is right — `ShippingRateType` takes a fourth member and
  `services/shipping` branches per type — and the missing input is **shop data entry**: nothing in
  the catalogue carries a weight. Reopens when the shop asks for it *and* commits to weighing the
  catalogue, in that order.
- **An admin user-management router.** `viewer` was removed rather than scoped (D1) because a role
  that can only be created by hand-written SQL is not a role; this router is the actual work behind
  ever having a read-only account. Reopens when the shop wants one without direct SQL.
- **An S3 `StorageBackend`.** The interface exists so it drops in. Reopens on outgrowing one box.
- **PDF and EPS preflight previews.** Rasterising either needs Ghostscript, poppler or pdfium, none
  of which is installed on a no-container VPS; both record `no_rasterizer_for_format` and the admin
  view shows format, pages, page size and colour mode instead. One function changes when it fires.
- **Safari desktop and iOS Arabic shaping are unverified** — an accepted launch risk, not a task
  (it needs Apple hardware). The escalation path is `HarfbuzzShaper` through the existing
  `TextShaper` seam, which exists for exactly this.
