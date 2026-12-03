# Phase 2 — Cart, Pricing and Checkout

Planning document. **No implementation code is written in this session.**

Scope reference: SPEC §15 "Phase 2 — Cart, Pricing and Checkout". Supporting sections:
§3 (domain model — Designs and orders, Commerce support), §4 (pricing engine), §8 (order
lifecycle), §10 (payments, shipping, notifications), §11 (admin order queue/detail), §12
(i18n/RTL), §13 (security — §13.2 price, §13.3 no base64, §13.4 rate-limit, §13.8 guest
lookup), §14 (pricing tests non-negotiable), §16 (deliverables).

---

## 1. Verification of the previous phase (Phase 1)

SPEC §15 Phase-1 acceptance has three clauses. All pass on the current `phase-1-foundation`
branch; BUILD_STATE records a live end-to-end walkthrough (T11, 2026-08-15). Re-verified the
artefacts exist on disk this session.

| §15 Phase-1 acceptance clause | State | Evidence |
|---|---|---|
| A visitor can browse categories in Arabic, open a product | **PASS** | `frontend/app/[locale]/page.tsx` (home tree), `category/[slug]/page.tsx`, `product/[slug]/page.tsx`; backend `backend/app/api/catalogue.py` + `services/catalogue.py`. Live: `/ar` renders `dir="rtl"` + Arabic category tree; product page renders. |
| Switch to English with correct layout mirroring | **PASS** | `components/LanguageSwitch` (route-preserving), `app/[locale]/layout.tsx` sets `<html lang dir>` per locale; Rule-5 physical-class ban enforced by `frontend/eslint.config.mjs`. Live: `/en/product/<slug>` → `dir="ltr"`, English content, Western numerals. |
| An admin can create a product and see it on the storefront | **PASS** | `backend/app/api/admin/products.py` + `services/admin_catalogue.py`; `frontend/app/[locale]/admin/` (login + product CRUD UI). Live: admin login → `POST /admin/products` with `X-CSRF-Token` → 201 → appears in public active category list; POST without CSRF → 403. |
| `make dev-api` / `make dev-web` work from a clean checkout following `SETUP.md` | **PASS** | Both targets present in `Makefile`; `SETUP.md` + `README.md` present. T11 verified on a fresh checkout; `make build` compiles 11 routes; `make test` 69 green; `make lint` green. |

**Nothing in Phase 1 fails its acceptance criteria.** Carry-over items that do **not** block
Phase 2:

- **Safari desktop + Safari on iOS Arabic verification** — still 2 of 4 engines (ADR-001 open
  item). Blocks **Phase 3** acceptance only; Phase 2 touches no canvas/configurator code.
- **§16 deferred deliverables** — Bruno/Postman collection and `ARCHITECTURE.md` remain
  deferred (BUILD_STATE "Known gaps"). Phase 2 grows the API surface substantially; if we ever
  author the API collection, do it at the end of Phase 2, not now.
- **Currency source split** — frontend formats from `NEXT_PUBLIC_CURRENCY_*` while the backend
  has both `core.config` and T7-seeded `currency.*` Setting rows. Phase 2 introduces
  server-side money arithmetic (pricing), so the **backend PricingService must read the scale
  from one authoritative source** (Setting rows, Rule 4) — see Q2 / task T3. Reconcile the two
  backend sources as part of that.
- **Storefront caching / rate-limiting / Sentry** — Phase 7 hardening (except the minimal quote
  rate-limit called out in Q11).

**Conclusion:** Phase 1 acceptance passes; nothing blocks starting Phase 2.

---

## 2. Hard Rules this phase touches

Phase 2 is where **Rule 2 stops being dormant** — it is the defining rule of the phase.

- **Rule 2 — Prices are always recomputed server-side (PRIMARY).** A single `PricingService`
  in the backend is the *only* pricing formula (SPEC §4, exposed via `POST /pricing/quote`).
  The frontend calls it for display and holds **no** duplicate formula (Rule 2 / CONVENTIONS
  §1.2). At checkout every line is re-priced from scratch; if the recomputed grand total
  differs from what the client displayed, return **409 Conflict** with the fresh breakdown and
  require re-confirmation (§4). Client-sent prices are display hints, discarded on receipt.
- **Rule 4 — Rules come from database rows.** Quantity tiers (`PriceTier`), coupons, shipping
  rates/zones, COD surcharge/cap, and tax rate all come from DB rows — never hardcoded prices,
  discount percentages, or method names. No `if code == "WELCOME10"` and no literal tier
  breakpoints in code.
- **Money as integers in minor units, banker's rounding (CLAUDE stack rule / SPEC §2, §4).**
  All pricing, tax, shipping, discount, and total arithmetic stays in integer dirham; **round
  once at the end using banker's rounding** (`ROUND_HALF_EVEN`). No float or `Decimal`-as-
  currency columns; the minor-unit scale is read from the DB Setting, not a literal `1000`.
- **Rule 5 — Arabic/RTL built in.** All new cart, checkout, tracking, and admin-order UI uses
  Tailwind **logical properties only** (lint-enforced). Every user-facing string — including
  order-status labels, payment/shipping method names, validation errors, and **bilingual
  notification templates** — lives in message files (frontend) / a bilingual backend template
  source (§12, §13; see Q4). No literals.
- **§13.3 — no base64.** The bank-transfer **receipt upload** and any thumbnail go through
  `StorageBackend`; only the URL is persisted, validated by magic bytes (reuse T6's
  `core/imagetype.sniff_image`).
- **§13.8 — guest lookup.** Order tracking for guests requires order number **plus** the phone
  number used at checkout — never order number alone.

**Touched in precursor form:**
- **Rule 3 — never trust the payload.** Phase 2 re-validates cart lines server-side on add and
  again at checkout (variant exists, is active, in stock). The *full design-payload* re-
  validation (§13.1) arrives with the configurator in Phase 3; Phase 2 has no `design_id` line
  items (see Q7).

**Not touched (no code may reference them):** Rule 1 (canvas/print files), Rule 6 (Fabric /
Zustand). No configurator, canvas, or design code belongs in Phase 2.

---

## 3. Task breakdown

Fifteen tasks, each ~200–400 lines of code + config. Backend and frontend split so each stays
reviewable. Money arithmetic and the pricing engine are the highest-risk surface and get the
most test coverage (§14 makes pricing tests non-negotiable).

Dependency graph:
```
Phase-1 models ─ T1 (cart/coupon/shipping models) ─┬─ T3 (pricing) ─┬─ T4 (cart API)
                                                    │                └─ T8 (checkout)
                 T2 (order models) ────────────────┴─ T8            
T1 ── T5 (shipping svc) ── T8                       
T2 ── T6 (payments) ── T8, T10                      
T7 (notifications) ── T8                            
T2 ── T9 (tracking/guest lookup)                   
T2, T6 ── T10 (admin orders)                       

Frontend:  T4→T11 (cart)   T8/T5/T6→T12 (checkout)   T9→T13 (tracking)   T10→T14 (admin)
T15 (verification + docs) depends on all.
```

### T1 — Cart, Coupon and Shipping models + migration
- **Files:** `backend/app/models/cart.py` (`Cart`, `CartItem` — `product_variant_id` **or**
  `design_id` per §3, `design_id` nullable + unused until Phase 3; `quantity`, computed
  `unit_price`/`line_total` integer dirham, nullable `personalization_set_id` column present
  but unused until Phase 6), `models/commerce.py` (`Coupon`, `ShippingZone`, `ShippingRate`),
  `models/__init__.py` (register), additive Alembic migration.
- **Spec:** §3 (Cart/CartItem, Coupon, ShippingZone, ShippingRate), §2 (integer money), §10
  (shipping model), §13 (guest carts — `Cart.user_id` nullable, tied to session otherwise).
- **Depends on:** Phase-1 T3 models.
- **Verify:** `alembic upgrade head` then `downgrade base` round-trip clean on `nibras_dev`;
  money columns integer; UUID PKs on customer-facing rows (Cart, Order later); the CartItem
  variant/design XOR is enforced (CHECK or documented) ; migration `tests/test_models.py`
  additions assert the new table set.

### T2 — Order models + migration
- **Files:** `backend/app/models/order.py` (`Order` — UUID PK, `order_number` unique,
  customer detail columns incl. the phone used for guest lookup, `status` enum, totals
  breakdown columns `subtotal`/`shipping`/`tax`/`discount`/`grand_total` integer dirham,
  `payment_method`/`payment_status`/`shipping_method`; `OrderItem` — frozen snapshot incl.
  `design_json` JSONB (null in Phase 2) + frozen `price_breakdown` JSONB; `OrderEvent` — audit
  trail with `from_status`/`to_status`/`actor`/`note`), status + payment enums as non-native
  enums with CHECK (matching T3's Phase-1 pattern), additive migration.
- **Spec:** §3 (Order/OrderItem/OrderEvent), §8 (status machine), §2 (integer money), §13.8
  (phone stored for lookup).
- **Depends on:** T1.
- **Verify:** migration round-trips; enums CHECK-constrained; `OrderItem` has JSONB snapshot
  columns; model test asserts the table set + enum values.

### T3 — PricingService + `POST /pricing/quote`
- **Files:** `backend/app/services/pricing.py` (the sole pricing formula — Rule 2),
  `schemas/pricing.py` (`QuoteRequest`, `PriceBreakdown` with an **itemised** list of line
  components + subtotal/discount/tax/shipping/grand_total), `api/pricing.py` (`POST
  /pricing/quote`), `core/ratelimit.py` (minimal Redis token-bucket — see Q11), reconcile the
  money-scale reader to the DB Setting.
- **Behaviour:** quantity tiers resolved from `PriceTier` rows (Rule 4); coupon lookup +
  validation + discount; **standard-product path only** in Phase 2 (variant `base_price +
  price_delta`), architected so the §4 configured-stole surcharges (method, printed area,
  press pass, fonts, personalization, setup/rush fees) plug in as additional breakdown lines
  in Phase 3 without rewrites; all arithmetic integer dirham, **banker's rounding once at the
  end**; cache inventory lookups in Redis (§4); idempotent + cheap.
- **Spec:** §4 (whole section), §2, §13.4 (rate-limit quote).
- **Depends on:** T1.
- **Verify (non-negotiable — §14):** `tests/test_pricing.py` — **tier boundary cases**
  (qty at each `min_qty`/`max_qty` edge, open-ended top tier, gaps), coupon percent + fixed +
  min-order + expired/inactive rejection, banker's-rounding half-even cases, breakdown sums to
  grand_total, unknown/inactive variant rejected with a code, Redis cache hit path. Rate-limit
  returns 429 with a code past the threshold.

### T4 — Cart API
- **Files:** `backend/app/api/cart.py`, `schemas/cart.py`, `services/cart.py`. Endpoints:
  `GET /cart` (current session/user cart), `POST /cart/items` (add variant + qty),
  `PATCH /cart/items/{id}` (qty), `DELETE /cart/items/{id}`, `POST /cart/coupon` /
  `DELETE /cart/coupon`. Each mutation **re-validates** the line server-side (variant exists,
  active, in stock — Rule 3 precursor) and recomputes `unit_price`/`line_total` via the T3
  `PricingService` (never trusts a client price). CSRF-guarded (reuses T4 `deps.require_csrf`);
  works for guest sessions.
- **Spec:** §3 (Cart/CartItem), §4 (re-price), §13.1 (re-validate), §13.2 (never trust price).
- **Depends on:** T3.
- **Verify:** pytest — add/update/remove; totals come from PricingService not the request;
  out-of-stock/inactive variant rejected with a code; coupon apply/remove reflected in totals;
  guest cart persists across requests in the same session.

### T5 — Shipping service + options API + seed data
- **Files:** `backend/app/services/shipping.py` (resolve `ShippingZone` by city/region →
  applicable `ShippingRate`s: flat, free-above-threshold, **in-store pickup = zero cost**;
  COD surcharge/cap surfaced per zone — see Q9/Q10), `api/shipping.py` (`POST
  /shipping/options` for a cart + address), extend `backend/scripts/seed.py` with demo zones,
  rates, a pickup option, and one demo `Coupon`.
- **Spec:** §10 (shipping zones × rates, pickup), §11 (shipping data), §16 (seed).
- **Depends on:** T1.
- **Verify:** pytest — a Tripoli address resolves its zone + rate; free-above-threshold kicks
  in past the subtotal threshold; pickup returns zero; unknown region falls back per Q9. Seed
  runs idempotently (existing T7 pattern) and produces at least one shippable zone + a coupon.

### T6 — Payment providers (interface + bank transfer / COD / pickup + card stub)
- **Files:** `backend/app/services/payments/` — `base.py` (`PaymentProvider` ABC with
  `initiate()`, `verify()`, `refund()`), `bank_transfer.py` (returns account details for
  display; **receipt upload → `StorageBackend` URL only**, magic-byte validated; admin marks
  verified), `cod.py` (per-zone surcharge + order cap from DB), `pickup.py` (cash on pickup),
  `card_stub.py` (leaves a hosted-gateway seam, no real integration — §10), a registry
  selecting a provider by method. Payment state persisted per Q5.
- **Spec:** §10 (payments, all three real methods + card stub), §13.3 (no base64), §13.6
  (magic-byte validation).
- **Depends on:** T2.
- **Verify:** pytest — provider registry returns the right impl by method; bank-transfer
  receipt persists a URL (asserted not base64), non-image → 415; COD surcharge added and order
  over the cap rejected with a code; `verify()`/`refund()` transition payment_status; card
  stub is inert but present.

### T7 — Notification channel interface + WhatsApp/SMS/Email stubs + bilingual templates
- **Files:** `backend/app/services/notifications/` — `base.py` (`NotificationChannel` ABC
  `send(template, recipient, context)`), `whatsapp.py`/`sms.py`/`email.py` **stubs** (log/
  enqueue, no live send in Phase 2), a bilingual template source (see Q4) keyed by template
  name + locale, chosen by the customer's language. Channel selection abstract.
- **Spec:** §10 (notification abstraction, WhatsApp/SMS/Email, bilingual by preference), §12.
- **Depends on:** Phase-1 (config/logging).
- **Verify:** pytest — `send()` dispatches to the selected stub; template resolves in `ar` and
  `en` with context interpolation and falls back gracefully on a missing translation; no live
  network call; PII redaction (§13.7) covers recipient phone/email in logs.

### T8 — Checkout & order creation
- **Files:** `backend/app/api/checkout.py`, `services/checkout.py`, `schemas/checkout.py`.
  Flow: validate the cart + address + shipping + payment method; **re-price every line from
  scratch** via T3 (`409 Conflict` + fresh breakdown if the client total differs, §4); freeze
  each line into `OrderItem` (product/variant snapshot + `price_breakdown`, `design_json` null
  in Phase 2 — orders never dereference live catalogue, §3); generate `order_number` (Q8);
  write the initial `OrderEvent` (`draft → awaiting_payment`); initiate payment via the T6
  provider; send the confirmation notification via T7; compute tax per Q2. CSRF-guarded; works
  for guests.
- **Spec:** §4 (re-price + 409), §3 (frozen snapshots), §8 (initial transition + OrderEvent),
  §10, §13.2.
- **Depends on:** T2, T3, T5, T6, T7.
- **Verify:** pytest — happy path creates an Order with a unique number, frozen OrderItems, an
  OrderEvent, `payment_status=awaiting`/pending; a **tampered client price** yields 409 with
  the recomputed breakdown (the §15 acceptance clause); out-of-stock at checkout rejected;
  order totals = pricing engine output; guest checkout stores the phone.

### T9 — Order tracking + guest lookup API
- **Files:** `backend/app/api/orders.py` (public), `schemas/order.py`, `services/orders.py`.
  Endpoints: `POST /orders/lookup` (**order_number + phone**, §13.8 — never number alone),
  `GET /orders/{order_number}` gated by the lookup token/session, returning the order +
  itemised breakdown + `OrderEvent` status history. Authenticated customers see their own
  orders too.
- **Spec:** §13.8 (guest lookup), §8 (status history), §11 (tracking).
- **Depends on:** T2.
- **Verify:** pytest — correct number+phone returns the order; wrong phone → generic not-found
  code (no enumeration leak); status timeline returned in order; base64/PII not leaked.

### T10 — Admin order management API
- **Files:** `backend/app/api/admin/orders.py` (`require_role(admin|production_staff)` per
  §11), `services/admin_orders.py`, `schemas/admin_order.py`. Endpoints: order queue grouped/
  filterable by status **and payment method** (§11), order detail (customer, itemised
  breakdown, snapshots), **mark bank-transfer payment verified** (→ `payment_confirmed`,
  drives §10 flow), status transition endpoint validating the §8 state machine and writing an
  `OrderEvent` (mandatory note on cancellation, §11), each transition fires a T7 notification.
- **Spec:** §8 (transitions + events), §10 (payment verify), §11 (queue/detail/RBAC).
- **Depends on:** T2, T6.
- **Verify:** pytest — non-admin blocked; queue filters by status/method; verifying a receipt
  moves payment_status + writes an event; an illegal transition is rejected; cancellation
  without a note is rejected; notification fired (stub asserted).

### T11 — Cart UI (frontend)
- **Files:** `frontend/app/[locale]/cart/page.tsx`, `components/cart/*`, `lib/api/cart.ts`
  (Zod mirror + fetchers), add-to-cart control on the product page. Displays line items,
  quantities, the **itemised breakdown from the quote API** (display-only — Rule 2), coupon
  entry. All strings in message files; logical Tailwind only.
- **Spec:** §4 (breakdown display), §12, §15 (cart step of the purchase flow).
- **Depends on:** T4.
- **Verify:** add a seeded standard product → cart shows server-computed totals; quantity
  change re-quotes; coupon updates the discount line; RTL correct in `/ar`; no client math.

### T12 — Checkout UI (frontend)
- **Files:** `frontend/app/[locale]/checkout/page.tsx`, `components/checkout/*`,
  `lib/api/checkout.ts` + `shipping.ts` + `payments`. Address form, shipping-method selection
  (from T5), payment-method selection (bank transfer w/ account details + **receipt upload
  widget**, COD, pickup — §10), place-order → on **409** show the fresh breakdown and require
  re-confirm (§4). Bilingual, logical Tailwind, receipt upload sends multipart (no base64).
- **Spec:** §4 (409 re-confirm), §10 (payment/shipping UI, polished bank-transfer flow), §12.
- **Depends on:** T8, T5, T6.
- **Verify:** guest completes checkout of a standard product → receives an order number; a
  simulated stale price triggers the 409 re-confirm UI; receipt upload persists a URL; RTL ok.

### T13 — Order confirmation + tracking UI (frontend)
- **Files:** `frontend/app/[locale]/orders/track/page.tsx` (guest lookup form: order# +
  phone), order confirmation page, order-detail/status view, `lib/api/orders.ts`. Bilingual
  status labels from message files; numerals via the existing formatter.
- **Spec:** §13.8 (lookup), §8 (status timeline), §12, §15 (tracking clause).
- **Depends on:** T9.
- **Verify:** after checkout, the confirmation shows the order number; tracking by number +
  phone returns the order and status history; wrong phone shows a localized not-found.

### T14 — Admin order UI (frontend)
- **Files:** `frontend/app/[locale]/admin/orders/*`, `components/admin/orders/*`,
  `lib/api/admin-orders.ts`. Order queue (filter by status/method), order detail with itemised
  breakdown + snapshots, **mark payment verified**, status-transition controls (mandatory
  cancellation note). Reuses T10 API + the Phase-1 admin auth/CSRF plumbing.
- **Spec:** §11 (queue/detail/transitions/RBAC), §12.
- **Depends on:** T10.
- **Verify:** admin verifies a bank-transfer receipt → status advances on the storefront
  tracking view; an illegal transition is blocked; cancellation requires a note; RTL ok.

### T15 — Phase-2 verification + docs + BUILD_STATE
- **Files:** finalise any `.env.example`/`Makefile` additions (e.g. notification/payment stub
  config keys); append Phase 2 to `docs/BUILD_STATE.md`; update `docs/CONVENTIONS.md` if a new
  convention emerged (e.g. money-rounding helper, template source).
- **Spec:** §15 acceptance, §16.
- **Depends on:** all.
- **Verify — live §15 Phase-2 acceptance** on `nibras_scratch` (mutations via
  `make dev-api-scratch`, CONVENTIONS §3): a **guest completes a purchase of a standard product
  end to end, receives an order number, and tracks it by number + phone**; a **tampered
  client-side price is rejected server-side (409)**; **pricing unit tests pass including tier
  boundaries**; `make test` + `make lint` + `make build` green.

**Deferred out of Phase 2 (do not build now):** the configurator / canvas / Fabric / Zustand
and any `design_id` cart line or configured-stole pricing terms (Phase 3); upload-order
preflight + ClamAV + `UploadedAsset` (Phase 7 / §9); production files + proof generation +
proof-approval gate (Phase 4 / §8 — standard products don't produce artefacts); bulk
personalisation / `personalization_set_id` behaviour (Phase 6 / §7 — column present, unused);
admin **reports** (revenue/method-mix/abandoned sessions, §11 — Phase 7 or later); shipping-
zone / coupon **admin CRUD UI** (seed + API suffice for acceptance; add later like Phase-1
category CRUD — see Q13); full rate-limiting/Sentry/signed-URL hardening (Phase 7, except the
minimal quote limiter in Q11); live payment/notification integrations (stubs only).

---

## 4. Open ambiguities (questions + recommended answers)

Recommended answer first. Resolve Q1–Q4 before T1/T3; the rest before their task.

> **Q1–Q6 + Q8 RESOLVED (2026-08-18)** — the recommended answer for each was adopted. See
> BUILD_STATE "Phase 2 decisions (2026-08-18, …)". Q7, Q9–Q13 remain open (resolve before
> their task).

**Q1 — CartItem for a standard product with no variant.** — **RESOLVED: recommendation adopted.** §3 says `CartItem` references
`product_variant_id` **or** `design_id`. A `standard` product may have no variant row.
*Recommended:* require every purchasable standard product to have at least one (default)
`ProductVariant`; the cart line always references a variant. Extend the T7 seed so the standard
products (classic stole already has 3; ensure the cap has ≥1) are purchasable. Keeps CartItem
faithful to §3. *Alternative:* add a nullable `product_id` to CartItem — a schema deviation;
avoid unless you object.

**Q2 — Tax base and source.** — **RESOLVED: recommendation adopted.** §3 Order carries a `tax` total; T7 seeded `tax.rate_percent` +
`tax.vat_number` Setting rows. The base isn't specified.
*Recommended:* compute tax as `round_half_even(rate_percent × (subtotal − discount))` — i.e. on
the discounted goods subtotal, **shipping not taxed** — with the rate read from the
`tax.rate_percent` **Setting** (Rule 4). Also make the PricingService read the **minor-unit
scale from the `currency.minor_unit_scale` Setting**, resolving the Phase-1 "two backend
currency sources" gap. Confirm the base (goods-only) now so seed prices and totals agree.

**Q3 — Order lifecycle states for a non-manufactured (standard) product.** — **RESOLVED: recommendation adopted.** §8's machine
includes `proof_sent`/`proof_approved`/`in_production`/`quality_check`, which are configured-
design concerns.
*Recommended:* keep the full §8 enum, but a **standard** order skips the proof + production
states: `awaiting_payment → payment_confirmed → ready_for_pickup | shipped → completed` (plus
`cancelled`/`refunded`). The proof gate and production states activate for configured/upload
orders in Phase 3/4. The T10 transition validator encodes which transitions are legal per order
composition.

**Q4 — Where do backend bilingual notification templates live?** — **RESOLVED: recommendation adopted.** §10/§12 require bilingual
templates chosen by customer language, but next-intl message files are a frontend concern.
*Recommended:* a backend-owned template registry (`services/notifications/templates/` as
`ar`/`en` JSON or Python dicts keyed by template name), selected by the order's language, with
graceful fallback — mirroring the frontend "strings in message files, no literals" rule on the
server side. Not shared with next-intl (different runtime).

**Q5 — How is payment state persisted?** — **RESOLVED: recommendation adopted (`Payment` table; logged as a deviation).** §3 lists `payment_method` + `payment_status` on
`Order` but no `Payment`/receipt table.
*Recommended:* keep `payment_method`/`payment_status` on `Order` (per §3) and add a minimal
`Payment` row per order to hold provider metadata, the **receipt URL**, verifier, and verified-
at timestamp — cleaner audit than stuffing columns onto `Order`, and it gives the card-gateway
stub a home. Flag as a **modelling addition beyond §3's explicit list** in BUILD_STATE
"Deviations". *Alternative:* a nullable `receipt_url` + `verified_by`/`verified_at` on `Order`
(fewer tables, weaker audit). Pick based on how much payment history you want.

**Q6 — Coupon fields.** — **RESOLVED: recommendation adopted (percent = whole int 0–100; fixed = dirham).** §3 lists `Coupon` with no fields.
*Recommended:* `code` (unique), `discount_type` (`percent` | `fixed_amount`), `value`,
`min_order_total` (nullable), `max_uses` / `used_count`, `starts_at` / `expires_at` (nullable),
`is_active`. Percent value is basis points or an integer percent (store canonically). All
validation server-side in the PricingService (Rule 4).

**Q7 — Which product types can be purchased in Phase 2?** The cart line is variant-based; upload
preflight is Phase 7 and configured designs are Phase 3.
*Recommended:* Phase 2 accepts **standard** (variant) line items only. Adding an `upload` or
`configurable` product to the cart is rejected with a specific code until its phase lands. The
acceptance criterion is a standard product, so this is sufficient and keeps scope tight.

**Q8 — Order-number format + concurrency.** — **RESOLVED: recommendation adopted (`NB-YYYY-NNNN`, per-year row-locked counter).** §3 example: `NB-2026-0417`.
*Recommended:* `NB-{YYYY}-{seq:04d}` where the sequence resets per year, backed by a **Postgres
sequence or a row-locked counter** (not a `COUNT(*)+1`, which races under concurrent checkout).
Confirm the prefix (`NB`) and zero-padding width.

**Q9 — Shipping rate model + weight.** §10 allows flat / weight-based / free-above-threshold,
but §3's `Product` has no weight column.
*Recommended:* Phase 2 implements **flat**, **free-above-threshold**, and **pickup**; defer
**weight-based** (no weight data exists and standard-product acceptance doesn't need it) rather
than adding a weight column speculatively. `ShippingRate.rate_type` enum leaves room. Also
define the fallback when an address matches no zone: *recommended* — a default/national zone
rather than blocking checkout.

**Q10 — COD surcharge + order cap location.** §10: "configurable per-zone surcharge and an order
cap."
*Recommended:* `cod_surcharge` + `cod_max_total` columns on `ShippingZone` (per-zone, as the
spec says), read at pricing/checkout time (Rule 4). A global default in a Setting is the
fallback when a zone leaves them null.

**Q11 — Rate-limiting now or Phase 7?** §13.4 wants Redis-backed rate limits on quotes, saves,
uploads, and the shared-link form.
*Recommended:* implement a **minimal reusable Redis limiter now, applied to the public
`POST /pricing/quote`** (unauthenticated + cheap to abuse) and the receipt upload; defer the
full policy (design saves, shared-link form — those endpoints don't exist yet) to Phase 7. This
avoids shipping a wide-open public pricing endpoint while keeping scope contained.

**Q12 — Guest cart identity.** Guest sessions exist (Phase-1 Q4) but carts need an owner.
*Recommended:* a guest `Cart` is keyed to the Redis session id (or a `Cart.session_id` column);
an authenticated user's cart is keyed to `user_id`. On login, merge the guest cart into the
user cart (or adopt it). Confirm whether login-time merge is in scope for Phase 2 — *recommended
yes, minimal* (adopt guest cart if the user has none), else defer.

**Q13 — Shipping-zone / coupon admin CRUD UI in Phase 2?** §11 lists them under admin.
*Recommended:* **defer the admin CRUD UI**; seed the zones/rates/coupon (T5) and rely on the
API + seed for acceptance, exactly as Phase 1 deferred category CRUD. The order-management
admin UI (T14) is in scope because the bank-transfer verify flow (§10) needs it. Bring shipping/
coupon CRUD forward only if you want to demo editing them.

---

*Next step: resolve Q1–Q4 (and Q5/Q6/Q8 before T1/T2), then implement tasks in dependency order
via `/task`. No implementation was done in this session.*
