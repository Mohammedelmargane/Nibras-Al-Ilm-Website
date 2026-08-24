# Nibras Al-Ilm — E-Commerce & Web-to-Print Platform
## System Architecture & Build Specification (v2)

**Objective:** Build a print-shop e-commerce platform for the Libyan market, combining (a) a conventional catalogue and upload-your-own-artwork print service, and (b) an interactive 2D configurator for custom graduation stoles that respects the physical limits of sublimation and vinyl heat pressing.

**Reference model:** eprintp.com (Arabic, RTL, category-driven print shop) — plus the stole configurator as the differentiating feature.

---

## 0. Read This First (Rules for the Implementer)

These constraints override any convenient shortcut. Violating one of them produces a system that appears to work in development and fails in production.

1. **The canvas JSON is not a print file.** `canvas.toJSON()` is a design record for re-editing. Manufacturing artefacts are generated separately, server-side, at physical dimensions. See §6.
2. **Prices are always recomputed server-side.** Any price arriving from the client is treated as a display hint and discarded. See §4.
3. **Design payloads from the client are untrusted.** Every colour, font, method and dimension is re-validated against the database before an order is accepted. See §13.
4. **Inventory data drives the rules — never hardcode colour names.** No `if (color === "Black")` anywhere in the codebase. See §5.1.
5. **Arabic and RTL are day-one requirements, not a later localisation pass.** See §12.
6. **Fabric.js owns canvas geometry. Zustand owns configuration.** One-way sync, canvas → store, debounced. Never drive Fabric object positions from React state. See §5.3.

---

## 1. Tech Stack

### Frontend
- **Next.js 15+ (App Router)**, React 19, TypeScript (strict mode on)
- **Tailwind CSS** — use logical properties (`ms-`, `me-`, `ps-`, `pe-`, `start-`, `end-`) exclusively, never `ml-`/`mr-`/`left-`/`right-`, so RTL works without a second stylesheet
- **Zustand** — configurator session state only
- **TanStack Query** — all server data (catalogue, inventory, pricing quotes)
- **Fabric.js v6.x** (ESM/TypeScript build — pin the exact version in `package.json`; the v5 API is materially different and most tutorials online are v5)
- **next-intl** — i18n and RTL direction
- **`next/font`** for font loading (do not use the deprecated Web Font Loader)
- **Zod** — client-side schema validation mirroring the Pydantic models

### Backend
- **FastAPI (Python 3.12+)**, SQLAlchemy 2.0 (async), Pydantic v2, Alembic for migrations
- **PostgreSQL 16** — JSONB columns for design payloads
- **Redis** — session cache, rate limiting, and job queue broker
- **RQ or Celery** — background worker for print-file rendering, thumbnail generation, and notification dispatch
- **Storage abstraction** — a `StorageBackend` interface with a local-filesystem implementation for development and a S3-compatible implementation for production. Never write upload paths directly into business logic.

### Deployment (no containers)
Docker is intentionally excluded from this project.

- **Development:** Postgres and Redis installed natively (or via the OS package manager). Backend runs in a Python virtualenv via `uvicorn --reload`. Frontend runs via `next dev`. Provide a `Makefile` with `make dev-api`, `make dev-web`, `make migrate`, `make seed`.
- **Production:** single VPS. Backend served by `uvicorn` workers behind **Caddy** (automatic HTTPS) or Nginx; frontend built with `next build` and served by `next start` on a separate port, reverse-proxied by the same web server. Both the API and the worker run as **systemd** units with restart policies.
- Provide: `deploy/nibras-api.service`, `deploy/nibras-worker.service`, `deploy/nibras-web.service`, a `Caddyfile`, and a `SETUP.md` documenting a clean-machine install from zero.
- All configuration via `.env` files loaded by Pydantic `BaseSettings`. Ship `.env.example` with every key documented. No secrets in the repository.
- Provide a `scripts/backup_db.sh` (pg_dump + rotation) intended for a nightly cron entry.

---

## 2. Business Context

- **Primary language:** Arabic (RTL). Secondary: English.
- **Currency:** Libyan Dinar (LYD), configurable. Prices stored as integers in the smallest unit (dirham) — never floats.
- **Two distinct order sources:**
  1. *Upload orders* — customer supplies a finished PDF/AI/PNG and selects quantity and options. This will be the majority of order volume.
  2. *Configured orders* — customer designs a stole in the browser. Lower volume, higher margin, the reason this platform exists rather than a Salla store.
- **Two production technologies:**
  - *Sublimation* — full-colour, requires light-coloured polyester fabric, transfer is printed mirrored.
  - *Vinyl (HTV)* — works on any fabric colour, restricted to physically stocked vinyl colours, each colour requires its own cut, weed and press pass.

---

## 3. Domain Model

Write SQLAlchemy models and Alembic migrations for the following. Use UUID primary keys for anything customer-facing.

### Catalogue
- `Category` — id, slug, name_ar, name_en, parent_id (self-referential), sort_order, image_url
- `Product` — id, category_id, slug, name_ar/en, description_ar/en, type (`standard` | `upload` | `configurable`), base_price, is_active, meta fields for SEO
- `ProductVariant` — id, product_id, sku, attributes (JSONB), price_delta, stock_qty
- `ProductImage` — id, product_id, url, alt_ar/en, sort_order
- `PriceTier` — id, product_id, min_qty, max_qty, unit_price *(quantity-break pricing; see §4)*

### Configurator inventory
- `StoleBase` — id, name_ar/en, hex, fabric_type, allowed_methods (array), print_area_width_mm, print_area_height_mm, base_price, stock_qty, is_active
- `VinylColor` — id, name_ar/en, hex, finish (`standard` | `metallic` | `glitter` | `flock`), price_per_press, stock_length_m, is_active
- `DesignFont` — id, family_name, supports_arabic (bool), file_path, google_font_name, is_active
- `ClipArt` — id, name_ar/en, svg_path, category, is_active

### Designs and orders
- `Design` — id, user_id (nullable for guests), stole_base_id, method, canvas_json (JSONB), thumbnail_url, share_token, created_at, updated_at
  *Designs are first-class rows, not blobs inside cart items. This enables save/resume, shareable links, reorder, and class-wide sharing.*
- `Cart` / `CartItem` — cart_item references either a product_variant_id **or** a design_id, plus quantity, computed unit_price, computed line_total, and `personalization_set_id` (nullable, see §7)
- `Order` — id, order_number (human-readable, e.g. `NB-2026-0417`), customer details, status, totals breakdown (subtotal, shipping, tax, discount, grand_total), payment_method, payment_status, shipping_method, created_at
- `OrderItem` — snapshot of the cart item at purchase time, including a **frozen copy of the design JSON and the price breakdown**. Orders must never dereference live catalogue data.
- `ProductionFile` — id, order_item_id, kind (`sublimation_transfer` | `vinyl_cut` | `proof`), color_hex (nullable, for per-colour cut files), file_url, generated_at
- `OrderEvent` — id, order_id, from_status, to_status, actor, note, created_at *(full audit trail)*
- `UploadedAsset` — id, user_id, original_filename, stored_url, mime, size_bytes, preflight_result (JSONB), virus_scan_status

### Commerce support
- `User`, `Address`, `Coupon`, `ShippingZone`, `ShippingRate`, `Setting` (key/value for tax rate, VAT number, shop hours, etc.)

---

## 4. Pricing Engine

Implement as a dedicated, unit-tested `PricingService` in the backend, exposed via `POST /api/pricing/quote`. The frontend calls this for live price display — it must not contain a duplicate pricing formula.

### Inputs
`{ item_type, product_id | design_id, quantity, options, coupon_code? }`

### Formula for a configured stole
```
unit_price =
    stole_base.base_price
  + method_surcharge(method)
  + printed_area_cost(design)          # mm² of ink/vinyl coverage × rate
  + press_pass_cost(design)            # vinyl only: distinct colour count × vinyl.price_per_press
  + font_licensing_surcharge(fonts)    # optional, usually zero
  + personalization_fee                # per-unit fee when names differ (see §7)

line_total = apply_quantity_tier(unit_price, quantity)
           + setup_fee(design)         # one-off per order, not per unit
           + rush_fee(if requested)
```

### Requirements
- Quantity tiers come from `PriceTier` rows, not code.
- The response must return an **itemised breakdown**, not just a number, so the UI can show the customer *why* it costs what it costs — this reduces support messages significantly.
- `POST /api/pricing/quote` must be idempotent and cheap; cache inventory lookups in Redis.
- At checkout, every line is re-priced from scratch server-side. If the recomputed total differs from what the client displayed, return `409 Conflict` with the new breakdown and require the customer to re-confirm.
- All arithmetic in integer minor units. Round once, at the end, using banker's rounding.

---

## 5. The Stole Configurator

### 5.1 Rule Engine (data-driven, no hardcoded colours)

The previous version of this spec contained rules like *"if the stole is Black, disable sublimation."* That is now forbidden. The rule is:

```
availableMethods = stoleBase.allowed_methods
```

That is the entire rule. Adding a navy stole, a grey stole, or a new print method must require **only a database row**, never a code change.

Derived UI behaviour:
- Methods absent from `allowed_methods` render disabled, with a tooltip sourced from a `disabled_reason` string on the record (e.g. *"التسامي لا يعمل على الأقمشة الداكنة"* / *"Sublimation does not work on dark fabrics"*).
- If the current selection becomes invalid after a stole change, auto-select the first available method and surface a non-blocking toast explaining the switch.
- **Sublimation selected:** render a full hex/RGB picker plus an eyedropper. Show a persistent note that screen colours are approximate versus printed output.
- **Vinyl selected:** hide the hex picker entirely. Render a swatch grid built from `VinylColor` rows where `stock_length_m > 0`. Out-of-stock swatches render greyed with a label. Show a live counter: *"Colours used: 3 — each colour adds a press pass."*
- Enforce a configurable maximum distinct vinyl colours per design (default 4). Block adding a fifth with an explanatory message.

### 5.2 State Shape

Separate server data from session state. Inventory is fetched with TanStack Query and never duplicated into Zustand.

```ts
// Zustand — client session only
interface ConfiguratorState {
  designId: string | null;
  selectedStoleId: number | null;
  selectedMethod: 'sublimation' | 'vinyl' | null;
  activeObjectId: string | null;
  usedColors: string[];          // derived from canvas, kept for rule checks
  isDirty: boolean;
  lastQuote: PriceBreakdown | null;
  history: { canUndo: boolean; canRedo: boolean };
}
```

The design geometry itself lives in Fabric, not here. Persist it by calling `canvas.toJSON()` on save.

### 5.3 Fabric.js Integration Rules

- Load the canvas component with `dynamic(() => import('./StoleCanvas'), { ssr: false })`. Fabric touches `window` at import time and will crash the server render otherwise.
- Fabric is the single source of truth for object position, scale, rotation and text content.
- Subscribe to `object:modified`, `object:added`, `object:removed`, `text:changed` → debounce 300ms → update `usedColors` and `isDirty` in Zustand and re-fetch a price quote.
- Never write a `useEffect` that sets Fabric object properties from Zustand state. This creates render loops and is the single most common failure mode in this architecture.
- Implement undo/redo as a bounded stack of serialised canvas states (cap at 30 entries), not via mutation replay.
- Autosave the design to the backend every 30 seconds when dirty, and on page unload via `navigator.sendBeacon`.

### 5.4 Canvas and Physical Units

- Define the canvas coordinate system explicitly: **1 canvas unit = 1 millimetre**, then scale the viewport for display. Never let the customer design in an arbitrary pixel space that you later try to reinterpret.
- Draw the **print area** as a visible dashed rectangle sourced from `stole_base.print_area_width_mm/height_mm` (the platen limit of the heat press).
- Objects dragged outside the print area snap back to the nearest valid position and flash a warning border. It must be impossible to submit an out-of-bounds design.
- Enforce a minimum text height and minimum vinyl stroke width — thin vinyl cannot be weeded and will tear. Reject designs below the threshold with a specific message.

### 5.5 Arabic Text — Settled

HTML canvas does not perform Arabic shaping or bidirectional reordering by default, and naïvely rendered Arabic appears as disconnected, reversed letterforms. The Phase 0 spike resolved how this platform handles it. **The decision is settled — do not re-open it during implementation.** Full rationale, spike evidence and open items: `docs/decisions/ADR-001-arabic-text.md`.

**Two tiers.**
- *Editor:* `fabric.Textbox` with `direction: 'rtl'`, using the browser's native shaper. Joining, lam-alef ligatures, RTL word order and mixed Arabic/Latin are verified correct — but only while the text stays inside Fabric's single-`fillText` fast path. The constraints that keep it there are in §5.8 and are mandatory.
- *Production:* server-side harfbuzz shaping with text converted to glyph outlines (§6). This is the authority for anything printed.

**Reconciliation.** The proof PDF (§8) is generated by the production pipeline, not the editor, so any divergence between browser shaping and server shaping is visible to the customer on the artefact they approve, before material is consumed. The proof-approval gate is what makes the two-tier split safe.

**Abstraction boundary.** Define a `TextShaper` interface in the frontend from the start, with `NativeShaper` as the only implementation, so a `HarfbuzzShaper` can drop in without touching the rest of the configurator.

The identical font binaries must be present in the frontend bundle and on the server (§6). A version mismatch between the two tiers produces shaping differences that are invisible until the print is wrong.

### 5.6 Stole Preview Rendering

Do not render a flat SVG fill — it looks synthetic and undersells the product.

Layer three elements:
1. Base SVG stole silhouette with a dynamic `fill` bound to `stole_base.hex`
2. A fixed PNG overlay of fabric shadows, folds and texture, composited with `globalCompositeOperation = 'multiply'`
3. The customer's design objects on top, with a subtle warp or opacity treatment to suggest fabric contact

One overlay asset serves every stole colour.

### 5.7 Design Assets

- **Text:** font family (filtered by `supports_arabic` when the string contains Arabic), size, colour, letter spacing, curve/arc along a path (very common on stoles), **text stroke** (an optional decorative stroke colour and width the customer sets on a text object — *not* the mandatory §6 glyph outlining, which happens to every artefact regardless of what the customer chooses).
- **Clip art:** searchable SVG library from the `ClipArt` table, recolourable, snapping to the vinyl palette when vinyl is active.
- **Customer image upload:** permitted for sublimation only (vinyl cannot reproduce photographs). Enforce minimum 150 DPI at placed size; warn below 300. Offer background removal — a plain white-background threshold removal covers the logos and marks customers actually upload; **model-based removal is deferred to Phase 7** and is justified only once sublimation photo uploads are shown to be real demand (§15).
- **Templates:** pre-built stole designs a customer can load and edit — the fastest path to conversion for customers who don't want to design from scratch.

### 5.8 Arabic Text Constraints

These encode the Phase 0 spike findings (ADR-001). Each must be enforced **both** in the editor UI and in the server-side validator (§13), because the client can be bypassed.

1. **A text object is uniformly styled.** No per-character colour, font, or size. A customer wanting two colours in one line uses two text objects. Enforce by never writing to `styles` on a Textbox.
2. **`charSpacing` is locked to 0** for any text object whose content contains Arabic characters. Hide the letter-spacing control entirely when Arabic is detected.
3. **Justify alignment disabled** for Arabic text objects.
4. **Curved/arc text disabled for Arabic.** The control renders disabled with a tooltip in Arabic and English. Rotation, scaling and skew of a flat textbox remain fully available and are unaffected — only text-on-path is broken. Most stole layouts need rotation, not curvature.
5. **Do not trust Fabric's bounding box for Arabic.** Build a `measureArabicText()` utility using native `ctx.measureText()` on the complete string, and use it for centring, auto-fit, and print-area bounds validation. The server-side bounds check must recompute with harfbuzz metrics rather than trusting client-supplied dimensions.
6. **Fonts are pinned and shipped, never CDN-loaded at runtime.** The identical font binaries must be present in the frontend bundle and on the server. A font version mismatch between the two tiers produces shaping differences that are invisible until the print is wrong. Record font file hashes in `DesignFont`.
7. **Arabic detection is a shared utility**, not an inline regex repeated in five places. One function, used by the UI gating and the validator both.

This constrains §5.7: curve/arc along a path is a Latin-only capability, and letter spacing is unavailable on Arabic text objects.

---

## 6. Production Output (Manufacturing Pipeline)

This section is what turns the platform from a mockup generator into a working shop tool. Implement as a background job triggered when an order reaches `in_production`.

### Endpoint
`POST /api/admin/orders/{order_id}/production-files` — enqueues generation, returns a job id. Files are stored as `ProductionFile` rows and downloadable from the admin order view as a ZIP.

### Sublimation output
- Vector **PDF** at true physical size (e.g. 120 × 900 mm) with 3 mm bleed
- **Horizontally mirrored** — transfer paper is pressed face-down
- Embedded fonts converted to **glyph outlines** (text converted to vector paths)
- Colour values passed through a configurable sublimation correction table (`Setting` rows) so printed output tracks the on-screen preview; document that this table must be calibrated against a physical test print

### Vinyl output
- **One SVG cut file per distinct colour**, each containing only the paths of that colour, positioned at true size on the sheet
- Paths as closed vector contours (all text converted to **glyph outlines** — vector paths) — a cutter cannot interpret text objects
- Include a `weeding_guide.pdf`: a single visual sheet showing all colours composited, with a layering order for the press operator
- Add a small registration mark set to each cut file for multi-layer alignment

### Both
- **All text is shaped server-side with harfbuzz and converted to glyph outlines (text converted to vector paths)** before it reaches any output file. No output artefact contains a live text object. This is a mandatory property of every production artefact and is unrelated to the optional §5.7 **text stroke** the customer may apply.
- **The server-side render is the authority for printed output.** The editor's browser-shaped preview is a working view, not a contract; where the two disagree, the server render is correct by definition. See §5.5.
- A **proof PDF** showing the composed mockup, order number, customer name, stole colour, method, quantity, and per-unit personalisation list. Because the proof comes from this pipeline, it is also what surfaces any editor/server shaping divergence to the customer at the §8 approval gate.
- A production **job sheet** with everything the press operator needs on one page

### Implementation note
Render server-side. Either run headless Fabric in a small Node service invoked by the worker, or reconstruct the design from the canvas JSON in Python (`svgwrite` + `cairosvg` / ReportLab). Do not screenshot the browser and do not accept a client-generated file as the production artefact.

---

## 7. Bulk Personalisation (Class Orders)

Graduation stoles are almost never sold singly — a graduating class orders together. This flow is the platform's strongest commercial differentiator and should not be deferred to "v2".

### Flow
1. Customer designs one **master design** with one or more fields marked as *personalised* (typically a name field, sometimes a department or year).
2. Customer supplies the variable data by either (a) uploading a CSV/XLSX, or (b) filling an inline editable table.
3. System validates: row count, empty cells, characters unsupported by the chosen font, and names too long for the field's bounding box at minimum legible size. Show a per-row preview with warnings.
4. System generates N `Design` records derived from the master, each with the field substituted.
5. Cart holds a single line item referencing a `PersonalizationSet`, priced as `quantity × unit_price + per-unit personalization_fee`, with quantity-tier discounts applied.
6. Production pipeline emits a nested file structure: `order/NB-2026-0417/{index}_{name}/...` plus a master index PDF.

### Supporting features
- **Shareable design link** — the class representative shares a link; classmates enter their own names into a form and the entries collect into the set automatically.
- **Group order status page** — a public tracking page keyed by order number and phone.

---

## 8. Order Lifecycle

```
draft → awaiting_payment → payment_confirmed → proof_sent
      → proof_approved → in_production → quality_check
      → ready_for_pickup / shipped → completed
                                   ↘ cancelled / refunded
```

- Every transition writes an `OrderEvent` row with actor and timestamp.
- **`proof_approved` is a hard gate.** No production files are generated and no material is consumed until the customer has explicitly approved a rendered proof. This eliminates the overwhelming majority of reprint disputes. Proof approval happens via a tokenised link requiring no login.
- Configurable auto-reminder if a proof sits unapproved for 24 hours.
- Notifications on every customer-visible transition, via the channel abstraction in §10.

---

## 9. Upload Orders and Preflight

For `type = upload` products, the customer supplies finished artwork. Build a `PreflightService` that runs on upload and returns structured results:

- Accepted types: PDF, AI, EPS, PNG, JPG, SVG, TIFF. Max size configurable (default 50 MB).
- Checks: effective DPI at the ordered size, colour mode (warn on RGB for print), presence of bleed, embedded vs missing fonts, transparency flattening, page count versus expected.
- Results are **warnings, not hard blocks**, except for corrupt or unreadable files — print customers frequently know their files are unconventional and want them printed anyway. Record the customer's acknowledgement of each warning.
- Generate a raster preview thumbnail for the admin view.
- Run a virus scan (ClamAV) before the file is accessible to staff.

---

## 10. Payments, Shipping, Notifications

### Payments — abstract behind an interface
Define `PaymentProvider` with `initiate()`, `verify()`, `refund()`. Implement:
- **Bank transfer with receipt upload** — customer uploads proof of transfer, admin marks verified. Expect this to be the dominant method; make it a polished first-class flow, not an afterthought, with clear account details and a receipt upload widget.
- **Cash on delivery** — with a configurable per-zone surcharge and an order cap.
- **Cash on pickup** — for in-store collection.
- Leave stubs for a hosted card gateway so one can be added later without touching order logic.

### Shipping
`ShippingZone` (by city/region) × `ShippingRate` (flat, weight-based, or free above threshold), plus **in-store pickup** as a zero-cost option. Support a local courier's manual waybill number field on the order.

### Notifications — abstract behind an interface
Define `NotificationChannel` with `send(template, recipient, context)`. Implement:
- **WhatsApp** (via Business API or a click-to-send admin helper) — this is the primary channel customers actually read in this market
- **SMS** as fallback
- **Email** for invoices and receipts
All templates bilingual, chosen by the customer's language preference.

---

## 11. Admin Dashboard

- **Order queue** grouped by status, filterable by method (so the vinyl operator sees only vinyl jobs), with a production-day view
- **Order detail:** customer info, rendered proof, itemised price breakdown, personalisation table, one-click production file generation and ZIP download, status transition controls with mandatory note on cancellation
- **Inventory:** stole stock, vinyl roll remaining length with low-stock alerts, automatic decrement on `in_production` and restock on cancellation
- **Catalogue CRUD** including price tiers, and configurator inventory CRUD (stoles, vinyl colours, fonts, clip art, templates)
- **Reports:** revenue by period, top products, method mix, average order value, abandoned configurator sessions
- Role-based access: `admin`, `production_staff` (order queue and files only), `viewer`

---

## 12. Internationalisation and RTL

- Arabic is the **default** locale; English is secondary. Routes: `/ar/...` and `/en/...`, with `/` redirecting by `Accept-Language`.
- `<html lang dir>` set per locale. Tailwind logical properties only (see §1).
- Every user-facing string in message files — no hardcoded text in components, including error messages and email templates.
- Arabic-Indic vs Western numeral display as a user preference; store canonically.
- Product, category, page and email content all bilingual at the database level (`*_ar` / `*_en` columns), with graceful fallback when a translation is missing.
- Test the configurator specifically in RTL — canvas coordinates do **not** flip with `dir`, and the toolbar layout around it does. This mismatch is a known source of confusing UI bugs.

---

## 13. Security and Data Integrity

1. **Never trust the design payload.** On cart add and again at checkout, verify server-side: the stole exists and is active; the method is in that stole's `allowed_methods`; every vinyl colour used exists in `VinylColor` and is in stock; every font is in `DesignFont`; all objects lie within the print area; the distinct-colour count is within limits. Reject with a specific error, never silently correct.
   - **Bounds validation recomputes text dimensions server-side.** Client-supplied widths and heights are never used for the print-area check — the validator re-measures the shaped text with harfbuzz metrics. Fabric's own bounding box is wrong for Arabic ligatures (§5.8 item 5), so trusting it would let out-of-bounds designs through even from an honest client.
   - The §5.8 Arabic text constraints are validator rules, not just UI behaviour: reject any text object carrying per-character styles, non-zero `charSpacing`, justify alignment, or a path when its content contains Arabic.
2. **Never trust the price.** See §4.
3. Do not store base64 thumbnails in the database or return them in API responses — upload to storage, persist the URL. A cart with ten base64 thumbnails will make your API responses several megabytes.
4. Rate-limit design saves, quote requests, uploads and the shared-link name-entry form (Redis-backed).
5. Signed, expiring URLs for uploaded assets and production files. Production files are never publicly reachable.
6. Validate uploads by magic bytes, not by file extension. Serve user content from a separate domain or with `Content-Disposition: attachment`.
7. Standard set: CSRF protection on session-cookie routes, argon2 password hashing, security headers, ORM-only queries, `.env` secrets, structured logging with PII redaction.
8. Guest checkout permitted; guest order lookup requires order number **plus** the phone number used at checkout.

---

## 14. Non-Functional Requirements

- Configurator interactive within 3 seconds on a mid-range Android device over 4G. Lazy-load Fabric and the clip-art library.
- Product and category pages server-rendered and statically cacheable; full SEO metadata, Open Graph tags, `sitemap.xml`, `robots.txt`, and JSON-LD `Product` schema (the reference site invests heavily here — it is how a print shop is found).
- Mobile-first. A large share of customers will design on a phone; the canvas needs functional touch handling — pinch-zoom, drag, and a bottom sheet toolbar rather than a desktop side panel.
- Tests: pytest for the pricing engine, the rule engine and the production pipeline (these three are non-negotiable); Playwright for the checkout and configurator happy paths.
- Structured JSON logging, Sentry, and a `/health` endpoint covering database, Redis and storage.

---

## 15. Execution Plan

Build in phases. **Each phase must end in a running, demonstrable system.** Do not begin a phase before the previous phase's acceptance criteria pass.

### Phase 1 — Foundation and Catalogue
Project scaffolding, settings and env handling, database models and initial migration, seed script with sample data, auth (register/login/guest), category and product listing pages, product detail page, Arabic/English switching with RTL working, admin login and product CRUD.

**Acceptance:** a visitor can browse categories in Arabic, open a product, and switch to English with correct layout mirroring. An admin can create a product and see it appear on the storefront. `make dev-api` and `make dev-web` work from a clean checkout following `SETUP.md`.

### Phase 2 — Cart, Pricing and Checkout
`PricingService` with tiers and full breakdown, cart, shipping zones and rates, coupon support, checkout flow, bank-transfer and COD providers, order creation with frozen snapshots, order confirmation and tracking page, notification channel with WhatsApp/SMS stubs.

**Acceptance:** a guest completes a purchase of a standard product end to end, receives an order number, and tracks the order by number plus phone. A tampered client-side price is rejected server-side. Pricing unit tests pass, including tier boundaries.

### Phase 3 — Configurator MVP
Stole and vinyl inventory models and admin CRUD, data-driven rule engine, canvas in millimetre units with print-area enforcement, text objects only, font loading, **Arabic shaping verified and working**, live price quote, save/resume design, add configured item to cart.

**Acceptance:** a customer selects a dark stole, sees sublimation disabled with a reason, adds Arabic text that renders with correct joining, sees the price update as colours are added, saves the design, reloads the page, and adds it to the cart. Adding a new stole colour to the database changes the UI with no code deployment.

Additionally, per ADR-001:
- The four spike strings render with correct joining, ligatures and word order in **Chromium, Firefox, Safari desktop, and Safari on iOS**. iOS matters disproportionately here given the target market. If any browser fails, escalate to `HarfbuzzShaper` in the editor before continuing — that is precisely why the `TextShaper` interface exists.
- Attempting to set per-character styling, non-zero `charSpacing`, justify, or a path on an Arabic text object is blocked in the UI *and* rejected by the API with a specific error.
- A design whose text is centred using `measureArabicText()` visually matches centre when rendered.

### Phase 4 — Production Pipeline
Background worker, mirrored sublimation PDF export at true size, per-colour vinyl cut SVGs, weeding guide, proof PDF and job sheet, `ProductionFile` storage, admin download, proof approval gate with tokenised link, full order status pipeline with audit events.

**Acceptance:** an order placed in Phase 3 produces a downloadable ZIP whose files measure correctly when opened in vector software, with the sublimation transfer mirrored and vinyl separated one file per colour. Production files cannot be generated before proof approval.

### Phase 5 — Rich Design Tools
Clip-art library, customer image upload with DPI validation, curved/arc text **(Latin only — disabled for Arabic per §5.8 item 4)**, **text stroke** (§5.7), templates, layered stole preview with the multiply texture overlay, undo/redo, mobile touch handling and bottom-sheet toolbar.

**Acceptance:** a customer designs a complete stole on a phone, using clip art and rotated Arabic text, without desktop assistance. The curve/arc control is available for Latin text and renders disabled with a bilingual explanation on any text object containing Arabic. If the shop confirms genuine customer demand for curved Arabic (ADR-001 open item), ADR-001 is revisited before this phase rather than after — **answered 2026-08-24: not demanded, so Latin-only stands and the ADR is not re-opened.**

**Background removal** (§5.7) is **deferred to Phase 7.** It is only useful for sublimation photo uploads, and whether customers upload photographs to stoles at all is unvalidated — an ML dependency in the deployment for a feature with unproven demand is the wrong trade. Phase 5 may ship a plain white-background threshold removal, which covers the logos and clip art customers actually upload; a model-based remover follows only if photo uploads prove to matter.

### Phase 6 — Bulk Personalisation
Master design with personalised fields, CSV/XLSX import and inline table entry, per-row validation and preview, N-design generation, bulk pricing, shareable class link with self-service name entry, nested production output.

**Acceptance:** a class representative uploads 60 names, sees warnings for three that overflow the field, corrects them, checks out as one order, and the production ZIP contains 60 correctly named subfolders plus a master index.

### Phase 7 — Upload Orders and Hardening
`type = upload` products, preflight service, virus scanning, admin preflight review, reporting dashboard, inventory decrements and low-stock alerts, rate limiting, Sentry, backup script, load check on the configurator, and **model-based background removal** (deferred from Phase 5 — build it only if sublimation photo uploads have proven to be real demand by then).

**Acceptance:** a customer uploads a low-DPI PDF, sees the warning, acknowledges it, and completes the order; the admin sees the preflight report attached to the order.

---

## 16. Deliverables Checklist

- [ ] `SETUP.md` — clean-machine install, no containers assumed
- [ ] `.env.example` with every key documented
- [ ] `Makefile` with dev, migrate, seed, test, build targets
- [ ] systemd unit files and `Caddyfile`
- [ ] `scripts/backup_db.sh`
- [ ] Seed script producing a browsable demo shop with realistic Arabic content
- [ ] OpenAPI schema exposed and a Postman/Bruno collection
- [ ] `ARCHITECTURE.md` explaining the Fabric/Zustand boundary and the production pipeline, for whoever maintains this next
