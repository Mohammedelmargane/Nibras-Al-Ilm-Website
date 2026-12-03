# Phase 7 — review decisions

**Date: 2026-09-04.** Decisions taken at the review of `docs/phases/phase-7.md`, which posed
twenty-three open questions (Q1–Q23). Six were answered; this file records those six and is the
input to the next session.

Written for someone with no prior context. Each entry gives the question as it was asked, the
decision, one line of reasoning, and — where it matters — what was actually found in the codebase
when the decision was applied, which in three cases was not what the question assumed.

The remaining questions in `docs/phases/phase-7.md` §4 are **still open** and are not affected by
anything here.

**This file has grown since.** D1–D7 are the review's six plus D7; **D8 onward were taken during the
tasks themselves**, each stamped with the date and the task that raised it — some answering a
planned question (D8/Q2, D10/Q4, D11/Q5, D14/Q6, D15/Q7, D20/Q11, D22/Q13, D23/Q18), some `(new)`,
surfaced by writing the code. Read the whole file, not the six the paragraph above promises.

---

## D1 (Q10) — Remove the `viewer` role

**Question.** SPEC §11 lists three staff roles: `admin`, `production_staff` (scoped in a
parenthesis to "order queue and files only"), and `viewer` — which the spec names and never
defines. `UserRole.viewer` existed in the code and no route accepted it. Keep the role, or remove
it?

**Decision. Removed.** The role is gone from the enum, from the database CHECK constraint, and from
the two tests that referenced it.

**Reasoning.** There is no admin user-management router, so a `viewer` account could only ever be
created by hand-written SQL, and user management is not in Phase 7 — a role that cannot be created
is not a role.

**Authorised by:** the product owner's Phase-7 review instruction of 2026-09-04, Task 1 — *"remove
the viewer role … A role that cannot be created is not a role. Remove it"* — which named the role
enum, the DB check constraint, the guards, the tests and the seeds, and asked for an Alembic
migration by name. **It reverses the 2026-09-02 disposition** in commit `087a946`, which had
recorded the gap and deferred the scope question with no enum or guard change. The reversal was
instructed; raising the contradiction *before* acting on it was the step that was missed.

**What was found when applying it.** **Zero rows** carry `viewer` in any database — a count that
was run, not an assumption: `SELECT count(*) FROM "user" WHERE role = 'viewer'` read-only against
every configured database, on **2026-09-02** (by the audit), **2026-09-04 before the migration was
written**, and **2026-09-04 after it was applied**. Every run returned 0 (`nibras_dev` holds one
user, `admin`; `nibras_test` none; `nibras_scratch` one, `admin`). So the migration converts no
data, nobody is locked out, and the removal is cheap to reverse. It tightens the `user_role` CHECK
constraint, which means it will **fail loudly** rather than silently converting if it is ever run
against a database that does hold a `viewer` row — the safe direction, and a deliberate choice
rather than an oversight.

**If this is ever reversed:** re-adding a role is a one-line enum change plus a constraint
migration. The expensive half — the user-management router that would let the shop create such an
account — does not exist and would be the actual work. See `docs/phases/phase-7.md` §5, which
carries that router as deferred with its trigger.

---

## D2 (Q9) — Customer PII is admin-only

**Question.** May a read-only staff role see customer PII — name, phone, email, delivery address —
on order detail, or only order and production data?

**Decision, recorded as a standing rule.**

> **Customer PII (name, phone, email, delivery address) is never exposed to any non-admin role.**
> A future read-only role gets order volumes, statuses, methods, quantities, line totals and
> production queues — identities are not part of that surface.

**Reasoning.** Revenue reporting and production scheduling — the work a read-only role would exist
to do — need no phone numbers, so withholding them costs nothing and removes the question entirely.

**Why it is recorded even though D1 removed the role that prompted it.** The rule is about the
*shape of any future read-only surface*, not about `viewer` specifically. §11's reporting dashboard
is still unbuilt (`docs/phases/phase-7.md` T17/T18), and whoever builds it needs this written down
before they design the response schemas, not after.

**Pinned alongside it, and not subject to revision:** production-file downloads stay
`admin | production_staff`. §11 scopes `production_staff` to "order queue and files only"; a
read-only observer has no business pulling cut files and transfers.

### Audit of the existing order and quote response schemas (2026-09-04)

Every Pydantic response model carrying a customer identity field, traced to the route that returns
it and the guard on that route. **Nothing was changed** — a public contract is not altered silently
to satisfy a rule written after it.

| Response model | Identity fields | Route | Guard | Verdict |
|---|---|---|---|---|
| `PriceBreakdown`, `QuoteLineOut` (`schemas/pricing.py`) | **none** | `POST /pricing/quote` | public, rate-limited | **clean** — the quote surface carries no identity field at all |
| `ProofOut` (`schemas/proof.py`) | **none** | `GET /proof/{token}` | opaque token | **clean** — deliberately carries order number, status and stole facts only |
| `OrderDetailOut` (`schemas/order.py:99`) | `customer_name`, `shipping_address` | `POST /orders/lookup`, `GET /orders/{n}` | ownership: own `user_id`, or a phone-verified lookup grant (§13.8); generic 404 otherwise | **clean** — the customer's own data, and the schema already omits the stored phone and email (§13.7) |
| `UserOut` (`schemas/auth.py`) | `full_name`, `phone` | `/auth/*` | own session | **clean** — own profile |
| `AdminOrderListItem` (`schemas/admin_order.py:33`) | `customer_name` | `GET /admin/orders` | `admin \| production_staff` | **FINDING** |
| `AdminOrderDetailOut` (`schemas/admin_order.py:99`) | `customer_name`, `customer_email`, `customer_phone`, `shipping_address` | `GET /admin/orders/{n}` + the two mutation routes | `admin \| production_staff` | **FINDING** |
| `AdminUnitOut` (`schemas/admin_order.py:65`) | `field_values` — graduates' names, i.e. **third parties'** PII | same router | `admin \| production_staff` | **FINDING (weaker)** |

**The finding, stated plainly: `production_staff` is a non-admin role and it currently sees full
customer PII** — name, email, phone and delivery address — on order detail, and a customer name on
the queue. Under D2 as written, that is a violation.

**It was not changed, and it should not be changed without a decision, for three reasons.**

1. **It is deliberate, not an oversight.** `schemas/admin_order.py:71` documents it in as many
   words: staff *"see the phone number the §13.7 tracking view redacts"*, because they match a
   table row against a directory on the press-floor machine. The `AdminOrderDetailOut` field group
   carries its own comment saying the same.
2. **§11 is ambiguous here, in the same way it was ambiguous about `viewer`.** It scopes
   `production_staff` to "order queue and files only" without saying whether the queue includes the
   name and address needed to actually ship the parcel. A shop floor that cannot read a delivery
   address cannot dispatch an order.
3. **Changing it is a product decision with an operational cost**, not a lint fix. It would mean
   either splitting `AdminOrderDetailOut` into an admin view and a staff view, or giving
   `production_staff` a redacted detail route — real work, and work that could stop the shop
   fulfilling orders if the redaction is drawn in the wrong place.

**The open question for the product owner, therefore:** *does D2's "non-admin role" mean
`production_staff` too, or only future read-only roles?* D2's own second sentence ("future
read-only roles get order volumes, statuses, and production queues — not identities") reads as
though read-only roles were the subject, which would leave `production_staff` outside the rule and
the current behaviour correct. Until that is answered, the rule is unambiguous and binding for any
**new** surface — which is what it was written for, and which the unbuilt T17/T18 reporting
dashboard must follow.

---

## D3 (Q3) — The `print-your-design` product gets variants

**Question.** The seeded `print-your-design` product (`ProductType.upload`) has no
`ProductVariant` rows, so nothing can price it. Does an upload line hang off a variant, like every
other product, or off the product directly?

**Decision. Off a variant, like every other product.** Three size variants were seeded (A4/A3/A2)
using the existing `_replace_variants` shape and the existing `price_delta` mechanism. No second
pricing mechanism was introduced and the schema was not extended.

**Reasoning.** `PricingService` resolves a unit base through `VariantPricing`
(`backend/app/services/pricing.py:446`) and inventory hangs off variants; a product-level line would
need a parallel pricing path for no gain.

**What was found when applying it — this is not yet finished, and the remainder is a decision, not
work.** Seeding the variants is necessary but **not sufficient**: the quote path refuses the
product one step earlier, at `backend/app/services/pricing.py:532`, which raises
`ItemNotPurchasable` for any product whose type is not `standard`. That gate is a deliberate
Phase-2 decision (Q7 of that phase), not an oversight.

So the upload product is now correctly *modelled* and still not *purchasable*. Verified against
`nibras_scratch` after a `make scratch-reset`, calling the same `pricing_service.quote` the
`POST /pricing/quote` route calls:

```
product type = upload, base_price = 95000
variants seeded = 3: ['PRINT-UPLOAD-A2', 'PRINT-UPLOAD-A3', 'PRINT-UPLOAD-A4']
  qty=1   REFUSED: ItemNotPurchasable: upload
  qty=20  REFUSED: ItemNotPurchasable: upload
```

**Lifting that gate was deliberately not done, and is the remaining decision.** It belongs to
Phase 7's T5 (`docs/phases/phase-7.md`), which must lift it in the cart and checkout paths at the
same time and attach the artwork reference the gate currently makes it impossible to forget.
Lifting it in the quote path alone would report a price for a line that cannot be added to a cart,
and would price artwork-less upload lines — exactly the Rule-3 surface T5 exists to build.

**What is left to do, when T5 runs:** admit `ProductType.upload` at `pricing.py:532`, in the same
change that gives an upload line its `uploaded_asset_id` and its cart-add and checkout
re-validation. One line of the three is in pricing; the other two are the point.

---

## D4 (Q1) — The placement fix migrates nothing, but must fail legibly

**Question.** Phase 7's T1 fixes the default text placement (an alef's ascender overshoots the
panel by 0.104 mm, so the ink lands off-panel — see `docs/phases/phase-7.md` §1 item 1). The fix
changes where every new text object lands. What happens to designs already saved under the old
behaviour?

**Decision. Nothing is migrated.** An affected design fails at its next quote.

**Reasoning.** A migration that rewrote saved coordinates would move customers' artwork without
asking; every design is already re-validated on every quote and again at checkout (§13.1), so the
truth arrives on its own — it just has to arrive legibly.

**The condition attached to the decision.** The failure must be an explicit, catchable error naming
the design and telling a non-technical person what to do — re-open it in the editor and save it
again. Not a traceback, not a silent wrong price, not a generic 500.

### The count, taken before anything was changed (read-only, 2026-09-04)

| database | designs | …carrying ≥1 text object | of those, referenced by an order | not referenced |
|---|---|---|---|---|
| `nibras_dev` | 0 | 0 | 0 | 0 |
| `nibras_test` | 0 | 0 | 0 | 0 |
| `nibras_scratch` | 0 | 0 | 0 | 0 |

**Zero everywhere — but read the caveat, because one of those zeros is one I created.**

* `nibras_dev` has **never held a design row**. It is the untouched development database, and its
  zero is the meaningful one: no saved design exists anywhere outside throwaway walkthrough state,
  so the decision not to migrate costs nothing that exists today.
* `nibras_scratch` **did** hold the Phase-6 T16 acceptance data — one master plus sixty derived
  designs, all carrying text, all referenced by order `NB-2026-0003`. **A `make scratch-reset`
  run while verifying D3 (Task 3) destroyed it**, an hour before this count was taken. That is what
  the scratch database is for (the Makefile calls it "the throwaway scratch DB"; CONVENTIONS §3
  keeps mutating runs off `nibras_dev` precisely so it can be reset), and the T16 run is repeatable
  from `e2e/class-order.spec.ts`. But the honest reading of its zero is "reset", not "never had
  any", and pretending otherwise would misrepresent the count.
* There is **no production database**, so "belongs to a real customer order" has no instances to
  count. The query defined it as *referenced by an `order_item.design_id`, or a derived
  personalisation unit on an ordered line*; had the scratch data survived, all 61 would have fallen
  on the ordered side.

**What this means for the decision: nothing changes it.** D4 was taken on the principle — a
migration must not rewrite a customer's artwork — and the count confirms there is no volume
argument on the other side either.

---

## D5 (Q22) — Model-based background removal is closed

**Question.** §5.7 offers background removal. Phase 5 shipped a plain white-background threshold
remover and deferred a model-based one to Phase 7, conditional on "sublimation photo uploads having
proven to be real demand by then". Build it now?

**Decision. Closed, not deferred a fourth time.** Reason recorded on the roadmap entry:
*deferred three times; closed rather than carried.*

**Reasoning.** The condition cannot be met before launch — there is no production traffic, so no
demand evidence can exist — and adding an ML dependency to a no-container VPS deployment for
unproven demand is the wrong trade, for the same reason it was the wrong trade a phase ago.

**Trigger that would reopen it:** sublimation photo uploads appearing in real orders. Recorded on
the roadmap entry (`docs/phases/phase-7.md` §5) as **closed with its reason**, not silently deleted.

**What was found when applying it — no code was removed, and this is important.** The model-based
remover was **never built**: there are no stubs, no dead branches, no feature flag and no
dependency for it (the backend has no ML package of any kind). What does exist is the *threshold*
remover — `remove_white_background` in `backend/app/services/assets.py:337`, its
`configurator.background_removal` Setting, and five tests — which is a **working, shipped Phase-5
feature that §5.7 requires**, not a stub for the model-based one. It was deliberately left
untouched. Removing it would have deleted a required capability. See the Task 5 report.

---

## D6 (Q19) — ADR-001's Safari desktop + iOS gate stays open

**Question.** SPEC §15 and `docs/decisions/ADR-001-arabic-text.md` make Arabic shaping verified in
**Chromium, Firefox, Safari desktop and Safari on iOS** a hard Phase-3 acceptance criterion.
Chromium 151 and Firefox 153 pass; the two Safari engines have never been tested, because no
session has had Apple hardware. It is now the oldest unmet criterion in the project (open since
2026-08-13).

**Decision. It stays open.** It is **not** accepted, **not** closed, and **no substitute test was
written** — a third HarfBuzz engine on Linux answers a different question than CoreText does, and
recording it as passing would be false.

**Reasoning.** It needs a person with a Mac and an iPhone, not a code change.

### OPEN ITEM — for the product owner to fill in

| | |
|---|---|
| **Owner** | _(blank — to be filled in)_ |
| **Target date** | _(blank — to be filled in)_ |
| **Status** | **OPEN** — untested on both Safari engines since 2026-08-13 |

**What running it involves.** On a Mac and on an iPhone, open two things:

1. `spike/arabic-canvas.html` — self-contained, needs no server and no network. It prints a results
   table and a user-agent banner.
2. The shipped `/configure` editor.

**What must be true to pass.** The four spike strings render with correct joining, ligatures and
word order; and a design centred with `measureArabicText()` visually matches centre.

**If either Safari engine fails.** Escalate to `HarfbuzzShaper` in the editor **before launch** —
the `TextShaper` seam (`frontend/lib/shaper/`, `NativeShaper` the only current implementation)
exists for exactly this drop-in.

**Do not close Phase 7 with this still marked untested.** Either it is run, or it is recorded as an
accepted launch risk with a name against it.

---

## D7 (Q24) — D2 is scoped: `production_staff` keeps what the shop floor uses, and loses the email

**Added 2026-09-04**, after the Phase-7 plan re-verification raised Q24. D1–D6 above were taken at
the review; this one answers the question that review's own audit left open.

**Question.** D2 wrote down a standing rule — *"customer PII is never exposed to any non-admin
role"* — and its audit then found that `production_staff`, a non-admin role, sees `customer_name`,
`customer_email`, `customer_phone` and `shipping_address` on `AdminOrderDetailOut`, a customer name
on the order queue, and sixty graduates' names on `AdminUnitOut`. D2's own second sentence reads as
though *future read-only roles* were its subject, which would leave `production_staff` outside it.
So: does D2 bind `production_staff`, or only future read-only roles?

**Decision. D2 is scoped to future read-only roles and to every new surface. `production_staff`
sits outside it, except for the email, which becomes admin-only.**

Concretely, on `/admin/orders/{n}` and the two mutation routes that return the same model:

| field | `admin` | `production_staff` |
|---|---|---|
| `customer_name` | visible | **visible** |
| `customer_phone` | visible | **visible** |
| `shipping_address` | visible | **visible** |
| `AdminUnitOut.field_values` (graduates' names) | visible | **visible** |
| `customer_email` | visible | **redacted — always `null`** |

**Reasoning.** The redaction has to be drawn where the work is, not where the rule reads most
cleanly. A shop floor that cannot read a delivery address cannot dispatch a parcel, and
`schemas/admin_order.py` documents the phone as a real workflow — staff match a table row against a
directory on the press-floor machine. The graduates' names are what each stole is *pressed with*, so
redacting them would make a class order unfulfillable. The email is the one contact detail no
shop-floor task uses, so it is the one that goes: the change costs the shop nothing and stops the
rule and the code contradicting each other.

**Authorised by:** the product owner, 2026-09-04, choosing "keep the phone" against the two
stricter alternatives put to them (drop the phone; drop the phone and the graduates' names). The
recommendation on record with the question was keep-address-and-name, drop-email, phone-is-your-call.

**What is unchanged and not subject to this scoping.**
- **D2 still binds every new surface unconditionally.** T17/T18's reporting schemas carry no
  identity field, whatever this says about `production_staff`.
- **Production-file downloads stay `admin | production_staff`** (pinned by D2, not revisited).
- **The §13.7 customer-facing tracking view still redacts the phone.** That redaction exists for a
  different reason — a tracking page reachable by order number plus phone must not echo the phone
  back — and is untouched.

**How it is implemented.** `services/admin_orders.build_detail` takes the caller's `role` and
withholds `customer_email` unless it is `admin`; the three routes returning `AdminOrderDetailOut`
pass it down. `role=None` redacts, so a caller that forgets to say who is asking fails closed.
A single nullable field rather than a second response model, because one field differs — and the
field was already nullable (a guest need not give an email), so the wire contract did not change and
the frontend needed no fix: `AdminOrderDetail.tsx:130` already renders nothing for a null.

**The cost, stated plainly.** A `null` email now means *either* "none on file" *or* "you are not an
admin", and nothing distinguishes them. That is recorded in the schema, the Zod mirror and here.
It is the right trade at one field; if a second and a third field ever join it, the honest shape
becomes a separate staff response model, not more nullable fields.

**Pinned by tests** (`tests/test_admin_orders.py`), by field name rather than by schema diff, so
moving the redaction to the wrong field fails: staff get `null` while the order genuinely carries an
address; staff still get the name, phone and shipping address; and the transition route redacts too,
because the redaction is applied per call site and a route that rebuilt the response without the
role would leak on exactly that path.

---

## D8 (Q2) — AI sniffs as PDF and carries its own label; EPS is its own format

**Added 2026-09-05**, during Phase-7 T2, which the plan gated on this question.

**Question.** SPEC §9 lists seven accepted artwork formats: PDF, AI, EPS, PNG, JPG, SVG, TIFF. Are
AI and EPS separate sniffed types, or aliases of PDF and PostScript?

**Decision. AI *is* PDF and is accepted as PDF, under its own display label. EPS gets its own
predicate.**

A modern `.ai` file is a PDF with a private Illustrator data block, so `core/artworktype._is_pdf`
matches it and every §9 preflight check (T3) works on it unchanged with no second code path. The
customer's `.ai` extension is recorded as `SniffedArtwork.label` — display only, so the operator
opening the file in the admin view knows it is Illustrator artwork. EPS is a genuinely different
container (`%!PS-Adobe`, or the DOS binary wrapper `C5 D0 D3 C6`) and gets its own predicate and,
in T3, its own narrower set of computable checks.

**§13.6 is not weakened by the label, and that is asserted from both directions.** The filename is
read for exactly one purpose — relabelling bytes that have *already* sniffed as PDF — and it can
never make an unacceptable file acceptable, never sets the content type and never sets the stored
extension. `tests/test_artworktype.py` pins a PNG renamed `.ai` as PNG labelled `png`, a PNG renamed
`.eps` as PNG, and a ZIP renamed `.pdf` as refused.

**The consequence for Rule 4.** The `upload.accepted_types` `Setting` carries **six** format codes
for §9's seven names, because AI is not independently switchable — removing `pdf` removes both. The
seed row's description says so, so the next reader does not read the six as a missing format.

**Authorised by:** the product owner, 2026-09-05, choosing the plan's recommendation over an
AI-specific predicate and over folding AI into PDF with no label at all.

---

## D9 (new) — an uploaded SVG is gated for active content only, not sanitised like clip art

**Added 2026-09-05**, during Phase-7 T2. Not one of the plan's numbered questions; it surfaced when
T2's note — *"the file must be sanitised the way `core/svgclipart.py` already sanitises clip art"* —
was held against what `sanitise_clip_art` actually does.

**Question.** An SVG is an executable document format, and the platform already has a sanitiser for
one. Should §9 artwork go through it?

**Decision. No — a narrower gate.** `core/artworktype` refuses a well-formed `<svg>` document that
can **execute, animate or fetch**: DOCTYPE/ENTITY declarations, the shared `ACTIVE_TAGS` set
(`script`, `foreignObject`, `style`, `iframe`, `animate*`, …), `on*` event attributes,
`javascript:` URIs, and any `href`/`xlink:href` that is not a `data:` URI or a local `#fragment`.
It **keeps** live `<text>`, gradients, filters and embedded rasters.

**Reasoning.** `sanitise_clip_art` rejects text, gradients and `<image>` outright and reduces what
survives to a closed-contour path in millimetres. That is correct for a mark a cutter must cut, and
wrong here: a customer's poster legitimately contains all three, and §9's stated posture is that
*"print customers frequently know their files are unconventional and want them printed anyway"* —
results are warnings, not blocks, except for a corrupt file. Running artwork through the clip-art
sanitiser would refuse most real print files at the door, which is a different product.

The security line is drawn at **what can reach outward or run**, and an external reference is on the
far side of it: it makes whatever renders the file fetch an address the customer chose. A `data:`
URI cannot, which is why an embedded raster — refused outright for clip art — passes here.

**One copy of the threat model.** `ACTIVE_TAGS`, `ENTITY_DECL`, `JAVASCRIPT_URI`, `HREF_ATTRS` and
`local_tag` were made public in `core/svgclipart.py` and are imported by `core/artworktype.py`; the
*manufacturing* constraints stay private to the clip-art module. A tag added to the executable set
must not have to be remembered in two places.

**Refusal shape.** `UnsafeArtwork` (code `artwork.unsafe_svg`) is **raised**, where an unaccepted
format merely returns `None` → `artwork.unsupported_type`. Two refusals, two codes, because §13.1
wants a specific error and because "we don't take PSDs" and "this file tried to run script in your
admin panel" need different things said to the customer.

**Authorised by:** the product owner, 2026-09-05, choosing "reject active content only" over full
clip-art-grade sanitisation and over deferring safety to T10's `Content-Disposition` header.

---

## D10 (Q4) — the artwork hangs off the line; the acknowledgement freezes at checkout

**Added 2026-09-05**, during Phase-7 T2. **Answered now, built in T5** — T2 adds no model. Recorded
here rather than deferred because the plan gates T2 on it and because T3's result shape is designed
against it.

**Question.** Where does an §9 uploaded artwork file attach to an order, and where does the
customer's acknowledgement of the preflight warnings live?

**Decision.** A nullable `uploaded_asset_id` FK on `CartItem` **and** on `OrderItem`, mirroring
`design_id` and `personalization_set_id` — the shape the model already uses three times. The
acknowledgement (the warning codes accepted, plus a timestamp) lives on `UploadedAsset` and is
**frozen into the `OrderItem` snapshot at checkout**.

**Reasoning.** §9 asks for a record of what the customer accepted *at the time they ordered*, and
the asset row can change afterwards — a re-run preflight, a re-upload, a threshold the shop
recalibrates. A live foreign-key read would answer "what do the warnings say now", which is a
different question from the one an order dispute asks. The same freezing discipline already governs
`OrderItem.price_breakdown` (Rule 2) and the frozen design snapshot (Rule 3).

The acknowledgement lives on the asset as well as in the snapshot so that a customer who
acknowledges, leaves and comes back to the cart does not lose it — the cart is not a place state can
be kept, because a cart line is rebuilt on every re-price.

**Not a licence to trust it.** A client-supplied "acknowledged" flag is a record that the customer
clicked, never a reason to skip a check (Rule 3). Every §9 preflight result is recomputed from the
file server-side; the acknowledgement only decides whether a *warning* stops the order, and a
corrupt file is refused regardless of what was ticked.

**Authorised by:** the product owner, 2026-09-05, choosing the plan's recommendation over holding
the acknowledgement in the snapshot alone and over deferring the question to T5.


---

## D11 (Q5) — No PDF or EPS preview, and no new rasterizer

**Added 2026-09-05**, during Phase-7 T3, which the plan gated on Q5.

**Question.** Which §9 preflight checks are computable without adding a dependency, and which are we
prepared to add one for?

**What was found.** The answer to the first half is *almost all of them*, and it was established by
probing the installed venv rather than by estimate. The render pipeline already carries `pypdf`,
`Pillow`, `cairosvg`, `fontTools` and `reportlab`, and between them:

| check | PDF | PNG/JPG/TIFF | SVG | EPS |
|---|---|---|---|---|
| effective DPI at ordered size | ✅ content-stream CTM walk | ✅ header | ✅ vector | ⛔ |
| colour mode | ✅ `/ColorSpace` + colour operators | ✅ `image.mode` | ✅ always RGB | ✅ DSC |
| bleed | ✅ raw `/TrimBox` vs `/MediaBox` | ⛔ | ⛔ | ⛔ |
| embedded fonts | ✅ `/FontDescriptor` → `/FontFile*` | ✅ n/a | ✅ never embeddable | ✅ DSC |
| transparency | ✅ `/Group`, `/ExtGState`, `/SMask` | ✅ alpha mode | ✅ `opacity` | ⛔ |
| page count | ✅ | ✅ TIFF frames | ✅ always 1 | ✅ DSC |

The **preview** is the one thing that costs something. Rasterising a PDF or an EPS page needs
Ghostscript, poppler or pdfium; the deployment box has none of them installed.

**Decision.** Ship previews for PNG/JPG/TIFF and SVG. PDF and EPS record
`{"status": "unavailable", "reason": "no_rasterizer_for_format"}`, and T7's admin view shows
format · pages · page size · colour mode instead of a picture. **No new dependency.**

**Reasoning.** §9's other five checks all work on a PDF, so a rasterizer would buy the preview and
nothing else. Each system package is an install-and-maintain obligation on a no-container Libyan
VPS — the cost Q5 itself names — and Ghostscript in particular carries a real CVE history for a
process that opens untrusted customer files.

**The cost of this decision, stated plainly.** PDF is the format most upload customers will bring,
so the admin screen is text-only for the common case. An operator can still open the customer's own
file; what they lose is the at-a-glance queue view.

**Rejected:** `pypdfium2` — a self-contained pip wheel rather than a system package, and therefore
genuinely lighter than what Q5 forbids; the product owner declined a new dependency before launch
regardless. And Ghostscript, which would also cover EPS but is the heaviest option available.

**Trigger that reopens it.** The shop asking for PDF previews. `pypdfium2` is then the cheapest
route, and `preflight.render_thumbnail` is the single function that changes — the stored record
already carries a `status`/`reason` shape that becomes `stored` with no change to any caller.

**Also settled by Q5, and applied throughout:** a check a format cannot answer emits an explicit
`not_checked` finding **with a reason**, never silence. A result always carries exactly one finding
per check. A warning list that omits what it could not inspect reads as a clean bill of health, and
§9's whole posture is that the customer is told what is known.

**Authorised by:** the product owner, 2026-09-05.

---

## D12 (new) — The ordered size lives on the variant

**Added 2026-09-05**, during Phase-7 T3. Surfaced by the task rather than inherited from the plan.

**Question.** §9's headline check is "effective DPI **at the ordered size**". The seeded upload
variants carried only display labels — `{"size_ar": "مقاس A4", "size_en": "A4"}` — and no dimensions
existed anywhere in the codebase. Where do the millimetres come from?

**Decision.** `width_mm`/`height_mm` on the three `PRINT-UPLOAD-*` variants' existing `attributes`
JSONB, read by `preflight.ordered_size(variant)`.

**Reasoning.** The ordered size is a property of the variant that names it. `attributes` is already
a free-form JSONB dict serialised straight through `schemas/catalogue.py` to the storefront, so
there was no migration and no schema change, and T6's widget reads the same numbers the DPI check
uses — one source, nothing to drift. The alternative is the preflight service knowing that A4 is
210×297, which is a hardcoded rule of exactly the kind Rule 4 exists to prevent. (The ISO 216
dimensions themselves are a physical paper standard, not a shop rule; what Rule 4 forbids is the
*mapping from a SKU to them* living in code.)

**Rejected:** a `upload.print_sizes` Setting mapping SKU → mm — it splits one fact across two rows
and breaks silently the moment T16's admin UI renames or adds a variant. And real columns on
`ProductVariant`, which would be meaningless NULLs on every stole and colour variant in the
catalogue: the schema paying for one product type.

**Guarded by** `test_seeded_upload_variants_carry_their_printed_size`, which asserts through
`preflight.ordered_size` rather than against the raw JSON, so a seed that stored the numbers under
different keys still fails.

**Authorised by:** the product owner, 2026-09-05.

---

## D13 (new) — The §9 warnings' wording ships with the backend that emits it

**Added 2026-09-05**, during Phase-7 T3.

**Question.** T3 is a backend task and T6 builds the widget that renders the findings. Should T3
also write the Arabic and English wording, or leave it to the task that can see the layout?

**Decision.** T3 writes both. The `Preflight` bag landed in `frontend/messages/{ar,en}.json`, and
`test_message_parity` grew a third invariant over it: every check × every severity, plus the one
hard block, answerable in both locales, with no wording for a code nothing can raise.

**Reasoning.** §9 requires *a record of the customer's acknowledgement of each warning*. A finding
whose code has no wording therefore reaches the customer as a bare machine key beside a checkbox
asking them to accept it — worse than no warning at all, because they are being asked to consent to
something unreadable. Rule 5 also asks these to read naturally in Arabic rather than as translated
engineering strings, and that is easier to get right beside the code computing the numbers than a
task later. T6 becomes pure rendering.

**The precedent this follows.** `test_message_parity` exists because T8 added a production-file kind
and both message files stayed as they were, leaving the master index labelled `master_index` on the
staff panel for two tasks. The same failure was available here, with a customer on the other end of
it instead of an operator.

**Authorised by:** the product owner, 2026-09-05.

---

## D14 (Q6) — A pending virus scan gates staff access, never checkout

**Added 2026-09-05**, during Phase-7 T4. Answers the plan's Q6, which gated T4.

**Question.** §9 says *"run a virus scan before the file is accessible to staff."* Does an unfinished
scan also block the customer from checking out?

**Decision. Only staff access.** A customer completes checkout while their artwork is still
`pending`. What is refused is the **manufacturing render** and the **`in_production` transition** —
the two places today where those bytes reach the shop floor. `infected` quarantines the object and
refuses both permanently.

**Reasoning.** §9's own words draw the line at staff, and the scan is asynchronous by design (it
runs in the RQ worker, because a 50 MB PDF through a signature database is not a thing to do while a
customer waits). Blocking checkout on it would turn a slow scanner — or a worker that is briefly
down — into a lost sale, for no security gain: nothing has been handed to anyone yet at the moment
of checkout.

**What is deliberately outside the gate: the customer's proof.** `services/proof.render_proof`
renders through `production._item_artefacts`, so gating the shared image-resolution step would block
the §8 `proof_sent` transition too. That is a customer-facing step showing the customer their own
file, and refusing it would be this question's rejected answer arriving through the side door. The
gate therefore sits on `generate_for_order` — the manufacturing artefacts, which are what staff
download — and not on `_resolve_images`.

**Authorised by:** the product owner, 2026-09-05.

---

## D15 (Q7) — ClamAV is required in production, optional in development, and absent means *fail closed*

**Added 2026-09-05**, during Phase-7 T4. Answers the plan's Q7, which gated T4.

**Question.** Is ClamAV a hard deployment dependency?

**Decision. Required in production, optional in development.** A `VirusScanner` ABC with
`ClamdScanner` and `NullScanner`, selected by `VIRUS_SCAN_ENABLED` — the same shape as
`PaymentProvider` and `NotificationChannel`. **`NullScanner` does not mark files clean.** It reports
a non-retryable error, the asset stays `pending`, and the §9 gate refuses `pending`.

**Reasoning.** The whole value of a default is which way it fails. A `NullScanner` that passed files
would make a production box whose flag was never set serve unscanned bytes with nothing anywhere
saying so — the failure is invisible precisely when it matters. Refusing instead makes the
misconfiguration loud and harmless.

**The cost, accepted rather than softened.** With no scanner, **no order carrying a customer image
can reach production**: the asset stays `pending` and both staff doors are shut. That is felt on
every dev machine without `clamav-daemon`, and it is the direct price of the paragraph above. It is
documented in `.env.example`, `SETUP.md` and `deploy/clamav.md`, and the escape is one apt install
plus one flag. The test suite is unaffected — it drives a fake clamd over a unix socket.

**No new dependency** (consistent with D11). clamd's INSTREAM protocol is a length-prefixed byte
stream over a unix socket, so `ClamdScanner` speaks it with the standard library rather than adding
a pip client to an install-and-maintain list on a no-container VPS.

**One operational edge worth naming.** clamd's `StreamMaxLength` defaults to **25 MB** and §9's
upload cap is **50 MB**, so a large legitimate print file returns `INSTREAM size limit exceeded`
unless the deployment raises it. That answer is reported as its own **non-retryable** reason
(`stream_size_limit_exceeded`) rather than as a generic failure, so it shows in the logs as the
configuration problem it is instead of retrying forever. `deploy/clamav.md` sets it to 64M.

**Authorised by:** the product owner, 2026-09-05.

---

## D16 (new) — An infected object is moved to a non-public prefix, not deleted

**Added 2026-09-05**, during Phase-7 T4. Surfaced by the task rather than inherited from the plan.

**Question.** When a scan comes back `infected`, what happens to the stored bytes?

**Decision. Moved to `quarantine/{id}`, which is not a public prefix.** The row keeps pointing at the
new location and `virus_scan_status` becomes `infected`. Nothing is deleted.

**Reasoning.** This is not a preference, it is a hole. Uploads land under `assets/`, which **is** in
`core/storage.PUBLIC_STORAGE_PREFIXES` and **is** mounted unauthenticated in `app.main` — the browser
fetches it directly to draw the bitmap (§5.7). Setting a column to `infected` and leaving the object
where it landed would record an infection while the file stayed one anonymous GET away. So
`record_scan` moves the bytes **before** it marks the row, and `quarantine` is deliberately absent
from that prefix list — the same reasoning that keeps `production` and `artwork` off it.

Keeping the object rather than deleting it is the cheaper half of the choice: an operator ringing a
customer about a rejected file benefits from being able to see what was uploaded, and a file nothing
can reach is not a risk worth destroying evidence over. Pruning quarantine stays a manual decision.

**Verified live** on `nibras_scratch` (2026-09-05): the real `scan_asset_job` against a stub clamd
answering `FOUND` moved the object, and both the old `assets/` URL and the new `quarantine/` URL
answer **404** over HTTP.

**Authorised by:** the product owner, 2026-09-05.

---

## D17 (new) — Every `UploadedAsset` is scanned, not only §9 upload-order artwork

**Added 2026-09-05**, during Phase-7 T4. Surfaced by the task rather than inherited from the plan.

**Question.** §9's scan sentence is in the *upload orders* section. Does it cover §5.7 configurator
images, which live in the same table?

**Decision. Every `UploadedAsset`.** One table, one `virus_scan_status` column, one `create_asset`
path, one job. The background-removed derivative is scanned too — re-encoding bytes does not vouch
for them.

**Reasoning.** The narrow reading would leave configurator images unscanned in a table whose column
says `pending` forever, and those images are customer-supplied bytes that are **served from a public
prefix** and **embedded into the production artefacts staff open**. Both halves of "accessible to
staff" apply to them exactly as they apply to a §9 print file. Scanning them costs one enqueue on a
path that already exists.

**Authorised by:** the product owner, 2026-09-05.

---

## D18 (new) — The §9 scan gates the customer's **file**, not the preview rendered from it

**Added 2026-09-05**, during Phase-7 T7. Surfaced by the task rather than inherited from the plan.

**Question.** §9 says two things that pull against each other while a scan is unfinished: *"run a
virus scan (ClamAV) before the file is accessible to staff"*, and *"generate a raster preview
thumbnail for the admin view"*. During the `pending` window — and forever, on a file that came back
`infected` — does the preview count as "the file"?

**Decision. The gate covers the download and not the preview.** The customer's original bytes are
refused until the scan says `clean`, through T4's `assert_clean`, which refuses `pending` as well as
`infected`. The preview PNG is served at every scan status, behind the same
`admin | production_staff` role check as everything else on the route.

**Reasoning.** §9's gate names *the file*, and the preview is not it: it is a PNG **this server**
rendered with Pillow/cairosvg at upload, from bytes the server had already parsed. Gating it would
leave the admin view blank in exactly the window §9 asked for a preview to fill — the shop opens a
new upload order, the worker has not answered yet, and the panel shows a report about a picture
nobody may look at. On an infected file it is worse than blank: quarantine is terminal, so the
preview would be withheld permanently, and the operator ringing the customer about a rejected file
is the person who most needs to see what arrived. That is D16's reasoning for keeping quarantined
bytes rather than deleting them, applied one layer up.

The preview stays behind the staff role check regardless — it is still the customer's artwork at a
lower resolution, and it never becomes a public object (`artwork/` is deliberately absent from
`core/storage.PUBLIC_STORAGE_PREFIXES`, §13.5).

**Two consequences worth recording**, because they are what makes the split cheap rather than a
special case:

* The **preview reads the frozen `OrderItem.artwork_snapshot`**, so it needs no live asset row and
  keeps answering after one is swept (T11). The **download needs the live row**, because the live row
  is the only thing that can say the file has cleared — and with nothing to prove clean it fails
  closed with a 404 rather than serving bytes. `assert_clean([])` succeeds vacuously, so the absent
  row is checked explicitly rather than being allowed to pass through the gate.
* This is the reason the admin artwork block carries **one live field among frozen ones**.
  `virus_scan_status` answers "may I open this now", which is a question about today; everything
  beside it answers "what was this order accepted under", which is Rule 3's question.

**Authorised by:** the product owner, 2026-09-05, choosing this against gating both and against
gating the preview only while `pending`.

---

## D19 (new) — An infected file **flags** its orders; it does not move them

**Added 2026-09-05**, during Phase-7 T7, closing the gap T4 recorded and owned to this task.

**Question.** §9's plan entry asks, on a positive scan, to *"quarantine the object and flag the
order for manual handling with its own status event"*. T4 shipped the quarantine but not the flag —
a scan runs seconds after upload, before any order exists, and no forward link from an asset to the
orders naming it existed until T5 added `OrderItem.uploaded_asset_id`. What should "flag" mean now
that it can be built?

**Decision. A §8 event that changes nothing.** `virusscan.flag_orders_for_infected_asset` appends an
`OrderEvent` with `from_status == to_status == the order's current status`, actor `system`, and the
machine note `virusscan.infected`, to every **live** order that references the asset. No status
moves, no new status is invented, and no notification is sent.

**Reasoning.** §8's machine has exactly twelve states and two transition tables; a "flagged" state
would be a thirteenth that neither table can leave, so an order carrying an infected file would be
stuck rather than handled. What the shop actually needs is for the order to *say so* on the screen
where it is worked, which is what the timeline is for. The **hard** stop already exists and is
unchanged: `assert_order_assets_clean` refuses the production render and the `in_production`
transition (T4), so this is the proactive half — an order nobody has tried to push yet announces the
problem instead of waiting to fail at a door.

Three details worth recording:

* **Both ways an order can name an asset are covered** — an §9 upload line names it on
  `OrderItem.uploaded_asset_id`, a §5.7 canvas image names it inside the frozen `design_json`. SQL
  narrows to rows that mention the id; `order_asset_ids` — the one parser for that question —
  confirms it, so a uuid that merely appears somewhere in a snapshot flags nothing.
* **Settled orders are left alone.** `completed`, `cancelled` and `refunded` are not waiting on a
  decision, and a flag on a finished order is noise on a record.
* **One flag per order, not one per file**, and the note is a machine key rather than a sentence
  (§13.1) — the admin timeline words it from `AdminOrders.eventNote.*` in the reader's language,
  the same way every refusal code is worded.

**Authorised by:** implemented under §9's own words; the *shape* above (a same-status event rather
than a new status or a notification) is T7's reading and is recorded here for the product owner to
confirm or redirect.

---

## D20 (Q11) — A local storage URL is signed with an HMAC, and the TTL is env config

**Added 2026-09-06**, at the start of Phase-7 T9. Q11 was one of the questions the phase plan left
open and marked as blocking its own task.

**Question.** §13.5 requires *"signed, expiring URLs for uploaded assets."* What signs one, where
does the lifetime live, and does T9 apply signing to any prefix or only build the mechanism?

**Decision, in three parts.**

1. **An HMAC-SHA256 over the key and the expiry**, keyed off `settings.secret_key`, carried as
   `?exp=…&sig=…` and verified by the mount in `app.main`. Both halves are inside the message, so a
   signature is non-transferable between keys and cannot have its deadline moved by hand.
2. **The TTL is `settings.signed_url_ttl_seconds`** in `core/config.py` and `.env.example`, default
   **900** (15 minutes) — **not** a `Setting` row, which is what Q11's parenthetical suggested.
3. **T9 signs no prefix.** `SIGNED_STORAGE_PREFIXES` ships empty; **T10** fills it.

**Reasoning, decision by decision.**

**Why HMAC.** It is stateless, so a media fetch costs no database round-trip — and these are image
URLs on a cart page, fetched in tens per render. It needs no new dependency, and it is the exact
shape `url_for(key, expires_in=n)` would have against S3, where the same call becomes
`generate_presigned_url("get_object", ExpiresIn=n)`. The alternative on the table was a stored
capability token per object, like `Design.share_token` and `Order.proof_token`; that would mean a
row for objects that have none (production artefacts, preflight previews) and a read on every fetch.

**One correction to the question as it was asked.** Q11 justified HMAC as *"the same primitive the
proof-token flow already relies on."* It is not. `services/proof` mints
`secrets.token_urlsafe(32)` and stores it on the order — a random capability in a column, with no
HMAC anywhere. Nothing in this codebase signed anything before T9, so this is a **new** primitive in
the tree, not a reuse of an existing one. The conclusion is unchanged; the reason for it is
different, and a later reader looking for the precedent Q11 promised would not find one.

**Why the TTL is not a `Setting` row.** This one is forced rather than preferred.
`StorageBackend.url_for` is **synchronous** and holds no database session — it is called from the
render pipeline and from RQ workers, not only from request handlers. Reading a `Setting` inside it
would make the whole storage interface async and thread a session through every call site that has
ever produced a URL. Rule 4 is about *shop rules* — colours, methods, prices — and a signing
lifetime is a deployment and security parameter, the same kind of thing as `session_ttl_seconds`,
which has always lived in config beside it.

**Why no prefix is signed yet.** Every entry in `PUBLIC_STORAGE_PREFIXES` has its URL **persisted in
the database** — `Payment.receipt_url`, `UploadedAsset.stored_url` — and read back by the frontend.
A signed URL is a credential with a deadline and must be minted at read time from the key, so
turning one prefix on is a read-layer and UI change, not a line in a set. That work is T10's, named
in the phase plan, and it carries the two prefixes with opposite answers: `receipts` must stop being
publicly reachable, being the only unambiguous customer PII here, while `products` must stay
unsigned and cacheable (Q12). `save()` therefore returns the **unsigned** URL even under a signed
policy, so that a persisted URL becomes a loud 403 on first read rather than a link that quietly
stops working overnight.

**One thing the mechanism does beyond what was asked.** A signature that is *presented* is always
verified, even on a prefix that does not require one — a stale `?sig=` on a product image is a 403,
not an ignored parameter. Ignoring a credential is how a prefix quietly stops being protected when
someone edits the policy set the wrong way, and nothing mints signatures for unsigned prefixes, so
it costs nothing today.

**Verified live** on the dev API (2026-09-06, read-only walkthrough — nothing mutates over HTTP):
an unsigned request to a signed prefix answers `403 storage.signature_missing`; a signature past its
expiry `403 storage.signature_expired`; a tampered signature and one minted for a *different* key
both `403 storage.signature_invalid`; a valid signature serves the bytes; and — the no-op
guarantee — an unsigned prefix serves exactly as it did before, with `production/` still a flat 404.

**Authorised by:** the product owner, 2026-09-06, answering all three parts.

---

## D21 (Q12 + the signing scope) — `assets` and `receipts` are signed and served as attachments; `designs`, `fonts` and `products` are not

**Question.** T9 built §13.5's signature and applied it to nothing. Which of the five public storage
prefixes does it guard? And §13.6 offers a choice — *"a separate domain **or**
`Content-Disposition: attachment`"* — which one does this platform take?

**Decision, as one table.** Each prefix answers three questions together, because they are one
decision and holding them apart is how a prefix acquires a signature while still being served inline
as a document (`app/core/storage.PUBLIC_STORAGE_POLICY`):

| prefix | signature | `Content-Disposition` | `Cache-Control` |
|---|---|---|---|
| `assets` | **required** | `attachment` | `private, max-age=31536000, immutable` |
| `receipts` | **required** | `attachment` | `private, no-store` |
| `designs` | no | inline | `private, max-age=31536000, immutable` |
| `fonts` | no | inline | `public, max-age=31536000, immutable` |
| `products` | no | inline | `public, max-age=31536000, immutable` |

`X-Content-Type-Options: nosniff` goes on all five, matching what the staff download routes have
sent since Phase 4.

**Reasoning, prefix by prefix.**

**Why `assets` and `receipts` are the signed pair.** §13.5's noun is *uploaded assets*. `assets/` is
exactly that — the customer's own photographs, uploaded from the editor — and `receipts/` is the one
unambiguous piece of customer PII in the table: a bank-transfer slip carrying an account name and an
amount, which until this commit was fetchable forever by anyone who had ever seen the URL. Those are
the two the spec is about and the two where a leaked address had unlimited life.

**Why `designs` stays unsigned, which is the part §13.5 does not settle.** A design thumbnail is
**generated**, not uploaded, so §13.5's noun does not reach it, and Q12 names it explicitly as
content that is *meant* to render inline. More decisively, it is the only public object this
platform renders on a page with **no session at all**: the §7 class link
(`components/personalization/NameEntryForm.tsx`) shows the master's thumbnail to a graduate holding
nothing but a share token. It is also what the cart, the resume list and the template picker draw —
list pages a customer leaves open. A 15-minute deadline there buys a UUIDv4's worth of extra
obscurity and costs broken images on a link the shop mails to sixty people. **Cheap to revisit:** it
is one line in the table plus five read sites, and the `key_for_url` / `reissue_url` pair the
receipts path already uses is what those sites would call.

**Why `fonts` stays unsigned.** These are shop typefaces every editor session loads. A signed URL is
a fresh URL on every `configurator/config` fetch, which is a cache-buster: the editor would
re-download every typeface on every page load. That is §14's mid-range-Android-over-4G budget, spent
on a binary that is not customer content and that the shop is publishing on purpose.

**Why `products` stays unsigned.** Q12, explicitly: catalogue images want to be cacheable and
CDN-friendly. They are the one thing here whose whole job is to be fetched by everyone.

**Why the header and not a second domain.** A `media.` host is a DNS and certificate obligation the
shop takes on; the header is one line and closes the actual risk (a served file executing in the
app's origin). The Caddyfile is written so a `media.` host can be switched on without touching
application code — but the Caddyfile does not exist yet and is **T21**'s deliverable (§16), so T10
records the choice and T21 writes the vhost. Recorded as a gap in BUILD_STATE with T21 named.

**Two consequences worth knowing, both found while building it.**

**A saved canvas carries a stale address, so the read layer replaces it.** `Design.canvas_json`
holds the `src` Fabric serialized when the customer placed the image. Once `assets/` is signed that
address is a 403, and a resumed design would come back missing its photograph.
`services.design.with_live_image_sources` re-mints every image's `src` from its `UploadedAsset`'s
`storage_key`, at every one of the five design routes, through the single `api/designs._to_out`.
This **tightens Rule 3** rather than bending it: the `src` a client *sends* has never been
dereferenced by either tier, and now the `src` a client *receives* is one this server minted. The
stored column is not rewritten, which is why signing a prefix needed no migration.

**`assets` is cached hard on purpose, and that is what keeps undo working.** The object at a key
never changes — the key is a UUID written once — so the *signature* is the only thing that expires.
A browser that already holds the bytes redraws them from its own cache with no fresh credential,
which matters because a §5.3 history snapshot and a stole-style remount both replay a canvas the
browser captured itself, carrying an address as old as the session. For the case the cache does not
cover, `StoleCanvas` re-asks `GET /assets/{id}` for the payload's assets and loads once more; a
second failure is not about the signature. `receipts` is the opposite and gets `no-store`: PII,
downloaded once by a staff member, on a machine the shop shares.

**Verified live** on the scratch API (2026-09-07, `make scratch-reset` first — the walkthrough places
an order): an unsigned `assets/` URL answers `403 storage.signature_missing`, an expired one
`storage.signature_expired`, one minted for a different key `storage.signature_invalid`, and a valid
one serves with `attachment` + `nosniff` + `private, max-age=31536000, immutable`; `fonts/` serves
plainly with `public, max-age=…` and still refuses a junk signature rather than ignoring it;
`production/`, `artwork/` and `quarantine/` are still 404 with no route at all. In the browser, in
`ar` desktop, `ar` 393 px and `en` desktop: an uploaded image draws in the picker **despite the
attachment header** (the regression to watch), the design saves **with** a thumbnail — so the
cross-origin fetch did not taint the canvas — the thumbnail URL is unsigned, and the resumed design
fetches its image at `200`. On the receipt path: the customer's response URL is signed, its bare
address is `403 storage.signature_missing`, and the staff link is a freshly minted one labelled
"Download receipt" that serves `attachment` + `private, no-store`.

**Authorised by:** the product owner, 2026-09-07, choosing the signed set.

---

## D22 (Q13) — An unreferenced **guest** upload is kept 30 days, as a `Setting` row, and `0` means off

**Question.** How long does a guest's uploaded asset live before the retention sweep reclaims it —
and, since the table also holds uploads owned by registered accounts, which rows does the sweep
touch at all?

**Decision, in four parts.**

**1. Thirty days, as a `Setting` row** (`assets.guest_retention_days`, Rule 4). Long enough that a
customer who uploads on Monday and comes back the following week still has their file; short enough
that abandoned bytes do not accumulate for ever. Unlike T9's `signed_url_ttl_seconds` — which had to
be env config because `url_for` is synchronous and holds no DB session (D20) — the sweep is a
one-shot with a session, so nothing stood between this number and a row.

**2. Guest-owned rows only** (`user_id IS NULL`). The gap this closes was recorded at Phase-5 T9 as
*"a guest's assets outlive their session with no owner able to reclaim them"*, and that clause is
the scope: a registered account is a durable owner that can still be reached, so its orphaned upload
is left alone. The cost is stated rather than hidden — a registered customer's abandoned upload is
kept indefinitely, and there is no screen on which they would notice either way. **This half was
re-confirmed by the product owner the same day**, after T11 shipped and wrote it up as a gap: it is
wanted behaviour, so BUILD_STATE now records it as **closed-unless-triggered** rather than deferred,
in the same class as Q17. The trigger is registered-account storage measurably growing *and* the
shop asking; the change would then be one predicate plus a second `Setting`, since a registered
upload would want a longer window than a guest one.

**3. `created_at` is the clock, not `updated_at`.** Q13 words the window as "from last reference",
and for anything this sweep can see the two dates coincide: an asset with a live reference is never
a candidate at any age, and `updated_at` moves on the §9 virus-scan write seconds after upload,
which would make the window a record of the scanner rather than of the customer. The one divergent
case — an asset freed by a *deleted* design after the window has already passed, which then goes on
the next tick rather than 30 days later — is the right outcome, since the customer deleted the only
thing that referenced it.

**4. `0` switches the sweep off; a malformed value falls back.** This inverts the convention the
rest of `services/assets` follows, deliberately. `_setting_float` treats a non-positive value as
malformed and reverts to the spec's number, because a disabled §5.7 DPI check is a manufacturing
risk. Here the operation *deletes customer data*, so the safe direction is the opposite one: a value
someone deliberately typed as `0` must stop the sweep rather than quietly mean 30 days of deletions.
A missing or unparseable row still falls back to 30 — "no row" means the shop has not expressed an
opinion, which is not the same as "the shop said never".

**What is never swept, and why that list is the whole guarantee.** An asset referenced by a saved
`Design`, a cart line, or any order — including one referenced *only* by a frozen `OrderItem`
snapshot, and including a photograph placed on a single §7 per-graduate unit canvas — is never
deleted at any age. **Nothing in the database enforces that.** `design.canvas_json` names an asset
inside JSONB with no foreign key; `order_item.uploaded_asset_id` deliberately carries none, because
an order outlives what it points at; and `cart_item.uploaded_asset_id` is `ON DELETE **CASCADE**`,
so deleting an in-cart asset would not raise — it would silently take the customer's cart line with
it. The reference set the sweep computes *is* the protection, which is why the canvas half is walked
in Python through `virusscan.asset_ids_in` / `virusscan.order_item_asset_ids` (T11 split the second
out of `order_asset_ids` for exactly this) rather than by a JSONB predicate in SQL. A second reader
that spelled `assetId` differently by one character would be caught by nothing, and the cost of
being wrong is a deleted file.

`DesignTemplate.canvas_json` is the same canvas shape and is **not** scanned: a template carrying an
image cannot be created (`services/admin_configurator` refuses the source design with
`TemplateImageNotSupported`), so the query could only ever return empty, and the reason is recorded
instead of dead code.

**Bytes before the row.** An interrupted pass therefore leaves a row pointing at bytes that are
gone; that row is still unreferenced, so the next pass finishes it. Row-first would leave an object
nothing in the system can ever name again. `StorageBackend.delete` is a no-op on a key already gone,
which is what makes re-running safe. A storage *failure* keeps the row on purpose and retries next
tick, for the same reason.

**Scheduling: a systemd timer, not RQ.** The phase plan proposed "an RQ scheduled job (beside
`app/reminders.py`, which is the existing pattern)" — but those are two different things, and the
existing pattern is the one-shot behind a timer that phase-4 Q8 chose *over* `rq-scheduler`
precisely to avoid a new dependency and a second supervised process. `deploy/nibras-asset-sweep.timer`
runs daily; the §8 proof reminder runs hourly because a 24-hour deadline needs finer resolution than
its own length, and a 30-day window does not.

**Authorised by:** the product owner, 2026-09-07, choosing 30 days and the guest-only scope.

---

## D23 (Q18) — Storage is where a design font lives; the two local directories are caches

**Question.** Where do design fonts live: storage, or `RENDER_FONTS_DIR`?
`POST /admin/configurator/fonts` writes `fonts/<uuid>.<ext>` through the `StorageBackend` while
`services/render/fonts.resolve_font` read `<render_fonts_dir>/<family lowercased>.woff2`. The two
never met, so a font the shop added resolved for **no** server tier and failed every quote with
`design.font_unavailable` (recorded as a gap at Phase-5 T2; the defect itself dates to Phase-4 T4).

**Decision, in three parts.**

**1. Storage is the source of truth; `RENDER_FONTS_DIR` becomes a cache** — the phase plan's own
recommendation, taken as written. `resolve_font` reads through the `StorageBackend` and caches
locally by the recorded sha256, and the seed writes the four bundled families into storage so both
paths agree. The alternative — have the upload also write into the local directory — is a smaller
change that does not survive §16's deployment: a second API host would serve a font the first one
uploaded and resolve nothing. It also leaves §5.8-6's "identical binaries on both tiers" *assumed*
rather than checkable, because the two copies could drift with nothing comparing them.

Resolution is three steps and the row's sha256 is the arbiter at each: the shipped bundle
(`<render_fonts_dir>/<family>.woff2`, a cache pre-warmed at build time and byte-identical to the
frontend's), then the fetch cache (`<render_font_cache_dir>/<sha256>.font`, content-addressed), then
storage. A hash mismatch is a *cache miss* at the first two steps and **fatal** at the third: at
storage there is nothing left to fall back to, and bytes that are not what the row names mean the
row is wrong. What never happens at any step is a substitute face — that is the failure §5.8-6
exists to prevent, and under Rule 1 it would be baked into a print file.

The fetch cache is a **separate directory** from the shipped bundle (`RENDER_FONT_CACHE_DIR`,
default `backend/var/font-cache`, gitignored). The bundle is a checked-in mirror of what the browser
loads and must stay immutable; mixing runtime downloads into it would blur which bytes are shipped
and which were fetched, and would not be writable on a read-only deployment. Being
content-addressed, a cache entry cannot go stale: its filename *is* the hash it is checked against,
and an entry that fails is discarded and refetched rather than served.

**2. The key is recorded on the row (`DesignFont.storage_key`), not reversed out of the URL.**
`file_path` is the public address a browser fetches (§13.3) and cannot be reversed into an object
once storage is S3 — the same argument that added `ProductionFile.storage_key` (`e2f3a4b5c6d7`) and
`UploadedAsset.storage_key` (`b4d6f8a1c3e5`), for the same reason: the render tier reads the bytes
*back*. `core.storage.key_for_url` exists and would have worked today, but it is documented as
best-effort and local-backend-only, so using it here would have resurrected this exact gap the day
storage moved. The column is nullable and never exposed in an API response; a row without a key
resolves from the bundle exactly as it did before, which is what a row predating the migration gets.

**3. The editor-side half is recorded as a gap, not built here.** `TextTool` offers *every* active
`DesignFont` from `GET /configurator/fonts`, but `StoleCanvas` registers only the four hardcoded
`BUNDLED_DESIGN_FONTS` as `FontFace`s — so after this task a shop-uploaded font quotes and prints
correctly and is still **measured against a substitute face in the browser**. T12's file list is
backend-only and the fix is frontend wiring plus a spec, so it is carried under "Known gaps /
deferred" with T14 named as its owner rather than folded in here.

**Authorised by:** the product owner, 2026-09-07, choosing all three at the start of T12.

---

## D24 (Q14 + the panel-geometry rules) — a style's geometry freezes once a design references it, and the platen it must fit is a `Setting`

**Question.** Once designs reference a `StoleStyle`, is the style editable? Asked because T13 adds
the write API for a stole's two dimensions — `StoleStyle`/`StolePanel` (how a stole is cut) and
`StoleColour` (the fabric) — neither of which had one. Before T13 the only creation path was
editing `STYLES` in `backend/scripts/seed.py` and deploying, so §15's "adding a new stole colour
changes the UI with no code deployment" was true only of a colour someone had already seeded.

**Decision, in three parts.**

**1. Panel geometry freezes once a design references the style; everything else stays editable** —
the phase plan's own recommendation, taken as written. `PUT /admin/configurator/stole-styles/{id}/
panels` replaces the whole geometry (the panel list, `panel_gap_mm`, `cross_align`) and returns
**409 `admin.style_in_use`** once any `Design` or `DesignTemplate` resolves through the style.
`code`, `name_ar`/`name_en`, `product_id` and `is_active` stay editable forever, through `PATCH`.

A saved design's coordinates are **absolute canvas millimetres** and mean nothing without the panel
positions they were placed against. Moving a panel under one silently changes where that design's
ink lands relative to its print area — the T1 failure mode arriving from the admin side, and under
Rule 1 it ends up baked into a print file. The shop's real operation is "retire this cut, add the
new one", which soft-delete plus create already supports, so nothing is lost.

The freeze is **structural, not a per-field guard**: `StoleStyleUpdate` carries no geometry fields
at all, and geometry lives behind the one route that checks. That is also why the replacement is a
`PUT` of the whole set rather than a `PATCH` of parts — all three inputs feed
`core.panels.panel_layout`, so they are one thing, and the seed's `_upsert_style` already rewrites
the panel list wholesale for the same reason (the list *is* the geometry; merging leaves stale
rows).

**Placed orders are deliberately not counted as references.** An `OrderItem` carries its own layout
snapshot (`services/stole_layout.freeze_style`) and never dereferences a live row, so retiring or
re-cutting a style cannot move ink on an order already paid for. That is exactly why *retiring* is
always allowed while *re-cutting* is not — and it is asserted, not assumed
(`test_retiring_a_style_leaves_a_frozen_order_rendering_identically`).

**2. "Panels must not overlap" was not a real check; "within the garment" became two `Setting`
rows.** The T13 plan asks that panel geometry validation reject panels that overlap and panels
outside the garment. **The first has nothing to check.** `stole_panel` carries no x/y — panels are
*packed* by `core.panels.panel_layout`, left to right, each starting after everything before it plus
one gap per boundary. Two panels cannot overlap because neither one has a position to collide with.
The plan's premise is wrong on that point and no code was written for it.

"Within the garment" has no stored extent either, so it is expressed as the thing that is physically
real: the press bed. `configurator.max_panel_width_mm` and `configurator.max_panel_height_mm`, both
seeded at **`0` = check off**, read through the existing `design_validation.threshold_mm`. A panel
*is* the platen limit of one pressing (§5.4), so a panel bigger than the press is a print area the
shop cannot run. How big that bed is, is a fact about the shop's own machine — a number in code
would be the hardcoded manufacturing rule Rule 4 exists to prevent — which is precisely the shape
already set by `configurator.min_text_height_mm` / `min_vinyl_stroke_mm`, which also ship at 0.

What *is* checked, beyond the schema's own bounds (≥1 panel, dimensions ≥ 1 mm, and the four
behaviour fields typed as the `core/panels` enums so an unknown value is a 422 here rather than a
`StoleLayoutError` at render time):

- **A repeated role → `admin.duplicate_panel_role`.** `role` is the identity that survives a style
  change: switching STANDARD → THREE_PLACE carries a design's content across by matching roles, via
  `panel_by_role`, which returns the *first* match. Two LEFTs make that pick one arbitrarily.
- **`position` is never client-supplied.** It is derived from the array's order, so duplicate or
  gapped positions cannot be expressed at all.

**3. The `StoleBase` pair got the error codes it never had.** Not asked, found while building: an
unknown `stole_colour_id`/`stole_style_id` or a re-offered pair reached the FK and
`uq_stole_base_colour_style` constraints and returned **500**. Both are now specific codes (§13.1) —
422 `admin.stole_colour_not_found` / `admin.stole_style_not_found`, 409 `admin.stole_pair_taken` —
guarded the same two ways as `FontFamilyTaken`: a pre-check for the clear code, backed by an
`IntegrityError` catch so a race still fails safely. In scope because T13's own acceptance runs
through creating that pair.

**Colours are *not* frozen.** Narrowing a colour's `allowed_methods` under a saved design makes that
design's next quote fail re-validation, which is Rule 3 working as intended — unlike geometry,
nothing about a colour moves ink the customer already placed.

**Authorised by:** the product owner, 2026-09-07, choosing parts 1 and 2 at the start of T13.

---

## D25 (Q16) — A low-stock alert goes two places: a banner derived from stock, and one WhatsApp message on the crossing

**Added 2026-09-09**, during Phase-7 T15. Answers the plan's Q16, which T15 declared as its
dependency (`docs/phases/phase-7.md`, "Needs Q16 (the alert channel)").

**Question.** §11 asks for *"vinyl roll remaining length with low-stock alerts"* and never says
where an alert goes. Movement has been automatic since Phase 4 — `services/inventory` decrements on
`in_production` and restocks on cancellation — so the numbers have always been right and nothing has
ever said them out loud. Where does the shop hear it?

**Decision. Both halves of the plan's recommendation, taken as written.**

**1. A banner on the admin dashboard**, derived from current stock on every load
(`LowStockBanner` over `GET /admin/inventory`'s `is_low` flags). It is the standing half: it appears
without anything having to fire, it has no dismiss state to forget, and **it clears itself the
moment the shop restocks** because there is nothing stored to clear.

**2. One WhatsApp message per crossing**, through the §10 `NotificationChannel` the shop and its
customers already use — the channel this market reads — enqueued onto the worker so an order
transition never waits on a send.

**The recipient is a `Setting` row and ships EMPTY** (`notifications.low_stock_recipient`, Rule 4).
Unlike the demo bank details in the same seed — which a customer can see are wrong — a made-up
number here would dispatch real messages to whoever owns it. **Empty is not an error and not a
failure: it means no message,** and the alert degrades to the banner, which needs no recipient. A
shop that never fills the row still sees every low material every time it opens the dashboard.

**The message is written in `settings.default_locale`, not `order.language`.** Every other
notification in the system is addressed to the customer and follows the customer's preference; this
one is addressed to the shop. Reaching for `order.language` here would send the shop its own stock
alert in whatever language the last buyer happened to pick.

**Two templates, not one, and the unit is why** (`low_stock_stole`, `low_stock_vinyl`). A stole is
*counted* and a roll is *measured in metres* — "3 left" and "1.5 m left" are different sentences,
and under Rule 5 neither the word nor the unit belongs in Python. The millimetres the column stores
are converted at the edge, exactly as the screen does it.

**Only active rows alert, and only active rows appear on the screen.** A retired stole or colour
cannot be sold or pressed, so "it is low" is not a fact anyone can act on — and a retired-at-zero
row would pin a banner the shop has no way to clear without un-retiring something it deliberately
withdrew. Retired rows keep their stock and stay visible on the configurator screens that own them.

**Two thresholds, because two units** (Rule 4). The stole half **reuses**
`inventory.low_stock_threshold`, the row that already bands a product variant "low stock" — the unit
and the meaning are identical, and one "this many left is low" number is easier for a shop to keep
true than two. The roll gets its own row, `inventory.vinyl_low_stock_mm`, seeded at 2 m as a
starting point rather than a platform rule: what "low" means is however much warning the shop's
supplier needs. **An absent or unset threshold alerts at empty**, never at an invented level — the
platform has no business guessing, but running *out* is always worth saying.

**Authorised by:** the phase plan's own Q16 recommendation, adopted unchanged at T15, 2026-09-09.

---

## D26 (new) — "Exactly once" is an edge, not a stored flag

**Added 2026-09-09**, during Phase-7 T15. Surfaced by the task: the T15 Verify clause asks that
consuming a roll past the threshold *"raises the alert exactly once (not on every subsequent
order)"*, and the obvious way to satisfy it is a column.

**Question.** What stops a busy day from sending forty identical "vinyl is low" messages?

**Decision. The transition, measured across one row's own movement** — `_crossed(before, after,
threshold)` is `before > threshold >= after`, evaluated per row inside
`apply_stock_movement`. Strictly *above* to *at or below*. A second order while stock is already low
starts below the line and says nothing. A restock, where `after >= before`, can never satisfy it,
which is why giving stock back is silent by construction rather than by a filter. Restocking past
the threshold **re-arms** the next crossing on its own.

**There is deliberately no `low_stock_alerted` column.** A stored flag is a second piece of state
that can disagree with the number it describes, and every path that raises stock would have to
remember to clear it — the restock, the admin edit form, the seed, a manual `UPDATE`. Miss one and
the row goes quiet forever, which is the failure mode that matters here: an alert that has stopped
working looks exactly like stock that is fine. The stock column already carries everything the
question needs.

**What this costs, stated plainly.** The rule is about *movement*, so a threshold **raised** above a
row's current stock does not fire on its own — the next decrement of that row does. And the single
message can be missed or scrolled past, after which nothing pushes again while the material stays
low. Both are why Q16 is answered with **two** surfaces and not one: the banner is derived from
current stock, not from movement, so it is correct in exactly the cases the edge is silent.

**It is tested as a property of the numbers, not of an order.** `apply_stock_movement` is public for
that reason — `test_inventory_alerts.py` moves stock directly to assert the crossing, the silence
that follows it, the re-arm, the zero-threshold case and the retired row, and then walks one real
order to `in_production` to prove the wiring.

**Authorised by:** taken during T15 while implementing D25, 2026-09-09.

---

## D27 (Q8) — An abandoned configurator session is a saved design that was never carted, never ordered, and then left alone

**Question.** §11 lists *"abandoned configurator sessions"* among the reports. The spec never
defines the term, and nothing in the system records a session at all — there is no telemetry for
"opened the configurator and closed it", and a `Design` row exists only once somebody saves one.

**Decision.** A `Design` with **no cart line, no order item and no roster entry**, whose
`updated_at` is older than a threshold `Setting` (`reports.abandoned_after_days`, default 7).
Reported as a count over the period plus the stole/method mix — *what were they trying to make when
they gave up*, which is the only part of the number a shop can act on.

**Reasoning.** This is the widest definition the data actually supports. Session-level telemetry
(started-but-never-saved) does not exist, and building it is a separate feature with its own privacy
question, not a line on a report. The staleness window is what keeps the number meaningful: without
it, every design saved this morning counts as abandoned and the current period always looks worst.

**The period is measured on `updated_at`, not `created_at`.** The date being reported is the date
they *gave up*. A design started in March and last touched in September was abandoned in September,
and filing it under March attributes the loss to a period nobody can act on any more.

**The third exclusion is the one that matters, and it was found while writing the query.**
`services/personalization.materialise_units` writes one real `Design` row per graduate, and **not
one of them is referenced by a cart line or an order item** — the roster holds them through
`PersonalizationEntry.design_id`. Excluding only the cart and the order would have reported a
*successful* sixty-name class order as **sixty abandoned sessions**, and the number would have grown
with the shop's best orders. `test_reports.test_a_class_orders_derived_units_are_not_abandoned_sessions`
pins it at sixty units, and its sibling pins the other half: an abandoned class master counts
**once**, not sixty-one and not zero.

**Authorised by:** the product owner, 2026-09-09, at the start of T17 — the plan's own
recommendation, taken as written.

---

## D28 (new) — Revenue is `payment_status = paid`, on the frozen `grand_total`

**Question.** T17 had to decide which orders are revenue and on which money column, and §11 says
only *"revenue by period … average order value"*.

**Decision.** Orders whose `payment_status` is `paid`, summed on `Order.grand_total` — the total the
customer was actually charged, shipping, tax and discount included.

**Reasoning.** Money actually taken, on the figure that reconciles against a bank statement. It also
needs **no §8 status list**: a refund stamps `PaymentStatus.refunded` (`services/payments/*.py`), so
refunded orders leave the report on their own. An explicit list of lifecycle statuses would be a
second copy of the §8 machine to keep in sync every time it changes, and the copy that is not
updated is the one that quietly reports the wrong number.

**The line metrics use the frozen line totals instead**, which exclude shipping — so top products
and method mix will not sum to the revenue figure beside them, deliberately: shipping is not a
product and does not belong to any press method.

**Rule 2 governs all of it.** Every figure is a sum of frozen columns; `PricingService` is never
called from `services/reports`. Re-pricing an August order under September's tiers is not a report,
it is a different number.

**Authorised by:** the product owner, 2026-09-09, at the start of T17.

---

## D29 (new) — Report figures are frozen; the labels beside them are read live

**Decision.** Aggregation groups on the **frozen id** (`product_snapshot['product_id']` /
`['stole_base_id']`); the name printed next to each row is read from the current catalogue, falling
back to the frozen snapshot name when the row is gone.

**Reasoning, and it is about the aggregate rather than the line.** Two failures, both real:

1. A product renamed mid-period would rank as **two rows** if the name were part of the group key,
   summing to neither's real total. Grouping on the id fixes the arithmetic; using the frozen name
   as the *label* would then leave an arbitrary choice between two names for one row.
2. The frozen design-line snapshot carries a stole's **colour and not its cut** (`stole_name_ar` and
   no style), so three pairs of the same colour in three different styles would all read "Navy" on
   a "top products" table. The cut has to come from `StoleBase → StoleStyle`, live.

This does **not** loosen Rule 2: no number changes, only the word next to it. Order *detail* remains
frozen end to end — that surface answers "what did this customer buy", where the name they were sold
is the correct one. A ranking answers "what is selling", read now, by staff who know the current
names.

`OrderItem` carries no foreign key to the catalogue by design (`models/order`: an order outlives
what it points at), so a hard-deleted product is an ordinary outcome here, not an error — hence the
frozen fallback rather than a join that drops the row.

**Authorised by:** taken during T17, 2026-09-09, while writing the aggregation.

---

## D30 (new) — Reports measure calendar days in a `reports.timezone` row, and the resolved name is what reaches Postgres

**Question.** Every date in this codebase is UTC and no feature before this one bucketed by calendar
day. A revenue report does.

**Decision.** The range bounds and the buckets both resolve through a `reports.timezone` `Setting`
(default `Africa/Tripoli`). `from`/`to` are inclusive calendar dates **in that zone**, converted to
UTC instants for the filter; `date_trunc` runs over `timezone(<zone>, created_at)`. The response
echoes the zone actually used.

**Reasoning.** Libya is UTC+2 with no DST, so UTC buckets file every sale between 00:00 and 02:00
local under the **previous day**, and month boundaries move with it. That is a wrong number on the
one screen whose whole purpose is a number, and it is wrong in a way nobody would notice — the
totals still add up.

**The fallback resolves the *name*, not just the object, and that was a bug before a test caught
it.** The first implementation fell back to UTC in Python and still handed the raw row to Postgres'
`timezone()`, which raises `InvalidParameterValueError` on a name it does not know — turning a typo
in a `Setting` row into a 500 from the database, which is precisely what the forgiving-reader pattern
exists to prevent. `_resolve_zone` now returns `(ZoneInfo, name)` together, and the response echoing
the resolved name is how a shop sees its row was not understood.

**Weeks start Monday (Postgres ISO 8601), and that is not configurable.** A report that let two
screens disagree about where a week begins would show two different totals for the same takings.

**Authorised by:** taken during T17, 2026-09-09.

---

## D31 (Q20) — Sentry is DSN-gated, and with no account the structured logs *are* the error tracker

**Question.** Q20: is a Sentry instance actually available, hosted or self-hosted — and does T19
block on the answer?

**Decision.** **No account exists.** Sentry is built, wired on both tiers, and **gated on
`SENTRY_DSN`**: empty (the shipped default) means `init_sentry` never calls `sentry_sdk.init`, no
client exists, nothing is sent, and the API starts and logs exactly as it did before T19. The
frontend goes further — its SDK sits behind a dynamic import, so with no DSN the bytes are never
even fetched. `docs/RUNBOOK.md` states plainly that **there is no error tracker and the structured
JSON logs are it**, with the `journalctl` incantations to read them, rather than implying a Sentry
that does not exist. Turning it on later is three env keys and a restart, no code change.

**Reasoning.** Q20's own recommendation, adopted unchanged: the answer must not block the work, and
a platform that assumes an error tracker it does not have is worse off than one that knows it is
reading logs. The important consequence is not the gate — it is what the gate makes true of the
logs. If the logs are the only record of a failure, then two things that were previously cosmetic
become load-bearing, and both were defects when T19 looked:

* **Nothing structured logged a server error at all.** An unhandled exception printed uvicorn's
  traceback to stderr with nothing tying it to a request. `RequestContextMiddleware` now writes one
  `request.failed` line carrying the method, the route and the request id.
* **`exc_info=True` was rendering as the literal `true`.** The structlog chain had no
  `format_exc_info`, so `JSONRenderer` wrote the boolean through and the traceback was discarded —
  `services/assets.storage_delete_failed` had been asking for one since Phase 5 and getting a flag.

**The package is a dependency; the service is what is optional.** `sentry-sdk` is declared in
`pyproject.toml` rather than behind an extra, so `import sentry_sdk` needs no `try/except
ImportError` — a second code path that only ever executes on a machine nobody tests.

**Rule 4 does not reach these keys.** A DSN is deployment config and a credential, not a shop rule,
on exactly the reasoning already recorded for `signed_url_ttl_seconds` in **D20**. It belongs in
`.env`, never in a `Setting` row the admin API can read back.

**Trigger that closes this:** the shop opening a Sentry account. Nothing in the codebase changes.

**Authorised by:** the product owner, 2026-09-10, during T19.

---

## D32 (new) — `/health` gains a `queue` probe, and it counts workers rather than keys

**Question.** T19 says to extend `/health` "to the queue if Q20 says so". Q20 is silent, and §14
names only database, Redis and storage.

**Decision.** **Add it**, non-critical, reported **only when `QUEUE_IS_ASYNC` is true**. It reports
registered RQ workers and the queue depth; zero workers is `down`, which degrades the endpoint to
`"degraded"` at HTTP **200** rather than failing it.

**Reasoning.** §14's three are the dependencies the platform had when §14 was written. It has since
grown a fourth, and that fourth is the only one that fails **silently**: with the RQ worker dead,
§10 notifications and §6 production renders are accepted, enqueued and never run. Nothing errors,
no customer is told, and the shop sees orders that simply stop advancing — a failure mode that
looks like slowness for as long as nobody checks. `redis` being `up` does not cover it: a reachable
broker is not a listening worker, which is exactly why the probe counts **`Worker.count`**, not keys.

**Conditional for the same reason `virus_scan` is (D15's shape).** With `QUEUE_IS_ASYNC` false,
`core.queue.enqueue` runs the job inline in-process and there is no worker to be down — reporting
`down` would make every dev machine permanently degraded, and reporting `up` would say the opposite
of what is true. A probe for a dependency the deployment does not have is worse than no probe.

**Non-critical because requests are still served.** Work defers, it does not fail; a load balancer
should not take the box out of rotation over it. `depth` rides alongside `workers` because the two
together are what an operator reads: zero workers with zero queued is a quiet Sunday, zero workers
with thirty-seven queued is press day stalled.

**It counts `Worker.all`, not `Worker.count`, and only running it live showed why.** RQ registers a
worker by adding its key to `rq:workers:<queue>` and writing a hash that expires on a heartbeat TTL.
A worker killed without a clean shutdown leaves the **set member behind** while its hash expires —
and `Worker.count` counts set members. Pointed at a dev Redis holding two such corpses it answered
**2 live workers while nothing was listening**, which is this probe's own failure mode reported as
`healthy`. `Worker.all` can only build a worker from a hash that still exists, so it answers the
question being asked. The cost is one HGETALL per registered worker. A test reproduces the stale
registration exactly and is red against `Worker.count`.

**Authorised by:** the product owner, 2026-09-10, during T19.

---

## D33 (new) — One sensitivity predicate, two sinks; and capability tokens are scrubbed from URLs

**Question.** What must an error event carry, and what must it never carry — given that D2 binds
every new surface and §7/§8 put capability secrets in URLs?

**Decision.** Three rules, all tested against the outbound bytes rather than against the options:

1. **`core.logging.is_sensitive_key` is the single definition of "sensitive."** The Sentry scrubber
   asks the same function the log redactor does. A redaction list written down twice is one that
   eventually disagrees with itself, and the half that drifts is the half nobody reads.
2. **Capability material is stripped from URLs on both tiers.** §8's `/proof/{token}` and §7's
   `/class/{token}` hand their bearer a customer's order or a graduating class's roster with **no
   session at all**, and §13.5's `?sig=`/`?exp=` is a valid storage capability for its whole TTL. An
   event carrying one is an event carrying the credential. The path survives — *which* endpoint
   failed is the entire diagnostic value of a URL; the token is the only part that is a secret.
3. **The request body is refused at two doors, not one.** This is the finding of the task.
   `send_default_pii=False` does **not** cover the body: `sentry_sdk` attaches it regardless
   (`integrations/_wsgi_common.py`), and `POST /orders/lookup`'s body is a customer's phone number —
   which §13.8 makes the *credential* for a guest order lookup, not merely PII. Setting
   `max_request_body_size="never"` shuts that door. **The body then arrived anyway, through the
   other one:** with `include_local_variables` at its default `True`, every stack frame's variables
   ride along, and FastAPI's own `routing.py` frame holds the raw request bytes. The phone number
   reached the event *after* being correctly redacted out of `request.data`. Both are now off.

**PII is scrubbed by key; capability tokens are scrubbed by shape — and the difference was forced by
what actually went over the wire.** Running the finished scrubber against a local ingest endpoint and
decompressing the envelope showed `request.url` correctly redacted **and the token still in the
payload twice**:

* **`request.query_string`** is its own event field and is not a URL, so `urlsplit` never saw it —
  the signature went out in full one key away from the URL that had just been cleaned;
* **a breadcrumb's `message`** is uvicorn's access-log line, captured verbatim by the logging
  integration, carrying the whole request line — token, signature and all.

Neither field is URL-keyed, and no list of keys would reliably have caught the second: nothing about
the key `message` says it holds a URL. So `scrub_text` matches the **shape** — a `/proof/<seg>` or
`/class/<seg>` path, a `sig=`/`exp=`/`token=` parameter — wherever it appears in any string.

**That rule stops precisely there, and the boundary is a test.** A phone number formatted into an
exception message is *not* pattern-matched and deliberately survives: guessing at PII inside
arbitrary strings is a different discipline with a far worse false-positive cost, and this codebase
does not put customer data in error strings. A capability token in a URL path is structurally
recognisable; a person's phone number in a sentence is not. What defends PII is not pattern matching
at all — it is refusing the request body and frame locals at the option.

**Over-scrubbing is its own defect, and it happened.** `filename` is on the sensitive list because
§9's `original_filename` is a customer's own file name — and applying the key rule to Sentry stack
frames replaced **every frame's source file** with the marker, leaving a traceback that named
nothing. Frames are now scrubbed structurally: their `vars` are, their `filename`/`function`/
`lineno` are not. For the same reason `name` was rejected as a bare substring on the log list: it
would have eaten `queue_name`, `template_name` and every other structural label, damaging the very
logs D31 makes the error tracker.

**Authorised by:** the product owner, 2026-09-10, during T19.


---

## D34 (new) — Production is two hostnames on one registrable domain, and that is a constraint, not a preference

**Question.** §1 says "single VPS … frontend served by `next start` on a separate port,
reverse-proxied by the same web server". One hostname or two? And is that free?

**Decision.** **Two** — `nibras.ly` for the site and `api.nibras.ly` for the API — and they **must
share a registrable domain**. Not stylistic: it is what the code already assumes and what the
cookie requires.

**Why two.** The frontend reaches the API by absolute URL (`NEXT_PUBLIC_API_BASE_URL`), the backend
knows the site by absolute URL (`PUBLIC_WEB_BASE_URL`, which builds §8's tokenised proof link), and
`app/main.py` runs `CORSMiddleware` with an explicit origin allowlist and `allow_credentials=True`.
That is a two-origin design, built in since Phase 1. Folding the API under `/api` on one host would
mean rewriting every one of those and re-testing the CSRF and cookie paths, to save one DNS record.

**Why the shared domain is load-bearing.** `_set_session_cookie` (`api/auth.py:41`) sets a
**host-only** cookie with `SameSite` from `SESSION_COOKIE_SAMESITE`, documented as `lax` in
production. SameSite is evaluated on the **registrable domain**, not the hostname — so
`nibras.ly` and `api.nibras.ly` are same-site and the cookie is sent. Give the API an unrelated
domain (`nibras-api.net`) and **every authenticated request silently stops carrying the session**:
`credentials: "include"` does not override SameSite, and a correctly configured CORS allowlist does
not help, because CORS governs whether the *response* may be read and SameSite governs whether the
*cookie* is sent at all. The symptom is a site that logs you in and then behaves as a guest.

**Found by reading, not by deploying**, and that is the point of recording it: nothing in the repo
stated it, so the first person to buy a separate API domain would have found it at launch. It is now
written beside `SESSION_COOKIE_SAMESITE` in `backend/.env.example`, at the top of
`deploy/Caddyfile`, beside `NEXT_PUBLIC_API_BASE_URL` in `frontend/.env.example`, and in the
runbook's install section. **If the API ever must live elsewhere**, the cookie becomes
`SameSite=None` with `SESSION_COOKIE_SECURE=true` — one config change, but it has to be a decision
rather than a discovery.

**Authorised by:** the product owner, 2026-09-11, during T21.

---

## D35 (new) — Caddy proxies `/media/*` to the application and never serves it from disk

**Question.** The public storage prefixes are files on the VPS's disk and Caddy is sitting in front
of them. Why pay uvicorn to serve a JPEG?

**Decision.** **Because the authorisation is in the application.** `app.main._mount_local_storage`
mounts every public prefix through `core.storage.SignedStaticFiles`, which is the only thing
enforcing §13.5's expiring signature on `assets/` and `receipts/` and D21's per-prefix
`Content-Disposition` / `Cache-Control`. A `file_server` at the edge knows none of it: it would
publish every customer's uploaded photograph and every bank-transfer receipt — an account name and
an amount — to anyone holding or guessing a URL, forever. That is the exact hole phase-7 T10 closed,
and it would be re-opened by a change that looks like an obvious performance win.

This is recorded as a decision rather than left implicit because **the wrong version is the
attractive one**. The Caddyfile therefore carries the reasoning inline, at the place someone would
edit, rather than only here.

Two consequences worth stating:

- **`Cache-Control` and `Content-Disposition` are never set at the edge.** D21 decides them per
  prefix — `assets` immutable and an attachment, `receipts` `no-store` and an attachment, `products`
  publicly cacheable — and one edge-wide value would flatten all five into whichever is wrong for
  the receipt.
- **No `request_body { max_size }` either.** The §9 upload ceiling is a `Setting` row the
  application reads (Rule 4) and refuses with a localizable 413. A smaller limit at the edge would
  answer with Caddy's own HTML error page, in neither of the shop's languages.

**The escape hatch, if the bytes ever matter:** move the objects to S3 and let the bucket presign
them. `core/storage` already documents that seam (`url_for(key, expires_in=n)` ↔
`generate_presigned_url`), and it moves the authorisation with the bytes instead of dropping it.

**Authorised by:** the product owner, 2026-09-11, during T21.

---

## D36 (new) — The backup verifies its own restore every night

**Question.** §16 asks for `scripts/backup_db.sh` (pg_dump + rotation). Is that the deliverable?

**Decision.** No — the script takes a dump **and restores it**, nightly, via a `--check` flag that
`deploy/nibras-backup.service` passes. It restores into a throwaway database, compares it table by
table against the source, asserts the restored `alembic_version`, and drops it.

**Why this is not gold-plating.** An unverified backup script is worse than no backup script,
because it converts *"we have no backups"* — a state someone would act on — into *"we have
backups"*, which nobody checks until the night it matters. The task's own verify clause says so.
Making it a flag rather than a one-off drill I performed at T21 is the difference between a property
that holds and a sentence in a document.

**The comparison is deliberately one-directional.** The live source may have **more** rows than the
dump (writes landed after `pg_dump` took its snapshot); it may never have fewer, and no table may
be missing. That asymmetry is what makes the check safe to run nightly against a live database
without false alarms — a two-sided equality check would page someone every time an order arrived
during the dump.

**Cost:** it roughly doubles the run (seconds on this dataset) and needs the role to hold
`CREATEDB`. A deployment that cannot grant that drops the flag and owes the restore drill in the
runbook on a written schedule instead.

**A timer, not cron** (§1 says "intended for a nightly cron entry"): the same nightly entry, plus
journal capture, a `Persistent=true` catch-up after downtime, and `systemctl list-timers` to show an
operator when it last ran. Phase-4 Q8 already chose timers for the proof reminder for the same
reasons. The cron one-liner is in the runbook for a host that prefers it.

**What is still not covered, named rather than implied:** the dumps are written to local disk and
rotated there, so they survive a dropped table and not a dead host; and the dump does not contain
`storage/`, so customer uploads and production artefacts need their own copy. Both are in the
runbook's "What is not automated".

**Authorised by:** the product owner, 2026-09-11, during T21.

---

## D37 (new) — The §16 API collection is generated from `openapi.json`, and pinned

**Question.** §16 wants "a Postman/Bruno collection". Hand-written or generated?

**Decision.** **Generated**, by `backend/scripts/gen_bruno.py`, from the artefact T20 committed —
and pinned by `tests/test_bruno_collection.py`, so `make test` is red when the collection falls
behind the schema. `make openapi` regenerates both, in order, because the second derives from the
first.

**Why.** A request collection that 404s is worse than none: the person holding it concludes the API
is broken rather than that their tool is old. This is the same argument T20 made about the Zod
mirrors, applied to the second hand-maintained copy of the same contract — and the phase already
recorded (phase-2 note) that a collection authored by hand *"would go stale immediately"*.

**What a generated collection cannot give you, stated so it is not mistaken for a scenario suite.**
Every route, verb, path parameter, query parameter and body shape is correct by construction. Two
things are not derivable and are therefore the operator's: **order** (log in before calling
`/cart`) and **which namespace a shared variable means** — `slug` is a *category* slug on
`/catalogue/categories/{slug}/products` and a *product* slug on `/catalogue/products/{slug}`, so one
value cannot satisfy both. Each request's `docs` block names the variables it reads, and the runbook
says this in as many words.

**Nothing secret is committed.** Path parameters bind to environment variables so a value is filled
in once rather than per request, and every variable — `csrfToken` included — ships **empty**, with a
test asserting it stays empty. An environment file is exactly where a real token gets pasted "just
for a minute" and then committed.

**Authorised by:** the product owner, 2026-09-11, during T21.

---

## D38 (new) — One hardening block, on all five units, at `ProtectSystem=full`

**Question.** The two new units are the public-facing ones. Do they get systemd hardening, and do
the three that shipped in earlier phases?

**Decision.** **All five, identically**: `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=full`,
`ProtectHome`, `ProtectKernelTunables`, `ProtectControlGroups`, `RestrictSUIDSGID`. Hardening only
the new files would leave `deploy/` looking like a considered split when it was really just
chronology — and the worker is the process that opens customer-uploaded files.

**`full`, not `strict`, and that is the whole decision.** `strict` makes the entire filesystem
read-only and would need every writable path named again as `ReadWritePaths=` — `STORAGE_LOCAL_ROOT`,
`BACKUP_DIR`, the render font cache. The day one of those moves in `.env`, the unit keeps starting
and uploads start failing with a permission error from inside a hardening directive nobody
remembers adding. `full` makes `/usr` and `/boot` read-only, leaves `/opt` and `/var` writable, and
needs no second list to stay correct. **A hardening directive that turns an upload into a 500 gets
deleted by whoever is on call**, which ends with less hardening than this.

Verified with `systemd-analyze verify` on all five units and all three timers, and
`systemd-analyze security` on the two new ones.

**Authorised by:** the product owner, 2026-09-11, during T21.

---

## D39 (Q21) — §14's SEO work and static caching are in scope, and this is the phase that has it

**Question.** §15's Phase-7 list does not name sitemap, robots, Open Graph, JSON-LD or static
caching. §14 does name all of them as requirements. Build it, or record the omission?

**Decision.** **Build it, as T22.** §14 is not ambiguous — it lists `sitemap.xml`, `robots.txt`,
full SEO metadata, Open Graph and JSON-LD `Product` by name, and adds its own reason in the same
sentence: *"the reference site invests heavily here — it is how a print shop is found."* §15's
phase list is an execution order, not a scope filter, and **there is no later phase**. Three
deferral pointers in the tree already named this one: `docs/CONVENTIONS.md` §4 ("SEO (Q8
decision) … are Phase 7"), `frontend/app/[locale]/(shop)/page.tsx` and
`backend/app/api/catalogue.py`. Closing them here is what keeps the Phase-1 deferral from becoming
the kind of unowned pointer the working agreement exists to prevent.

The alternative — launching without it — was a legitimate call for the product owner to make, and
would have been recorded here rather than left as an omission. It was not made.

**Authorised by:** the product owner, 2026-09-11, at the start of T22.

---

## D40 (new) — Cache invalidation is server-to-server, awaited in the request, and speaks slugs

**Question.** §14 wants the catalogue pages cached. T22's verify clause wants an admin edit to
invalidate them. What calls what?

**Decision.** **The API posts to the site**, awaited inside the admin request, with a shared
secret, carrying **slugs**. Three parts, each ruling something out.

**1. Not browser-initiated, because it cannot be authenticated.** The obvious design is the admin
page calling `/api/revalidate` after a successful save. It does not work: the session cookie is
host-only on the API origin — there is no cookie `Domain` anywhere in `backend/app/core/config.py`
— so a Next server on the site host **never receives it**. The endpoint would have to accept
anyone, which makes it a cache-churn lever for any visitor. This is the second time the
two-hostname shape has decided a design (D34 was the first); it is a property of the deployment,
not a detail of this feature.

**2. Not on the worker, reversing how it was first written.** Every other piece of out-of-band work
here is an RQ job, and this was one too. The argument against is **D32's own**: *a dead worker is
this platform's one silent failure.* Notifications and production renders already stop silently
when it dies; routing the storefront's freshness through the same queue would make a shop editing
prices into a site that never changes — with the API perfectly healthy and nothing in any log. So
the POST is awaited in the request, capped by `WEB_REVALIDATE_TIMEOUT_SECONDS` (2 s). The cost is
real and bounded: when the site is unreachable an admin save takes that much longer and **still
succeeds**. Admin catalogue writes are human-paced and rare; a silently frozen storefront is
neither. `make test-e2e` proved the reversal rather than argued it — on the queue version,
`admin-variants.spec.ts`'s "the option reaches the storefront" failed, because nothing was
delivering.

**3. The body names slugs, never cache tags.** `{"products": [...], "categories": [...]}`. The tag
format (`catalogue:product:<slug>`) lives only in `frontend/lib/seo/tags.ts`. A literal string
format shared between the Python and TypeScript tiers is something two languages must keep agreeing
about with nothing checking — the drift `core/arabic.py` and `_TOKEN_PATH_PARENTS` are each
documented guards against. Here it is avoidable, so it is avoided;
`test_the_body_names_slugs_and_never_a_cache_tag` keeps it that way.

**Empty `WEB_REVALIDATE_SECRET` means off**, the `SENTRY_DSN` gate shape (D31), and off is shipped.
A mismatch between the two tiers is loud rather than silent: the site answers 401 and the API
writes `web.revalidate.failed` with the status.

---

## D41 (new) — Three declarations that look like dead weight are what make the pages cacheable

**Not a question anyone asked.** Recorded because it cost most of T22 to find and would be deleted
by a reasonable reviewer.

Setting `export const revalidate` on the catalogue routes achieved **nothing**. Every page still
answered `Cache-Control: private, no-cache, no-store`. The build output reported the routes as
cacheable throughout; the only way to see it was to `curl -I` a real `next start`. Three separate
causes, each sufficient on its own:

1. **next-intl's middleware writes a `NEXT_LOCALE` cookie.** A response carrying `Set-Cookie` is
   one Next refuses to cache — so *every* storefront page was uncacheable no matter what any route
   declared. `localeCookie: false` in `i18n/routing.ts`. Nothing §12 asks for is lost: `/` still
   redirects by `Accept-Language` (`localeDetection` is untouched); what goes is the cookie
   *memory* of a previous choice, which only applied to a bare `/` visit — and with
   `localePrefix: "always"` every real address already carries its locale.
2. **`app/[locale]/(shop)/layout.tsx` never called `setRequestLocale`.** `SiteHeader` is a *server*
   component calling `getTranslations()`, and with no locale in next-intl's request store that call
   falls back to `headers()` — opting the **entire storefront subtree** out of static rendering.
   A latent defect since the route group was introduced, invisible until something wanted to cache.
3. **A dynamic segment is not cached unless it declares `generateStaticParams` at all** — even when
   the function returns nothing. The two `[slug]` routes return `[]`, which is exactly the shape
   Phase 1 chose: nothing prerendered at build (so a clean `next build` still needs no running
   API), each slug rendered once on first request and cached after.

Measured after, not assumed: `x-nextjs-cache: MISS` then `HIT`, `Cache-Control: s-maxage=3600,
stale-while-revalidate`. `lib/seo/revalidate-config.test.ts` pins (3) and the absence of
`force-dynamic`; `e2e/seo.spec.ts` asserts the `HIT` itself, which is the only check that covers
all three at once. The consequence worth carrying: **a dropped tag is served stale once while Next
regenerates**, so an edit shows on the second read, not always the first.

---

## D42 (new) — The resume lookup returns every roster; the *editor* picks the oldest one still open

**Date: 2026-09-11, during T23.**

**Question.** T23 gives the editor a way to find the roster it forgot:
`GET /personalization-sets?master_design_id=…`. A master can have several — the defect it closes is
what created them — so two things had to be decided: which one the click reopens, and where that
choice lives.

**Decision.** The route answers **every** roster the owner holds against that master, **oldest
first**, `entries_open` on each. The editor reopens **the first one that is still open**, and
creates only when there is none.

**Oldest, not newest.** The first roster is the one holding the names *and* the one whose
`share_token` was handed to the graduating class — §7's shareable link. A duplicate made by the
defect is always the younger, emptier row, and reopening it would leave the classmates' own
submissions arriving somewhere the representative still could not see. (`id` breaks the tie, because
`created_at` defaults to `func.now()` — the transaction clock — so two sets written in one
transaction carry the same instant. Only a test does that; the ordering assertion would otherwise
have been decided by a random UUID.)

**Open, not merely existing, and this is the half a resume could have broken.** `entries_open` is
false once checkout froze the order (`services/checkout.py:424`). Resolving onto a frozen roster
would trap the shop's *repeat* customer — a second graduating class off the same design — on sixty
names already pressed, in a table that refuses every edit because a cart line was sold against it
(`personalization.set_in_cart`). So a frozen roster is skipped and the next class starts clean.
`e2e/class-order.spec.ts` asserts exactly that, after the order it just placed.

**The filter is not in the service.** The route reports what exists and the caller decides, because
a roster hidden from this route is hidden from every future reader of it — the admin surface that
wants to see a finished class order among the duplicates included. `entries_open` and `row_count`
are on the wire for that decision, which is why neither is trimmed from the list view.

**The 404 stays on the master.** An unknown *or* foreign `master_design_id` is the generic
`personalization.set_not_found`, never an empty list: an empty list would answer whether that design
id is real (§13.1). A master that simply has no roster yet answers `[]` — the precondition `POST`
exists for, and the one case the two must not be confused in.

---

## D43 (new) — The §13.4 personalisation budget is raised for the e2e API, because the whole suite is one IP

**Date: 2026-09-11, during T23.**

**Not a question anyone asked.** Recorded because the symptom names nothing close to the cause, and
the next person to add a class-flow assertion will meet it.

`personalization_rate_limit_max` is **20 requests per 60 s per client IP** (§13.4). Playwright runs
`workers: 1` from `127.0.0.1`, and the desktop project finishes in ~45 s — so `class-link`,
`class-order`, `class-table` and their `@mobile` twins **share one counter inside one window**.
Counted off the API's access log at T23, the suite made exactly **20** rate-limited personalisation
requests. It was sitting on the ceiling.

T23's one added table-open was the 21st. What that looks like is a **90-second
`waitForResponse` timeout** in `@mobile the class table is usable on a phone` — a spec that has
nothing to do with the change, reported as a frontend hang, with no 429 named anywhere in the
failure. The only trace of the real cause was the rate-limit message rendered in the page snapshot.

**`make test-e2e` now starts its API with `PERSONALIZATION_RATE_LIMIT_MAX=200`.** §13.4 bounds one
abuser, not twenty-three browser tests behind one address, and the limiter's own behaviour is pinned
where it belongs — `test_rows_endpoint_is_rate_limited`, which monkeypatches the setting and asserts
the 429. **Raised, not disabled:** a runaway refetch loop still exhausts 200, which is the
regression a browser suite could otherwise only notice as slowness. The reasoning is written at the
`make test-e2e` recipe, not only here.

---

## D44 (Q15) — The §15 load check is a gate with a number, and the number is the product owner's

**Date: 2026-09-11, at the start of T24.**

§15 lists *"load check on the configurator"* among Phase 7's deliverables and defines neither what
it measures nor what passes. Both halves are answered here, because a load check with no threshold
is a number somebody reads once and a load check with a threshold nobody agreed to is a gate that
gets deleted the first time it goes red.

**What it measures:** `GET /configurator/config` and `POST /pricing/quote`, at a stated concurrency,
reporting p50/p95/p99 and an error rate per endpoint. The quote is the hot path, not the catalogue:
it re-runs on every debounced edit a customer makes.

**What passes — the product owner's numbers, confirmed 2026-09-11: p95 < 500 ms at 50 concurrent
quote requests, zero errors.** `scripts/loadcheck.py` exits non-zero when either half is missed.

**What it does not measure, recorded so the two are never conflated.** §14's *"interactive within 3
seconds on a mid-range Android over 4G"* is a **device** claim about bundle, parse and paint. No
server-side timing can answer it; a green load check is not evidence for it. Its neighbour is
`make lighthouse-configure`, and its real answer is a handset. That gap stays open and is named.

**The payload is discovered, never written down** (Rule 4): the stole, its panel geometry, the
method its colour allows, the font family and the swatch all come from the shop's rows through the
public endpoints the editor itself uses. A hardcoded colour or method anywhere in the rule engine
would have made this script impossible to write, so it doubles as a check on Rule 4.

**It runs the deployed shape.** `make loadcheck` starts `uvicorn --workers $(WEB_CONCURRENCY)`,
matching `deploy/nibras-api.service`. Measuring the single-process dev server would measure a server
nobody deploys, and worker count turned out to be the first-order term in every figure.

**It raises §13.4's quote budget for its own run, and says so.** `quote_rate_limit_max` is 60 per
60 s **per IP**; a load check is one IP. Unraised, the sanctioned run 429s after the first second and
reports a 100 % error rate that reads exactly like a broken server — the D43 failure mode, one
endpoint over. Raised to 5000, never disabled, and 429s are counted and named separately from errors.

## D45 (Q19) — The Safari desktop + iOS shaping gate is an accepted launch risk with a name on it

**Date: 2026-09-11, T24. Decided by the product owner (Mohammed Elmargane).**

ADR-001 requires the four spike strings to shape correctly in **Chromium, Firefox, Safari desktop
and Safari on iOS**. Chromium 151 and Firefox 153 passed on 2026-08-13; the two WebKit engines have
never been tested, because testing them needs Apple hardware nobody on this project has. It is the
oldest unmet acceptance criterion in the repo and it has been carried as "untested" for four weeks.

**It is closed as an accepted launch risk, dated, with the product owner's name against it** — not
carried, not assigned, not deferred. There is no Phase 8 and there is no task here: this is hardware,
not engineering. Recording it as an owned risk is the honest outcome; leaving it as "untested" in a
gap list is how it reached a fourth week.

**What the risk actually is, stated so it can be judged rather than feared.** WebKit shapes Arabic
with CoreText where Chromium and Firefox both use HarfBuzz — so the untested engines are the two
that share an implementation the tested pair does not. The §5.8 guardrail breakages reproduced
*identically* in both tested engines, which is evidence they are engine-independent rather than
Chromium workarounds, and the server renders every production artefact with its own HarfBuzz
regardless of the browser (Rule 1) — so a WebKit divergence would mis-position the customer's
*preview*, never the print file. The proof gate sits between the two.

**The remedy, if it fires:** escalate to `HarfbuzzShaper` behind the existing `TextShaper` seam,
which exists for exactly this and is why ADR-001 wrote it. **The trigger:** the first iOS customer
reporting text that looks wrong, or anyone acquiring a Mac or an iPhone, whichever comes first —
`spike/arabic-canvas.html` is self-contained and needs no server, so the check costs minutes.

## D46 (Q23) — The parked npm advisories are taken where the pins allow, and the residue is named

**Date: 2026-09-11, T24.**

Phase 1 parked the frontend advisories for "Phase 7 hardening" with a hard constraint: `npm audit
fix --force` would move the SPEC-required exact Fabric v6 pin and the framework majors, which is
why it was parked rather than run. **The non-forced fix is taken; the constraint holds.**

**Moved** (three real packages, the rest their platform binaries): `next` 15.5.23 → **15.5.25**,
closing two *critical* advisories — an unauthenticated RCE on Windows-hosted servers, and one in the
image-optimisation API via AVIF; `sharp` 0.34.5 → **0.35.4** (libvips/libheif CVEs); `js-yaml`
4.3.1 → **4.3.2**. `package.json` ranges are untouched — every move was already inside a declared
range, so this is a lockfile change. Re-proved after the bump: `make lint`, `make test`
(1617 + 650), `make build` at an unchanged 103.0 kB shared, `make test-e2e` 23/23.

**Held, with the reason each pin stands:**

* **`fabric` 6.9.1** — the SPEC-required exact pin; the fix is `fabric@7`, a major. Both advisories
  are **SVG-export XSS** (`toSVG()` serialization, and gradient `colorStops` escaping), and
  `grep` over the whole frontend source finds **no `toSVG`, no `Gradient`, no `colorStops`**: the
  editor serialises with `toObject()`/`toJSON()` and rasterises thumbnails with `toDataURL`. Phase 1
  called these "dormant" because nothing used Fabric yet; that word is no longer right — the
  configurator has been live since Phase 3 — but the **code path is still unreachable**, which is a
  stronger statement than dormancy and is the one recorded here.
* **`next-intl` 3.26.5** — the fix is 4.x, a major across every message-bag call site and the
  middleware. The open redirect is the live half; the prototype pollution needs
  `experimental.messages.precompile`, which this project does not use.

**Two of the seven residual advisories are against packages that are not installed**, which is worth
stating because a "critical" in `npm audit` output otherwise reads as a critical in the product.
`tar` and `canvas@2.x` are reachable only through `fabric`'s **optional** `canvas ^2.11.2`; this
project supplies its own `canvas@3.2.3` devDependency (the Node-side Fabric layout tests), npm dedupes
to it, and `npm ls tar` returns empty. Neither is on disk and neither ships to a browser — and
`canvas` is a devDependency in any case. The remaining `postcss 8.4.31` is `next`'s own bundled copy,
used at build time.

**Count: 9 advisories (2 critical, 6 high, 1 moderate) → 7 (1 critical, 4 high, 2 moderate)**, with
the critical and two of the highs being the not-installed `tar`/`canvas` chain.
**Trigger for revisiting:** a Fabric 7 migration, or `next-intl` 4, each its own task.
