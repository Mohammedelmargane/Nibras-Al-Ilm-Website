# Architecture — Nibras Al-Ilm

For whoever maintains this next. This documents the parts of the system whose design is not obvious
from the code alone — chiefly the **stole configurator** (the Fabric/Zustand boundary and the two-tier
Arabic model, SPEC §16). It describes **what exists today** (through Phase 3). The full requirements are
`docs/SPEC.md`; the decision record for Arabic is `docs/decisions/ADR-001-arabic-text.md`; conventions a
change must follow are `docs/CONVENTIONS.md`; current build state is `docs/BUILD_STATE.md`.

## Stack (one line)
Next.js App Router + React 19 + TypeScript strict + Tailwind + next-intl + TanStack Query + Zustand +
Fabric.js 6.9.1 on the frontend; FastAPI + SQLAlchemy 2.0 async + Pydantic v2 + PostgreSQL + Redis + RQ
on the backend. No Docker. Money is always integer minor units (dirham = 1/1000 LYD).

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
- **Production tier (Phase 4, not yet built):** server-side HarfBuzz shaping → glyph outlines → PDF/SVG.
  This is the authority for anything printed (§6). The proof-PDF approval gate reconciles any divergence
  between browser and server shaping before material is consumed.
- **The seam:** `frontend/lib/shaper/` defines a `TextShaper` interface with `NativeShaper` the only
  implementation. If Safari/iOS shaping fails the cross-browser gate (ADR-001 open item), a
  `HarfbuzzShaper` drops in here without touching the rest of the configurator.
- **Fonts** are pinned + shipped, never CDN-loaded: the four `.woff2` binaries in
  `frontend/public/fonts/` are the same bytes the server will shape from in Phase 4; their sha256 is
  recorded on each seeded `DesignFont` row. `frontend/lib/arabic.ts` `isArabic` is the exact twin of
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

## Backend shape (brief)
Routers (`api/`) stay thin; business logic lives in `services/`; Pydantic `schemas/` are the wire
contract; domain errors surface as machine `{"code": …}` keys the client localizes. Rules that gate the
configurator (which colours/methods/caps/reasons exist) are **database rows**, not code — adding a stole
colour or rewording a disabled-method reason is a row change with no deploy. Config is Pydantic
`BaseSettings` over `.env` (documented in `.env.example`); files go through the `StorageBackend`
interface.

## Not yet built
- **Production pipeline (Phase 4, SPEC §6):** the background worker, mirrored sublimation PDF, per-colour
  vinyl cut SVGs, weeding guide, proof PDF + approval gate, `ProductionFile`, and the server-side
  HarfBuzz shaper the `TextShaper` seam anticipates. Hard Rule 1 (`canvas.toJSON()` is never a print
  file) is enforced today by the *absence* of any output path; Phase 4 adds the real one.
- **Rich design tools (Phase 5):** clip art, image upload + DPI, curved/arc text (Latin only), outlines,
  templates, layered multiply preview, undo/redo, mobile bottom-sheet toolbar.
- **Bulk personalisation (Phase 6)** and **upload orders + hardening (Phase 7)**.
