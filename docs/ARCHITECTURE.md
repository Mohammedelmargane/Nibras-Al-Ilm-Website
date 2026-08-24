# Architecture — Nibras Al-Ilm

For whoever maintains this next. This documents the parts of the system whose design is not obvious
from the code alone — chiefly the **stole configurator** (the Fabric/Zustand boundary and the two-tier
Arabic model) and the **production pipeline** (SPEC §16). It describes **what exists today**
(through Phase 4). The full requirements are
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
A configured stole prices as `base + method_surcharge + press_pass` (one press pass per distinct vinyl
colour), every term a `Setting` row (Hard Rule 4). At the cart boundary and at checkout the price is
recomputed from scratch server-side.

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

The fonts the server shapes from are the **byte-identical twins** of the ones the browser loads:
`RENDER_FONTS_DIR` holds the binaries and the resolver verifies each against the `sha256` recorded
on its seeded `DesignFont` row. A silently swapped font is the failure mode this prevents.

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
height / vinyl stroke thresholds, the vinyl **waste margin**, and the proof-reminder window.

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

## Backend shape (brief)
Routers (`api/`) stay thin; business logic lives in `services/`; Pydantic `schemas/` are the wire
contract; domain errors surface as machine `{"code": …}` keys the client localizes. Rules that gate the
configurator (which colours/methods/caps/reasons exist) are **database rows**, not code — adding a stole
colour or rewording a disabled-method reason is a row change with no deploy. Config is Pydantic
`BaseSettings` over `.env` (documented in `.env.example`); files go through the `StorageBackend`
interface.

## Not yet built
- **Rich design tools (Phase 5):** clip art, image upload + DPI, curved/arc text (Latin only), **text
  stroke** (the optional §5.7 decorative stroke a customer sets — distinct from the §6 **glyph
  outlining** above, which every artefact gets regardless), templates, layered multiply preview,
  undo/redo, mobile bottom-sheet toolbar. Model-based **background removal** is Phase 7.
- **Bulk personalisation (Phase 6)** and **upload orders + hardening (Phase 7)**.
- **Deployment deliverables still outstanding (§16, Phase 7):** the `nibras-api`/`nibras-web` systemd
  units, the `Caddyfile`, and `scripts/backup_db.sh`. The worker + proof-reminder units ship today.
