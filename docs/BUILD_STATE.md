# BUILD_STATE

## Current position
Phase: **7 — Upload Orders and Hardening, IN PROGRESS** (planned in `docs/phases/phase-7.md`,
revised 2026-09-04 at `8b066c2`; **24 tasks**, T1–T23 built — only **T24**, the phase's own
verification and hand-over, remains). Phases 1–6 complete.

Last completed task: **T23 (Phase 7) — the class-roster resume lookup, and the twenty-first request
that broke an unrelated spec** (2026-09-11). §1 item 11 is closed: the gap recorded on 2026-09-03,
re-assigned twice and named a closer that never closed it, is gone — `GET /personalization-sets?
master_design_id=…` exists, and the editor **resolves before it creates**. The defect was never
visible in the roster it returns; it was visible in the *second* one, because the set id lived only
in the configurator store and a reload clears it — so a representative who came back to a saved
design got an empty table beside their sixty names, **with the class link their graduates were
already holding still pointing at the first roster**. **The resume reopens the oldest roster still
open** (D42), and `entries_open` is doing real work there: checkout freezes a roster, and resolving
onto a frozen one would trap the shop's repeat customer — a second graduating class off the same
design — on names already pressed, in a table that refuses every edit. Both branches are browser
assertions, and both were proved able to fail. **The finding is in the harness and names nothing
close to its cause (D43):** the added table-open was the **21st** rate-limited personalisation
request of the suite, against §13.4's 20-per-60-s **per-IP** budget — Playwright is one worker on
one address and the desktop project finishes inside one window, so the three class specs and their
`@mobile` twins share one counter. Counted off the access log, the suite was sitting at exactly 20.
It surfaced as a 90-second `waitForResponse` timeout in an unrelated `@mobile` spec with no 429
named anywhere. `make test-e2e` now runs its API at `PERSONALIZATION_RATE_LIMIT_MAX=200` — raised,
not disabled. `make lint` green, `make test` **1617** backend (+5) + **650** frontend (+2) green,
`make test-e2e` **23/23**, `make build` green at shared 103.0/115.0 kB.

Previous task: **T22 (Phase 7) — SEO and static caching, and the three declarations that
were the difference between a cached page and a comment** (2026-09-11). §14's SEO clause is built:
`sitemap.xml`, `robots.txt`, Open Graph, canonical + `hreflang`, and a JSON-LD `Product` document,
all walked from database rows rather than written down. **Q21 is answered as D39 — in scope**,
because §14 names every one of those as a requirement and there is no later phase.
**The finding is that setting `revalidate` on the catalogue routes achieved nothing and nothing
said so.** Every storefront page kept answering `Cache-Control: no-store`; `next build` reported
the routes as cacheable, `make test` was green, and only `curl -I` against a real `next start`
showed it. Three independent causes (D41), each sufficient alone: next-intl's middleware wrote a
`NEXT_LOCALE` cookie and Next will not cache a response carrying `Set-Cookie`; the `(shop)` layout
never called `setRequestLocale`, so `SiteHeader` — a *server* component calling `getTranslations()`
— fell back to `headers()` and opted the whole subtree out of static rendering; and a dynamic
segment is not cached at all unless it declares `generateStaticParams`, even returning `[]`. Fixed
and measured: MISS→HIT at `s-maxage=3600` on every catalogue page in both locales.
**Invalidation is server-to-server because the obvious design cannot be authenticated** (D40): the
session cookie is host-only on the API origin, so the site could never identify an admin browser
calling it. It was written on RQ first and `make test-e2e` reversed that — with nothing delivering,
`admin-variants.spec.ts` failed — and the deeper reason is D32's own, that a dead worker is this
platform's one silent failure and the storefront's freshness must not become the fourth thing that
stops quietly. `make lint` green, `make test` **1612** backend (+12) + **648** frontend (+34)
green, `make test-e2e` **23/23** (+5), `make build` green with the API down.

**The Phase-6 launch blocker is closed.** **The Phase-6 launch blocker is closed.** The §15 Phase-6 acceptance order is now fulfillable in
full: the six derived units whose ink fell 0.10 mm off the platen — 54 `vinyl_cut` files against 60
`weeding_guide`s, six of them orphans, with nothing anywhere saying which graduates were missing —
are fixed at the placement and refused at the table if they ever recur. `test_production.py`'s
`test_sixty_side_panel_graduates_yield_sixty_cut_files_and_sixty_guides` asserts **60 and 60** and
fails loudly at the pre-fix placement, so the count is a test rather than a walkthrough. Full
measurements in the T1 entry under "Completed tasks".

Before that: **T21 (Phase 7) — the §16 deployment deliverables, and the two ways this
platform breaks quietly on a real host** (2026-09-11). §16's checklist is now complete: the
`nibras-api` and `nibras-web` units, `deploy/Caddyfile`, `backend/scripts/backup_db.sh`, and the
Bruno collection — **generated from the `openapi.json` T20 committed**, which is what answered the
Phase-1 objection that a hand-authored collection "would go stale immediately". **Two findings
came from reading the code rather than from the spec, and both fail silently in production.**
(1) **The Caddyfile must *proxy* `/media/*`, never serve it.** `SignedStaticFiles` in the
application is the only thing enforcing §13.5's signature on `assets/` and `receipts/` and D21's
per-prefix headers; a `file_server` at the edge — the obvious performance win — would republish
every customer photograph and every bank-transfer receipt to anyone holding a URL, re-opening
exactly the hole T10 closed. The reasoning is written at the line someone would edit, not only in
the decision log (D35). (2) **The API host and the site must share a registrable domain.** The
session cookie is `SameSite=Lax`, judged on the registrable domain — so `api.nibras.ly` works and
`nibras-api.net` would mean every authenticated request silently stops carrying the session, with
CORS configured perfectly and no error anywhere (D34). Nothing in the repo had stated it; four
files do now. The backup **verifies its own restore nightly** (D36) rather than leaving that as a
drill someone remembers: `--check` restores what it just wrote, compares it table by table
one-directionally (the live source may have gained rows, never lost them), and asserts the restored
`alembic_version` — proved working against `nibras_scratch` (32 tables, 142 rows) **and proved able
to fail**, exit 1 on a truncated dump. The same hardening block went on **all five** units rather
than only the two new ones, at `ProtectSystem=full` not `strict`, because a directive that turns an
upload into a 500 gets deleted by whoever is on call (D38). **`docs/RUNBOOK.md` was owned by
`root` and unwritable** — which is why T19's claimed Operations section never existed; it is written
now. `make lint` green, `make test` **1600** backend (+4) + **614** frontend green,
`systemd-analyze verify` clean on 5 units + 3 timers, `caddy validate` valid in both vhost states.

And before that: **T20 (Phase 7) — the OpenAPI contract test, and the checkout refusal a
configured-stole customer could not see** (2026-09-10) — the Phase-6 §1 item 5 gap, deliberately
deferred to here. The 23 Zod mirrors in `frontend/lib/api/` were hand-maintained copies of the
Pydantic schemas and **nothing had ever compared them**; the check now does, from the committed
`openapi.json`, at every one of the **97** places `lib/api` turns a response body into a typed
value. **It found six drifts on its first run and one of them was a live defect on the checkout
path.** `checkout.ts` kept its own copy of the §4 price-conflict breakdown, and the copy modelled a
*variant* line only — `variant_id`/`product_id` non-nullable, `item_type`/`stole_base_id`/`method`
absent. A **configured-stole** line sends nulls in exactly those two fields, so a price change
mid-checkout failed `safeParse`, `PriceChangedError` was never thrown, and the customer got a
generic error where §4 requires the fresh breakdown and an explicit re-confirm — on the one product
line this business exists to sell. Demonstrated, not reasoned: the pre-T20 mirror was run against
the bytes `test_checkout.py` now pins and rejects them. **The other five were the schema
under-describing itself**, not the client being wrong: eight response fields typed `str` where the
`In` schema beside them already used the enum (`PanelRole`, `TextOrientation`, `LinePolicy`,
`TextAlign`, `CrossAlign`, `PrintMethod`, `VinylFinish`, the DPI verdict), two typed `dict` where
both producers build the same two floats, `is_guest` missing from the guest-session mirror, and a
`?locale=` the receipt route has never declared. **The §4 409 body was the one response shape the
OpenAPI document did not carry at all** — `PriceChangedResponse` existed and was never declared in
`responses=` — so the mirror nothing could check was the mirror that was wrong. It is declared now,
envelope and all. `make lint` green, `make test` **1596** backend (+1) + **614** frontend (+189)
green, `make test-e2e` 18/18, `make build` green at shared 103.0/115.0 kB.

And before that: **T19 (Phase 7) — Sentry, `/health` completion, and the two ways a customer's
phone number reached an error report** (2026-09-10) — §14's third clause. **Two of its three parts
existed; the third did not, and neither did the correlation id that makes any of them useful:**
there was no error tracking of any kind, nothing structured ever logged a server error, and
`grep -rn "request_id" app/` returned nothing — no middleware, no contextvar, no header — so the
task's own verify clause named an id the platform did not have. **Q20 is answered as D31: the shop
has no Sentry account, so `SENTRY_DSN` ships empty and the structured JSON logs *are* the error
tracker**, which RUNBOOK now says in as many words instead of implying one that does not exist. That
answer is what made two latent logging defects load-bearing, and both were real: the failure path
had no structured line at all, and **`exc_info=True` was rendering as the literal `true`** because
the structlog chain had no `format_exc_info` — `services/assets` had been asking for a traceback
since Phase 5 and getting a flag. **The finding of the task is that `send_default_pii=False` does not
mean what its name suggests.** `sentry_sdk` attaches the request body regardless, and
`POST /orders/lookup` carries the phone number §13.8 makes the *credential* for a guest order;
`max_request_body_size="never"` shut that door and **the body arrived anyway through the other one**
— with local capture on, FastAPI's own `routing.py` frame holds the raw request bytes, so the phone
number reached the event *after* being correctly redacted out of `request.data`. A field-by-field
assertion would have passed; serialising the envelope and searching the bytes is what caught it, and
is how the test is written. **Over-scrubbing proved to be its own defect in the same hour**: adding
`filename` for §9's `original_filename` blanked *every stack frame's source file*, so frames are now
scrubbed structurally, and a bare `name` was rejected from the log list for the same reason —
it would eat `queue_name` and every other structural label, damaging the very logs D31 just promoted.
`/health` gains a **`queue`** probe (D32), gated like `virus_scan`, because a reachable broker is not
a listening worker and a dead worker is the platform's one silent failure — and **that probe shipped
wrong and the walkthrough caught it**: `Worker.count` counts registry *set members*, which a worker
killed without a clean shutdown leaves behind, so against a dev Redis holding two corpses it reported
**"up, 2 workers" while nothing was listening** — its own failure mode, as `healthy`. **Two further
leaks only the live run could show**, both after `request.url` was already clean: `request.query_string`
is a separate field `urlsplit` never sees, and a breadcrumb's `message` is uvicorn's access line
carrying the whole request — so capability tokens are now matched by **shape** wherever they appear,
while PII stays key-matched and a phone number in an exception message is deliberately left alone.
(The first pass at that check searched the *compressed* bytes and proved nothing; decompressing is
what found them.) The browser half is `@sentry/browser` **behind a dynamic import**, so the shipped
DSN-less build never fetches it and §14's budget is untouched. `make lint` green, `make test`
**1592** backend (+34) + **425** frontend (+8) green, `make test-e2e` 18/18, `make build` green at
shared 102.0/115.0 kB.

And before that: **T18 (Phase 7) — the reporting dashboard, and the chart that was drawing a
timeline it did not have** (2026-09-10) — the screen for §11's *"Reports"*. T17 built all five
figures and **nothing called them**: `GET /admin/reports` answered the whole dashboard in one
payload and no page asked it anything, so the reports were readable by a developer with an HTTP
client and not by the shop. `/admin/reports` now answers, linked from `AdminNav`, `admin`-only, with
every figure a formatted server integer and **no arithmetic anywhere on a number** (Rule 2 — the
average order value is the server's, rounded once, never `total / order_count` recomputed on the
client). **Top products is ranked by revenue with units as a *column*, not a toggle** (product
owner): the backend ranks by revenue and truncates to `reports.top_products_limit`, so re-sorting
those rows by units would render "the top N by revenue, reordered" under a units heading — a
different list whose omissions are exactly the rows a units ranking exists to surface. The walkthrough
data makes the case visible: a 12-unit product ranks **fourth** on a four-row table, and the note
under the heading says why. **The one real defect this task found is in the drawing, and only real
data showed it:** the report is **sparse** — `_revenue` groups paid orders, so a day that sold
nothing produces no row — and four sales spread over thirty days drew as **four adjacent bars**,
which says "four comparable periods, back to back" about data that says nothing of the kind.
`fillRevenueBuckets` puts the gaps back, and takes the grid's **phase off a bucket the server already
returned** rather than writing "weeks start Monday" a second time in TypeScript; it invents no
figure (the bars it adds are zero) and falls back to the raw series if the derived grid would lose a
bucket, because a tidier chart missing a day's takings is worse than an untidy one. `formatDate` is
new for the same class of reason: `formatDateTime` renders `2026-09-01` as a UTC *instant* in the
browser's zone, filing every bucket a day early for a reader west of Greenwich and throwing away the
D30 resolution that `reports.timezone` exists for. **§12's numerals resolve to Western digits on both
locales**, per the shipped `numeralSystemForLocale` decision — a deviation from T18's verify clause
as written, recorded below. `make lint` green, `make test` **1558** backend + **417** frontend (+29)
green, `make test-e2e` **18** green (+2); walked live on `nibras_scratch` in both locales against
seeded paid, refunded and unpaid orders. **Closes the T17 gap: §11's reports now have a screen.**

Before that: **T17 (Phase 7) — the five §11 report lines, and the sixty-graduate trap
underneath one of them** (2026-09-09) — §11's *"Reports: revenue by period, top products, method
mix, average order value, abandoned configurator sessions"*. **Nothing in the codebase read orders
in aggregate:** `services/admin_orders` lists and filters them one at a time, so the shop could
answer "what is this order" and not "what sold last month". `GET /admin/reports` now answers all
five over one window, `admin`-only, with **every figure a sum of frozen columns** — `grand_total`
for revenue, `line_total`/`quantity` for the line metrics — and `PricingService` never called
(Rule 2: re-pricing an August order under September's tiers is not a report, it is a different
number). **Q8 is answered as D27** — an abandoned session is a `Design` with no cart line, no order
item and **no roster entry**, stale past a `Setting` — and that third exclusion is the whole task in
miniature: `materialise_units` writes one real `Design` row per graduate and none is referenced by a
cart or an order, so excluding only the two obvious referents would have reported a **successful**
sixty-name class order as **sixty abandoned sessions**, with the number growing alongside the shop's
best orders. **Revenue is `payment_status = paid` on `grand_total` (D28)**, which needs no §8 status
list to keep in sync — a refund stamps `refunded` and leaves on its own. **Figures are frozen,
labels are live (D29):** grouping is on the frozen id, but a product renamed mid-period would
otherwise rank as two rows summing to neither's total, and the frozen design-line snapshot carries a
stole's colour and **not its cut**, so three pairs of the same colour would all read "Navy".
**`reports.timezone` is the one non-UTC date in the codebase (D30)** — UTC buckets file every
Libyan sale before 02:00 under the previous day, a wrong number nobody would notice because the
totals still add up — and its fallback was a genuine bug until a test caught it: falling back in
Python while still handing the raw row to Postgres' `timezone()` turns a typo in a `Setting` into a
500 from the database. **D2 is asserted against the bytes**, not against a reading of the schema: no
report body carries a customer name, phone, email, address or even an order number, and the pin that
production downloads stay `admin | production_staff` is checked rather than assumed. `make lint`
green, `make test` **1558** backend (+38) + **388** frontend green; walked live on `nibras_scratch`.
**Recorded backend-complete / UI-deferred — the dashboard is Phase-7 T18.**

Before that: **T16 (Phase 7) — the variants panel, and the Phase-1 deferral that sat five
phases without an owner** (2026-09-09) — §11's *"Catalogue CRUD"* for the one part of a product the
dashboard could not touch. **The API has been complete since Phase-1 T6 and nothing ever called
it:** `POST` / `PATCH` / `DELETE /admin/products/{id}/variants` shipped 2026-08-14, the T10 editor
covered bilingual fields, price tiers and images, and a SKU, a size or a stock count could be
changed only with an HTTP client or by re-running the seed. The original note said *"a later task
(or Phase 2) can add the editor"* — it named no owner, so no one did, for five phases; that entry is
the reason the working agreement has a backend-complete / UI-deferred rule at all.
`/admin/products/{id}` now carries an options panel — create, edit, adjust stock, and delete behind
a confirmation that names what is lost. **The one real design decision is the `attributes` dict.**
It is free-form JSONB carrying *two* JSON types that both matter — bilingual labels as strings,
printed dimensions as numbers — and the numbers are load-bearing: `variantOrderedSize` answers
`null` for a width that comes back as `"210"`, so §9's DPI check would fall to `not_checked` with
nobody told. A key/value editor that stored everything as text would have introduced exactly that,
the first time an admin corrected a typo in a SKU, with no error raised anywhere. So each attribute
row carries an explicit **type** — text, number, or a `json` lane that exists only so the editor
cannot destroy a value it has no field for — and a mistyped one is **refused**, with its own
row-level wording, rather than coerced (§13.1). **Stock is shown raw, with no band drawn over it**:
the in/low/out label is derived server-side against a `Setting` the admin catalogue API does not
serve, and T15 settled the general form — a threshold comparison written twice is one that
eventually disagrees with itself. **`price_delta` needed a signed parser**, being the one money
field whose contract is signed: the shared `majorToMinorUnits` answers `NaN` for a minus, which
`JSON.stringify` writes as `null` and the API refuses with nothing on the screen to explain it.
**Three `admin.*` codes got wording that had never existed** — `variant_sku_taken` and
`variant_not_found` unworded since Phase-1 T6, `image_not_found` since the same day — and with them
every `admin.*` code the backend can raise is answerable in both locales **for the first time**, so
`test_message_parity` now asserts that as an invariant instead of trusting the next person to
notice. `make lint` green, `make test` **1520** backend (+6) + **388** frontend (+33) green,
`make test-e2e` **16/16 green** (15 before this task), including a new `ar` spec that walks the
whole verify clause: an option created with a label and a measurement, the measurement read back off
the API as a **number**, a duplicate code refused in words, stock driven to zero and the storefront
agreeing, and the option removed from the table and from the shop.

Before that: **T15 (Phase 7) — the §11 stock screen, and the low-stock alert that says a
roll is running out** (2026-09-09) — §11's *"Inventory: stole stock, vinyl roll remaining length
with low-stock alerts"*. **The movement half has been automatic since Phase 4, and nothing ever said
the numbers out loud:** `services/inventory` decrements on `in_production` and restocks on
cancellation, so the stock has always been right and only ever visible inside the edit forms that
happen to carry it — a stole's count was not visible anywhere at all, and a roll ran down in a column
nobody opened until press day. `/admin/inventory` now reads every **active** pair and roll in one
payload, banded server-side against thresholds that are `Setting` rows (Rule 4), and **Q16 is
answered as D25**: the alert goes two places — one WhatsApp message on the crossing, through §10's
channel to a recipient held in a `Setting` row, and a dashboard banner **derived from current stock
on every load**, which is what makes it clear itself the moment the shop restocks, with nothing to
dismiss and no second state to update. **"Exactly once" is an edge, not a flag (D26):** the alert
fires on the transition from *above* the threshold to at-or-below it, measured across a row's own
decrement, so a busy day sends one message and not forty and a restock re-arms the next crossing by
itself — there is deliberately no `low_stock_alerted` column, because a stored flag is a second piece
of state that can disagree with the number it describes and would have to be cleared on every path
that raises stock. **The route is read-only on purpose**: restocking is editing the row that carries
the number, which the configurator screens already do, and two write paths onto one column is how the
two of them drift — so the screen links out to that form rather than growing a control of its own.
**`admin` only**, unlike the production routes: §11 scopes `production_staff` to "order queue and
files". The recipient row **ships empty, and empty means no message** — an invented number would
dispatch real messages to whoever owns it — so the alert degrades to the banner until the shop gives
its own number, recorded as a gap with that as its trigger. Only active rows alert or appear: a
retired colour cannot be pressed, so "it is low" is not a fact anyone can act on. `make lint` green,
`make test` **1514** backend (+22) + **355** frontend (+5) green, `make test-e2e` **15/15 green**
(14 before this task), including a new `ar` spec that names no threshold — it reads both off the
payload — and walks the whole verify clause: a roll stocked and read back in metres on a different
screen, driven down to the threshold, shown low, named in the dashboard banner, restocked, and the
banner gone.

Earlier task: **T14d (Phase 7) — the clip-art and template screens: the last two of
§11's five** (2026-09-08) — and with them **T14 is complete**: every resource §11 names under
*"configurator inventory CRUD (stoles, vinyl colours, fonts, clip art, templates)"* is now editable
by the shop, so §15's "no code deployment" claim is true of the dashboard and not only of the
database. **The phase plan grouped these two wrongly and this task did not follow it.** T14's size
note pairs them as *"both file-upload forms and share a component"*; clip art is an upload and a
template carries no file at all, so they are two different shapes and got two independent forms —
which the previous entry had already flagged as worth re-reading before starting. **Clip art is the
one screen whose row is geometry, not a file**: an SVG is an executable document, so `core/svgclipart`
reduces the upload to closed contours in millimetres and the document is *discarded*, and the table
draws each mark from `svg_path` itself — the same inline `<path>` the customer's picker draws — which
is the only preview that can say the sanitiser kept the drawing recognisable. **Templates are the
Rule 3 case**: the form posts a **design id**, never a canvas, so the source field takes the editor
address an admin can actually copy (`?design=<uuid>`) and pulls the id out of it, and the server
copies and re-validates that row. Ten clip-art refusal codes and three template ones got bilingual
wording, one per cause, each naming the fix — convert text to outlines, flatten gradients, simplify
the shapes — because §13.1's specificity is only worth what the last step preserves; the `design.*`
codes a refused promotion carries needed none, since `useApiErrorMessage` already falls through to
the shared `DesignErrors` bag. `make lint` green, `make test` **1492** backend + **350** frontend
green, `make test-e2e` **14/14 green** (13 before this task), including a new `ar` spec that walks
the whole loop — artwork with live text refused by its own code, a mark uploaded and read back as
path data rather than a stored file, that mark inserted on a canvas, the design saved and promoted
to a template, the template offered to a customer, and both retired out of the pickers with their
rows intact. **All five configurator-inventory screens now exist.**

Before that: **T14c (Phase 7) — the design-fonts screen, and the font a customer's canvas
actually shapes with** (2026-09-07) — §11's fonts half of "configurator inventory CRUD", plus the
frontend half of a divergence open since Phase-4 T4. **The screen was the smaller part.** `TextTool`
has listed every active `DesignFont` since Phase 3 and T12 made an uploaded one resolvable by the
render tier — but `StoleCanvas` registered only `BUNDLED_DESIGN_FONTS`, four families hardcoded in
the frontend, so a family the shop added was **selectable and never in `document.fonts`**: Fabric
measured and drew it with a substitute while the server quoted, validated and printed the real
binary. A customer positioning text against metrics the press will not have is exactly what §5.8-6
exists to prevent, one tier down. Both the editor and the §7 row preview now build their face list
from `GET /configurator/fonts` (`designFontAssets`), with the bundled four as a floor so a failed
query degrades to today's behaviour instead of a fontless canvas. **In its own effect, deliberately**
— adding the font list to the canvas build effect's dependencies would rebuild the canvas when the
query resolves, the tear-down the stole-colour prop was moved out of that effect to avoid — so the
build effect leaves a re-measure behind a ref and the font effect calls it once the faces settle.
**A second real bug was found on the way:** `loadDesignFont` hardcoded `format("woff2")`, which is
fatal for the TTF/OTF/WOFF the upload route accepts — a wrong `format()` makes the browser discard
the source unread. `fontFaceSource` now declares a format only for a container it recognises and
omits it otherwise, letting the browser sniff bytes the server has already judged by magic number.
**And a third, incidental:** `lib/fonts/design-fonts.ts` has carried a literal **NUL byte** in a
template literal since Phase-5 T7, which made git treat the file as *binary* — every change to it
for four phases showed as `Bin 5025 -> …` with no diff, and `grep -I` skipped it entirely. Written
as `\u0000` now: same key, same behaviour, a file that can be reviewed. `make lint` green,
`make test` **1492** backend + **350** frontend (+10) green, `make test-e2e` **13/13 green**,
including a spec whose own negative pre-check caught that `document.fonts.check()` answers `true`
for a family nothing ever registered — it cannot see this bug, so the assertion is over the set's
own contents instead. **One screen remains**: clip art + templates (T14d).

And before that: **T14b (Phase 7) — the three stole screens: cuts, fabrics, and the pairs
they make** (2026-09-07) — §11's "configurator inventory CRUD" for the thing §15's acceptance
sentence is actually about. T14a proved "no code deployment" for **vinyl**, the restocking surface;
a *stole* took three more screens, because a stole is a **colour cut in a style** and its three
resources had a write API since T13 and no screen at all. `/admin/configurator/stole-styles`,
`/stole-colours` and `/stoles` now exist, and the sub-nav lists them in the order the shop builds a
stole — describe the cut, add the fabric, pair them at a price — because **a fabric with no pair
reaches no customer**, which is the first thing that goes wrong and is now said on the screen rather
than discovered. **D24's freeze is carried into the UI structurally, not as a guess**: labels and
geometry are two forms with two saves, because `PATCH` is always allowed and
`PUT …/panels` is refused once a design references the cut, and a rename must not be lost to a
refusal. Whether a style is in use is deliberately **not** predicted — the admin API does not expose
customer designs, and it should not — so the form is always offered and `admin.style_in_use`
answers, with wording that names the operation that does work (retire this cut, add the new one).
**The T13 error codes got their wording here**, all nine, in both locales. Geometry is a list, not a
row at a time: each print area is its own labelled group, order *is* `position` (the server derives
it), and a repeated `role` is refused in the browser as well as at the API, because a role is the
identity a design's content is carried across a style change by. `make lint` green, `make test`
**1492** backend + **340** frontend (+11) green, `make test-e2e` **12/12 green** (11 before this
task), including a new `ar` spec that runs the whole loop — a cut described with two print areas,
re-cut while nothing uses it, a fabric added, the pair priced, the stole appearing in a customer's
editor, and the swatch leaving again when the pair is retired — naming no seeded colour, fabric or
cut (Rule 4) and asserting no price (Rule 2). **Two screens remain**: fonts (T14c) and clip art +
templates (T14d).

And before it: **T14a (Phase 7) — configurator admin foundation + the vinyl-colour screen**
(2026-09-07) — §11's "configurator inventory CRUD", launch-blocking because restocking is a routine
weekly act. All five backends existed and **nothing in the frontend called any of them**, so §15's
"no code deployment" claim was true of the database, true of the API, and not true of the shop.
**The plan's split was reordered deliberately**: T14's own Verify clause ("add a vinyl colour,
reload `/configure`, and it appears in the palette") and its launch-blocking rationale both name
vinyl, so this slice is the shared plumbing plus that screen, and the remaining four land on
finished plumbing. Built once for all five: the Zod-mirrored admin client, the section layout
carrying `RequireAdmin`, and an `AdminConfigurator` message namespace in both locales. Metres go in
the field and integer millimetres on the wire (`lib/format/length`), reading the fraction as an
integer count so a 12.5 m part-roll is exactly 12500 — a separate module from the money scale on
purpose, since one is the SI and the other is a configurable currency. **A mobile regression was
caught by the harness, not by review:** the fourth `AdminNav` link overflowed at 393 px and failed
an existing `@mobile` "must not scroll sideways" assertion written for a different feature; the navs
now wrap and the table scrolls in its own box. `make test-e2e` **11/11 green**, including a new spec
that performs the §15 loop in `ar` — admin fills the form, the swatch appears in a customer's
editor, retiring it takes it back out — naming no colour or fabric (Rule 4) and asserting no price
(Rule 2). **The other four screens are not built**, still owned by T14. `make lint` green,
`make test` **1492** backend (+3) + **329** frontend (+8) green.
Before that: **T13 (Phase 7) — `StoleStyle` / `StolePanel` / `StoleColour` write API**
(2026-09-07) — the missing half of §15's "adding a new stole colour changes the UI with no code
deployment". A stole is a **colour cut in a style**, and `/admin/configurator` routed only the
*pair*; its two dimensions had **no write surface at all**, so a new fabric — or a genuinely new cut
— meant editing `scripts/seed.py` and deploying. Three route groups now describe a stole:
`/stole-colours`, `/stole-styles` and the existing `/stoles`. **Q14 is answered as D24** — panel
geometry **freezes once a design references the style** (409 `admin.style_in_use`), because a saved
design's coordinates are absolute canvas millimetres and moving a panel under one silently changes
where its ink lands; labels, `code`, `product_id` and `is_active` stay editable. The freeze is
structural: geometry is not on `PATCH` at all, it is replaced whole through
`PUT /stole-styles/{id}/panels`, the one route that checks. Placed orders are deliberately not
references — an `OrderItem` carries its own layout snapshot, which is why *retiring* a cut is always
allowed while *re-cutting* one is not, and the test asserts a frozen layout byte-for-byte unchanged
after the live style is re-cut **and** retired. **The plan's "panels must not overlap" turned out
not to be a check that exists** — `stole_panel` carries no x/y and `panel_layout` packs panels, so
they have no positions to collide with; what replaced it is the real limit, the press bed, as
`configurator.max_panel_width_mm` / `max_panel_height_mm` seeded at **0 = off** (Rule 4, the shape
`min_text_height_mm` already set). Also enforced: a repeated panel `role` (the identity that carries
a design across a style change) and a derived, never-client-supplied `position`. The `StoleBase`
pair stopped **500-ing** on an unknown dimension id or a re-offered pair — both are codes now.
**UI: none — backend-complete / UI-deferred, owner T14.** `make lint` green, `make test` **1489**
backend (+12) + **321** frontend green.
Task before that: **T12 (Phase 7) — admin design fonts resolvable by the render tier**
(2026-09-07) — a Phase-4 T4 defect, found at Phase-5 T2 and open since: the admin upload wrote
`fonts/<uuid>.<ext>` through the `StorageBackend` while the resolver read
`<render_fonts_dir>/<family>.woff2`, so **only the four seeded families resolved** and any font the
shop added failed every quote with `design.font_unavailable`. **Q18 is answered as D23** — storage
is the source of truth and both local directories are caches. Resolution is three steps with the
row's sha256 as the arbiter at each: the shipped bundle, then a **content-addressed** fetch cache
(`<sha256>.font`, so an entry cannot go stale — its name *is* the hash it is checked against), then
storage; a mismatch is a cache miss at the first two and **fatal at the third**, because there the
row itself is wrong and a substitute face is what §5.8-6 exists to prevent. **`DesignFont` gains
`storage_key`** (migration `a2c4e6b8d0f1`, backfilled from the URL's last segment) for the reason
`ProductionFile` and `UploadedAsset` already have one: the render tier reads the bytes *back*, and a
URL is not a key. **The seed now writes the four binaries into storage** and refuses to seed if one
does not match its pinned hash — §5.8-6 checked rather than assumed. Verified live on
`nibras_scratch`: a font uploaded under a family the bundle has never carried quotes at
130 000 dirham instead of `design.font_unavailable`, and renders in a proof PDF from a cache entry
whose sha256 equals the hash recorded at upload. **The editor half is a recorded gap, not built** —
the picker offers shop fonts the canvas never registers, so one is still measured against a
substitute face in the browser (owner: T14). `make lint` green, `make test` **1477** backend (+10) +
**321** frontend green.
And before that: **T11 (Phase 7) — guest-asset retention sweep** (2026-09-07) — §13.5's
retention half, closing a gap open since Phase-5 T9: a guest's uploaded image had an owner
(`session_id`) but no way back, so a session that lapsed without producing a design, a cart line or
an order left the row and the bytes behind for ever. **Q13 is answered as D22** — 30 days, as
`assets.guest_retention_days` (Rule 4); **guest-owned rows only**, because "no owner able to reclaim
them" is exactly what the gap said; `created_at` as the clock; and **`0` = off**, which inverts this
module's own convention on purpose, since a mis-set row here deletes customer data rather than
disabling a check. **The reference set is the whole guarantee, because the database provides none**
— `design.canvas_json` has no FK, `order_item.uploaded_asset_id` deliberately has none, and
`cart_item.uploaded_asset_id` is `ON DELETE CASCADE`, so a miss would silently take the customer's
cart line with the file. The canvas half is therefore walked through the readers that already exist
(`virusscan.asset_ids_in` / the newly extracted `order_item_asset_ids`), not a JSONB predicate in
SQL that could drift on a key name. **Bytes before the row**, so an interrupted pass self-heals and
a storage failure retains rather than orphans. `make lint` green, `make test` **1467** backend (+23)
+ **321** frontend green, both systemd units verified, every protection test mutation-checked, and a
live scratch walkthrough in which a cart-held §9 artwork survived and then went — with its
`artwork/` preview — the moment its line was deleted.
Earlier still: **T10 (Phase 7) — apply signing to every prefix; §13.6 attachment
serving** (2026-09-07) — T9 built the mechanism and guarded nothing with it; T10 throws the switch,
and two §13 clauses go from unimplemented to enforced. **The hole it closes is concrete:** a
bank-transfer receipt — an account name and an amount, photographed by a customer — was fetchable
forever by anyone who had ever seen its URL, with no credential; it now answers
`403 storage.signature_missing`. **Q12 and the signing scope are answered together as D21**:
`assets` and `receipts` require a signature and are served `Content-Disposition: attachment`;
`designs`, `fonts` and `products` are served plainly and inline, each for a stated reason — and the
one to challenge is `designs`, unsigned because a thumbnail is *generated* rather than uploaded and
because it is the only public object rendered on a page with **no session at all**, the §7 class
link. `nosniff` on all five; `production/`, `artwork/` and `quarantine/` still have no route at all.
Two consequences carry the task. **A saved canvas holds a stale address**, so
`services.design.with_live_image_sources` re-mints every image's `src` from its asset's storage key
through the single `api/designs._to_out` — which *tightens* Rule 3, since the `src` a client
receives is now one this server minted, and needs **no migration** because the stored column is left
alone. **`assets` is cached hard on purpose**: the key is a UUID written once, so only the signature
expires and a browser redraws from its own bytes — which is what keeps undo and a stole-style
remount working, with a single `GET /assets/{id}` retry in `StoleCanvas` for the case the cache does
not cover. §13.6's *separate domain* half is deferred to **T21** with the Caddyfile, recorded as a
gap. `make lint` green, `make test` **1444** backend (+29) + **321** frontend (+9) green,
`make test-e2e` green at 6 desktop + 4 mobile.
Before that: **T9 (Phase 7) — signed, expiring URLs: the interface and the local
implementation** (2026-09-06) — §13.5's first half, which the tree had no mechanism for at all: a
storage URL was permanent and the five public prefixes were mounted with no credential check. T9
builds the primitive — an HMAC over the key **and** the expiry, `?exp=…&sig=…`, verified by every
public mount — and **T10 decides what it guards**, because every one of those prefixes has its URL
persisted in the database and read by the frontend, so signing one is a read-layer change rather
than a line in a set. **Q11 is answered as D20** in three parts (HMAC; the TTL in env config, not a
`Setting`, because `url_for` is synchronous and has no DB session; and no prefix signed yet), and
D20 also corrects the plan's claim that the proof-token flow already used this primitive — it does
not, and nothing in this codebase signed anything before now. Two choices go beyond the question and
are the ones to know: **`save()` returns the unsigned URL**, so a persisted URL becomes a loud 403
under T10 rather than a link that quietly dies overnight; and **a presented signature is always
verified**, even on a prefix that does not require one, so the gate is live from this commit instead
of dead code. The no-op guarantee is asserted in two files, each naming T10. `make lint` green,
`make test` **1415** backend (+26) + **312** frontend green.
Earlier still: **T8 (Phase 7) — the §15 Phase-7 acceptance as a browser spec**
(2026-09-06) — §9's slice was finished at T7 and proven the way T7 proves it: by hand, once. That is
the mistake Phase-6 T15 recorded and T16 closed for §7, and T8 closes it for §9. `make test-e2e` now
walks the acceptance sentence itself — *"a customer uploads a low-DPI PDF, sees the warning,
acknowledges it, and completes the order; the admin sees the preflight report attached to the
order"* — in `ar`, on the desktop lane and the 393 px lane, with **the harness's first staff
session**. The fixture is a genuine file and its numbers are the point: an A4 page carrying a
**794 × 1123 px bitmap drawn edge to edge**, which *is* A4 at 96 DPI, measured at **96.0 / 67.9 /
48.0 DPI** at the three sizes the shop seeds — under 300 at every one of them, so the spec can take
the widget's default size and still be testing something. **Rule 3 shapes the assertions**: what the
shop is asserted to hold is read off `GET /admin/orders/{n}`, and the acknowledgement asserted is the
**server's recomputed warning set**, not the ticks the browser clicked. **Rule 4 keeps the numbers
out of the spec**: the DPI clause is `detail.dpi < detail.required`, the shop's threshold against the
shop's measurement. §9's scan gate is asserted as a coupling rather than as a status — the download
agrees with `virus_scan_status`, whatever it is — so it holds on a box with no ClamAV and on one with
a worker; what it therefore never walks is the served `clean` download, which pytest and T7's
walkthrough cover. No product code changed. `make lint` green, `make test` **1389** backend + **312**
frontend green and unchanged, `make test-e2e` green at **6 desktop + 4 mobile**.
Before that: **T7 (Phase 7) — admin preflight review + the artwork on order
detail** (2026-09-05) — the shop's half of §9's upload slice, and the end of it. T2–T6 built the
file, the six checks, the scan, the line and the customer's widget; a staff member opening the
resulting order saw a price, a SKU and **no way to reach the one artefact the job exists to
print**. T7 hangs an artwork panel under the line — the frozen preflight report, which of its
warnings the customer ticked and when, §9's raster preview, and the download — plus two routes
behind the existing `admin | production_staff` guard. **Everything on the block is read off the
frozen `OrderItem.artwork_snapshot` except one field**: the virus-scan status, because "what was
this order accepted under" (Rule 3) and "may I open this now" are different questions and only the
second one is about today. §9's gate is on the **file** and not on the preview rendered from it
(**D18**): `pending` and `infected` both refuse the download with the T4 codes, while the preview —
a PNG this server rendered, never the customer's bytes — is served at every scan status, which is
what lets an operator ring a customer about a quarantined file and say what actually arrived.
**The task also closed the two gaps T4 left it**: the staff download route (which inherits
`assert_clean` rather than restating it) and, new here, **§9's order-side flag** — an infected scan
now walks to every live order naming the asset and records a §8 event that changes no status
(**D19**). One thing found in the browser and fixed: the API never exposed `Content-Disposition`
across origins, so **every** staff download — §6 production artefacts included, which are named
after the graduate whose stole they are — had been saving under the client's fallback name.
`make lint` green, `make test` **1389** backend + **312** frontend green; live walkthrough on
`dev-api-scratch` in `ar` desktop, `ar` 393 px and `en` desktop below.
Earlier: **T6 (Phase 7) — storefront: the upload widget and the warning
acknowledgement** (2026-09-05) — the sixth of §9's six-task vertical slice, and the one that puts a
customer in front of it. T2–T5 built the file, the checks, the scan and the line, and **not one of
them could be reached from a browser**: `print-your-design` rendered as a price, three SKUs and no
way to buy it. T6 is the storefront half, and its centre is the interaction §9 names in so many
words — *"record the customer's acknowledgement of each warning"*. Warnings are shown **per issue**,
in the customer's language, with the real numbers in the sentence ("96 DPI at 210×297 mm, and sharp
printing wants 300"), and each one is ticked before the line may be added. **Size is chosen before
the file, and that is a rule rather than a layout choice**: §9's headline check is stated *at the
ordered size*, and the same PNG measures 96 DPI at A4 and 48 at A2 — so the size select is above the
picker, rides on the upload as `?variant_id=`, and switching it re-asks `GET /uploads/artwork/{id}`
rather than re-uploading (D12). **All six findings are rendered, not just the two that warn** (D11):
a report that hid what it could not inspect would read as a clean bill of health. The copy was
already there — D13 had T3 ship the `Preflight` bag in both locales — so this task is pure
rendering, and the pure half of it (`lib/preflight/findings.ts`) is 17 vitest cases. Two decisions
taken with it, both about what a tick means. `make lint` green, `make test` **1373** backend +
**302** frontend green; browser walkthrough on `dev-api-scratch` in `ar` desktop, `ar` 393 px and
`en` desktop below.
Task before that: **T5 (Phase 7) — the upload order data path: cart line, pricing, frozen
snapshot** (2026-09-05) — the fifth of §9's six-task vertical slice, and the one that makes the
`print-your-design` product **purchasable**. T2–T4 built everything about the *file*; T5 builds the
**line**. An upload line is a variant line plus an artwork reference (D3/D10), so the Phase-2
`ItemNotPurchasable` gate is lifted at `pricing.PURCHASABLE_TYPES` — admitting `upload`, still
refusing `configurable` — in the **same change** that makes the artwork mandatory, owned, scanned
and re-validated, which is exactly why D3 left it standing. The Rule-3 gate
(`cart._validate_upload_line`) runs at cart-add **and again at checkout**, recomputing every §9
finding from the stored profile against the size actually ordered and the thresholds in force now;
six refusals, each with its own code. **The acknowledgement recorded is the server's computed
warning set, never the client's list** — a client-supplied tick is a record that the customer
clicked, not a reason to skip a check. `OrderItem.artwork_snapshot` freezes the file, the preflight,
the findings at the ordered size and the acknowledgement, so a dispute reads what the order was
accepted under rather than what the file says today. The route T2 and T3 both named —
`POST /uploads/artwork` — ships here, storing under the **non-public** `artwork/` prefix. Two
decisions taken with it (the `artwork_snapshot` column, and the read path staying permissive where
add and checkout are strict). `make lint` green, `make test` **1373** backend + **285** frontend
green; migration `d4f6a8c1b3e5` round-trips; live walkthrough on `dev-api-scratch` below. A
review of the finished task added a third decision — an upload line is **not** gated by its
variant's nominal `stock_qty`, because a print service is made to order.
Before that: **T4 (Phase 7) — `VirusScanner` interface + ClamAV + the access gate**
(2026-09-05) — the fourth of §9's six-task vertical slice, and the one that closes a line the
platform had carried unhonoured since Phase 5: `virus_scan_status` had existed for two phases and
had only ever held `pending`. `services/virusscan` is an interface, a real ClamAV client speaking
clamd's INSTREAM protocol on the **standard library** (no new dependency), and the §9 staff-access
gate. **The load-bearing property is that it fails closed**: `NullScanner` — a box with no ClamAV
configured — does *not* mark files clean, so a misconfigured production deployment serves nothing
rather than serving unscanned bytes. The gate is **staff-only** (D14): a customer checks out on
`pending`, but the manufacturing render and the `in_production` transition both refuse with a
specific 409, before any stock is consumed or any audit row written. **Quarantine closes an actual
hole** (D16) — `assets/` is a public, unauthenticated prefix, so an infected object is moved to
`quarantine/` *before* the row is marked. Four decisions taken with it: **D14** (Q6) and **D15**
(Q7), which the plan had left open and which gated the task, plus **D16** and **D17**, which the
code forced. Two gaps recorded, both owned by **T7**. `make lint` green, `make test` **1333**
backend + **285** frontend green.
Before that: **T3 (Phase 7) — `PreflightService`: the §9 checks and the raster preview**
(2026-09-05) — the first code in the platform that reads *inside* a customer's print file, and the
third of §9's six-task vertical slice. `services/preflight` is three separable layers: `read_profile`
turns bytes into facts (no thresholds, no verdicts), `run_checks` turns facts plus the ordered size
plus the `Setting` thresholds into `{code, severity, detail}` findings, and `preflight_artwork`
stores the preview and returns the JSONB. **§9's posture is a type, not a comment**: the severity
vocabulary is `ok`/`warn`/`not_checked` with **no `block` member**, so the only refusal in the module
is `CorruptArtwork` from the readers — asserted as a property across every format, not as one happy
case. The DPI verdict is **not frozen at upload**, following `assets.report_for` exactly: the same A4
file measures 91.9 DPI ordered at A4 and 46.0 at A2. Every result carries **exactly six findings**,
one per check, because a list that omits what it could not inspect reads as a clean bill of health
(Q5). Three decisions taken with it: **D11** no PDF/EPS preview and no new rasterizer (the cost is
stated — PDF is the commonest upload, and its admin view is text-only), **D12** the ordered size is
variant data, **D13** the Arabic wording ships with the backend that emits it. Three gaps recorded
with triggers and named owners. `make lint` green, `make test` **1312** backend + **285** frontend
green.
Before that: **T2 (Phase 7) — artwork type sniffing + the accepted-type and size
configuration** (2026-09-05) — the identification layer §9's whole vertical slice (T3 preflight, T4
scan, T5 order line, T6 widget) stands on. `core/artworktype.sniff_artwork` decides which of §9's
seven formats a byte string is **from its content**, never its name (§13.6); `services/artwork`
decides which of them *this shop* takes, from a `Setting` row, and `GET /meta` publishes the list
and the 50 MB cap so the T6 widget builds its file picker with **no format literal in TypeScript** —
the Rule-4 trap the plan named. Three decisions taken with it: **D8** AI is PDF and carries a
display label only, **D9** an uploaded SVG is gated for active content and *not* sanitised like clip
art (which would refuse most real print files), **D10** (Q4) the artwork hangs off the cart/order
line and the acknowledgement freezes at checkout — answered now, **built in T5**. `make lint` green,
`make test` **1204** backend + **285** frontend green.
Before that: **T1 (Phase 7) — the cross-axis overshoot and the silent unit loss**
(2026-09-04) — the launch blocker, both halves in one session. The editor reserved a text object's
cross axis as a *height from its pivot* while the renderer inks a *band offset from it* by
`fontSize × 1.13 − ascent`; the shared `cross_axis_band` twin fixes the placement, the row verdict
gained `personalization.row_off_panel` so `materialise_units` can make the refusal its docstring
promised, and the renderer now raises `RenderFailed` rather than dropping geometry or emitting a
weeding guide with nothing to weed. Recorded with it: **a third silent-loss path the fix itself
uncovered** — a unit that inks nothing produced no artefacts at all, which is sixty arriving
fifty-nine strong from the other direction, now `personalization.row_no_ink`. `make lint` green,
`make test` **1154** backend + **285** frontend green, `make test-e2e` green at **6 desktop + 2
mobile** on an **unchanged** `NAME_POOL`.
Earlier still: **T16 (Phase 6) — Phase-6 verification + docs + BUILD_STATE** (2026-09-04) —
the acceptance run, `e2e/class-order.spec.ts` so it is repeatable rather than a one-off script,
`derive_canvas` sizing the derived box (product owner: *hug, both directions*),
`docs/ARCHITECTURE.md` through Phase 6, `docs/CONVENTIONS.md` §9, and `.env.example` verified key by
key against `core/config.py` (41/41, zero drift). Recorded with it: **a failed `make test-e2e` used
to turn `make lint` red** — Playwright's report and trace artefacts are gitignored, but eslint and
prettier walk the working tree, so a failing browser run left hundreds of `no-undef` errors in a
vendored minified bundle.
Before that: **T15 (Phase 6) — admin: the §11 personalisation table + per-unit production
files** (2026-09-04) — the surface T8 handed forward. Staff open a class order and read every
graduate with the `{index}_{name}` folder their stole will be pressed under, and the production
panel groups the artefacts the way the ZIP groups them instead of listing "Vinyl cut file" sixty
times. Recorded with it: **`master_index` had been a `ProductionFileKind` since T8 with no label in
either message file**, and `test_message_parity` now fails until a new kind can be named in both
locales.
Earlier task: **T14 (Phase 6) — the class link page + cart / checkout / group-status display**
(2026-09-03) — §7's two supporting features and §7 item 5's way into the cart. A graduate opens a
forwarded link with no session, no login and no shop navigation, types their own name, and sees
their own row and nobody else's; the representative copies that link out of the class table and
orders the whole class as **one** line whose quantity is not editable. Every storefront route moved
into an `app/[locale]/(shop)/` route group so the class link can render without the site header —
URLs unchanged. Recorded with it: the API's `cors_allow_origins` defaults to `http://localhost:3000`
alone, so a harness moved to another port fails every request with a permanently disabled "add to
cart" button as the only symptom.
Earlier task: **T13 (Phase 6) — the per-row preview** (2026-09-03) — §7 item 3 complete: selecting a
row draws that graduate's stole, at the size the server measured for them, on a surface that touches
neither the editor's Fabric instance nor its store. **The preview found a real defect in what the
shop presses on its first live run** — the box gap above, closed at T16.
Earlier tasks: **T12** the class table (inline entry, import, per-row warnings); **T11** the
Playwright harness and §14's never-built browser gate; **T10** marking a text object as a
personalised field; **T9** the class link's self-service name entry. Three **audit fixes** from the
2026-09-01 spec audit landed outside the task sequence (§13.5 storage mount, §5.1 + §13.1 colour cap
and `design.*` messages, Rule 4 + Rule 5 + §13.1 literals); **the audit is now fully dispositioned**
— see the entries in "Completed tasks".
**Phase-7 review decisions applied 2026-09-04, before any Phase-7 task was started**
(`docs/decisions/phase-7-decisions.md`, D1–D6; six commits `55dcaba`..`45f680f`). No Phase-7 task
has begun. Two of the six change shipped behaviour and one is **breaking**:
- **BREAKING — the `viewer` role is removed** (`28efad8`, migration `c8e1b4d7f306`). `UserRole` now
  has `admin`, `production_staff`, `customer`. Zero rows carried `viewer` (verified twice, and the
  migration refuses to run if it ever finds one), no route ever accepted it, and no guard was
  collapsed because none existed to collapse. **This superseded the 2026-09-02 disposition in
  `087a946`**, which had deferred the scope question with no enum change. Deviation from SPEC §11.
- **`design.stale_placement`** (`9268dae`) — a design saved under the pre-T1 placement is refused
  with its own code and an actionable bilingual message ("re-open and save it again") instead of
  `design.object_out_of_bounds`'s "move it inside", which named a movement of a tenth of a
  millimetre the customer could not see and did not cause. The T1 placement fix will migrate
  nothing (D4); this is what makes that decision safe.
- Model-based background removal is **closed, not deferred** (`45f680f`) — deviation from SPEC §5.7.
- Seeded variants for `print-your-design` (`a4cd438`) — necessary but **not sufficient**: the quote
  path still refuses it at `services/pricing.py:532` (`ItemNotPurchasable`), which Phase-7 T5 must
  lift together with the cart and checkout paths. Verified through the real quote path.
- **One finding reported, not fixed:** `production_staff` is a non-admin role and sees full customer
  PII on order detail. Deliberate and documented; §11 is ambiguous. Awaiting a product-owner answer
  — see "Known gaps / deferred".

**Phase 7 — Upload Orders and Hardening: PLANNED, not started.** `docs/phases/phase-7.md`,
**revised 2026-09-04 at `8b066c2`** (it was first written against `4f4304a`, before the six decision
commits). **24 tasks**, T1 the launch blocker. The revision re-ran the Phase-6 acceptance
verification against the current tree — `make lint` **green**, `make test` **green** at **1074**
backend (up from 1071: D1's and D4's new tests) + **280** frontend across 19 files — and re-checked
every claim in the plan's §1. **All nine original findings still hold; two are new:**
- **`production_staff` sees full customer PII and D2 says no non-admin role may** — the finding D2's
  own audit reported and correctly did not fix. Raised as **Q24** and **ANSWERED and APPLIED the
  same day as D7** (see below). T7 is no longer gated.
- **The class-roster duplicate-open gap had no owner.** Its entry named Phase-6 T14 as its closer;
  T14 did not close it and the entry was never corrected. Re-assigned to **Phase-7 T23** (new), and
  the entry under "Known gaps / deferred" is corrected in this same change.

Also corrected here: the *"Curved text is shaped grapheme by grapheme until T8"* gap entry was
**closed by Phase-5 T8 and never struck** — `render/scene.py:845-847` shapes the line once and
splits it by cluster advance. Neither correction is a code change; both were making the gap ledger
untrustworthy, which is the ledger Phase-7 T24 has to hand over with no Phase 8 to point at.

**D7 (Q24) applied 2026-09-04, before any Phase-7 task was started** — the seventh decision on top
of the review's six, and the only one that changes a shipped response. **`customer_email` is now
admin-only**; `production_staff` keeps the customer name, the phone, the delivery address and the
graduates' names on a class order, because dispatching a parcel and matching a press-floor row
against a directory are the work the role exists to do, and the graduates' names are what each stole
is pressed with. D2 is thereby **scoped** — it binds future read-only roles and every *new* surface
(T17/T18's reporting schemas carry no identity field regardless), not `production_staff` on the
existing order surface. Authorised by the product owner, choosing "keep the phone" against two
stricter alternatives. Implemented as `services/admin_orders.build_detail(..., role=...)`, which
**fails closed on `role=None`**, with the three `AdminOrderDetailOut` routes passing it down; three
tests in `test_admin_orders.py` pin it **by field name** so a later change cannot widen the staff
surface silently. **Cost recorded rather than hidden:** a `null` email now means either "none on
file" or "not an admin", and nothing distinguishes them — acceptable at one field, and the signal
that a second would call for a separate staff response model instead. The frontend needed no change
(`AdminOrderDetail.tsx:130` already rendered nothing for a null). Deviation from nothing in SPEC;
§11 was ambiguous and D7 is the disambiguation. Full record: `docs/decisions/phase-7-decisions.md`
D7.

**T1 is built; nothing blocks T2 or T7.** Do not begin
unprompted. The phase's inherited **launch blocker is closed** (T1); still open are the ADR-001
**Safari desktop + iOS** shaping gate, §11's unbuilt admin surfaces (configurator inventory, the
production-day view, low-stock alerting), guest asset
sweeping and virus scanning, and the §16 deployment deliverables (`nibras-api`/`nibras-web` systemd
units, `Caddyfile`, `scripts/backup_db.sh`). Do not begin unprompted.
**Phase 6 — Bulk Personalisation** (SPEC §7, §15). **Planned 2026-08-30** in
`docs/phases/phase-6.md`: **16 tasks**, and **§4 Q1–Q20 adopted at their recommended answers by the
product owner** — see "Phase 6 decisions" below. Two things the phase inherited as debt because §7
item 5 stood on them: **§4's `apply_quantity_tier` had never existed for a configured stole** and
**`personalization_fee` had never existed** — **both cleared in T6** (2026-08-31). **§14's Playwright
gate is closed as of T11** (2026-09-02) and carries the §15 acceptance itself as of T16.

## Completed tasks
- **T23 (Phase 7) — The class-roster resume lookup (backend + frontend)** (2026-09-11). §7 item 1,
  §13.1, Rule 3/4. deps: —. No open question. New decisions: **D42–D43**.
  - **Closes §1 item 11** — the "a click-after-reload can open a second, empty class roster" gap,
    recorded 2026-09-03, whose entry named Phase-6 T14 as its closer and which T14 did not close.
    The entry under "Known gaps / deferred" is **struck in this same commit**, with evidence rather
    than a pointer.
  - **What the platform could not ask.** `POST /personalization-sets` creates and
    `GET /personalization-sets/{id}` reads one by id; there was **no lookup by master design**. The
    editor's only memory of a roster was `useConfiguratorStore.personalizationSetId`, which
    `setDesignId` clears — so resuming a saved design with `?design=…` and clicking "class list"
    again opened an empty table beside the sixty names, **with the class link the graduates were
    already holding still pointing at the first one**. Their self-service submissions kept arriving
    in a roster the representative could no longer reach.
  - **`GET /personalization-sets?master_design_id=…`**, owner-scoped, oldest first, with each
    roster's `row_count` and `entries_open`. `services.personalization.sets_for_master` resolves the
    master through `design_service.get_design` — the line `create_set` already had — so an unknown
    **or** foreign master is the one generic `personalization.set_not_found` and never an empty
    list, which would answer whether that design id is real (§13.1). A master with no roster yet
    answers `[]`: the precondition `POST` exists for, and the one case the two must not be confused
    in. Ownership is re-checked per row through the existing `_owns` rather than restated as a SQL
    clause, so the predicate cannot drift from the one `get_set` applies. Row counts come from one
    grouped `row_counts_for`, not N calls to `row_count`. **Not rate-limited**, like the cheap
    `GET /{set_id}`: it measures nothing, and it runs on the same click as the limited `POST`.
  - **The editor resolves before it creates** (`DesignActions.onOpenClassList`). The in-session
    store hit still short-circuits with **no request at all**; a click with no memory asks, and
    reopens **the oldest roster still open** (D42). `entries_open` is the predicate because checkout
    sets it false (`services/checkout.py:424`) — so the shop's *repeat* customer, a second
    graduating class off the same master, is not trapped on sixty names already pressed in a table
    that refuses every edit (`personalization.set_in_cart`). The list route itself filters nothing:
    a roster hidden there is hidden from every future reader of it.
  - **Both halves are browser assertions, and both were proved able to fail.** `class-table.spec.ts`
    reloads the **editor** (not the table — the table's id is in its URL and proves nothing), clicks
    through, and asserts the same `setId`, the names still in it, and one `GET` with **no `POST`**;
    reverted to the pre-fix handler and rebuilt, it fails on the URL with a different roster id.
    `class-order.spec.ts` goes back to the editor **after the order is placed** and asserts a
    *different*, empty roster — the `entries_open` branch nothing else exercises.
  - **The finding is in the harness, and it names nothing close to its cause (D43).** The added
    table-open was the **21st** rate-limited personalisation request of the suite, and §13.4's
    budget is 20 per 60 s **per IP**: Playwright is one worker on `127.0.0.1`, and the desktop
    project finishes in ~45 s, so `class-link`, `class-order`, `class-table` and their `@mobile`
    twins share one counter inside one window. Counted off the API's access log, the suite was
    sitting at **exactly 20** — on the ceiling, where whatever anyone added next would tip it. What
    it looked like was a 90-second `waitForResponse` timeout in *`@mobile the class table is usable
    on a phone`*, a spec unrelated to the change, with no 429 named anywhere in the failure; the
    only trace was the rate-limit message in the page snapshot. `make test-e2e` now starts its API
    with `PERSONALIZATION_RATE_LIMIT_MAX=200` — raised, not disabled, so a runaway refetch still
    exhausts it — and the reasoning is written at the recipe. The limiter itself stays pinned by
    `test_rows_endpoint_is_rate_limited`.
  - **Contract artefacts regenerated** (`make openapi`): `openapi.json` carries the new operation
    and the Bruno collection gains `get-list-sets.bru` (the `seq` renumbering in that folder is the
    generator's, not a hand edit). The Zod mirror `personalizationSetListSchema` is checked against
    the schema at its call site like the other 97; `EXPECTED_CALL_SITES` is 98.
  - `make lint` green, `make test` **1617** backend (+5) + **650** frontend (+2) green,
    `make test-e2e` **23/23**, `make build` green at shared 103.0/115.0 kB.
- **T22 (Phase 7) — SEO and static caching (§14) (frontend + backend)** (2026-09-11). §14, §12,
  §3, §11, §13.1. deps: —. **Q21 answered as D39** (in scope). New decisions: **D39–D41**.
  - **What existed: title and description, and nothing else.** No `sitemap.xml`, no `robots.txt`,
    no Open Graph, no JSON-LD, no canonical link, no `hreflang`, and no cache header on any
    catalogue page. Three deferral pointers in the tree named this task — `CONVENTIONS.md` §4,
    `app/[locale]/(shop)/page.tsx:13` and `backend/app/api/catalogue.py:9` — and all three are now
    closed rather than moved.
  - **The finding of the task: `export const revalidate` on the catalogue routes achieved nothing,
    and nothing said so.** Every storefront page kept answering `Cache-Control: private, no-cache,
    no-store`. `next build` reported the routes as cacheable throughout; `make test` was green; the
    only thing that showed it was `curl -I` against a real `next start`. **Three separate causes,
    each sufficient on its own** (D41): (1) next-intl's middleware writes a `NEXT_LOCALE` cookie and
    Next refuses to cache a response carrying `Set-Cookie`, so *no* route could be cached whatever
    it declared — `localeCookie: false`; (2) `app/[locale]/(shop)/layout.tsx` never called
    `setRequestLocale`, and `SiteHeader` is a **server** component calling `getTranslations()`,
    which then falls back to `headers()` and opts the whole storefront subtree out of static
    rendering — a latent defect since the route group was introduced, invisible until something
    wanted to cache; (3) Next caches a dynamic segment only if it declares `generateStaticParams`
    **at all**, even returning `[]`. Measured after: `x-nextjs-cache` MISS then HIT,
    `Cache-Control: s-maxage=3600, stale-while-revalidate=31532400`, on `/ar`, both `[slug]` routes
    and both locales. All three look like dead weight and `lib/seo/revalidate-config.test.ts` plus
    `e2e/seo.spec.ts` are what stop them being deleted as such.
  - **Invalidation is server-to-server, and the obvious design could not have worked (D40).** The
    admin browser calling `/api/revalidate` cannot be authenticated: the session cookie is host-only
    on the API origin (no cookie `Domain` exists in `core/config.py`), so a Next server on the site
    host never receives it and the endpoint would accept anyone. The API posts it instead, with a
    shared secret, carrying **slugs** — the tag vocabulary (`catalogue:product:<slug>`) lives only
    in `frontend/lib/seo/tags.ts`, so the two tiers share a payload shape rather than a string
    format nothing checks.
  - **It was written on RQ first, and `make test-e2e` reversed that.** With delivery queued and no
    worker running, `admin-variants.spec.ts`'s "the option reaches the storefront" failed — the
    caching regression the queue could not close. The deeper argument is D32's own: *a dead worker
    is this platform's one silent failure*, and the storefront's freshness must not become the
    fourth thing that stops without a sound. The POST is now awaited in the admin request, capped
    at `WEB_REVALIDATE_TIMEOUT_SECONDS` (2 s); an unreachable site makes a save slower, never
    failed. **Empty `WEB_REVALIDATE_SECRET` means off**, the `SENTRY_DSN` gate shape (D31), and off
    is shipped — a mismatch between the two tiers is loud (401 + `web.revalidate.failed`), not
    silent.
  - **A slug change retires two URLs, not one**, and a re-categorised product invalidates the
    listing it left. `update_product` captures the previous slug and category before mutating and
    sends both; `_revalidate_product` is called after **every** commit in `services/admin_catalogue`
    (nine of them), after rather than before, because a pre-commit webhook makes the web tier cache
    the row the write was about to replace.
  - **Rule 2 held at the JSON-LD boundary.** `Offer.price` is `base_price` alone — exactly what
    `ProductDetailView` displays — because nothing on the client adds `price_delta` and an
    `AggregateOffer` range would have meant inventing client-side price arithmetic for a rich
    snippet. `availability` is derived from the variants' §13 bands and **omitted entirely** when a
    product has no variants, rather than asserting `InStock` with no evidence. Prices serialise
    through a new `formatMoneyDecimal` in `lib/format/numerals` (the only module that reads the
    minor-unit scale, CONVENTIONS §2), built from integer minor units so `45001` cannot render as
    `45.000999999999998`.
  - **`<` is escaped in the JSON-LD payload.** `dangerouslySetInnerHTML` does no escaping and
    `JSON.stringify` does not either, so a product named `</script>…` would close the tag. Product
    names arrive through an admin form, not a code review; the test asserts the escape *and* that
    the document still parses back to the original name.
  - **The sitemap emits one URL per locale per page**, each carrying the full `hreflang` set
    including itself — Google's actual requirement, where the common one-entry-with-alternates
    shorthand declares only half the set. It walks the category tree from the database and falls
    back to the static routes when the API is unreachable, preserving the Phase-1 property that a
    clean `next build` needs no running API (verified: `make build` green with port 8000 closed).
    `robots.txt` expands every disallowed prefix across `routing.locales`, because `Disallow:
    /admin/` matches nothing real when every route is locale-prefixed.
  - **Scope.** The task's file list is frontend-only; the invalidation clause in its own verify
    section needed a backend half (`services/revalidation.py`, a config key, the hooks in
    `services/admin_catalogue`, `httpx` promoted from a dev to a runtime dependency). Precedent:
    `/meta` shipped inside frontend-focused Phase-1 T9 for the same reason. `generateMetadata` was
    added to the **category** page too, which the file list does not name and §14's "product **and
    category** pages" does.
  - `make lint` green, `make test` **1612** backend (+12) + **648** frontend (+34) green,
    `make test-e2e` **23/23** (+5), `make build` green at shared 103.0/115.0 kB.
- **T21 (Phase 7) — §16 deployment deliverables (ops)** (2026-09-11). §16, §1 "Deployment (no
  containers)", §13.6. deps: —. **Q12 was already answered as D21** (T10, 2026-09-07), which names
  T21 as the `media.` vhost's owner; the phase plan's "still open" list was stale. New decisions:
  **D34–D38**.
  - **What existed and what did not.** `deploy/` held the worker, proof-reminder and asset-sweep
    units; there was **no `nibras-api` unit, no `nibras-web` unit, no `Caddyfile`, no
    `backup_db.sh` and no API collection**. All five now exist, and `systemd-analyze verify` is
    clean on five units and three timers (the `/opt/nibras` "not executable" notices are the same
    baseline the three pre-existing units give on a dev box, not a regression).
  - **The Caddyfile proxies `/media/*` to the application, and the file says why at the line
    someone would edit (D35).** This is the finding of the task. `app.main._mount_local_storage`
    serves the public prefixes through `core.storage.SignedStaticFiles`, which is the **only** thing
    enforcing §13.5's expiring signature on `assets/` and `receipts/` and D21's per-prefix
    `Content-Disposition` / `Cache-Control`. A `file_server` rooted at `storage/` — faster, and the
    obviously correct thing to write — knows none of it: it would publish every customer's uploaded
    photograph and every bank-transfer receipt, an account name and an amount, to anyone holding or
    guessing a URL, forever. That is the hole phase-7 T10 was written to close, re-opened by a
    performance tweak. **The wrong version is the attractive one**, which is why the reasoning is
    inline rather than only in the decision log. Two corollaries: `Cache-Control` and
    `Content-Disposition` are never set at the edge (D21 decides them per prefix, and one edge-wide
    value flattens all five into whichever is wrong for the receipt), and there is no
    `request_body { max_size }` (the §9 ceiling is a `Setting` row the app refuses with a
    localizable 413; a smaller edge limit answers with Caddy's HTML error page, in neither of the
    shop's languages).
  - **The API host and the site must share a registrable domain, and nothing said so (D34).** The
    second finding, also from reading rather than deploying. `_set_session_cookie`
    (`api/auth.py:41`) sets a **host-only** cookie with `SameSite` from config, documented `lax` in
    production. SameSite is judged on the **registrable domain**, so `nibras.ly` + `api.nibras.ly`
    are same-site and it works — but give the API an unrelated domain and **every authenticated
    request silently stops carrying the session**: `credentials: "include"` does not override
    SameSite, and a correct CORS allowlist does not help, because CORS governs whether the response
    may be *read* while SameSite governs whether the cookie is *sent*. The symptom is a site that
    logs you in and then behaves as a guest. Now stated in four places (both `.env.example`s, the
    Caddyfile header, the runbook) with the `SameSite=None; Secure` escape hatch named.
  - **`--proxy-headers` on the API unit is load-bearing, not decoration.** Seven routes rate-limit
    by `request.client.host` (§13.4 — design saves, quotes, uploads, the class form, the proof
    endpoint, the order lookup, the receipt upload). Behind Caddy without it, every client is
    `127.0.0.1` and all seven buckets collapse into **one shared bucket**, so one person exhausts
    the limit for everybody. The unit sets `--proxy-headers --forwarded-allow-ips 127.0.0.1`.
  - **The backup proves its own restore, every night (D36).** §16 asks for "pg_dump + rotation";
    `backup_db.sh --check` also restores the dump it just wrote into a throwaway database, compares
    it table by table, asserts the restored `alembic_version`, and drops it — and
    `deploy/nibras-backup.service` passes the flag. T21's own verify clause says an unverified
    backup script is worse than none, and a flag is the difference between a property that holds
    and a sentence in a document. **The comparison is deliberately one-directional**: the live
    source may have *more* rows than the dump (writes after the snapshot) and never fewer, which is
    what makes it safe to run nightly against a live database without paging someone every time an
    order arrives mid-dump. A **timer, not cron** (§1 says cron; phase-4 Q8 already chose timers for
    the same job shape, and a timer adds journal capture, `Persistent=true` catch-up and
    `systemctl list-timers`); the cron one-liner is in the runbook.
  - **The Bruno collection is generated and pinned (D37)** — 128 files, 109 operations, one folder
    per OpenAPI tag. The Phase-1 deferral was right that a hand-authored collection "would go stale
    immediately"; **T20 is what made the other answer possible**. `backend/scripts/gen_bruno.py`
    reads the committed `openapi.json`, `make openapi` regenerates both in order, and
    `tests/test_bruno_collection.py` fails when the collection falls behind — including a count
    assertion, so a generator that silently emitted nothing cannot pass the diff. Path parameters
    bind to environment variables (fill `order_number` in once, not per request) and **every
    variable ships empty**, `csrfToken` included, with a test asserting it stays that way: an
    environment file is exactly where a real token gets pasted "just for a minute" and committed.
    Two things a generated collection cannot know are named in the runbook rather than papered over:
    **order** (log in before `/cart`) and **which namespace a shared variable means** (`slug` is a
    category slug on one route and a product slug on another, so one value cannot satisfy both).
  - **One hardening block, on all five units, at `ProtectSystem=full` (D38).** Hardening only the
    two new files would make `deploy/` look like a considered split when it was really chronology —
    and the worker is the process that opens customer-uploaded files. `full` not `strict`: `strict`
    would need `STORAGE_LOCAL_ROOT`, `BACKUP_DIR` and the font cache named again as
    `ReadWritePaths=`, and the day one moves in `.env` the unit keeps starting while uploads fail
    from inside a directive nobody remembers adding. **A hardening directive that turns an upload
    into a 500 gets deleted by whoever is on call**, which ends with less hardening than this.
  - **`docs/RUNBOOK.md` was `root:root` and unwritable, and that is why T19's Operations section did
    not exist.** Found while writing this task's own deliverable — T19's entry claims the file
    gained an Operations section with `journalctl … | jq` lines; it never did, and T19 was not
    careless, it was blocked by a file permission with no error it could act on. Reported in the
    T19 commit message when the T19/T20 commits were split, and **closed here**, inside the task
    that owns the file. (`docs/CLAUDE_CODE_SETUP.md` had the same ownership; both were chowned by
    the product owner on 2026-09-11 — `sudo` cannot authenticate without a TTY in this session.)
    The new **Production operations** half covers the install, the release order, log reading,
    `/health` interpretation, the restore drill and the collection.
  - **Verified.**
    1. `systemd-analyze verify` — clean on `nibras-{api,web,worker,proof-reminder,asset-sweep,backup}.service`
       and the three timers.
    2. `caddy validate --adapter caddyfile` — **valid**, and valid again with the `media.` vhost
       uncommented, so the half that ships commented out is known to parse. `caddy fmt` clean.
       (Caddy is not installed on this box; the v2.11.4 release binary was fetched to the session
       scratchpad, which is where it stayed.)
    3. `backup_db.sh --check` against `nibras_scratch` after `make scratch-reset`: **32 tables, 142
       rows, restored at migration `a2c4e6b8d0f1`**. Rotation proved with `BACKUP_KEEP=3` — five
       dumps written, three survive. Refuses to guess a target (exit 2 with no `DATABASE_URL` and no
       reachable `.env`). **Proved able to fail:** a copy that truncates its own dump before the
       restore exits **1** at `pg_restore: could not read from input file`, and the `trap` drops the
       throwaway database (confirmed: no `%restorecheck%` rows left in `pg_database`).
    4. The collection **executed**, not merely parsed: `npx @usebruno/cli run` against a scratch API
       — all three `catalogue` requests 200 with a real slug filled in, and all five `auth` requests
       reaching the right routes with the right refusals (200 guest, 200 me, 422 on an empty login
       body, 403 with no CSRF token). The environment was restored empty afterwards.
    5. Revert-proof for the new test: a route added to `api/meta.py` with the schema regenerated and
       the collection not makes `test_bruno_collection.py` fail with *"the schema has 110 operations
       and the collection has 109 requests. run `make openapi`"*. Reverted; `make openapi` produces
       no diff.
    6. `make lint` green; `make test` **1600** backend (+4) + **614** frontend green.
  - **Files.** New: `deploy/nibras-api.service`, `deploy/nibras-web.service`,
    `deploy/nibras-backup.service` + `.timer`, `deploy/Caddyfile`, `backend/scripts/backup_db.sh`,
    `backend/scripts/gen_bruno.py`, `bruno/` (128 files), `backend/tests/test_bruno_collection.py`.
    Changed: the three existing units (the hardening block), `Makefile` (`make openapi` does both
    artefacts, `make contract` covers both, new `make backup`), `backend/.env.example` (production
    values, the cookie constraint, `WEB_CONCURRENCY` / `BACKUP_DIR` / `BACKUP_KEEP` marked `[ops]`
    as not read by the app), `frontend/.env.example` (the rebuild-or-nothing-changes rule),
    `SETUP.md` (§8 "Deploying to a server"), `docs/RUNBOOK.md`, `.gitignore` (`backups/`),
    `docs/decisions/phase-7-decisions.md`.
  - **`systemd-analyze security` was planned and not run.** Unlike `verify`, it queries the
    *installed* unit through the running systemd, so it needs the file in `/etc/systemd/system` and
    a `daemon-reload` — root on this box. `verify`, which is what T21's clause asks for, passes.
    **Not a deferral and not a gap:** it is a score, not a check, and D38 records the reasoning the
    score would have summarised. Whoever installs these units gets it for free with one command,
    and the runbook's install section is where it belongs if the shop wants it recorded.
  - **What §16 still does not automate, listed in the runbook rather than implied by silence:** no
    monitoring polls `/health`; no log shipping or journal retention policy; **no off-host copy of
    the dumps** (local disk only — survives a dropped table, not a dead host); and **no `storage/`
    backup** — the database dump does not contain customer uploads, and while §6 artefacts can be
    re-rendered from a restored database, a customer's uploaded artwork cannot. Each is an
    **accepted risk with the shop named against it**, not a task: they are host-provisioning
    choices, not code.

- **T20 (Phase 7) — OpenAPI contract test: the Zod mirrors against the schema (frontend + backend)**
  (2026-09-10). §14, §16. deps: —. No open question. Closes the Phase-6 §1 item 5 gap, which was
  deliberately deferred to Phase 7 *"where the OpenAPI surface has stopped moving"*.
  - **What was missing was not a test but a comparison.** `frontend/lib/api/*.ts` holds 23
    hand-written Zod copies of the Pydantic schemas, and nothing in six phases had ever put the two
    side by side. Phase-6 T11's browser specs catch the defect class end to end **for the paths they
    walk**; a mirror that drifted on a route no spec walks was silent. `/openapi.json` had been
    exposed since Phase 1 and nothing consumed it.
  - **The artefact is committed.** `backend/scripts/dump_openapi.py` writes `app.openapi()` to
    repo-root `openapi.json` (11 995 lines), `make openapi` regenerates it, and
    `tests/test_openapi_contract.py` fails when it goes stale, naming that target. Committed rather
    than generated at test time for a reason worth the extra step: **a change to a response model
    then arrives as a diff in a reviewed file** instead of as a surprise in a customer's browser.
    It is also the document §16's Bruno collection (T21) is generated from, and it lets the frontend
    suite run with no Python venv.
  - **The check reads the source, not a list.** `lib/contract/callsites.ts` parses each
    `lib/api/*.ts` with the TypeScript compiler API and extracts every place a response body becomes
    a typed value — the path (parameters collapsed to `{}`, a trailing `queryString(…)` lifted out
    as its keys), the method (a literal `method`, or the first argument of `csrfJson`/`jsonInit`),
    and the schema. `lib/contract/openapi.ts` resolves `$ref`s, reads Pydantic's
    `anyOf: [T, null]` as *nullable T*, matches the path against the route template and finds the
    2xx body. `lib/contract/compare.ts` walks the two shapes together. **No endpoint, field or value
    is written into the checker** (Rule 4): everything comes from the document and the source.
  - **It reports both directions, for two different reasons.** A field the server sends that the
    mirror does not declare is *silently stripped by `z.object`* — the UI cannot see it, which is
    how `OrderItemOut.artwork` shipped with nothing rendering it. A field the mirror declares that
    the server does not send throws `ZodError` in a customer's browser. Nullability is checked both
    ways too: under-permissive is a live failure, over-permissive is drift that hides the next one.
  - **Three rules keep it from going quietly green**, which is the only failure mode a checker of
    this kind has. (1) An unrecognised schema type **throws** rather than passing — a checker that
    shrugs at what it does not understand reports green on the shapes it understands least. (2) The
    call-site count (**97**) is pinned, so a scan that found nothing fails instead of passing 0
    assertions. (3) Every `.parse`/`.safeParse` in `lib/api` must be accounted for: pinned to a
    route by a `// contract: <METHOD> <path> [<status>]` directive, or declared out of scope by
    `// contract: internal — <why>` **with the reason in the source**. Three exist and all three are
    named. A new bespoke fetcher cannot be added without one. `z.unknown()` is not an escape either
    — it is accepted **only** where the operation has no body, and the three sites are exactly the
    three 204s.
  - **The engine is unit-tested from both sides** (`lib/contract/*.test.ts`, 65 tests): every rule
    is pinned matching-pair-passes *and* each-specific-drift-reported, including the two directions
    of nullability, `.int()` against a float, enum membership, a recursive component
    (`CategoryNode.children`) terminating **and still reporting drift inside itself**, and the
    unknown-type throw.

  **The six drifts it found on its first run, and what each turned out to be.**
  - **1. A live defect: the §4 price-conflict body a configured-stole customer could not parse.**
    `checkout.ts` carried its own `priceBreakdownSchema` — a second copy of what `pricing.ts` already
    mirrored — and the copy modelled a **variant** line only: `variant_id`/`product_id` non-nullable,
    `item_type`/`stole_base_id`/`method` missing. A design line reports the first two as `null` and
    carries the design identity instead (`QuoteLineOut`). So on a §4 price change during a
    configured-stole checkout, `priceChangedDetailSchema.safeParse` **failed**, `PriceChangedError`
    was never thrown, and the customer saw a generic error instead of the fresh breakdown and the
    re-confirm §4 requires. `pricing.ts`'s own comment had *noticed* the two lines differed and left
    the checkout copy variant-only. **Demonstrated rather than argued**: the pre-T20 schema was run
    against the exact body `test_checkout.py::test_price_conflict_on_a_design_line_carries_the_
    design_identity` now pins, and rejected it. Fixed by deleting the copy — `checkout.ts` imports
    the one mirror in `pricing.ts` (CONVENTIONS §9: *"a second copy of a rule is a second copy that
    drifts"*), and the new backend test holds the schema to the bytes the way the contract check
    holds the mirror to the schema.
  - **2. The §4 409 was the one response shape the OpenAPI document did not carry.**
    `PriceChangedResponse` existed in `schemas/checkout.py` and was never named in `responses=`, so
    the mirror with the most bespoke client handling was the mirror nothing could check — and it was
    the one that was wrong. `POST /checkout` now declares `409 → PriceChangedEnvelope`, a two-line
    model describing the `{"detail": …}` wrapper FastAPI actually sends, and `code` became a
    `Literal` because the client branches on it. The frontend mirrors the envelope rather than
    stripping it first, so the wrapper is checked too.
  - **3. Eight response fields were typed `str` where the request beside them used the enum.**
    `StolePanelIn.role` is a `PanelRole`; `StolePanelOut.role` was a `str`. Same for `orientation`,
    `line_policy`, `default_align`, `StoleStyleOut.cross_align`, `StoleColourOut.allowed_methods`,
    `VinylStockOut.finish` and the DPI verdict. The client mirrored all eight as `z.enum([…])` — it
    was *right*, and the schema was not saying so. Narrowed to the enums the code already believes
    in (`admin_configurator.py`'s own docstring already claimed as much), and `services/assets`'
    three loose `STATUS_*` strings became a `DpiStatus` `StrEnum` so the verdict has one definition.
    **Not a Rule 4 question:** these are structural classifications — `core/panels` says so in as
    many words, and BUILD_STATE already disposed of the same question for `ProductType`.
  - **4. Two fields were typed `dict` where both producers build the same two floats.**
    `ArtworkAssetOut.checked_at_size` and `OrderArtworkOut.ordered_size` are always
    `{"width_mm": …, "height_mm": …}` — `services/preflight` and `services/checkout` both build
    exactly that — and the client had always mirrored those two floats. Now `OrderedSizeOut`, so the
    two statements are one statement.
  - **5. `is_guest` was on the wire and not in the mirror.** `GuestResponse` sends it; the mirror
    omitted it, so `z.object` stripped it. Harmless today (a guest session is a guest by
    construction) and precisely the shape of the defect that was not harmless in item 1.
  - **6. A `?locale=` the receipt route has never declared.** `uploadReceipt` sent one to
    `POST /orders/{order_number}/receipt`, which takes no such parameter and answers a stored URL
    plus a status code with nothing in it to translate. Found by the query-parameter half of the
    check, which compares statically visible keys against the operation's declared parameters.
    Dropped, along with the now-unused `useLocale()` in `ReceiptUpload`.

  - **Verified — the revert-proof discipline Phase-6 T11 set, in four directions.**
    1. `ProductDetail.subtitle: str | None = None` added to the Pydantic model, **without**
       regenerating → `test_openapi_contract.py` fails: *"The committed openapi.json is stale — the
       app's schema has moved … run `make openapi`"*.
    2. `make openapi`, then the frontend half → `lib/api/catalogue.ts:122` fails naming
       *"response.subtitle: the schema sends this field; the mirror does not declare it, so
       `z.object` strips it and the UI can never see it"*. **This is the task's own verify clause.**
    3. `.nullable()` removed from `productDetailSchema.description` → *"response.description: the
       schema sends null here; the mirror is not `.nullable()` — a real null throws ZodError in the
       browser"*.
    4. `/meta` renamed to `/site-meta` in the mirror → *"the API has no route matching `/site-meta`
       at all"*; a `.parse` added with no directive → the completeness assertion names the file and
       line. All four reverted; `make contract` green afterwards.
  - **Files.** New: `openapi.json` (repo root), `backend/scripts/dump_openapi.py`,
    `backend/tests/test_openapi_contract.py`, `frontend/lib/contract/{callsites,openapi,compare}.ts`
    + their three test files, `frontend/lib/api/contract.test.ts`. Changed: `Makefile`
    (`openapi`, `contract` — both halves also run inside `make test`, under `test-api` and
    `test-web`, so `make test` is red on drift without the new target),
    `backend/app/api/checkout.py`, `backend/app/schemas/{checkout,admin_configurator,
    admin_inventory,design,order,upload}.py`, `backend/app/services/assets.py`,
    `backend/tests/test_checkout.py`, `frontend/lib/api/{checkout,pricing,auth,payments,
    configurator,assets,client}.ts`, `frontend/components/checkout/ReceiptUpload.tsx`,
    `docs/CONVENTIONS.md`.
  - **What the check deliberately does not cover, stated so it is not mistaken for coverage:**
    **request bodies** (built as inline object literals at the call sites, with no Zod mirror to
    compare), **error responses** other than a status a `// contract:` directive pins, and
    **endpoints the frontend never calls** (the document's own coverage, not the mirrors'). Adding
    request-body checking would mean mirroring the request shapes first, which is a change to how
    the client is written rather than a check on how it already is. **Trigger:** the first request
    mirror that is written for another reason. **No owner is named because nothing is deferred** —
    this is the boundary of what T20 built, not a piece of T20 left undone.

- **T19 (Phase 7) — Sentry, `/health` completion, structured-log review (backend + frontend)**
  (2026-09-10). §14's third clause: *"Structured JSON logging, Sentry, and a `/health` endpoint
  covering database, Redis and storage."* deps: —. **Answers Q20 as D31**; D32 and D33 are new.
  - **Two of §14's three existed. The third did not, and neither did the thing that makes any of
    them useful.** There was no error tracking of any kind, *and* nothing structured ever logged a
    server error: an unhandled exception printed uvicorn's traceback to stderr with nothing tying it
    to a request. Underneath that, `grep -rn "request_id" app/` returned **nothing** — no
    middleware, no contextvar, no header — so T19's verify clause ("a deliberate exception reaches
    it **with the request id**") named a correlation id the platform did not have. Building it was
    part of the task, not an assumption it could make.
  - **Q20 is answered as D31: there is no Sentry account, so the structured logs *are* the error
    tracker.** `SENTRY_DSN` ships empty; `init_sentry` then never calls `sentry_sdk.init`, no client
    exists, nothing is sent, and the app starts and logs exactly as it did before. The package is a
    declared dependency and the *service* is what is optional — an `ImportError` branch would be a
    second code path that only ever runs where nobody tests. `docs/RUNBOOK.md` gains an
    **Operations** section that says this in as many words, with the `journalctl … | jq` lines to
    read, rather than implying a tracker that does not exist.
  - **That answer is what made two latent logging defects load-bearing, and both were real.**
    (1) The failure path had no structured line at all — `RequestContextMiddleware` now writes one
    `request.failed` carrying the method, the **route** (never the query string, never the body) and
    the request id. (2) **`exc_info=True` was rendering as the literal `true`**: the structlog chain
    had no `format_exc_info`, so `JSONRenderer` wrote the boolean through and the traceback was
    discarded. `services/assets.storage_delete_failed` had been asking for a traceback since Phase 5
    and getting a flag. Both are asserted, the second against the rendered JSON line.
  - **The middleware is pure ASGI, and that is not a style choice.** `BaseHTTPMiddleware` runs the
    downstream app in a *separate task*; `contextvars` are per-task, so an id bound there would not
    reach a log line written by the endpoint — which is the entire point. Written at the ASGI level
    it shares the endpoint's task and `structlog.contextvars` works as documented. It is mounted
    **after** CORS (so, outermost), adopts a client's `X-Request-ID` when it is sane and mints a
    uuid4 otherwise — **replaced, never truncated**, because a truncated id is a *wrong* id and two
    requests would silently share it — and `expose_headers` gained `X-Request-ID`, the same CORS
    trap already recorded there for `Content-Disposition`. `ApiError` carries it on all three throw
    sites, so a browser report names the server's own log line.
  - **The finding of the task is that `send_default_pii=False` does not do what its name suggests,
    and it took asserting against the outbound bytes to see it.** `sentry_sdk` attaches the request
    **body** independently of that flag (`integrations/_wsgi_common.py`) — and `POST /orders/lookup`
    carries a customer phone number, which §13.8 makes the *credential* for a guest order, not
    merely PII. `max_request_body_size="never"` shut that door. **The body then arrived anyway,
    through the other one:** with `include_local_variables` at its default `True`, every stack
    frame's variables ride along and FastAPI's own `routing.py` frame holds the raw request bytes,
    so the phone number reached the event **after** being correctly redacted out of `request.data`.
    A field-by-field assertion would have passed. Serialising the envelope and searching the string
    is what caught it, and that is how the test is written (D33).
  - **Over-scrubbing is its own defect, and it happened in the same hour.** `filename` joins the
    sensitive-key list because §9's `original_filename` is a customer's own file name — and running
    the key rule over Sentry stack frames replaced **every frame's source file** with the marker,
    leaving a traceback that named nothing. Frames are now scrubbed structurally: their `vars` are,
    their `filename`/`function`/`lineno` are not. For the same reason a bare `name` was **rejected**
    from the log list: it would have eaten `queue_name`, `template_name` and every other structural
    label — damaging the very logs D31 just made the error tracker. There is a test for each
    direction.
  - **`core.logging.is_sensitive_key` is now the single definition of "sensitive"**, asked by both
    the log redactor and the Sentry scrubber. The log review also widened it to the PII columns that
    exist on a model today (`filename`, `full_name`, `customer_name`, `address`, `field_values`) and
    made `redact_pii` **recurse through lists**, not only dicts — §7 rosters reach a log call as
    `{"rows": [{"full_name": …}]}`, the one shape a dict-only walk stepped straight over. **An audit
    of all 13 existing log call sites found no live leak**: every one logs ids, counts and enum
    values, and storage keys are UUID basenames. This widens a backstop; it does not fix a breach.
  - **§7 and §8 put capability secrets in URLs, and an error tracker attaches the URL to every
    event** (D33). `/proof/{token}` and `/class/{token}` hand their bearer a customer's order or a
    graduating class's roster with **no session at all**, and §13.5's `?sig=` is a valid storage
    capability for its whole TTL — so an event carrying one carries the credential. `scrub_url`
    (backend) and `scrubUrl` (frontend) replace the token segment and the signature on both tiers,
    written to the same rule and tested against the same cases. **The path survives**: which
    endpoint failed is the entire diagnostic value of a URL.
  - **The live run found three more defects that no unit test would have, and each is now pinned.**
    The walkthrough drove real failures at a local ingest endpoint and **decompressed the envelope**
    — the first attempt searched the compressed bytes and proved nothing, which is worth saying,
    because "no phone number found" in brotli is a green light that means nothing.
    (1) **`request.query_string` is its own event field and is not a URL**, so `urlsplit` never saw
    it: the §13.5 signature went out in full, one key away from the `request.url` that had just been
    correctly cleaned. (2) **A breadcrumb's `message` is uvicorn's access-log line**, captured
    verbatim, carrying the whole request line — token, signature and all — and nothing about the key
    `message` says it holds a URL, so no list of keys would reliably have caught it. Both are why
    capability tokens are now matched by **shape** (`scrub_text`) wherever they appear rather than
    only at URL-shaped keys. (3) **`/health` reported two live workers while nothing was listening**
    — see the queue bullet below.
  - **PII is scrubbed by key; capability tokens are scrubbed by shape, and the boundary is a test.**
    A phone number formatted into an exception message is deliberately **not** matched — guessing at
    PII inside arbitrary strings is a different discipline with a far worse false-positive cost, and
    this codebase does not put customer data in error strings. A `/proof/<token>` path is
    structurally recognisable; a person's phone number in a sentence is not. What defends PII is not
    pattern matching at all — it is refusing the request body and frame locals at the option.
  - **`/health` gains a `queue` probe (D32)** — non-critical, and reported **only when
    `QUEUE_IS_ASYNC` is true**, the exact gate `virus_scan` already uses. §14 names three
    dependencies; the platform has since grown a fourth, and it is the only one that fails
    **silently**: with the RQ worker dead, §10 notifications and §6 production renders are accepted,
    enqueued and never run — nothing errors, no customer is told, and orders just stop advancing.
    `redis: up` does not cover it, so the probe counts **live workers** and reports the depth beside
    them (zero workers with zero queued is a quiet Sunday; zero with thirty-seven is press day
    stalled). With `QUEUE_IS_ASYNC` false, jobs run inline and there is no worker to be down, so the
    key is absent — a probe for a dependency the deployment does not have is worse than no probe.
    `health.py` calls **through `core.queue`** rather than binding the factory at import, or the
    conftest fakeredis patch would be stepped around and every `/health` test would reach for a live
    Redis.
  - **The queue probe shipped wrong and the walkthrough caught it.** It first used `Worker.count`,
    which counts members of `rq:workers:<queue>` — and a worker killed without a clean shutdown
    leaves its **set member behind** while its hash expires on the heartbeat TTL. Against a dev
    Redis holding two such corpses it answered **"up, 2 workers" while nothing was listening**:
    this probe's own failure mode, reported as healthy. `Worker.all` can only build a worker from a
    hash that still exists, so it answers the question actually being asked. The test reproduces a
    stale registration exactly and is **red against `Worker.count`**, checked by reverting.
  - **The browser SDK is `@sentry/browser` behind a dynamic import, not `@sentry/nextjs`.** The Next
    SDK wraps `next.config`, wants an auth token for source maps and makes the *build* depend on
    Sentry — the opposite of optional. Behind a dynamic import gated on the DSN, the shipped
    (DSN-less) build never fetches the SDK at all, so §14's bundle budget is untouched: `make build`
    green at **shared 102.0/115.0 kB** and **/configure 13.1 kB route / 169.0 kB first load**, with
    the SDK's ~450 kB sitting in async chunks that are not in `rootMainFiles`. A static import would
    have cleared the shared ceiling outright, and raising it to carry an error tracker no customer
    benefits from would be the wrong trade on the one page §14 measures. **No browser tracing**
    (`BrowserTracing` filtered out), which is why there is no frontend traces knob to match the
    backend's — it is a materially bigger bundle answering a question §14 does not ask.
  - Files: new `backend/app/core/observability.py`, `backend/tests/test_observability.py`,
    `frontend/lib/observability/{config,scrub}.ts` + `scrub.test.ts`,
    `frontend/components/ErrorTracking.tsx`; changed `core/logging.py`, `main.py`, `api/health.py`,
    the three worker entrypoints (`worker.py`, `reminders.py`, `assetsweep.py`), `core/config.py`,
    `lib/api/{client,checkout,binary}.ts`, `app/[locale]/layout.tsx`, both `.env.example`s,
    `pyproject.toml`, `package.json`, `docs/CONVENTIONS.md` §3, `docs/RUNBOOK.md`.
  - `make lint` green; `make test` **1592** backend (+34) and **425** frontend (+8) green;
    `make test-e2e` **18/18** green; `make build` green with the §14 budget unmoved (shared
    102.0/115.0 kB, `/configure` 13.1 kB route / 169.0 kB first load). Walked live on
    `nibras_scratch` and against a local ingest endpoint: five secrets — proof token, storage
    signature, phone, card number and session cookie — all absent from the **decompressed**
    envelope, with the request id, the exception and the frame filenames all intact.
- **T18 (Phase 7) — Admin UI: the reporting dashboard (frontend)** (2026-09-10). The screen for
  §11's *"Reports: revenue by period, top products, method mix, average order value, abandoned
  configurator sessions"*. deps: T17. **Closes T17's backend-complete / UI-deferred gap.**
  - **The API was the only way in.** T17 shipped the whole aggregation and nothing called it —
    `frontend/app/[locale]/(shop)/admin/` had no reports route and `AdminNav` linked none — so §11's
    reports were readable by a developer with an HTTP client and not by the shop, which is not what
    §11 asks for. `app/[locale]/(shop)/admin/reports/page.tsx`, `components/admin/reports/` (six
    components), `lib/api/reports.ts` (the Zod mirror), `lib/admin/reports.ts` (the view maths) and
    `lib/format/numerals.formatDate` are new; `AdminNav` gained its sixth link.
  - **One request for the whole screen**, as T17 designed it: five round trips would let the five
    halves of one screen describe five slightly different windows.
  - **Rule 2 is the constraint here as much as it was in T17.** Money is divided by the currency
    scale for display and that is the only arithmetic that touches a figure. The average order value
    is the server's — rounded once, §4 — and is never recomputed as `total / order_count`, which
    would be a second rounding that disagrees with the first at the edges. What `lib/admin/reports`
    computes is **bar heights and share widths**: drawing, not figures, and never rendered as a
    number.
  - **The defect the task found, and it took real data to see it.** The revenue series is
    **sparse** — `services/reports._revenue` groups paid orders, so a period that sold nothing
    produces no row and is simply absent. Four sales spread across thirty days therefore drew as
    **four adjacent equal-width bars**: "four comparable periods, back to back", about data that
    says nothing of the kind. The gaps are most of what a revenue chart is *for*.
    `fillRevenueBuckets` restores them, and the interesting part is what it refuses to do: it takes
    the grid's **phase from a bucket the server already returned** and steps by whole grains from
    there, rather than writing "Postgres puts weeks on Monday" a second time in TypeScript — the
    rule `_revenue` calls deliberate and not configurable, and the second copy is the one that
    eventually disagrees. It invents no figure (added buckets are zero, and the total is unchanged),
    and if the derived grid would **lose** a returned bucket it returns the raw series instead: a
    tidier chart missing a day's takings is worse than an untidy one. Ten tests.
  - **Top products: ranked by revenue, units as a column, no toggle** (product owner, 2026-09-09).
    The server ranks by revenue and truncates to `reports.top_products_limit`, so a client-side
    "by units" re-sort of those rows is **the top N by revenue, reordered** — a different list, and
    the rows it omits are exactly the ones a units ranking exists to surface, with nothing on the
    screen saying so. The walkthrough shows the case rather than describing it: a 12-unit catalogue
    product ranks **fourth** of four, and the note under the heading states that the units column
    counts the same rows and does not re-rank them. **The cost, recorded rather than hidden:** the
    shop still cannot see "what sold the most copies" if that product fell outside the revenue top
    N. Closing that needs a second ranked list from the backend, which is a T17 contract change and
    was declined as out of scope for a task named "(frontend)". Entered under "Known gaps".
  - **`formatDate` is new, and the bug it avoids is invisible from Libya.** `formatDateTime` does
    `new Date("2026-09-01")` — a UTC *instant*, rendered in the browser's zone — so a staff member
    west of Greenwich would read every bucket a day early, throwing away exactly the D30 resolution
    `reports.timezone` exists to produce. `formatDate` rebuilds the date as UTC midnight and formats
    **as** UTC, so the string on the screen is the string on the wire. Pinned by a test that renders
    the same value the old way in `America/New_York` and shows it landing on 31 August.
  - **The mix shares against the mix, never against the revenue tile above it.** `line_total`
    excludes shipping and unpressed lines are not in the mix at all, so the two deliberately do not
    add up — 660,000 of press revenue under an 870,000 total in the walkthrough. Sharing against the
    tile would have rendered 48% + 28% and read as a missing slice. Stated in the copy as well as in
    the code.
  - **Rule 4.** The period presets are `data.period_presets` — the `Setting` row T17 put in the
    response for this — so a shop that reports by fortnight edits a row. The three grains *are* a
    TypeScript tuple, and deliberately: the schema names them a `Literal` and calls them
    *"structural — three calendar grains, not shop data"*. Print-method names come from the
    configurator's own `Configurator.method` bag, the same one the order queue reads, with a
    `.has()` fallback to the raw machine value.
  - **"Today" is the shop's, not the browser's.** A preset means "the last N days ending today", and
    today in `reports.timezone` is not today in every browser — at 01:00 in Tripoli, London is still
    on yesterday. The anchor is the `to_date` of the range the server resolved; nothing on this
    screen reads the local clock.
  - **Both range refusals are reachable, worded and recoverable.** A custom range that is inverted
    or too long 400s, and `useApiErrorMessage("AdminReports.errors")` resolves T17's two codes to
    their own wording rather than to "Something went wrong" — asserted in the browser, which is the
    last step where §13.1's specificity is usually lost. The selector **survives the error** (a
    screen that replaced itself with an error box would strand the staff member with no control to
    fix it) and "back to the default period" clears both bounds to a window that cannot be refused.
  - **`AdminReports` grew from 5 keys to 42, in both locales**, guarded by `test_message_parity`'s
    `ADMIN_BAGS` — the guard T17 added for this exact moment. T17's five refusal strings are carried
    **verbatim**; this task adds screen copy and does not retranslate shipped wording. **Four Arabic
    plurals were wrong on the first pass and were found by looking at the rendered page**, not by a
    test: `آخر 7 يوم` for "last 7 days" is understood and is not Arabic. Arabic pluralises a counted
    noun six ways and the seeded presets land in three of them, so `presetDays`, `bucketLabel`,
    `abandonedBody` and `abandonedNote` are full ICU plurals — `آخر 7 أيام`, `آخر 30 يوماً`.
  - **No charting library** (the stack is pinned; SPEC §1 names none). A series is a row of boxes
    with a height, and CSS already does that — which is also how the RTL behaviour comes out right
    rather than being fought for: the bars are a logical flex row, so time runs start→end, which is
    **right→left** on `/ar`. Verified on the rendered page, not asserted from the markup. Each bar
    carries its date, revenue and order count as both `aria-label` and `title`; the axis names its
    two ends, because thirty bars cannot each wear a visible date.
  - **D2 holds by construction.** No component under `reports/` renders a customer name, phone,
    email, address or order number, because the payload carries none.
  - `make lint` green; `make test` **1558** backend + **417** frontend (+29); `make test-e2e`
    **18** green (+2: `e2e/admin-reports.spec.ts` desktop in `ar` with `dir="rtl"`, and an
    `@mobile` run asserting the document does not scroll sideways at 393 px while the chart still
    can). Walked live on `nibras_scratch` in both locales against seeded paid, refunded and unpaid
    orders — the refunded and unpaid ones stay out of revenue, which is D28 shown rather than
    asserted.
  - **Deviation from the task's own verify clause, stated rather than glossed.** T18 says *"every
    figure renders in Arabic-Indic numerals on `/ar` and Western on `/en`"*. It does **not**:
    `lib/format/numerals.ts:18` maps both locales to `latn`, because *"Libya writes numbers with
    Western (Latin) digits in both languages — Arabic-Indic digits (٠١٢٣) are Egyptian/Levantine/Gulf
    usage and read as foreign here"*. That decision is shipped and every other screen follows it, so
    this one follows it too; §12's substance — no component formatting a number itself — is met by
    routing every figure through `lib/format/numerals`. The `arab` branch stays reachable through
    the explicit `numeralSystem` argument if §12's preference toggle is ever built.
- **T17 (Phase 7) — Reports: the aggregation service and API (backend)** (2026-09-09). §11's
  *"Reports: revenue by period, top products, method mix, average order value, abandoned
  configurator sessions"* — five figures the shop has never been able to see. deps: —.
  **backend-complete / UI-deferred; closed by Phase-7 T18 (the reporting dashboard).**
  - **Nothing in the codebase read orders in aggregate.** `services/admin_orders` lists and filters
    them one at a time, so the shop could answer "what is this order" and not "what sold last
    month". `app/services/reports.py`, `app/schemas/reports.py` and `app/api/admin/reports.py` are
    all new; `GET /admin/reports?from=&to=&granularity=` returns the whole dashboard in one payload,
    following `admin_inventory`'s precedent — five round trips would let the five halves of one
    screen describe five slightly different windows.
  - **Q8 is answered as D27.** An abandoned configurator session is a `Design` with **no cart line,
    no order item and no roster entry**, whose `updated_at` is older than
    `reports.abandoned_after_days` (default 7), reported as a count plus the stole/method mix.
    Session-level telemetry does not exist and inventing it is a separate feature. The period is
    measured on `updated_at`, not `created_at`: the date being reported is the date they gave up.
  - **The third exclusion is the whole trap, and it was found writing the query.**
    `personalization.materialise_units:597` writes one real `Design` row per graduate and **not one
    of them is referenced by a cart line or an order item** — the roster holds them through
    `PersonalizationEntry.design_id`. Excluding only the cart and the order would have reported a
    *successful* sixty-name class order as **sixty abandoned sessions**, and the number would have
    grown with the shop's best orders. Pinned at sixty units by
    `test_a_class_orders_derived_units_are_not_abandoned_sessions`, with its sibling pinning the
    other half: an abandoned class master counts **once**, not sixty-one and not zero.
  - **Revenue is `payment_status = paid` on the frozen `grand_total` (D28).** Money actually taken,
    on the figure that reconciles against a bank statement — and it needs **no §8 status list**,
    because a refund stamps `PaymentStatus.refunded` and leaves the report on its own. A list of
    lifecycle statuses would be a second copy of the §8 machine, and the copy nobody updates is the
    one that quietly reports the wrong number. The line metrics sum frozen `line_total`, which
    excludes shipping, so top products and method mix deliberately do **not** add up to the revenue
    beside them: shipping is not a product and belongs to no press method.
  - **Rule 2 is the whole design constraint.** Every figure is a sum of frozen columns and
    `PricingService` is never called from this module. Re-pricing an August order under September's
    tiers is not a report, it is a different number.
  - **Top products ranks catalogue products and configured stoles in one list, by revenue *and* by
    units** (product owner, 2026-09-09) — the two measures routinely disagree, and the shop asked
    for both rather than a second round trip. **Two queries, not one CASE:** the two line shapes
    group on different frozen keys at different JSON paths (`product_id` vs `stole_base_id`) and
    carry their own name pairs; merged and ranked in Python, ties broken on id so a refresh does not
    reorder rows.
  - **Figures frozen, labels live (D29).** Grouping is on the frozen id; the name beside it is read
    from the current catalogue with the frozen snapshot as fallback. Two real failures forced it: a
    product renamed mid-period would rank as **two rows** summing to neither's real total, and the
    frozen design-line snapshot carries a stole's **colour and not its cut**, so three pairs of the
    same colour would all read "Navy". No number changes — only the word next to it. Order *detail*
    stays frozen end to end, because it answers a different question.
  - **`reports.timezone` is the one place in the codebase where a date is not UTC (D30).** Libya is
    UTC+2 with no DST, so UTC buckets file every sale between 00:00 and 02:00 local under the
    **previous day** — a wrong number that nobody would notice, because the totals still add up.
    Range bounds and buckets both resolve through the row. **The fallback was a bug until a test
    caught it:** the first cut fell back to UTC in Python and still handed the raw row to Postgres'
    `timezone()`, which raises `InvalidParameterValueError` — turning a typo in a `Setting` into a
    500 from the database, the exact failure the forgiving-reader pattern exists to prevent.
    `_resolve_zone` now returns `(ZoneInfo, name)` together and the response echoes the resolved
    name. Weeks are Postgres ISO (Monday) and deliberately not configurable.
  - **D2 holds unconditionally, and is asserted against the bytes.** No report response carries a
    customer name, phone, email, address — or the order number.
    `test_no_report_carries_customer_pii` scans the serialised body for each of the five, rather
    than trusting a reading of the schema classes. The route is **`admin` only** (§11 scopes
    `production_staff` to "order queue and files only"; D1 removed `viewer`), and **the D2 pin is
    checked rather than assumed**: `test_production_downloads_still_admit_production_staff` proves
    the production-file listing and the ZIP still answer `production_staff` with a 404 for a missing
    order, not a 403.
  - **Six `Setting` rows, no constants (Rule 4).** `reports.period_presets` (served in the response
    so T18's selector is not a TypeScript array beside a Python tuple — the §9 accepted-type trap),
    `reports.default_period_days`, `reports.max_range_days` (the guard against aggregating the whole
    history), `reports.top_products_limit`, `reports.abandoned_after_days`, `reports.timezone`.
    Seed count 56 → **62**.
  - **Two refusals, worded in both locales.** `admin.report_range_invalid` (from after to) and
    `admin.report_range_too_long`, both 400 — nothing is missing and nothing conflicts; the request
    names a period that cannot be reported on. A new `AdminReports` message bag carries them, and
    joins `ADMIN_BAGS` in `test_message_parity` so the T18 dashboard's copy cannot land in `en.json`
    alone. **This is the only frontend change in the task** — wording, no screen.
  - `make lint` green, `make test` **1558** backend (+38) + **388** frontend green. Walkthrough run
    live on `nibras_scratch` after `make scratch-reset`: an order placed over HTTP and verified
    (`NB-2026-0002`, 300 000 goods + 15 000 shipping) reports `revenue.total` **315 000** over one
    bucket with AOV 315 000, `top_products` one row at **300 000 / 4 units** (the line total, so no
    shipping), presets `[7,30,90,365]`, timezone `Africa/Tripoli`, and **none of the five PII
    strings present**. An inverted range answered `400 admin.report_range_invalid`; a
    `production_staff` account was refused the reports with `403 auth.forbidden` and still read
    `/admin/orders/NB-2026-0002/production-files` with a 200.
- **T16 (Phase 7) — Admin UI: product variants (frontend)** (2026-09-09). §11's *"Catalogue CRUD
  including price tiers"*, for the part of the catalogue that had a write API and no screen.
  deps: —. **Closes the Phase-1 T10 deferral**, the oldest entry in "Known gaps / deferred".
  - **What existed and what did not.** Phase-1 T6 shipped `POST /admin/products/{id}/variants` and
    `PATCH` / `DELETE /admin/products/{id}/variants/{variant_id}` on 2026-08-14, admin-guarded and
    tested. Phase-1 T10 built the product editor over fields, price tiers and images and stopped
    there, recording *"a later task (or Phase 2) can add the editor"*. **Nothing in
    `frontend/app/[locale]/(shop)/admin/` has ever called those three routes.** So a `standard`
    product's SKUs, its option labels and — the one that bites weekly — its **stock counts** could
    be changed only with an HTTP client or by editing `scripts/seed.py` and re-seeding. This is the
    surface T15 deliberately pointed at when it kept `ProductVariant` out of `inventory_view`
    (*"still visible on the product screens that own it"*); until now those screens did not own it.
  - **The panel.** `components/admin/VariantEditor.tsx` (the table, the create/edit switch and the
    delete confirmation) and `VariantForm.tsx` (one row's fields), mounted by `ProductForm` in edit
    mode beside `PriceTierEditor` and `ProductImageManager` — all three need a product id, which is
    why creating a product still redirects to the edit route first. Rows are addressed **one at a
    time**, unlike the tier ladder next door which is replaced whole: a tier is a rule about
    quantity and only means anything as a set, while a variant is a sellable thing with its own SKU,
    its own stock and, once sold, order lines that name it.
  - **`attributes` is the whole design problem, and it is about JSON types, not strings.** The
    column is free-form JSONB and the catalogue proves it carries two kinds at once: bilingual
    labels as **strings** (`color_ar` / `color_en`, §12 at the database level) and printed
    dimensions as **numbers** (`width_mm` / `height_mm`, phase-7 D12). The numbers are load-bearing
    — `lib/preflight/findings.variantOrderedSize` answers `null` unless `typeof width === "number"`,
    and `services/preflight.ordered_size` reads the same pair off the same JSONB — so a key/value
    editor that round-tripped every value as text would have rewritten `210` as `"210"` the first
    time somebody fixed a typo in a SKU, dropped §9's DPI check to `not_checked` with a reason, and
    raised **no error anywhere**. `lib/admin/variant-attributes.ts` therefore decodes each entry to
    a row with an explicit `kind`: `text`, `number`, or `json` — the last a residual lane that makes
    the round trip lossless for a boolean, a null, an array or a nested object an API caller put
    there. Nothing in the catalogue uses `json`; it exists so that *opening* a variant cannot
    destroy a value the form has no field for. A number that is not a number, JSON that does not
    parse, a blank key and a repeated key are all **refused with their own wording** (§13.1 — a
    repeated key would silently drop one of the two values the shop entered), all rows at once so
    one submit answers the whole form.
  - **Stock is raw, deliberately.** The column shows `stock_qty` and draws no low-stock band over
    it. The band the storefront renders is derived server-side against `inventory.low_stock_threshold`,
    a `Setting` the admin catalogue API does not serve, and T15 already settled the general form of
    this: a threshold comparison written twice is a threshold comparison that eventually disagrees
    with itself, and the copy on the screen is the one the shop would believe.
  - **`price_delta` needed a signed parser.** It is the only money field in the platform whose
    contract is signed (`schemas/admin_catalogue`: *"signed minor units"*) — an option may cost less
    than its product's base price. `majorToMinorUnits` matches a **non-negative** decimal and
    answers `NaN` otherwise, which `JSON.stringify` writes as `null` and the API refuses with 422
    and nothing on the screen to explain it. `signedMajorToMinorUnits` strips the sign, parses the
    magnitude through the same integer path (§2 — no fractional float is ever multiplied) and
    reapplies it, and cannot produce `-0`. The unsigned helper is left non-negative on purpose:
    every other field it serves is validated `ge=0` server-side, and a minus typed into one of those
    should stay the `NaN` that keeps it out of the payload.
  - **Deleting is a hard delete, and the row says so before it happens.** `ProductVariant` carries
    no `is_active`, so unlike every other admin screen there is no "retire" — the row goes, and
    `cart_item.product_variant_id` cascades, so a line holding it disappears from that shopper's
    cart. Placed orders are unaffected: `OrderItem` keeps a **no-FK reporting reference** beside a
    frozen snapshot, which is exactly why order history survives this. The confirmation is inline in
    the row and names both halves of that, rather than a `window.confirm` — no browser dialog exists
    anywhere in this codebase and one could not be translated (Rule 5).
  - **Three error codes got wording they had never had, and then the gap was closed structurally.**
    `admin.variant_sku_taken` and `admin.variant_not_found` have existed since Phase-1 T6 and
    `admin.image_not_found` since the same commit; with no key in any bag, `useApiErrorMessage` fell
    through to *"Something went wrong. Please try again."* for a duplicate SKU. This is the third
    task in a row to add `admin.*` wording after the fact (T13's nine codes waited for T14b), and
    BUILD_STATE recorded it twice — a recorded gap is not a forcing function. **T16 is the first
    moment every `admin.*` and `admin_orders.*` code the backend can raise is answerable in both
    locales**, which is when the invariant becomes assertable, so `backend/tests/test_message_parity.py`
    now asserts it, alongside `Admin` joining `ADMIN_BAGS` for whole-bag locale parity (the bag grew
    by ~30 keys here, its first substantial growth since Phase 1). The codes are read **off the
    source**, not off a constant: they have no enum — some are values in a router's `_ERROR_STATUS`
    map, some are inline `HTTPException` literals, two are constructor arguments in
    `services/admin_configurator` — and a scan for the quoted literal is the only enumeration that
    sees all three shapes. It is a **floor, not a ceiling**: it proves some admin surface can say
    what each code means, not that the right screen has it, which is the failure that has actually
    happened. Proved red by deleting one key and watching it name it.
  - **Beyond the task's file list, and why.** The `test_message_parity` addition and the
    `signedMajorToMinorUnits` helper are not in the T16 plan's file list. The first is the guard for
    the defect class this task spent its last hour fixing instances of, and it passes today for the
    first time — waiting would mean adding it after the next code ships unworded. The second is what
    lets the form express a contract the API already had.
  - **Files.** New: `frontend/lib/admin/variant-attributes.ts` + `.test.ts`,
    `frontend/components/admin/{VariantEditor,VariantForm}.tsx`,
    `frontend/e2e/admin-variants.spec.ts`, `frontend/lib/format/numerals.test.ts`. Changed:
    `frontend/lib/api/admin.ts` (`createVariant` / `updateVariant` / `deleteVariant`, the
    `VariantCreateInput` / `VariantUpdateInput` types and an exported `AdminVariant`),
    `frontend/lib/format/numerals.ts`, `frontend/components/admin/ProductForm.tsx`,
    `frontend/app/[locale]/(shop)/admin/products/[id]/page.tsx` (comment),
    `frontend/messages/{ar,en}.json`, `backend/tests/test_message_parity.py`. **No backend change
    and no migration** — the API was complete.
  - **Verified.** `make lint` green. `make test` **1520** backend (+6, all in `test_message_parity`)
    + **388** frontend (+33: 28 for the attributes codec, 5 for the signed parse) green.
    `make test-e2e` **16/16 green** (12 desktop + 4 mobile; 15 before this task), the new spec in
    `ar` with `dir="rtl"` asserted, naming no seeded product, SKU, colour or size (Rule 4) and
    asserting no price (Rule 2) — it types a negative price difference and asserts only its **sign**,
    which is a fact about the contract rather than about a price, and it reads the availability band
    off the public API rather than deriving one from the stock it entered. The spec walks: an option
    created with a text label and a numeric measurement → the measurement read back through
    `GET /admin/products/{id}` as a **JSON number** → the same SKU refused a second time with
    `admin.variant_sku_taken`'s own wording → the stored attributes still in the form on re-open →
    stock adjusted to zero, the public catalogue banding it `out_of_stock`, and the number lane still
    a number after an unrelated field was edited → the option deleted through its confirmation and
    gone from the table, the admin payload and the storefront.
- **T15 (Phase 7) — Admin UI: inventory and low-stock alerting (frontend + backend)**
  (2026-09-09). §11's *"Inventory: stole stock, vinyl roll remaining length with low-stock alerts,
  automatic decrement on `in_production` and restock on cancellation"* — the two clauses of that
  sentence the shop could not see. deps: —. Answers **Q16** (**D25**), and raises **D26**.
  - **What existed and what did not.** The movement half has been automatic since Phase 4:
    `consume_for_order` / `restock_for_order` move `stole_base.stock_qty` and
    `vinyl_color.stock_length_mm` on the two §8 transitions, and `inventory.low_stock_threshold` was
    seeded and read. Nothing **reported**. A roll's remaining length was visible only inside the
    vinyl edit form, a stole's count was not visible on any screen at all, and no threshold anywhere
    produced a word. Stock that falls silently is discovered by an operator finding an empty roll on
    press day.
  - **`GET /admin/inventory` — one read, two readers** (`api/admin/inventory.py`,
    `schemas/admin_inventory.py`, `services/inventory.inventory_view`). Every **active** stole pair
    and vinyl colour with what is left of it, each row carrying the server's own `is_low` band and
    the two thresholds riding along, so the screen can say what "low" currently means without a
    second round trip **and cannot disagree with the message the shop received** (Rule 4). The
    inventory screen and the dashboard banner share the one query key — the banner's "is anything
    low" and the screen's "here is what is low" are the same question, and answering it twice is how
    the two of them start to differ.
  - **Read-only, deliberately.** There is no write shape in the schema and no control on the screen:
    restocking is editing the row that holds the number, which `api/admin/configurator` already
    does. A second write path onto `stock_qty` / `stock_length_mm` is how the two of them drift, so
    each row links to the form that owns it instead.
  - **`admin` only.** §11 scopes `production_staff` to *"order queue and files only"* — the shop
    floor runs jobs, it does not manage stock — so unlike `api/admin/production` this router names
    one role. Asserted at the route, not assumed
    (`test_inventory_route_refuses_production_staff`).
  - **The alert: one WhatsApp message on the crossing (D25).** `alert_low_stock` enqueues through
    §10's existing `NotificationChannel` — the channel this market reads — onto the worker, so an
    order transition never waits on a send. Two templates, `low_stock_stole` and `low_stock_vinyl`,
    because the **unit** is a user-facing word: a stole is counted and a roll is measured in metres
    (Rule 5). Written in `settings.default_locale`, **not** `order.language`: the shop reads this
    one, not the customer.
  - **"Exactly once" is an edge, not a stored flag (D26).** `_crossed(before, after, threshold)` is
    `before > threshold >= after`, evaluated per row inside `apply_stock_movement`. A second order
    while stock is already low starts below the line and says nothing; a restock — where
    `after >= before` — can never satisfy it, so giving stock back is silent **by construction**
    rather than by a filter, and restocking past the threshold re-arms the next crossing on its own.
    No `low_stock_alerted` column: a stored flag is a second piece of state that can disagree with
    the number it describes, and every path that raises stock would have to remember to clear it —
    miss one and the row goes quiet forever, which looks exactly like stock that is fine.
  - **Two thresholds, because two units (Rule 4).** The stole half **reuses**
    `inventory.low_stock_threshold`, the row that already bands a product variant "low stock" — same
    unit, same meaning, and one number is easier for a shop to keep true than two. The roll gets its
    own `inventory.vinyl_low_stock_mm` (seeded 2 m, a starting point and not a platform rule). An
    absent or unset threshold alerts **at empty** rather than at an invented level.
    `notifications.low_stock_recipient` ships **empty**, and empty means no message — unlike the
    seed's demo bank details, which a customer can see are wrong, a made-up number here would
    dispatch real messages to whoever owns it. Recorded under "Known gaps" with the shop as trigger.
  - **Only active rows alert and appear.** A retired stole or colour cannot be sold or pressed, so
    "it is low" is not a fact anyone can act on — and a retired-at-zero row would pin a banner the
    shop has no way to clear without un-retiring something it withdrew. Retired rows keep their
    stock and stay visible on the configurator screens that own them.
  - **The banner is derived, never stored** (`LowStockBanner`, `lib/admin/inventory.lowStockItems`).
    Computed from current stock on every load of the dashboard — the surface staff open daily — so
    it appears without anything having to fire and **clears itself the moment the shop restocks**.
    Stoles lead the list: running out of a garment stops the order outright, while a short roll of
    one colour usually stops only the designs that use it. It stays silent while the query is
    loading or failing, because an error box above the dashboard about a *secondary* read is noise.
  - **Millimetres on the wire, metres on the screen.** `stock_length_mm` is passed through exactly
    as stored and converted at the view layer by the existing `lib/format/length`, the same
    conversion the vinyl edit form uses; the backend's own `_metres` formats the fraction as an
    integer count of millimetres rather than dividing, so 12500 mm is "12.5" and never
    "12.499999999999998". `to_int` joins `to_float`/`to_bool` in `services/render/settings` as the
    parser a count-valued `Setting` needed.
  - **Closes the gap it was given.** The T5 entry left *"the §11 low-stock surface will show three
    upload variants that can never run out"* with **Owner: T15**; the surface enumerates
    `StoleBase` and `VinylColor` — the two things `services/inventory` actually moves — and never
    touches `ProductVariant`, so a made-to-order `PRINT-UPLOAD-*` size cannot appear on it. No
    filter to get wrong later.
  - **Verified:** `make lint` green (ruff + eslint + `tsc --noEmit`); `make test` **1514** backend
    (+22, `test_inventory_alerts.py`) + **355** frontend (+5) green; `make test-e2e` **15/15 green**
    (14 before this task). The new `ar` spec `e2e/admin-inventory.spec.ts` walks the verify clause
    through the browser — a roll stocked and read back **in metres on a different screen** than the
    metres field it was typed into, driven down to the threshold, shown low, **named in the
    dashboard banner**, restocked, the banner gone, then retired out of the screen with its row
    intact. It names no threshold and no seeded material (Rule 4): both thresholds come off the
    payload and every figure it types is derived from them, and it skips itself on a shop that
    alerts only at empty. Its absence assertions wait on the banner's own response first, so "the
    dashboard does not say this" is a claim about a dashboard that has finished asking.
- **T14d (Phase 7) — Admin UI: clip art + templates, the last two configurator-inventory
  screens (frontend)** (2026-09-08). §11's *"configurator inventory CRUD (stoles, vinyl colours,
  fonts, clip art, templates)"* — the two that remained. **T14 is complete with this.** deps: T14a.
  - **Frontend only.** Both write surfaces already existed and are untouched:
    `api/admin/configurator.py`'s `/clip-art` and `/templates` groups, their services, their schemas
    and `core/svgclipart`. Nothing in `frontend/app/.../admin/` called either, which is the same
    shape T14a found for vinyl and T14b for stoles — true of the database, true of the API, not true
    of the shop.
  - **The phase plan's grouping is wrong, and this task says so rather than following it.** T14's
    size note pairs these as *"both are file-upload forms and share a component"*. Clip art is an
    upload; a template carries **no file at all** — `POST /admin/configurator/templates` names an
    existing design id. Two different shapes, two independent forms. (The T14c entry had already
    flagged this as worth re-reading before starting, which is what made it cheap to notice.)
  - **Clip art: the row is geometry, and the screen is built around that.** An SVG is an executable
    document, so the upload is never stored — `core/svgclipart` reduces it to closed contours in
    millimetres and the document is discarded. So `ClipArtTable` draws each mark **from `svg_path`
    itself**, the same inline `<svg viewBox><path d>` the customer's `ClipArtPicker` uses: no fetch,
    no `<img src>`, and the one preview that can say the sanitiser kept the drawing recognisable —
    which a name and a byte count cannot. The table also shows `content_sha256`'s prefix, the mark's
    identity, the role `DesignFont.file_sha256` plays for a face.
  - **Create is multipart; edit is metadata only**, the same split as fonts and for a sharper reason:
    there is no stored file to replace, so `ClipArtForm` says the artwork is fixed and why, instead
    of offering a file field the API would ignore. A different drawing is a different mark.
  - **Ten refusal codes, one per cause, each naming the fix** (§13.1). `ClipArtRejected` raises
    `not_svg`, `entity`, `active_content`, `external_reference`, `unsupported_element`,
    `invalid_geometry`, `empty` and `too_complex`, plus `not_found` and `too_large` from the route.
    All ten now have bilingual wording that tells the admin to convert text to outlines, flatten
    gradients and effects, simplify the shapes — because a refusal that says only "we could not use
    that" is how the same broken export gets uploaded three times.
  - **Templates: the Rule 3 case, and the reason the form has a field no other screen has.** The
    payload carries a **design id, never a canvas** — shop catalogue content must not hold
    client-supplied geometry, and the server copies the stole, method, canvas and thumbnail off that
    row and re-validates it before writing. So the workflow is "design it in `/configure`, save,
    promote it", and the source field takes **the editor address an admin can actually copy**
    (`?design=<uuid>`) as readily as a bare id, extracting the UUID client-side. Chosen over adding
    a `GET /admin/designs` picker (offered to the product owner 2026-09-08): that is API T14 does not
    name, and it would expose every customer's saved design to staff, a privacy surface no spec
    section asks for.
  - **A refused promotion needs no wording of its own.** `TemplateInvalid` carries the underlying
    `design.*` code, and `useApiErrorMessage` already falls through to the shared `DesignErrors` bag
    — so "that design has text off the platen" reaches the admin for free. Only the three codes that
    are *not* design-validation failures were added: `template_not_found`,
    `template_source_design_not_found`, `template_image_not_supported` (a design placing a customer
    image cannot be a template — the asset belongs to the session that uploaded it).
  - **`TemplateTable` does not render `canvas_json`** (Rule 1). It is a re-editing record, never a
    print file; the honest preview is the thumbnail the source design carried, and a template with
    none shows "no preview" rather than a rendering the screen invented. A template whose stole no
    longer exists is called out in words, not left as a bare id — it is still listed here and no
    longer offerable, and the id alone would not say why.
  - **`ConfiguratorNav` now lists all five**, and its "only screens that exist" rule is kept as the
    rule for anything added later rather than deleted as spent. Order: the three stole resources (the
    order the shop builds a stole), then vinyl, then the three things that go *on* a stole — a
    template to start from, the fonts its text is set in, the marks placed on it.
  - **Messages.** Two new groups (`clipArt`, `templates`) and two nav keys in the `AdminConfigurator`
    bag, both locales, 58 keys each. `test_message_parity` already guards whole-bag parity for this
    namespace and would fail on a key added to one locale alone.
  - **`e2e/admin-clip-art.spec.ts` — both screens, one claim, in `ar`.** The mark and the template do
    not exist; artwork with live text is refused **by its own code** (not `errors.generic`); a clean
    mark is uploaded and read back as *path data with millimetre extents and a hash*, never a stored
    URL — the assertion that says the document really was discarded; the customer's picker finds it
    by search and inserts it; the design is saved **in the editor** and promoted from its real id
    (a fixture design posted over the API would skip the one step the design exists to prove); the
    template is offered; both are retired and leave the pickers with their rows intact. Two committed
    fixtures under `e2e/fixtures/artwork/`: `mortarboard.svg` (two closed contours, so a reader can
    see both survived normalisation) and `live-text.svg` (valid but for its `<text>`, so the refusal
    is about the one thing that is wrong). Rule 4 — the only inventory the spec names is the
    inventory it creates.
  - **One spec bug, found and fixed by the run, in the spec and not the app:** `getByRole("alert")`
    matches Next's permanently-empty `__next-route-announcer__` on every page in this app, so the
    error assertion resolved to two elements. Scoped to the form. The screen had rendered the exact
    Arabic sentence.
  - Verified: `make lint` green, `make test` **1492** backend + **350** frontend green,
    `make test-e2e` **14/14** green (13 before this task).
- **T14c (Phase 7) — Admin UI: design fonts, and registering a shop font with the canvas
  (frontend)** (2026-09-07). §11's *"configurator inventory CRUD"* for fonts, and the frontend half
  of the Phase-4 T4 gap T12 closed on the server. deps: T14a.
  - **The gap, precisely.** `TextTool` lists every active `DesignFont` (Phase 3); T12 made an
    uploaded family resolvable by the measure/render tier. `StoleCanvas` called `designFontsReady()`
    with its default argument — `BUNDLED_DESIGN_FONTS`, the four families shipped in
    `public/fonts/`. So a shop font was **offered in the tool and absent from `document.fonts`**,
    and Fabric measured and drew it with a fallback face while the server quoted, validated and
    printed from the real binary. Not a T12 regression: the family was wholly unusable before T12
    and was usable everywhere except the canvas after it.
  - **`designFontAssets(rows)`** merges the API rows onto the bundled floor. Bundled first and a
    bundled family wins: those binaries are the same pinned bytes the seeded rows point at (the seed
    writes them into storage and refuses to seed on a hash mismatch, T12), so preferring
    `public/fonts/` costs nothing and saves a round trip through the storage mount — and a family
    name is unique on the row, so this de-duplication keeps a guarantee rather than resolving a
    conflict. An empty or failed list degrades to exactly today's behaviour.
  - **Its own effect in `StoleCanvas`, not a new dependency of the build effect.** Adding the font
    list to `[style, controllerRef]` would rebuild the whole canvas when the query resolves — the
    tear-down-and-reload the stole-colour prop was deliberately moved out of that effect to avoid.
    So the build effect stores its re-measure (drop Fabric's `charWidthsCache` and `ShapedTextbox`'s
    memo, re-run `initDimensions` + `autoFitWidth` + `constrain`) behind a ref, and the font effect
    calls it once `designFontsReady` settles. Read through `queryClient.fetchQuery` rather than
    `useQuery`, so the rows never touch the render path.
  - **`RowPreview` too** (§7 item 3): a master design may name a shop family, and a preview drawn in
    a fallback face would put a name on two lines where the press puts it on one — the same class of
    error the shaped-textbox fix exists for.
  - **A real bug found on the way: `format("woff2")` was hardcoded.** The upload route accepts
    WOFF2/WOFF/TTF/OTF (`core/fonttype`, magic bytes), and a *wrong* `format()` is fatal — the
    browser discards the source unread — while *no* `format()` merely means it sniffs. So the first
    TTF the shop uploaded would have failed to register with no error anywhere. `fontFaceSource`
    declares a format only for a recognised extension, read from the path so a query string (a
    signed URL) cannot hide it.
  - **An incidental find, fixed because the file could not otherwise be edited safely: a committed
    NUL byte.** `lib/fonts/design-fonts.ts` has carried a raw NUL inside the `loads` cache key since
    Phase-5 T7. It works at runtime, which is why nobody noticed — but it made the file **binary to
    git** (four phases of changes shown as `Bin 5025 -> …`, never as a diff, so no line of it was
    ever reviewable in a commit) and invisible to `grep -I`, which is the repo's own search default.
    Now written as `\u0000`: byte-identical key, reviewable file. The NUL itself is the right
    separator and is kept — it cannot occur in a family name or a URL.
  - **The screen** (`FontTable.tsx` + `FontForm.tsx`). Create is **multipart**, the only one of the
    five that is: the row is metadata over a binary judged by magic bytes (§13.6), stored through
    the `StorageBackend`, hash recorded. Edit is JSON and metadata-only, and the form *says so*
    rather than offering a file field the API would ignore — a replacement binary is a different
    face under the same name, which is a new font, not a PATCH. The table shows the sha256 prefix
    because that is the value ADR-001's two-tier guard compares, and draws each family **in its own
    face**: a name that does not render as itself is one the browser could not load, which is what
    the customer's canvas hits next.
  - **`supports_arabic` is the shop's claim, never inferred.** A face without the Arabic block
    shapes as empty boxes, and the person uploading it is the one who can see that; the form says
    so instead of guessing from the binary.
  - **Tests.** `lib/fonts/design-fonts.test.ts` (+10): the format keywords (`ttf` → `truetype`, not
    `ttf`), the omission for an unknown container, the extension read past a query string, the
    bundled floor, a bundled family winning over a row, a repeated family registered once, a row
    with no file skipped, and the manifest not mutated.
  - **`e2e/admin-fonts.spec.ts` — the whole loop, in `ar`**, uploading the bundled Amiri bytes under
    a new family name (a genuinely new family to every tier, while "supports Arabic" stays a true
    claim rather than a fixture's convenient lie). **Its negative pre-check earned its place**: the
    first version asserted `document.fonts.check()`, and the "not registered yet" step is what
    caught that `check()` answers **true** for a family nothing has registered — an unresolvable
    family falls back to a system face, and a shorthand that resolves to *something* counts as
    available. That assertion could not have seen this bug at any point in its life. The spec now
    asks the font set which faces it holds and whether they **loaded** (an errored face is present
    too, and shapes as a substitute exactly like an absent one).
  - **Not built: clip art + templates (T14d)**, still owned by T14. Recorded under "Known gaps /
    deferred".
- **T14b (Phase 7) — Admin UI: stole styles, fabric colours, and the stoles they pair into
  (frontend)** (2026-09-07). §11's *"configurator inventory CRUD"* for the resource §15's acceptance
  sentence names: *"adding a new stole colour to the database changes the UI with no code
  deployment."* T14a made that true for **vinyl**, which is the §11 restocking surface. A stole is a
  **colour cut in a style**, so it needed three more screens: T13 built the write API for all three
  and BUILD_STATE recorded it *backend-complete / UI-deferred, owner T14*. deps: T13, T14a.
  - **Three screens, ordered the way a stole is built.** `/admin/configurator/stole-styles` (the
    cut), `/stole-colours` (the fabric), `/stoles` (the pair, at its own price), each a page over a
    table component, all on T14a's section layout — so the role guard, the admin bar and the
    sub-nav are still written once. `ConfiguratorNav` lists the three in that order rather than
    alphabetically, because **a fabric with no pair reaches no customer at all**
    (`services/configurator.list_stoles` filters the dimensions down to those appearing in a live
    pair). That is the first thing that goes wrong on these screens, so each one's intro says it
    instead of leaving "I added the colour and nothing happened" to be discovered.
  - **The price is on the pair, and nowhere else.** No price field appears on the fabric or the cut
    — §4 puts `base_price` on `StoleBase` because a maroon standard stole and a maroon three-place
    stole are different garments. The pair form types LYD and sends integer dirham, boundary
    parsing rather than pricing math (Rule 2); the stoles table renders stored money read-only in
    the locale's own numerals.
  - **D24's geometry freeze is structural in the UI too.** `PATCH /stole-styles/{id}` carries no
    geometry and is always allowed; `PUT /stole-styles/{id}/panels` replaces the whole geometry and
    is refused once a design references the cut. So the edit path is **two forms with two saves**
    (`StoleStyleForm` + `StoleStylePanelsForm`), not one form that PUTs everything — otherwise a
    rename would be lost to a refusal the shop could not have predicted. **At create there is no
    split**: a style with no print area is refused by `stole_layout.specs_of_style` rather than
    defaulted, so the panel editor is embedded in the create form and posted in the same request.
  - **Whether a style is in use is deliberately not predicted.** No admin endpoint answers it, and
    none should — a customer's saved design is not admin inventory — so the geometry form is always
    offered and the 409 is the answer. Its wording names the operation that *does* work: retire this
    cut and add the new one, which is what leaves saved designs where they are. A disabled button
    with a guessed reason would have been wrong in both directions.
  - **`lib/admin/stole-style.ts` — the geometry seam, pure and unit-checkable.** `toGeometryInput`
    turns typed strings into the integer millimetres the column stores (truncating **inwards**: a
    print area is a rectangle the press has to clear); `repeatedRoles` catches at the form what
    `admin.duplicate_panel_role` catches at the API, because `role` is the identity a design's
    content is carried across a style change by (`core.panels.panel_by_role` returns the *first*
    match, so a doubled role makes that carry-over arbitrary); `blankPanel` offers the first unused
    role and **deliberately does not derive behaviours from the role** — that a side panel's text
    runs along its length is a fact about this shop's cut, and deciding it in the frontend would put
    a manufacturing rule where the admin cannot see it disagreeing with the garment.
  - **`position` is never sent.** The server derives it from array order, so the editor moves rows
    (`Move earlier` / `Move later`) instead of exposing a field with a second source of truth. Each
    print area is its own `fieldset`, so a control belongs to a *named* area rather than to a
    position in the document — which is also what lets the e2e spec address one.
  - **The one number these screens interpolate goes through `formatNumber`.** A print area's name
    carries its ordinal, and a bare `{position}` in an ICU message is formatted by
    *intl-messageformat*, not by `lib/format/numerals` — so its digits would come from whatever
    numbering system the runtime's ICU defaults `ar` to, bypassing the 2026-08-29 decision that maps
    **both** locales to Latin digits. Node 26's ICU happens to resolve `ar` to `latn`, so this was
    not a visible defect; it was an unowned one. Formatting first and substituting a string keeps
    that decision's "single point of change" true.
  - **The T13 error codes got their wording, all nine, in both locales** — `admin.style_in_use`,
    `admin.duplicate_panel_role`, `admin.panel_exceeds_platen`, `admin.style_code_taken`,
    `admin.stole_pair_taken`, `admin.stole_colour_not_found`, `admin.stole_style_not_found`,
    `admin.stole_not_found`, `admin.product_not_found` — closing the gap T14a recorded. The panel
    vocabulary (roles, orientations, line policies, alignments, cross-alignments, print methods) is
    message keys throughout, so no role or wrapping policy is spelled out in a component (Rule 4),
    and the alignment vocabulary stays logical — `start`/`center`/`end`, never left/right (Rule 5).
  - **Tests.** `lib/admin/stole-style.test.ts` (+11): millimetre truncation and the `NaN` an empty
    field must produce (`Number("")` is 0, which would have been a zero-width print area), the
    unused-role default, repeated roles named once however many panels claim them, and the
    round-trip of a stored panel through the form and back onto the wire with no `position`.
    `backend/tests/test_message_parity.py` needed no change and did its job: the whole-bag parity it
    added at T14a covers every key added here.
  - **`e2e/admin-stoles.spec.ts` — the §15 loop across all three screens, in `ar`.** A cut is
    described with two print areas and read back from the admin API as positions `[0, 1]` at the
    millimetres typed; it is **re-cut** while nothing references it and comes back replaced whole
    rather than merged; a fabric is added and asserted to reach **no** customer while it has no
    pair; the pair is priced, and the cut then appears in the customer's style picker with that
    fabric selectable beside it; retiring the pair takes it back off sale while leaving the fabric
    active. Names no seeded colour, fabric or cut and reads the print-method checkboxes off the
    form's own options (Rule 4); types a price and asserts none (Rule 2); `dir="rtl"` asserted.
  - **Not built: fonts (T14c) and clip art + templates (T14d)**, still owned by T14. Recorded under
    "Known gaps / deferred". The `admin.style_in_use` *refusal* is covered by T13's backend tests
    rather than by the browser spec — reaching it in Playwright would mean saving a customer design
    against the new cut first, which is the configurator spec's subject, not this one's.
- **T14a (Phase 7) — Configurator admin foundation + the vinyl-colour screen (frontend)**
  (2026-09-07). §11's *"configurator inventory CRUD (stoles, vinyl colours, fonts, clip art,
  templates)"*, **launch-blocking** in the phase plan because restocking is a routine weekly act.
  All five backends existed — vinyl/fonts/clip-art/templates since Phase-3 T4, stoles/styles/colours
  since T13 — and **nothing in the frontend called any of them**: `admin/` held `login`, `orders`
  and `products` only, and `AdminNav` linked no configurator page. §15's "no code deployment" claim
  was therefore true of the database, true of the API, and **not true of the shop**. deps: T13.
  - **The split was reordered, deliberately.** T14's size note pre-authorises T14a
    stoles/styles/colours → T14b vinyl+fonts → T14c clip-art+templates. This session took
    **foundation + vinyl** as T14a instead, because **T14's own Verify clause** ("add a vinyl
    colour, reload `/configure`, and it appears in the palette") **and its launch-blocking
    rationale** (restocking) both name vinyl — a stoles-first slice could have demonstrated
    neither. The remaining screens land on finished plumbing. Chosen with the product owner at the
    start of the task.
  - **Shared plumbing, built once for all five screens.** `lib/api/admin-configurator.ts` (Zod
    mirrors of the admin contract — bilingual passthrough, `is_active` exposed, retired rows
    included, unlike the locale-resolved public `configurator.ts`); `adminVinylColorsQuery` in
    `lib/api/queries.ts`; an `admin/configurator/layout.tsx` carrying `RequireAdmin` + `AdminNav` +
    `ConfiguratorNav`, so five screens do not repeat the role guard five times and forget it on one;
    and a new `AdminConfigurator` message namespace in both locales. **The file carries the vinyl
    contract only** — mirrors for the other four surfaces arrive with their screens, because
    writing them now would be scaffolding for unbuilt work.
  - **`csrfJson` moved to `lib/api/auth.ts`** from its private home in `lib/api/admin.ts`. Two admin
    API clients need the CSRF-replay init (§13.7) and `auth.ts` already owns `CSRF_HEADER`; it is
    also the only non-circular home, since `client.ts` cannot import `auth.ts`. A dedup, no
    behaviour change.
  - **`lib/format/length.ts` — metres in the field, integer millimetres on the wire.** §3 names the
    column `stock_length_m` and §11 says "vinyl roll remaining length"; both are metres, which is
    what is printed on a roll. The column stores integer **mm** (the recorded Phase-3 T1 deviation).
    `metresToMillimetres` reads the fraction as an integer count of millimetres rather than
    multiplying a float — the same technique `majorToMinorUnits` uses for money — so a part-roll of
    `12.5` m is exactly `12500`, not `12499.999999999998` against an integer schema. **A separate
    module from `numerals.ts` on purpose:** the ×1000 here is millimetres-per-metre, a fact about
    the SI; `currencyMinorUnitScale` is a fact about the currency, which §2 says is configurable.
    They coincide today, and sharing the constant would silently rescale every vinyl roll the day a
    shop switched currency.
  - **The screen** (`components/admin/configurator/VinylColorTable.tsx` + `VinylColorForm.tsx`).
    Every row including **retired** ones — the storefront palette shows only active colours, so this
    is the only place a retired one can be brought back. Create/edit inline; retire is the soft
    delete, never a hard one, because a placed design resolves its vinyl colours by id. Price typed
    in LYD → integer dirham, roll typed in metres → integer mm, both view-layer parsing and not
    pricing math (Rule 2). The finish select is the structural enum with its labels in message
    files, so no finish name is spelled in a component (Rule 4).
  - **A mobile regression, caught and fixed by the harness rather than by review.** Adding a fourth
    link to `AdminNav` made the bar overflow at 393 px, which failed
    `@mobile upload-order.spec.ts`'s existing "the page must not scroll sideways" assertion — a spec
    written for a different feature doing exactly its job. `AdminNav` and `ConfiguratorNav` now
    wrap; the seven-column table scrolls inside its own `overflow-x-auto` box so the page never does.
  - **Tests.** `lib/format/length.test.ts` (+8): the fractional roll, the short-fraction padding
    (`1.5` m is 1500 mm, not 1005), sub-millimetre truncation, `NaN` for anything not a
    non-negative decimal, and the round-trip. `backend/tests/test_message_parity.py` (+3): the
    `AdminConfigurator` bag carries the same keys in both locales and none is blank — this is the
    bag every future inventory screen adds keys to, and adding them to `en.json` alone is exactly
    how Arabic becomes a translation layer added later (Rule 5). It mirrors no backend enum, so
    locale parity is the only thing there is to guard; nothing checked whole-bag parity before.
  - **`e2e/admin-configurator.spec.ts` — the §15 loop end to end, in `ar`.** An admin signs in,
    fills the form, and the swatch appears in a customer's editor with nothing in between but the
    running system; retiring it takes the swatch back out. `dir="rtl"` asserted on both halves, every
    control addressed by message key. What was *stored* is read off the admin API's own bytes
    (`stock_length_mm === 12500`), not off the table the spec just rendered. **It names no colour or
    fabric** (Rule 4) — the helper tries the cuts and colours the API offers until one permits vinyl
    — and asserts no price (Rule 2). `make test-e2e` **11/11 green**.
  - **Not built: the other four screens** (stoles/styles/colours, fonts, clip art, templates), still
    owned by T14 under the revised split. Recorded under "Known gaps / deferred". T15 owns low-stock
    **alerting** and the dedicated inventory view; this screen edits the roll length and raises no
    alert.
- **T13 (Phase 7) — `StoleStyle` / `StolePanel` / `StoleColour` write API (backend)** (2026-09-07).
  The missing half of §15's *"adding a new stole colour to the database changes the UI with no code
  deployment"*. A stole is a **colour cut in a style** (the 2026-08-28 remodelling), and
  `/admin/configurator` routed only the *pair* — `StoleBase` — plus vinyl, fonts, clip art and
  templates. Its two **dimensions** had no write surface at all: the only way to add a fabric colour
  or a genuinely new cut was editing `STYLES` in `backend/scripts/seed.py` and deploying. So the §15
  claim held only for a colour someone had already seeded. `StoleColourCreate`/`StoleColourUpdate`
  had been sitting in `schemas/admin_configurator.py` since the remodelling, written and unrouted.
  deps: none.
  - **Q14 answered as D24**, with the product owner (2026-09-07), in three parts: **panel geometry
    freezes once a design references the style** (the phase plan's own recommendation); **"within
    the garment" becomes two `Setting` rows**, because "panels must not overlap" turned out not to
    be a check that exists; and **the `StoleBase` pair got the error codes it never had**. Full
    record: `docs/decisions/phase-7-decisions.md` D24.
  - **Three route groups, because a stole is a pair.** `/stole-colours` (the fabric facts, incl.
    `allowed_methods`), `/stole-styles` (the cut — a named, ordered set of print areas) and the
    existing `/stoles` (the pair, at its own price). Each is list / create / get / patch /
    soft-delete; paths mirror their model's spelling, as `VinylColor` → `/vinyl-colors` already did.
    Geometry is **not** on `PATCH`: it is replaced whole through
    **`PUT /stole-styles/{id}/panels`**, carrying the panel list, `panel_gap_mm` and `cross_align`
    together — all three feed `core.panels.panel_layout`, and a design's absolute canvas
    coordinates mean nothing without every one of them. The seed's `_upsert_style` already rewrote
    the panel list wholesale for the same reason (the list *is* the geometry; merging leaves stale
    rows), and the relationship's `delete-orphan` cascade makes the replacement converge.
  - **The Q14 freeze is structural, not a per-field guard** (`services/admin_configurator.py`
    `_style_in_use`, `replace_style_panels`). `StoleStyleUpdate` carries no geometry fields at all,
    so there is nothing for `PATCH` to refuse; the one route that can move a panel is the one that
    checks, returning **409 `admin.style_in_use`** once any `Design` or `DesignTemplate` resolves
    through the style. `code`, `name_ar`/`name_en`, `product_id` and `is_active` stay editable
    forever. **Placed orders are deliberately not counted as references:** an `OrderItem` carries
    its own layout snapshot (`stole_layout.freeze_style`) and never dereferences a live row, which
    is exactly why *retiring* a cut is always allowed while *re-cutting* one is not.
  - **"Panels must not overlap" was not a real check.** The T13 plan asked for it; `stole_panel`
    carries no x/y. Panels are *packed* by `panel_layout`, left to right, each starting after
    everything before it plus one gap per boundary — two panels have no positions to collide with.
    No code was written for it, and D24 records why. What replaced it is the physically real limit:
    **`configurator.max_panel_width_mm` / `max_panel_height_mm`**, both seeded **`0` = off**, read
    through the existing `design_validation.threshold_mm`. A panel *is* the platen limit of one
    pressing (§5.4), so a panel bigger than the press bed is a print area the shop cannot run —
    422 `admin.panel_exceeds_platen`. How big that bed is, is a fact about the shop's own machine
    (Rule 4), which is the shape `configurator.min_text_height_mm` / `min_vinyl_stroke_mm` already
    set: they ship at 0 too, waiting on a physical measurement.
  - **What the geometry validation does check.** A repeated role → 422
    `admin.duplicate_panel_role`: `role` is the identity that survives a style change (switching
    STANDARD → THREE_PLACE carries a design's content across by matching roles, via `panel_by_role`,
    which returns the *first* match), so two LEFTs make that pick one arbitrarily. `position` is
    **never client-supplied** — derived from the array's order, so duplicate or gapped positions
    cannot be expressed. At least one panel, dimensions ≥ 1 mm, and the four behaviour fields typed
    as the `core/panels` enums, so an unknown orientation or line policy is a 422 here rather than a
    `StoleLayoutError` at render time — which is what makes every admin-written row loadable by
    `stole_layout._spec_of`.
  - **The `StoleBase` pair stopped 500-ing** (not asked; found while building). An unknown
    `stole_colour_id`/`stole_style_id` or a re-offered pair reached the FK and
    `uq_stole_base_colour_style` constraints raw. Now 422 `admin.stole_colour_not_found` /
    `admin.stole_style_not_found` (via `StoleDimensionNotFound`, which carries its own code — the
    404-vs-422 split `TemplateSourceDesignNotFound` already makes: the addressed resource is a
    *stole*, and it is the payload that is wrong) and 409 `admin.stole_pair_taken`. Guarded the same
    two ways as `FontFamilyTaken`: a pre-check for the clear code, backed by an `IntegrityError`
    catch so a race still fails safely. In scope because T13's own acceptance runs through creating
    that pair. `_stole_fields` went with it — its `allowed_methods` coercion had been dead since
    the field moved to `StoleColour`; the live copy is now `_colour_fields`, where it is needed.
  - **Colours are not frozen.** Narrowing a colour's `allowed_methods` under a saved design makes
    that design's next quote fail re-validation, which is Rule 3 working — unlike geometry, nothing
    about a colour moves ink the customer already placed.
  - **Files:** `app/api/admin/configurator.py` (two route groups + the panels route; `_http_error`
    now honours a code carried on the exception), `app/schemas/admin_configurator.py`
    (`StolePanelIn`/`Out`, `StoleStyleCreate`/`Update`/`GeometryIn`/`Out`),
    `app/services/admin_configurator.py`, `backend/scripts/seed.py` (the two `Setting` rows),
    `backend/tests/test_admin_configurator.py` (+12). **No migration** — no schema change; the three
    tables have existed since the remodelling.
  - **Tests (+12, `make test` 1489 backend).** The §15 loop performed through the API alone: a
    fabric, a cut with declared panel geometry, the pair — and `GET /configurator/stoles` offers a
    stole it has never seen, with no seed re-run. Plus the duplicate role; the platen ceiling
    rejecting geometry that the *same* request accepts while the `Setting` is 0; wholesale geometry
    replacement, re-read through `layout_of_style`; the Q14 freeze with a rename still succeeding
    beside it; **a frozen order's layout asserted byte-for-byte unchanged after the live style is
    re-cut and retired** (the T13 acceptance clause, via `freeze_style` → `layout_from_frozen`);
    and the code/pair/FK conflicts.
  - **UI: none — `backend-complete / UI-deferred`, owner T14.** T13 is the backend half by the phase
    plan's own split; **T14 (admin UI: the five configurator-inventory screens)** depends on it and
    is the named closer. No `admin.*` message keys were added in either locale, because there is no
    screen yet to resolve them; T14 adds the screens and the keys together. Recorded under "Known
    gaps / deferred".
- **T12 (Phase 7) — Admin design fonts resolvable by the render/measure tier** (2026-09-07). The
  Phase-4 T4 gap, found at Phase-5 T2 and carried in "Known gaps" ever since:
  `POST /admin/configurator/fonts` saved the binary through the `StorageBackend` as
  `fonts/<uuid>.<ext>` and recorded its sha256, while `services/render/fonts.resolve_font` read
  `<render_fonts_dir>/<family lowercased>.woff2` — two addresses that never met. **Only the four
  seeded families resolved.** Before T2 a shop font failed late, at proof-render; T2 moved the
  failure forward to the quote (`design.font_unavailable`), which is the right place for it and made
  the gap plainly visible. deps: none.
  - **Q18 answered as D23**, with the product owner (2026-09-07), in three parts: **storage is the
    source of truth and the local directories are caches** (the phase plan's own recommendation);
    **the key is recorded on the row**, not reversed out of the URL; and **the editor-side half is a
    recorded gap, not built here**. Full record: `docs/decisions/phase-7-decisions.md` D23.
  - **Resolution is three steps, and the row's sha256 is the arbiter at every one**
    (`app/services/render/fonts.py`). (1) The **shipped bundle**, `<render_fonts_dir>/<family>.woff2`
    — the checked-in mirror of `frontend/public/fonts/`, i.e. a cache pre-warmed at build time; the
    seeded four never leave it, so the quote hot path still costs one file read and no storage
    round-trip. (2) The **fetch cache**, `<render_font_cache_dir>/<sha256>.font`. (3) **Storage**,
    read by the row's `storage_key`, then verified and cached. `resolve_font` grew `storage_key=` and
    `cache_dir=`; `resolve_design_font` passes the row's key through. `design_metrics.resolve_fonts`
    and `services/production._resolve_fonts` needed no change — the key travels on the row.
  - **A hash mismatch means different things at different steps, and that is deliberate.** At the
    two caches it is a **miss**: the bytes are simply not the font this row names, so resolution
    moves on and the entry is overwritten. At **storage** it is **fatal**, because there is nothing
    further to fall back to and bytes that are not what the row records mean the *row* is wrong.
    What never happens at any step is a substitute face — that is precisely the failure §5.8-6
    exists to prevent, and under Rule 1 it would be shaped into a print file where nobody would see
    it until the garment was wrong.
  - **The cache is content-addressed, which is what makes a cache safe here.** An entry's filename
    *is* the hash it is checked against, so it cannot go stale and cannot be poisoned into service —
    a test writes valid-magic garbage at `<sha>.font` and asserts the resolver discards it and
    refetches. Written atomically (temp file + `os.replace`), and a failed write is swallowed: a
    read-only or full disk costs a refetch per resolve, which is slow, not wrong.
  - **A separate directory from the shipped bundle, on purpose.** `RENDER_FONT_CACHE_DIR`
    (`backend/var/font-cache`, gitignored) rather than writing downloads into `RENDER_FONTS_DIR`.
    That directory is a checked-in, byte-identical mirror of what the browser loads — the artefact
    §5.8-6 is *about* — and mixing fetched bytes into it would blur which are shipped and which were
    downloaded, besides not being writable on a read-only deployment.
  - **`DesignFont.storage_key`** (`models/configurator.py`, migration `a2c4e6b8d0f1`) — nullable,
    never in an API response, and added for the reason `ProductionFile.storage_key` (`e2f3a4b5c6d7`)
    and `UploadedAsset.storage_key` (`b4d6f8a1c3e5`) already exist: `file_path` is the public address
    a browser fetches (§13.3) and cannot be reversed into an object once storage is S3, while the
    render tier has to read the bytes *back*. `core.storage.key_for_url` would have worked today and
    was rejected for that reason — it is documented as best-effort and local-backend-only, so it
    would have resurrected this exact gap the day storage moved. Backfilled in pure SQL from the
    URL's last path segment (`'fonts/' || substring(file_path from '[^/]+$')`), which is
    base-URL-independent; a row the pattern misses keeps a NULL key and resolves from the bundle
    exactly as before, which is the pre-T12 behaviour rather than a new failure. **Verified on 4 real
    rows** by downgrading and re-upgrading the seeded scratch DB: all four keys recovered exactly.
  - **The seed writes the binaries into storage and checks them** (`scripts/seed.py`). Each of the
    four families is read from `RENDER_FONTS_DIR`, its sha256 **compared against the pinned
    `file_hashes` entry** — the seed now *refuses* rather than seeding a binary that is not the one
    the rows claim, which is §5.8-6 checked instead of assumed — then written to
    `fonts/<family>.woff2`, with `file_path` taken from the `storage.save()` return value rather than
    a hand-built `f"{_MEDIA}/fonts/…"` literal, so the address and the key cannot drift apart. This
    is what makes a seeded font and a shop-uploaded one resolve by exactly the same mechanism.
  - **Tests (+10).** `test_render_fonts.py` gains the storage path in full: a storage-only family
    resolves and caches; the cache answers with the storage object **deleted**; a poisoned entry is
    discarded and refetched; a storage hash mismatch raises **and caches nothing**; non-font content
    and a missing object each raise their own message; a row with **no** `storage_key` stays
    bundle-only; and a bundled family resolves without the cache directory ever being created. The
    §5.8-6 test the task asked for is in `test_admin_configurator.py` and is end to end — a real
    binary uploaded through the admin API under a family the bundle has never carried, then resolved
    through `resolve_design_font`, asserting **the sha256 recorded at upload equals the sha256 of the
    bytes the render tier loaded** and that the bytes are the uploaded ones. `test_seed.py` asserts
    every seeded row has a key, the object exists, its hash matches the row, and the URL addresses
    that same object; its new autouse fixture also stops the suite writing into the working
    `./storage` tree. One existing stub (`test_design_metrics.py`'s `_Row`) gained `storage_key =
    None` — a row with nowhere else to fetch from, which is what that test means.
  - **Verified live on `nibras_scratch`** (scratch API, CONVENTIONS §3). A font uploaded as
    **"Nibras Kufi"** — a family `assets/fonts/` has never carried, so storage is the *only* way it
    can resolve — landed at `fonts/a6baebd7db744ab1a5fe884777dc32ee.woff2` with its key on the row.
    `POST /pricing/quote` on a design setting `مبروك` in that family returned **130 000 dirham**
    (base 120 000 + method 5 000 + press pass 5 000), where the same payload naming a family that
    does not exist returns `design.font_not_found`. The render tier then produced a **141 416-byte
    proof PDF** from the design, resolving the font out of
    `var/font-cache/16d0f64b….font` — whose own filename equals the sha256 the upload recorded.
  - **Known gap opened in the same commit: the editor never registers a shop font.**
    `TextTool.tsx` offers **every** active `DesignFont` from `GET /configurator/fonts`, but
    `StoleCanvas.tsx` calls `designFontsReady()` with its default — the four hardcoded
    `BUNDLED_DESIGN_FONTS`. So a shop-uploaded family is selectable, quotes correctly and prints
    correctly, and is **measured against a substitute face in the browser**, which is the same class
    of wrongness §5.8-6 names. T12's file list is backend-only and the fix is frontend wiring plus a
    spec, so it is carried under "Known gaps / deferred" with **T14** named as its owner.
  - Verified: `make lint` green; `make test` **1477** backend (+10) + **321** frontend green;
    `alembic upgrade head` on a fresh `nibras_scratch`, and `downgrade -1` / `upgrade head` on the
    seeded one to exercise the backfill. Not built here: the editor registration above (T14).
- **T11 (Phase 7) — guest-asset retention sweep** (2026-09-07). §13.5's retention half, and the
  close of a gap `BUILD_STATE` has carried since Phase-5 T9: `uploaded_asset.session_id` gives a
  guest ownership of the image they place on a stole, and when that session lapsed without producing
  a design, a cart line or an order, **nothing was ever going to reclaim the row or its bytes**. T9
  and T10 closed §13.5's signing half; this closes the other one. `app/assetsweep.py` is a one-shot
  behind `deploy/nibras-asset-sweep.timer` (daily), the shape `app/reminders.py` established.
  - **Q13 answered as D22**, with the product owner (2026-09-07), in four parts: **30 days**, as
    `assets.guest_retention_days` (a `Setting` row, Rule 4 — the sweep holds a DB session, so
    unlike T9's TTL nothing forced this number into env config); **guest-owned rows only**
    (`user_id IS NULL`), because the recorded gap is precisely "no owner able to reclaim them" and a
    registered account is a durable owner; **`created_at` as the clock**, since for anything the
    sweep can see "creation" and "last reference" are the same date — a referenced asset is never a
    candidate at any age, and `updated_at` moves on the §9 scan write seconds after upload;
    and **`0` = off**, which deliberately inverts this module's own convention (`_setting_float`
    reverts a non-positive value to the spec's number, because a disabled DPI check is a
    manufacturing risk — here the operation deletes customer data, so a zero someone typed must stop
    it rather than quietly mean 30 days of deletions). A missing or unparseable row still falls back
    to 30.
  - **The reference set is the entire guarantee, because the database provides none.**
    `design.canvas_json` names an asset inside JSONB with no FK; `order_item.uploaded_asset_id`
    deliberately carries none (an order outlives what it points at); and
    `cart_item.uploaded_asset_id` is `ON DELETE **CASCADE**` — so deleting an in-cart asset would
    not raise, it would silently take the customer's cart line with it. That is why the canvas half
    is walked in Python through the readers that already exist rather than by a JSONB predicate in
    SQL: `virusscan.asset_ids_in` and `virusscan.order_item_asset_ids`, the same pair the §9 virus
    gate and the production renderer resolve images with, reading `assetId` through
    `core.fabric.asset_id`. **T11's only change to `virusscan` is splitting
    `order_item_asset_ids` out of `order_asset_ids`** (no behaviour change) so the sweep and the
    gate read a frozen line through one function. A second reader that spelled the key differently
    by one character would be caught by nothing, and the cost of being wrong is a deleted file.
  - **What is never swept:** an asset held by a saved `Design`, a live cart line, or any order —
    including one held *only* by a frozen `OrderItem`, and including a photograph placed on a single
    §7 per-graduate unit canvas and on no master. `DesignTemplate.canvas_json` is the same shape and
    is **not** scanned, because a template carrying an image cannot be created
    (`admin_configurator` raises `TemplateImageNotSupported`) — the reason is recorded instead of a
    query that could only ever return empty.
  - **Bytes before the row, on purpose.** An interrupted pass leaves a row pointing at bytes that
    are gone; that row is still unreferenced, so the next pass finishes it. Row-first would leave an
    object nothing can ever name again. `StorageBackend.delete` is a no-op on a key already gone,
    which is the idempotence the task asked for. A storage *failure* keeps the row and retries next
    tick (`retained` in the result), for the same reason. Two objects go per asset: `storage_key` —
    read from the column, so a quarantined file is cleared from `quarantine/` where T4 moved it —
    and the §9 preflight preview under `artwork/`.
  - **Files:** `app/services/assets.py` (the sweep, `referenced_asset_ids`, `guest_retention_days`,
    `AssetSweepResult`), `app/services/virusscan.py` (the extraction), `app/assetsweep.py` (new),
    `scripts/seed.py` (the row), `deploy/nibras-asset-sweep.{service,timer}` (new), `Makefile`
    (`asset-sweep`, plus `asset-sweep-scratch` — the sweep opens its own connection, so without it
    a CONVENTIONS §3 walkthrough would reclaim the wrong database's files),
    `tests/test_asset_sweep.py` (new, +23).
  - **Verified:** `make lint` green; `make test` **1467** backend (+23) + **321** frontend green;
    `systemd-analyze verify` on both new units (only the VPS-only `ExecStart` path flagged, as with
    the worker and reminder units); every protection test **mutation-checked** — disabling each half
    of the reference walk, and stopping the keyset pagination after one page, each fails the tests
    that name it. **Live on the scratch API** (2026-09-07, `make scratch-reset` first): a fresh
    guest upload swept **nothing** (`considered: 0`); aged to 31 days, the unreferenced one lost
    **row and bytes** while one placed on a saved design survived and its `src` still fetched
    `200`; a second pass reported `considered: 1, deleted: 0` (idempotent); the window set to `0`
    reported `considered: 0` and kept an expired row; a §9 artwork sitting in a **cart** survived
    with its line intact, and once the line was deleted the next pass took it with
    `objects_deleted: 2` — the file **and** its `artwork/` preview.
  - **Out of scope, settled:** a registered account's upload is never swept (D22's scope
    boundary). Written up as a gap when this shipped and **re-confirmed by the product owner the
    same day** as the wanted behaviour, so it is recorded below as closed-unless-triggered rather
    than deferred — a future session should not "fix" it.
- **T10 (Phase 7) — apply signing to every prefix; §13.6 attachment serving** (2026-09-07). T9 built
  the mechanism and guarded nothing with it; T10 throws the switch and does the read-layer work that
  has to land in the same commit. Two §13 clauses go from unimplemented to enforced: §13.5's
  *"signed, expiring URLs for uploaded assets"*, and §13.6's *"serve user content from a separate
  domain or with `Content-Disposition: attachment`"* — the public media mounts had neither, while
  the staff download routes have sent `attachment` + `nosniff` since Phase 4. **The hole this
  closes is concrete:** a bank-transfer receipt — an account name and an amount, photographed by a
  customer — was fetchable forever by anyone who had ever seen its URL, with no credential. It now
  answers `403 storage.signature_missing`.
  - **Q12 and the signing scope answered together as D21**, with the product owner (2026-09-07).
    `PUBLIC_STORAGE_PREFIXES` and the empty `SIGNED_STORAGE_PREFIXES` become one policy table,
    `core/storage.PUBLIC_STORAGE_POLICY`, and both flat names are **derived** from it so a prefix
    cannot be mounted under one policy and signed under another:

    | prefix | signature | `Content-Disposition` | `Cache-Control` |
    |---|---|---|---|
    | `assets` | **required** | `attachment` | `private, max-age=31536000, immutable` |
    | `receipts` | **required** | `attachment` | `private, no-store` |
    | `designs` | no | inline | `private, max-age=31536000, immutable` |
    | `fonts` | no | inline | `public, max-age=31536000, immutable` |
    | `products` | no | inline | `public, max-age=31536000, immutable` |

    `nosniff` on all five. `production/`, `artwork/` and `quarantine/` are still absent from the
    table entirely, so they have no route at all rather than a route that checks and refuses.
  - **Why `designs` is *not* signed, which is the half §13.5 does not settle and the one to
    challenge.** A thumbnail is **generated**, not uploaded, so §13.5's noun does not reach it, and
    Q12 names it as content meant to render inline. The decisive fact was found in the tree rather
    than argued: it is the only public object rendered on a page with **no session at all** — the §7
    class link shows the master's thumbnail to a graduate holding nothing but a share token — and it
    is what the cart, the resume list and the template picker draw on pages a customer leaves open.
    A 15-minute deadline there buys a UUIDv4's worth of extra obscurity and costs broken images on a
    link the shop mails to sixty people. `fonts` stays unsigned for a measurable reason: a signed
    URL is a fresh URL on every config fetch, so the editor would re-download every typeface on
    every page load — §14's mid-range-Android budget, spent on a binary the shop publishes on
    purpose. `products` is Q12's explicit "must stay cacheable".
  - **The consequence that carried the task: a saved canvas holds a stale address.**
    `Design.canvas_json` carries the `src` Fabric serialized when the image was placed, and once
    `assets/` is signed that address is a 403 — a resumed design would come back missing its
    photograph. `services.design.with_live_image_sources` re-mints every image object's `src` from
    its `UploadedAsset.storage_key`, through the single `api/designs._to_out`, which is why one
    change covers all five design routes (create, from-template, shared, get, update) and therefore
    resume-by-id, resume-by-token and the §7 `RowPreview`. **This tightens Rule 3 rather than
    bending it:** the `src` a client *sends* has never been dereferenced by either tier
    (`core/fabric.asset_id`), and now the `src` a client *receives* is one this server minted. The
    stored column is not rewritten — the persisted `src` stays as inert as it always was — which is
    why signing a prefix needed **no migration**.
  - **Where a URL is re-minted, and from what.** A caller holding a real key mints from the key
    (`UploadedAsset.storage_key` → `url_for`), which cannot be defeated by the shop moving
    `STORAGE_LOCAL_BASE_URL`. `Payment.receipt_url` is the one thing that stores a URL and no key,
    so it goes through the new `storage.reissue_url`, built on `storage.key_for_url` — which is
    `api/admin/products._storage_key_from_url` promoted out of the router, so "what key is this
    URL?" now has **one** answer rather than two that could drift. `key_for_url` drops the query
    string, so re-minting an already-signed URL is idempotent. `save()` still returns and persists
    the **unsigned** URL (D20), so a stored address is a loud 403 rather than a link that quietly
    dies overnight.
  - **`assets` is cached hard on purpose, and that is what keeps undo working.** The object at a key
    never changes — the key is a UUID written once — so the *signature* is the only thing that
    expires and a browser holding the bytes redraws them with no fresh credential. That matters
    because a §5.3 history snapshot and a stole-style remount both replay a canvas the browser
    captured itself, carrying an address as old as the session; Fabric v6 enlivens *before* it
    clears, so a failed load leaves the canvas untouched and the symptom is an undo that silently
    does nothing. For the case the cache does not cover, `StoleCanvas` re-asks `GET /assets/{id}`
    for the payload's assets (new `lib/api/assets.getAsset`), rewrites the sources with the new pure
    `lib/canvas/image-sources`, and loads **once** more; a second failure is not about the
    signature. `receipts` is the opposite case and gets `no-store`: PII, downloaded once by a staff
    member, on a machine the shop shares.
  - **The `<img>` question, which is why the attachment header is safe on `assets`.** A browser
    consults `Content-Disposition` on a *navigation*, not on a subresource load, so the picker's
    thumbnails and the canvas bitmap render exactly as before. Asserted in the browser rather than
    assumed, in all three lanes — and beside it the thing that would have proved otherwise: the
    design still saves **with** a thumbnail, so the cross-origin fetch did not taint the canvas.
  - **UI:** the staff receipt link now downloads rather than opening, so `payment.viewReceipt`
    becomes `payment.downloadReceipt` in both message files (§12). No `download` attribute — the API
    is a different origin, where it would be inert; the header does the work.
  - **Deferred, with an owner: §13.6's *separate domain* half.** D21 takes the header now and
    prepares a `media.` host in the Caddyfile — but the Caddyfile does not exist yet and is **T21**'s
    deliverable (§16 deployment). Recorded under "Known gaps / deferred" naming T21.
  - `make lint` green, `make test` **1444** backend (+29) + **321** frontend (+9) green,
    `make test-e2e` green at **6 desktop + 4 mobile**, unchanged. Live walkthrough on
    `dev-api-scratch` below.

  **Live walkthrough** (2026-09-07, `make scratch-reset` first — it places an order; every mutating
  step ran against the scratch API per CONVENTIONS §3).

  The gate, over HTTP:

  ```
  GET /media/assets/{uuid}.png                 403 {"code":"storage.signature_missing"}
  GET /media/assets/{uuid}.png?exp=…&sig=…     200 content-type: image/png
                                                   x-content-type-options: nosniff
                                                   cache-control: private, max-age=31536000, immutable
                                                   content-disposition: attachment
  …with an expiry in the past                  403 {"code":"storage.signature_expired"}
  …with a signature minted for another key     403 {"code":"storage.signature_invalid"}
  GET /media/fonts/{uuid}.woff2                200 cache-control: public, max-age=31536000, immutable
                                                   (no content-disposition)
  …the same font with ?exp=…&sig=junk          403 {"code":"storage.signature_invalid"}
  GET /media/production/…  /artwork/…  /quarantine/…   404, 404, 404   (no route at all)
  ```

  The configurator, in `ar` desktop 1440×900, `ar` 393×852 and `en` desktop — identical in all
  three: the image tool uploads, the picker thumbnail's `src` carries `exp`+`sig`, **the `<img>`
  renders despite `Content-Disposition: attachment`**, the placed design saves with a thumbnail
  (`/media/designs/{uuid}.png`, **unsigned**, per D21), the `src` the API returns in `canvas_json`
  carries a *newer* signature than the one saved, and a fresh page load of `?design={id}` fetches
  the image at **200**. Zero `/media/` responses ≥ 400 across all three lanes.

  The receipt, `en` desktop:

  ```
  customer response receipt_url  /media/receipts/{order}/{uuid}.png?exp=…&sig=…
  the same address, bare          403 {"code":"storage.signature_missing"}
  admin link label                "Download receipt"
  admin link href                 …?exp=…&sig=…   (a *later* exp — minted at read, not echoed)
  following it                    200  content-disposition: attachment
                                       cache-control: private, no-store
  ```
- **T9 (Phase 7) — signed, expiring URLs: the interface and the local implementation** (2026-09-06).
  §13.5 asks for two things and this codebase had neither: *"signed, expiring URLs for uploaded
  assets"*, and the mechanism to make one. `url_for(key)` returned a permanent URL and the five
  public prefixes were mounted as bare `StaticFiles` with no credential check at all. **T9 builds
  the mechanism; T10 applies it** — the phase plan's own split, and the reason for it is in the
  data: every prefix in `PUBLIC_STORAGE_PREFIXES` has its URL *persisted in the database*
  (`Payment.receipt_url`, `UploadedAsset.stored_url`) and read back by the frontend, so signing one
  is a read-layer and UI change rather than a line in a set. Backend only; no migration, no
  frontend change, no new dependency.
  - **Q11 answered as D20**, in three parts, all with the product owner (2026-09-06):
    HMAC-SHA256 over the key **and** the expiry, keyed off `settings.secret_key`, carried as
    `?exp=…&sig=…`; the TTL in **env config** (`signed_url_ttl_seconds`, default 900), not a
    `Setting` row; and **no prefix signed in this commit**.
  - **Why the TTL is not a `Setting`, since Rule 4 is the first thing a reader will reach for.**
    `StorageBackend.url_for` is **synchronous and holds no DB session** — it is called from the
    render pipeline and from RQ workers, not only from request handlers — so a row would make the
    whole storage interface async and thread a session through every call site that has ever
    produced a URL. Rule 4 governs *shop rules*: colours, methods, prices. A signing lifetime is a
    deployment parameter, the same kind of thing as `session_ttl_seconds` two blocks above it in
    `core/config.py`. Recorded in D20 rather than left as an unexplained divergence from Q11's own
    parenthetical, which had asked for a `Setting`.
  - **The signature is bound to the key and the expiry together**, `\n`-separated (a storage key
    cannot contain one), which is what makes it non-transferable: a link to one object authorises
    nothing about another, and moving `exp` forward by hand invalidates the whole thing. Verified
    both ways in `test_storage.py` and again over HTTP.
  - **A presented credential is always verified, even on an unsigned prefix.** A stale `?sig=` on a
    product image is a 403, not an ignored query parameter. This is beyond what Q11 asked and is
    deliberate: ignoring a credential is how a prefix quietly stops being protected when someone
    edits the policy set the wrong way, and since nothing mints signatures for unsigned prefixes it
    costs nothing today. It is also what keeps the gate from being dead code until T10.
  - **The HMAC is checked before the expiry**, so `storage.signature_expired` is only ever the
    answer for a link this server genuinely issued; a forged one is `storage.signature_invalid`
    whatever timestamp it carries.
  - **`save()` now returns the *unsigned* URL** rather than routing through `url_for`. Callers
    persist what `save()` returns, and a stored credential that expires overnight is the worst
    failure shape available here. For a signed prefix the persisted URL will be a **403 on first
    read** — loud and immediate, which is precisely the signal T10 needs to stop persisting URLs and
    start minting them from the key. Asserted directly (`test_save_returns_an_unsigned_url_even_
    under_a_signed_policy`).
  - **The gate is `SignedStaticFiles` in `app.main`**, on **every** public mount, overriding
    `get_response` rather than `__call__` so Starlette's own path normalisation still runs first —
    the existing `../production/…` traversal tests pass unchanged. Refusals are 403 in the app's
    usual envelope (`{"detail": {"code": …}}`), matching how S3 answers a bad presigned URL. Whether
    a signature is *required* is asked per request, so `SIGNED_STORAGE_PREFIXES` is the only thing
    T10 has to change.
  - **The S3 seam is documented, not implemented** — the task said so explicitly. `url_for(key,
    expires_in=n)` is `generate_presigned_url("get_object", ExpiresIn=n)` and `save()`'s unsigned
    return is the object's canonical URL; there is no S3 backend in this tree and inventing one to
    prove a seam is out of scope.
  - **One correction to the phase plan, recorded in D20.** Q11 justified HMAC as *"the same
    primitive the proof-token flow already relies on."* It is not — `services/proof` mints
    `secrets.token_urlsafe(32)` and stores it on the order, with no HMAC anywhere. Nothing in this
    codebase signed anything before T9. The conclusion stands; the stated precedent does not, and a
    reader looking for it would not have found one.
  - **The no-op guarantee, asserted twice.** `SIGNED_STORAGE_PREFIXES == frozenset()` is a test in
    *both* `test_storage.py` and `test_media_mount.py`, each naming T10 — so the day someone signs a
    prefix, the failing test tells them which task they are in. `git grep url_for backend/app` still
    shows one application call site (`services/virusscan.py:410`) plus `save()`; no URL this app
    produces has changed.
  - **Tests: +26** (1389 → **1415**). `test_storage.py` covers the round trip, a leading-slash key
    hashing alike, a signature refused on another key, a moved expiry, expiry-vs-invalid ordering, a
    forged signature under a different secret, four malformed credentials, the missing-signature
    refusal, a bad signature on an unsigned prefix, `url_for` plain by default, `url_for` signed
    under policy, an explicit `expires_in` on an unsigned prefix, a non-positive TTL raising, and
    `save()` staying unsigned. `test_media_mount.py` walks the same five refusals over ASGI.
  - Verified: `make lint` green, `make test` **1415** backend + **312** frontend green. Live
    walkthrough on the **dev API** — read-only, nothing mutates over HTTP, so CONVENTIONS §3 does not
    require scratch: `probe [200]` unsigned and signed, `storage.signature_expired [403]`,
    `storage.signature_invalid [403]` for both a tampered signature and one minted for another key,
    `production/NB-2026-0001/1/transfer.pdf [404]` unchanged, and — with the policy set to
    `{"products"}` on a throwaway port, a preview of the day T10 lands — `storage.signature_missing
    [403]` unsigned against `probe [200]` signed.
- **T8 (Phase 7) — the §15 Phase-7 acceptance as a browser spec** (2026-09-06).
  §9's six-task slice (T2–T7) is finished and was proven the way T7's entry proves it: by hand,
  once, in a live walkthrough. **That is exactly the mistake Phase-6 T15 recorded and T16 closed for
  §7.** T8 closes it for §9 — the acceptance sentence itself, in the T11 harness, run on both lanes.
  Frontend/e2e only; no product code, no message, no dependency and no config changed.
  - **The whole sentence, both clauses.** *"A customer uploads a low-DPI PDF, sees the warning,
    acknowledges it, and completes the order; the admin sees the preflight report attached to the
    order."* `e2e/upload-order.spec.ts` walks it end to end: the §9 widget, the report, the ticks,
    the cart, checkout, then an **admin session** — the harness's first — opening the order and
    reading the panel. The second clause is why `e2e/fixtures/admin.ts` exists: every spec before
    this one was a customer.
  - **A genuine low-DPI PDF, and the measurements are the point.**
    `e2e/fixtures/artwork/low-dpi-a4.pdf` is an A4 page carrying a **794 × 1123 px RGB bitmap drawn
    edge to edge** plus a Helvetica caption — 794 × 1123 *is* A4 at 96 DPI, so the "low" in
    "low-DPI" is a round number a reader can check by hand. Through the real `services/preflight` at
    the seeded thresholds it answers **96.0 DPI at A4, 67.9 at A3, 48.0 at A2** — under 300 at
    *every* size the shop seeds, which is what lets the spec take the widget's default size and
    still be testing something, and ~3× under at the sharpest of them, so a recalibrated
    `upload.warn_dpi` would have to move a very long way before this file silently became a passing
    one (the margin discipline `class-order.spec.ts` records for its overflowing names). Four
    warnings (dpi, rgb, no bleed, a non-embedded standard-14 font) and two `ok`. Built with
    reportlab + Pillow, the two libraries `tests/test_preflight.py::_pdf` already uses, so it is a
    real producer's output rather than a hand-rolled minimal PDF — **and the generating program is
    recorded verbatim in `e2e/fixtures/artwork.ts`**, so the blob is reproducible rather than opaque.
  - **Rule 3 is what the assertions are shaped around.** Every claim about what was *recorded* is
    read off the API's own bytes and never off the ticks the spec just clicked: `POST
    /uploads/artwork` for the six findings and the ordered size, `GET /admin/orders/{n}` for the
    frozen snapshot. The acknowledgement asserted at the end is **the server's recomputed warning
    set**, compared against the codes the server reported as warnings — so a client that sent a
    longer list, or a server that trusted one, fails here.
  - **Rule 4 too, and it is why the spec reads instead of naming.** No format, DPI threshold, page
    count, printed size or price appears in the spec's logic. The DPI assertion is
    `detail.dpi < detail.required` — the shop's own threshold against the shop's own measurement —
    not a number written into a test. The size is whatever variant the widget offers first. The
    fixture's measurements are documented in the fixture module, which describes the *file*, not the
    shop.
  - **§9's acknowledgement asserted as the interaction it is.** Add-to-cart is asserted **disabled**
    before any tick, one checkbox per server-reported warning (a page offering one blanket tick
    fails the count), then enabled. Warnings are not blocks — nothing refuses the file — but the
    record §9 requires must exist before the line does.
  - **The scan gate asserted as a coupling, not as a status.** §9 wants the file unreachable until
    the scan clears it. Writing `pending` into the spec would encode this machine's configuration as
    the rule, so instead the spec reads `virus_scan_status` off the admin response and asserts the
    download button agrees with it — disabled with the matching notice while it is not `clean`,
    enabled when it is. It holds on a box with no ClamAV (T4's `NullScanner` fails closed at
    `pending`, which is the branch that ran: both e2e uploads landed `pending`), on one with a
    worker, and after the day a scanner is configured. **What the browser therefore never walks is
    the served `clean` download** — `make test-e2e` starts no RQ worker — and that is covered where
    it can be: `test_admin_orders.py` serves the file byte-for-byte as a named attachment, and T7's
    live walkthrough drove all three statuses by hand. The preview branch is read the same way off
    `preview_available`, so the day a PDF rasteriser lands the spec asserts the image instead of
    D11's "download it to see it" sentence, without an edit.
  - **Both lanes walk the whole acceptance, not a lean phone variant.** §14's "a large share of
    customers will design on a phone" is at its most literal here — the file being uploaded is
    usually on the phone uploading it — and the report a customer must read before agreeing to it is
    six paragraphs in a 393 px column. The mobile lane adds the one assertion that only means
    something at that width: neither the product page nor the staff panel scrolls sideways (the
    check `class-table.spec.ts` makes, and the staff panel is the more dangerous of the two, since a
    customer's artwork is any aspect ratio at all).
  - **Three fixture modules, each with one subject**, following `messages.ts` / `api.ts` /
    `class-master.ts`: `fixtures/artwork.ts` (the file, its provenance, and the customer's steps —
    shared so the two lanes cannot drift), `fixtures/checkout.ts` (walking a cart through §10 for
    the specs whose subject is either side of it — **`checkout.spec.ts` deliberately does not use
    it**, because there the address form and the §13.8 lookup *are* the subject and each step
    carries its own assertion), and `fixtures/admin.ts` (the staff session, credentials read from
    the seed's own `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` so there is one name for them and no
    password here that is true anywhere but a throwaway database). `UPLOAD_PRODUCT_SLUG` sits beside
    `STANDARD_PRODUCT_SLUG` in `checkout-data.ts` — both answer "which seeded product does this spec
    walk through".
  - **Files:** new `frontend/e2e/upload-order.spec.ts`,
    `frontend/e2e/fixtures/{artwork,checkout,admin}.ts`,
    `frontend/e2e/fixtures/artwork/low-dpi-a4.pdf`; edited `frontend/e2e/fixtures/checkout-data.ts`.
  - **Gates.** `make lint` green; `make test` **1389** backend + **312** frontend green and
    **unchanged** — `e2e/*.spec.ts` is not collected by vitest, which is Q17 made structural.
    `make test-e2e` green from a reset `nibras_scratch` at **6 desktop + 4 mobile** (10 tests, up
    from 8), the whole run in 20.7 s. **Recorded with it: earlier entries say "6 desktop + 2 mobile"
    for that same eight** — the total was right and the split was not; the harness has been 5 + 3
    since Phase-6 T14, and is 6 + 4 now.
- **T7 (Phase 7) — admin preflight review + the artwork on order detail** (2026-09-05).
  The last of §9's slice and the one that lets the shop do the job. T2 sniffed the file, T3
  preflighted it, T4 scanned it, T5 froze it onto a line and T6 sold it — and an upload order
  opened in the admin still read as a price, a SKU and a line item, with the customer's artwork
  reachable from nowhere. Backend + frontend; the Playwright acceptance of the whole flow is T8's.
  - **The staff artwork block is the customer's, widened** (`AdminOrderArtworkOut(OrderArtworkOut)`,
    mirrored by `adminOrderArtworkSchema.extend`). A subclass rather than a sibling, so a field
    added to the §9 contract reaches staff too, and there stays exactly one reader of
    `OrderItem.artwork_snapshot` — the staff panel cannot describe a different report than the
    customer's tracking page does. Added: `asset_id` (the handle the two routes take), `label`,
    `size_bytes`, `virus_scan_status`, `preview_available`. **Still no URL and no storage key**: an
    artwork object and its preview live under the non-public `artwork/` prefix (§13.5), so the
    response carries an id and no address, the `ProductionFileOut` precedent.
  - **One live field among frozen ones, and that is the design** (D18). Everything on the block is
    read off the frozen snapshot because a dispute asks what the order was accepted under (Rule 3,
    D10); `virus_scan_status` is read from the live `UploadedAsset` row because it answers *may I
    open this now*. A frozen `pending` would be a lie the moment the worker answered. Omitting
    `scan_states` reports `None`, which the panel renders as "not available" — a caller that forgets
    it under-promises rather than claiming a file has cleared.
  - **§9's gate is on the file, not on the preview rendered from it** (**D18**, new). The download
    runs `virusscan.assert_clean` on the **live** row, so `pending` and `infected` both refuse with
    the T4 codes — a box with no scanner configured serves nothing (D15, fail closed) — and the
    absent row is checked explicitly, because `assert_clean([])` succeeds vacuously and would turn
    "the row is gone" into "you may open it". The preview is served at **every** scan status: it is
    a PNG this server rendered with Pillow/cairosvg at upload, never the customer's bytes, and
    withholding it would leave the admin view blank in exactly the window §9 asked for a preview to
    fill — and permanently blank on the quarantined file whose customer most needs telling what
    arrived. It reads the frozen snapshot, so it keeps answering after the asset row is swept (T11).
  - **D7's pattern applied rather than re-litigated** (Q24). Nothing on the artwork block is withheld
    from `production_staff` — staff open the customer's file to print it, which is the whole job —
    and `test_production_staff_sees_the_whole_artwork_block` asserts it **by field name**, beside
    the three D7 tests, so the next change to this response cannot widen the staff surface silently.
  - **§9's order-side flag, the gap T4 owned to this task** (**D19**, new).
    `virusscan.flag_orders_for_infected_asset` walks from an infected asset to every **live** order
    naming it — an upload line through `OrderItem.uploaded_asset_id`, a canvas image through the
    frozen `design_json`, both confirmed against `order_asset_ids` — and appends a §8 event that
    **changes no status** (`status → the same status`, actor `system`, note `virusscan.infected`).
    §8 has no "flagged" state, and a thirteenth one would be a state neither transition table can
    leave; the hard stop stays `assert_order_assets_clean` at the two staff doors, and this is the
    proactive half. Settled orders are left alone; the flag is written once however often the scan
    re-runs. The admin timeline words the machine note from `AdminOrders.eventNote.*` (§13.1) —
    a system note is a code, a human's note is their own words and is still shown as typed.
  - **`lib/api/binary.ts`, extracted at the second caller.** Production artefacts (§6) and customer
    artwork (§9) both live under prefixes `app.main` does not serve, so neither can be an `<a href>`
    and both need the staff session attached; `fetchBinary` / `downloadBinary` / `objectUrlFor` are
    now shared, and `lib/api/production` lost 46 lines to the move. `apiFetch` is deliberately not
    the seam they share — it exists to parse and validate JSON, which is what a PDF is not.
  - **Two things found by looking at the rendered page**, both fixed here. (1) The API never set
    `expose_headers`, so `Content-Disposition` was invisible to the browser across origins and
    **every** staff download saved under the client's fallback name — including §6 artefacts named
    after the graduate whose stole they are. Verified in Chromium: the file saved as
    `NB-2026-0001-artwork.png` before and `NB-2026-0001-graduation-poster.png` after. (2) A file's
    size printed in megabytes to one decimal reads **"0 MB"** for a 5 KB SVG, so `lib/preflight/
    artwork.fileSize` picks the unit and the panel picks the message key (Rule 5); the binary
    divisor T6 fixed for the cap moved here with it and is now under a test rather than a constant
    beside each caller.
  - **Rule 5 throughout**: logical properties only, every string from the message files, and the
    panel's own `AdminOrders.artwork.*` wording rather than the customer's — `Upload.widget.*` is
    deliberately soft ("we'll print it as it is") because §9's warnings are not blocks, and what the
    shop needs is the operational reading ("do not print it").
  - **Tests.** `tests/test_admin_orders.py` — **11 new** (the frozen report and the acknowledgement,
    the whole block for `production_staff` by field name, the report is the frozen one and not a
    fresh read, the scan status is the only live field, the download refused at `pending` and at
    `infected` with their own codes, a clean file served byte-for-byte as a named attachment, the
    download that cannot reach another order, the customer who cannot reach the routes at all, the
    preview served whatever the scan says, and the preview surviving the asset row going away);
    `tests/test_virusscan.py` — **5 new** on the flag (it lands on the live order, an upload line is
    reached through its own column, a settled order is left alone, one flag however often the scan
    runs, and a uuid that merely appears in a snapshot flags nothing);
    `frontend/lib/preflight/artwork.test.ts` — the pure half (`fileSize`, and
    `artworkDownloadState` **failing closed on an unknown status**, which is the property worth
    pinning). `make lint` green, `make test` **1389** backend + **312** frontend green.
  - **Live walkthrough** (fresh `make scratch-reset`, mutations via `make dev-api-scratch`, per
    CONVENTIONS §3; Chromium against `make dev-web`): guest → A4 → a 794×1123 RGB PNG → two
    warnings ticked → cart → checkout **`NB-2026-0001`** (190 000 + 15 000 + 3 000 COD = 208 000) →
    admin opens the order and the panel reads the file name, `png · 4.9 KB`, "checked at 210 × 297
    mm", the preview, all six findings with ✓ against the two acknowledged, the acknowledgement
    timestamp and the frozen-report note. Then the gate, at each status: `pending` → **409
    `virusscan.pending`** with the preview still **200 image/png**; `clean` → **200**, 5 005 bytes,
    byte-identical to the upload, `attachment; filename="NB-2026-0001-graduation-poster.png"`,
    `nosniff`; `infected` (a real `record_scan`, EICAR signature) → **409 `virusscan.infected`**,
    the preview still served, the panel's status flipping live each time. Refusals: another order's
    number → **404**, an unknown asset id → **404**, a customer session → **403**. The flag: the
    infected scan wrote `awaiting_payment → awaiting_payment`, actor `system`, and the timeline
    rendered it in Arabic with the order still `awaiting_payment`. All of it walked in `ar` desktop,
    `ar` at 393 px and `en` desktop, `dir` asserted `rtl`/`ltr` per lane.
- **T6 (Phase 7) — storefront: the upload widget and the warning acknowledgement** (2026-09-05).
  The sixth and last of §9's vertical slice, and the only one a customer can see. T2 sniffed the
  file, T3 preflighted it, T4 scanned it and T5 made the line purchasable — and the seeded
  `print-your-design` product still rendered as a price, three SKUs and **no way to buy it**, because
  `ProductDetailView.tsx:47` gated add-to-cart on `product.type === "standard"` and its comment named
  this phase. Frontend only; the admin review of the same report is T7's, the Playwright acceptance
  of this flow is T8's.
  - **The acknowledgement is the task** (§9). `components/upload/PreflightReport.tsx` renders one row
    per finding — chip, the localized sentence with its numbers interpolated, and on a `warn` a
    checkbox — and `ArtworkUpload.tsx` holds the button shut until every warning is ticked. **All six
    findings are shown, not only the warnings** (D11): the server was careful to emit one per check
    with a reason on the ones it could not run, and listing only the warnings would have thrown that
    away at the last step and read as a clean bill of health. The copy came free — D13 had T3 ship
    the `Preflight` bag in both locales precisely so this task would be pure rendering — and
    `test_message_parity` guards it.
  - **Size before file, because §9's check is stated "at the ordered size"** (D12). The select sits
    above the picker, is defaulted so the question is always answerable, and rides on the upload as
    `?variant_id=`. Switching it re-asks `GET /uploads/artwork/{id}?variant_id=` — no re-upload, the
    `assets/dpi-report` precedent the route was built on. Live: the same PNG reports **96.0 DPI at
    210×297** and **48.0 at 420×594**.
  - **Nothing here is authoritative** (Rule 3). The button's gate is a preview of the server's
    answer: `cart._validate_upload_line` recomputes all six findings at cart-add and again inside the
    checkout transaction, and what is recorded is the server's warning set, never this list.
    Confirmed by defeating the gate over HTTP — no ticks → **422 `cart.artwork_warnings_unacknowledged`**,
    one of two ticks → **422**, both → **201**.
  - **No format, extension or cap is named in TypeScript** (Rule 4). `accept`, the "we accept …" line
    and the pre-upload size check all read `GET /meta`'s `upload.accepted_types` / `upload.max_bytes`
    Setting rows, which T2 put there for exactly this; the ordered millimetres come from the
    variant's own `attributes`, the same pair `preflight.ordered_size` reads. The frontend mirror had
    never carried the `upload` block the backend has served since T2 — added here.
  - **Rule 5 throughout**: logical properties only (the eslint rule is the gate), every string from
    the message files, and the report verified in `ar` at 1280 px and at **393 px**, and in `en`.
  - **The customer's own order page now shows the frozen artwork block.** T5 shipped
    `OrderItemOut.artwork` and recorded that the tracking page showed it; no Zod mirror and no UI
    were ever built, and T7 covers the *admin* order. `OrderDetail.tsx` renders it off the snapshot —
    filename, ordered size, all six findings with a ✓ against the acknowledged ones, the timestamp,
    and a line saying the report is the one the order was accepted under. **No download link**, by
    contract: the object is under the non-public `artwork/` prefix (§13.5) and a link the customer
    cannot follow is worse than none — signed URLs are T9/T10's.
  - **Pure parts, tested** (`lib/preflight/findings.ts` + 17 vitest cases, node env, no DOM). What is
    pinned is the four ways the report can lie: the `dpi.ok_vector` branch (a vector file has no DPI
    to quote, and the generic sentence would have printed the literal `{dpi}`), a warning set that is
    exactly the tickable list, a gate that a tick on an unraised code does not open, and
    `variantOrderedSize` answering **null** rather than `NaN` millimetres for the stole variants that
    carry no dimensions. `formatList` was added to `lib/format/numerals` for the fonts finding's
    `{missing}` array — the separator and conjunction are locale conventions, not punctuation a
    component picks (§12).
  - **Two things found by looking at the rendered page**, both fixed here: the MB divisor was decimal,
    so a `upload.max_bytes` of 52 428 800 printed as *"up to 52 MB"* against a shop rule of 50; and
    `Upload.errors` had no `generic`, so `useApiErrorMessage` would have thrown on any code the bag
    does not word rather than showing a message.
  - **Tests.** `frontend/lib/preflight/findings.test.ts` — **17 new**; `make lint` green, `make test`
    **1373** backend + **302** frontend green.
  - **Live walkthrough** (fresh `make scratch-reset`, mutations via `make dev-api-scratch`, per
    CONVENTIONS §3; browser driven through Chromium against `make dev-web`): guest session → A4 →
    upload a 794×1123 RGB PNG → six findings, two `warn` with real numbers, one `not_checked` with
    its reason → **add-to-cart disabled**; one tick → still disabled; both → enabled → added, the
    line reads `upload` / `PRINT-UPLOAD-A4` / 95 000 a unit and names the file → switch to A2 → the
    DPI redraws at **48**, **the ticks clear and the button locks again** → back to A4, re-tick, add
    → checkout **`NB-2026-0001`** (380 000 + 15 000 = 395 000) → the tracking page renders the frozen
    block with both acknowledged codes, the A4 ordered size and the timestamp. Same three steps in
    `ar` desktop, `ar` at 393 px and `en` desktop; `dir` asserted `rtl`/`ltr` per lane.
- **T5 (Phase 7) — the upload order data path: cart line, pricing, frozen snapshot** (2026-09-05).
  T2–T4 built everything about the uploaded *file*: what it is (§13.6 magic bytes), what it says
  (§9's six checks), and whether it is safe (§9's scan). None of it could be **bought**. The
  `print-your-design` product was correctly modelled and still not purchasable, because
  `pricing.py:532` refused any product whose type was not `standard` — a deliberate Phase-2 gate
  (its Q7) that **D3 left standing on purpose**, because lifting it alone would have priced
  artwork-less upload lines. T5 lifts it in the same change that makes an upload line's artwork
  mandatory, owned, scanned and re-validated. Backend only; the storefront widget is T6's and the
  admin review T7's, both named in the plan.
  - **An upload line is a variant line plus an artwork reference** (D3/D10), which is the shape
    `design_id` and `personalization_set_id` already have. `cart_item.uploaded_asset_id` carries a
    real FK with `ON DELETE CASCADE` — a live line whose file is gone is unfulfillable, and SET NULL
    would silently turn a print job into an empty one — under a CHECK holding the artwork to the
    variant side of the existing variant⊕design XOR. `order_item` takes the mirror column with
    **no FK**, like `design_id` beside it: an order is a record of what was bought and outlives
    every row it names. Migration `d4f6a8c1b3e5`, hand-written, all-nullable, no backfill: every
    existing row is a non-upload line, which is exactly what NULL means. Round-tripped
    `downgrade`/`upgrade` against seeded scratch data.
  - **The gate lifted by exactly one membership test** (`pricing.PURCHASABLE_TYPES`,
    `{standard, upload}`). No second pricing mechanism: an upload line resolves its unit price
    through the same `_resolve_unit_base` ladder plus the variant's `price_delta`, so the seeded
    `PRINT-UPLOAD-*` variants price off `PriceTier` rows like everything else (Rule 4). Live on
    scratch: qty 5 → 95 000 each; qty 20 crosses the seeded break to **80 000** each. `configurable`
    is still refused — it is bought as a **design** line, priced by the §4 formula. `QuoteLineOut`
    now reports the product's own type, so an upload line says `"upload"` rather than a literal.
  - **`cart._validate_upload_line` is the Rule-3 gate, and it runs twice** — at cart-add and again
    inside the checkout transaction (§13.1), because between them a file can be found infected and a
    shop can move `upload.warn_dpi`. Nothing is taken from the request but two ids and the
    acknowledgement list; every finding is recomputed from the stored profile against the size
    actually ordered (D12) and the thresholds in force *now*. Six refusals, each with its own code:
    `cart.artwork_required` (an upload variant with no file), `cart.artwork_not_allowed` (a file on a
    product that prints none), `cart.artwork_unavailable` (missing **or another session's** — the
    same generic 404 a foreign design answers, so a cart cannot enumerate other people's uploads),
    `cart.artwork_unreadable` (a §5.7 configurator image passed off as a print file — the mirror of
    `assets.report_for` refusing an artwork record, and the same safe direction),
    `cart.artwork_warnings_unacknowledged`, and `virusscan.infected` (409). Each has a `checkout.`
    twin so the same failure can be worded differently mid-cart and mid-checkout.
  - **A `pending` scan never blocks the customer; `infected` always does** (D14). §9's sentence is
    "before the file is accessible to *staff*", so `virusscan.assert_not_infected` was added beside
    the existing `assert_clean` rather than reusing it — a scan that has not finished must not stand
    between a customer and their own order, but a scanner that has already answered must. The staff
    gate is unchanged and still refuses `pending`.
  - **The acknowledgement is the server's, not the client's** (§9, D10, Rule 3). The request's
    `acknowledged_warnings` decides only whether the line is *accepted*; what is written to
    `uploaded_asset.acknowledged_warnings` is the **warning set the server computed**, with a
    timestamp. Asserted directly: a client that ticks a code the server never raised does not get it
    recorded. It lives on the asset as well as in the order snapshot so a customer who acknowledges,
    leaves and comes back does not lose it — a cart line is rebuilt on every re-price.
  - **`OrderItem.artwork_snapshot` is the freeze** (D10, Rule 3): the file's URL and storage key, the
    §9 preflight record as it stood, the findings recomputed at the ordered size, and the
    acknowledgement with its timestamp. Frozen rather than dereferenced for the reason D10 gives —
    the asset row keeps changing after the order (a re-run preflight, a recalibrated threshold, a
    quarantine), and "what do the warnings say now" is a different question from the one a dispute
    asks. Verified by mutating the asset row after checkout and reading the snapshot back unchanged.
  - **`POST /uploads/artwork` + `GET /uploads/artwork/{id}`** — the route T2 and T3 both named in
    their docstrings and that no later task owned (T6 is frontend-only). A sibling of `/assets`, not
    a branch of it: a different sniffer, a different preflight record, and the **non-public**
    `artwork/` storage prefix, because a customer's finished print file is not something a browser
    fetches by URL and nothing has scanned it when it lands (§13.5). Confirmed live: the stored URL
    returns 404 from the media mount. CSRF-guarded, rate-limited on its own bucket (§13.4 — the
    helper was promoted out of `api/assets` rather than copied), and the scan enqueued after the
    commit. The GET re-answers at a different size, the `dpi-report` precedent: a verdict is a file
    *paired with a size*, so switching A4 → A3 must not require re-uploading.
  - **The §9 staff gate sees the new reference.** `virusscan.order_asset_ids` reads
    `OrderItem.uploaded_asset_id`, so an upload order cannot reach `in_production` or render until
    its file has cleared the scan — the line T4 wrote in anticipation, now connected.
  - **Read surface + wording.** `OrderItemOut.artwork` shows the customer their own file on the
    tracking page — filename, findings, what they accepted and when — read entirely off the frozen
    snapshot, and **without the stored URL**, which is unfetchable until T9/T10's signed URLs.
    Eleven `Cart.errors` keys and a new `Upload.errors` bag in both locales (D13's rule: the backend
    ships the wording it emits). The unsupported-type message deliberately does **not** list the
    accepted formats — that list comes from `/meta`, so copy cannot drift from the row (Rule 4).
  - **And one thing the review caught.** `_validate_variant` was applying the **stock check** to
    upload lines, so a 500-copy order was refused with `cart.insufficient_stock` against a nominal
    999 — a countable-item rule on a made-to-order service. Fixed inside this task rather than
    deferred, because it is the line T5 itself made reachable: `cart.STOCK_EXEMPT_TYPES` exempts
    `upload`, an ordinary product is still counted, and both directions are asserted. See the third
    decision under "Phase 7 decisions … during T5".
  - **Tests.** `tests/test_upload_orders.py` — **38 new**, the whole slice over ASGI: the route
    (magic-byte refusal of a `.pdf`-named text file, the size cap, the one hard block, the scan
    enqueued, no bytes or storage key in the response, another session's 404), pricing (the tier
    ladder, the 20+ break, the variant delta, `configurable` still refused), the gate (all six
    refusals, at add *and* at checkout), D14 (`pending` checks out, `infected` does not), the
    acknowledgement (required, code-specific, recorded as the server's set), and the freeze
    (survives the asset changing; the order item outlives the asset; the cart line does not). Plus
    three in `test_pricing.py` (the §14 non-negotiable file) for the admitted type and its break.
    `make lint` green, `make test` **1373** backend + **285** frontend green.
  - **Live walkthrough** (fresh `make scratch-reset`, mutations via `make dev-api-scratch`, per
    CONVENTIONS §3): guest session → `POST /uploads/artwork?variant_id=1` with a 96-DPI A4 PNG →
    six findings, two `warn` (`preflight.dpi` 96 vs 300 required, `preflight.colour_mode` rgb), one
    `not_checked` with its reason → cart-add without the acknowledgement **422
    `cart.artwork_warnings_unacknowledged`** → with it **201**, `item_type` `upload`, 95 000/unit →
    quantity 20 → **80 000**/unit → tampered `expected_grand_total` **409** with the server's
    breakdown → honest total **201 `NB-2026-0001`** (1 600 000 + 15 000 = 1 615 000) → `POST
    /orders/lookup` shows the frozen artwork block with both acknowledged codes and the A4 ordered
    size → the artwork URL returns **404** from the media mount, and the asset is still `pending`
    (no worker running), which did not block any of it.
- **T4 (Phase 7) — `VirusScanner` interface + ClamAV + the access gate** (2026-09-05).
  SPEC §9's last line — *"run a virus scan (ClamAV) before the file is accessible to staff"* — had
  never been honoured. Since Phase 5 `uploaded_asset.virus_scan_status` had existed and had **only
  ever held `pending`**; three source comments said so. Nothing scanned, and nothing checked. T4 is
  both halves. Backend only; the task names no UI surface, and the admin review of a flagged file is
  T7's by the plan's own breakdown.
  - **The interface first, the daemon second** (`app/services/virusscan.py`), the shape
    `services/payments` and `services/notifications` already set: a `VirusScanner` ABC, two concrete
    implementations, and a config selector. Scanners are web-agnostic and **never raise for a scan
    that could not run** — that is `ScanOutcome.error`, so every caller has one thing to reason
    about. `ScanResult` carries `retryable`, which separates *"the scanner was busy"* from *"there
    is no scanner"*: both leave the asset `pending`, but only the first is worth queueing again.
  - **`ClamdScanner` speaks clamd's INSTREAM protocol on the standard library** — `zINSTREAM\0`,
    `>I`-length-prefixed chunks, a zero terminator, one null-terminated reply. **No new dependency**
    (consistent with D11): a scanner client is not an install-and-maintain obligation worth taking
    on a no-container VPS for a length-prefixed byte stream. `zPING` backs the `/health` probe.
  - **Fail closed is the load-bearing property** (**D15**, answering the plan's Q7). `NullScanner` —
    what a box with no ClamAV configured gets — **does not mark files clean**. It reports a
    non-retryable error, the asset stays `pending`, and the gate refuses `pending`. A production box
    whose `VIRUS_SCAN_ENABLED` was never set therefore serves **nothing** rather than serving
    unscanned bytes with no signal that anything was wrong.
  - **The gate is staff-only, never checkout** (**D14**, answering Q6). A customer checks out on
    `pending`; what is refused is `generate_for_order` and the `in_production` transition — the two
    places today where customer bytes reach the shop floor, both returning **409** with
    `virusscan.pending` / `virusscan.infected`. The `in_production` check runs **before**
    `_apply_transition` and `consume_for_order`, so a refusal decrements no stock and writes no
    audit row claiming production began. **The customer's proof is deliberately outside the gate**:
    `services/proof` renders through `production._item_artefacts`, so gating the shared image
    resolution would block `proof_sent` — a customer-facing step, on the customer's own file, which
    is Q6's rejected answer arriving through the side door.
  - **Quarantine closes a hole rather than expressing a preference** (**D16**, taken during the
    task). Uploads land under `assets/`, which **is** in `PUBLIC_STORAGE_PREFIXES` and **is** mounted
    unauthenticated — the browser fetches it to draw the bitmap (§5.7). Marking a row `infected` and
    leaving the object there would record an infection while the file stayed one anonymous GET away.
    So `record_scan` moves the bytes to `quarantine/{id}` **before** it marks the row, and
    `quarantine` is deliberately absent from that prefix list. The object is kept, not deleted: an
    operator ringing a customer about a rejected file benefits from seeing what was uploaded, and a
    file nothing can reach is not worth destroying evidence over.
  - **Everything in the table is scanned** (**D17**, taken during the task), including §5.7
    configurator images and the background-removed derivative — they are customer bytes served from
    a public prefix and embedded into artefacts staff open, so both halves of "accessible to staff"
    apply to them exactly as to a §9 print file.
  - **`_images_in` now delegates to `virusscan.asset_ids_in`.** One parser, because the render and
    the gate must agree *exactly* on which assets an order references — a gate checking a different
    set from the one about to be embedded is not a gate. `order_asset_ids` reads the master canvas
    **and every frozen §7 unit canvas**; reading only the master would let sixty graduates' worth of
    unscanned artwork through, which is Phase-6's orphan-weeding-guide shape of miss from a new
    direction. It reads tolerantly: a snapshot too malformed to walk is the renderer's subject, and
    answering "unscanned" for it would be the wrong error at the wrong layer.
  - **The enqueue is in the route, not the service** (`api/assets.py`, after `db.commit()`): the job
    opens its own session and cannot see an uncommitted row, the same reason `admin/production`
    places the render job from the router. T5's artwork upload inherits the one-liner.
  - **`/health` gained a `virus_scan` probe**, non-critical (an unreachable clamd degrades the shop
    without stopping it serving), **omitted entirely when `VIRUS_SCAN_ENABLED` is false** — a
    scanner this deployment does not run is not a dependency it has, and reporting it "up" would say
    the opposite of what is true.
  - **Tests: a fake clamd, not a mock.** There is no ClamAV on the build machine, so
    `tests/test_virusscan.py` runs a real `AF_UNIX` server in a thread speaking the actual wire
    format — the length prefixes, the null-terminated reply, the EICAR `FOUND` line. It asserts the
    daemon received the payload **byte-identical across chunk boundaries**, because a scanner
    inspecting a prefix of the file and reporting the rest clean by omission is a pass that means
    nothing. Also pinned: an unrecognised reply is an `error` and **never** a clean, and
    `NullScanner` refuses to vouch for EICAR.
  - **One operational edge named rather than discovered later.** clamd's `StreamMaxLength` defaults
    to **25 MB** against §9's **50 MB** upload cap, so a large legitimate print file returns
    `INSTREAM size limit exceeded` unless the deployment raises it. Reported as its own
    **non-retryable** reason so it reads as the configuration problem it is instead of retrying
    forever; `deploy/clamav.md` sets 64M.
  - **The cost, stated rather than softened:** with no scanner, no order carrying a customer image
    can reach production. That is the direct price of fail-closed, it is felt on every dev machine
    without `clamav-daemon`, and the escape is one apt install plus one flag —
    `.env.example`, `SETUP.md` and `deploy/clamav.md` all say so. The test suite is unaffected.
  - **Verified live on `nibras_scratch`** (2026-09-05, scratch API per CONVENTIONS §3): upload →
    `pending` + the job on the queue; both staff routes **409** with `virusscan.pending`; the asset
    flipped to `clean` and both **200**; the real `scan_asset_job` against a stub clamd answering
    `FOUND` moved the object out of `assets/` to `quarantine/` and both URLs answer **404**; the
    gate then refused with `virusscan.infected`. `/health` shows no `virus_scan` key disabled, and
    `{"status": "up", "critical": false}` against a reachable socket.
  - `make lint` green, `make test` **1333** backend + **285** frontend green.
- **T3 (Phase 7) — `PreflightService`: the §9 checks and the raster preview** (2026-09-05).
  The first code in the platform that reads *inside* a customer's print file. T2 decided what the
  bytes are and whether the shop takes them; neither opened the document. This answers §9's six
  questions about it. Backend only; the task names no UI surface, and its customer-facing wording
  shipped with it (D13) so T6 is pure rendering.
  - **Three layers, deliberately separable** (`app/services/preflight.py`). `read_profile(data,
    sniffed)` → an `ArtworkProfile`: what the file **is**, with no thresholds and no verdicts in it.
    `run_checks(profile, ordered_size, warn_dpi, expected_pages)` → `PreflightFinding(code,
    severity, detail)` records: pure, synchronous, no database and no bytes, so every §9 rule is
    testable against a hand-built profile and every reader is testable without a threshold.
    `preflight_artwork` stores the preview and returns the JSONB.
  - **§9's posture is expressed as a type, not as a comment.** *"Warnings, not hard blocks, except
    for corrupt or unreadable files."* So the severity vocabulary is `ok` / `warn` / `not_checked`
    and **there is no `block` member at all** — `run_checks` has no way to refuse anything. The one
    refusal in the module is `CorruptArtwork` (`preflight.corrupt`), raised by the readers. Asserted
    as a property over the whole fixture matrix, not as one happy case: a future check that decides
    to refuse something fails `test_nothing_but_a_corrupt_file_can_block`.
  - **The verdict is not settled at upload, because it cannot be.** "Effective DPI **at the ordered
    size**" is a function of the size ordered, exactly as §5.7's rule is a function of the size an
    image is *placed* at. So this follows `services/assets.build_preflight` / `report_for` one for
    one: the profile is stored, and `findings_for` recomputes against whatever variant the customer
    actually chose. Measured on scratch: the same A4 file is **91.9 DPI** ordered at A4 and
    **46.0 DPI** ordered at A2, `page_scale` 2.0. A customer who uploads for A4 and switches to A2
    gets the A2 answer, because the answer was never frozen to the upload.
  - **Silence is not a clean bill of health (Q5).** Every result carries **exactly one finding per
    code in `ALL_CHECKS` — six, always, for every format**, and a `not_checked` always names its
    reason. Both are asserted per-format. A warning list that quietly omits what it could not
    inspect reads as "we looked and it was fine", which is the failure Q5 names.
  - **The PDF DPI reader is the one piece of real machinery.** An image XObject records its pixel
    count but not the size it is drawn at — that lives only in the transformation matrix in force
    when `Do` executes. `pypdf.generic.ContentStream` is walked tracking the CTM through `q`/`Q`/
    `cm`, and the current matrix's column magnitudes *are* the drawn extents, which makes it
    rotation-proof. The same walk collects the colour operators (`rg`/`k`/`g`), which is what makes
    the colour check work on a **vector** PDF: a file with no images has no `/ColorSpace` resources
    and declares its inks nowhere else.
  - **Bleed needed its own box lookup.** `page.trimbox` falls back to the MediaBox when the key is
    absent — right for rendering, wrong here, where the whole question is whether the key was
    written at all. `_inherited` walks the page then the `/Pages` tree for the raw key, with a hop
    cap so a malformed cyclic `/Parent` cannot hang a request.
  - **An O(1) truncation check, because the header reader cannot see one.** Pillow reads a PNG's
    IHDR and stops (deliberately — `assets.intrinsic_size` refuses to decode, since a few megabytes
    of PNG can declare a gigapixel canvas and §9 accepts 50 MB), so an upload cut off mid-transfer
    reports its declared dimensions perfectly and looks healthy. Found by
    `test_a_corrupt_file_is_the_only_refusal`. Closed by checking the terminator (`IEND…` / `FFD9`).
    **TIFF has none** and is the stated exception — pinned by its own test so the docstring and the
    code cannot drift apart.
  - **A dead branch found and removed rather than kept.** `_profile_svg` originally treated
    `@font-face` inside a `<style>` as an embedded face. It is unreachable: `svgclipart.ACTIVE_TAGS`
    lists `style` (CSS can fetch and animate), so T2's D9 gate refuses any SVG carrying one. Live
    text in an SVG that reaches preflight is therefore **always** a missing font, and that is now
    what the code says. Pinned from the T2 side too, so removing `style` from `ACTIVE_TAGS` fails
    this file rather than silently leaving the font reader a case it does not handle.
  - **Font names are cleaned where they are produced.** `/ABCDEF+Cairo-Bold` → `Cairo-Bold`. The
    string goes straight into the customer's Arabic warning, and the alternative is every surface
    that renders a finding re-deriving the same tidy-up and one of them getting it wrong.
  - **Rule 4 throughout.** `upload.warn_dpi` (300), `upload.expected_pages` (1),
    `upload.thumbnail_max_px` (1024) are seeded rows whose fallbacks equal the seed, so a fresh
    database and one whose rows were deleted behave identically; a malformed row falls back rather
    than raising. The **ordered size** is variant data (D12), read by `preflight.ordered_size` —
    `test_seeded_upload_variants_carry_their_printed_size` is what stands between that and the
    `if sku == "PRINT-UPLOAD-A4"` the rule forbids.
  - **§13.3 / §13.5 on the preview.** Stored through the `StorageBackend`, URL and key persisted,
    never base64 (asserted). It lands under **`artwork/`, which is deliberately absent from
    `PUBLIC_STORAGE_PREFIXES`** — a preview of a customer's print file is that customer's artwork at
    lower resolution, and it reaches a browser through T7's admin route, never as a public object.
    The omission is now documented in `core/storage.py` beside `production`'s, so T9/T10 do not have
    to guess it was deliberate.
  - **`preflight_result` JSONB is reused, as the plan asked us to confirm — no schema change, no
    migration.** It is now a discriminated record: `kind: "image_dpi"` (§5.7, `assets`) and
    `kind: "artwork"` (§9, here). The two are read by two different functions and never by each
    other; `assets.report_for` raises `UnreadableAsset` on an artwork record and `findings_for`
    raises `CorruptArtwork` on an image one. Both fail closed, which is the safe direction: a §9
    print file is not a thing to place on a stole, and an asset whose preflight cannot be read must
    never be reported as clean.
  - **Q5 answered by probing the venv, not by assumption.** PDF: all six. Raster: DPI, colour,
    transparency, page count (`not_checked` for bleed). SVG: colour, fonts, transparency, pages
    (DPI `not_checked` only when it embeds an `<image>` — "vector, therefore fine" would be the
    exact false clean bill Q5 forbids). EPS: colour, fonts, pages from the DSC header, with DPI,
    bleed and transparency `not_checked` because reading the PostScript body needs Ghostscript.
  - **Verified live on `nibras_scratch`** (`make scratch-reset`, no HTTP mutation — the upload route
    is T5's). A real A4 PDF with a 92-DPI RGB image, Helvetica and no bleed produced four warnings
    and two passes, each naming its numbers; the same file at A2 dropped to 46 DPI; truncated to 200
    bytes it raised `preflight.corrupt`. Full findings in the task report.
  - `make lint` green. `make test` **1312** backend (+108 over T2's 1204) + **285** frontend green.
- **T2 (Phase 7) — Artwork type sniffing + the accepted-type and size configuration** (2026-09-05).
  The identification layer §9's whole vertical slice stands on — T3's preflight, T4's scan gate,
  T5's order line and T6's widget all dispatch on what this decides. Backend only; the task names no
  UI surface.
  - **`core/artworktype.sniff_artwork` — what the bytes are.** The third sniffer in the family
    (`core/imagetype` for configurator photos, `core/fonttype` for admin font binaries) and the
    first whose input is a customer's *print file*. Returns `SniffedArtwork(format, content_type,
    extension, label)` or `None`; predicates in a `_CHECKS` tuple modelled on `imagetype._CHECKS`,
    binary-first with the one text parse (SVG) asked last and only about bytes nothing else claimed.
    **PNG and JPEG delegate to `imagetype.sniff_image`** rather than re-declaring their magic bytes;
    its WebP and GIF results fall through to `None`, since §9 names neither.
  - **AI is PDF, and the filename is read exactly once (D8).** A modern `.ai` *is* a PDF with a
    private Illustrator block, so the PDF predicate matches it and every T3 check will work on it
    unchanged. The `.ai` extension sets `label` — display only, so the operator knows what they are
    opening — and **only on bytes that already sniffed as PDF**. It never sets the format, the
    content type or the stored extension. Pinned from both directions: a PNG renamed `.ai` is PNG
    labelled `png`, a PNG renamed `.eps` is PNG, a ZIP renamed `.pdf` is refused (§13.6).
  - **The SVG gate is narrower than clip art's, deliberately (D9).** The plan's note said to
    sanitise uploads "the way `core/svgclipart.py` already sanitises clip art"; held against what
    `sanitise_clip_art` actually does, that would have been wrong. It rejects live `<text>`,
    gradients and `<image>` outright — correct for a mark a cutter must cut, and a refusal of most
    real print files, against §9's stated posture that unconventional files still print. So
    `artworktype` refuses only what can **execute, animate or fetch**: DOCTYPE/ENTITY declarations,
    `ACTIVE_TAGS`, `on*` attributes, `javascript:` URIs, and any `href`/`xlink:href` that is not a
    `data:` URI or a `#fragment`. Text, gradients, filters and embedded rasters pass. **The threat
    model has one copy**: `ACTIVE_TAGS` / `ENTITY_DECL` / `JAVASCRIPT_URI` / `HREF_ATTRS` /
    `local_tag` were made public in `core/svgclipart.py` and are imported here, while that module's
    *manufacturing* constraints (`_DRAWABLE_TAGS`, `_CONTAINER_TAGS`, `_REFERENCE_TAGS`) stay
    private to it.
  - **Two refusals, two codes.** An unaccepted format returns `None` → `artwork.unsupported_type`;
    a dangerous SVG **raises** `UnsafeArtwork` → `artwork.unsafe_svg` (the `ClipArtRejected` shape,
    with a machine `reason`). §13.1 wants a specific error, and "we don't take PSDs" and "this file
    tried to run script in your admin panel" need different things said to the customer. Asserted
    both ways round: a non-SVG XML document carrying `<script>` is an *unknown format*, not an
    unsafe SVG.
  - **Entity declarations are refused without parsing.** The stdlib parser *expands* internal
    entities, so handing it a billion-laughs document is the attack rather than the detection.
    Identity on that path is settled by `_first_element_name`, a regex for the first element
    start-tag, used only on a document already destined to be refused.
  - **Rule 4 — the trap the plan named.** §9's format list and cap are `Setting` rows
    (`upload.accepted_types` as JSON, `upload.max_bytes`), read by `services/artwork` and published
    by `GET /meta` so the T6 widget builds its `accept` attribute and size check from the response.
    Verified live: `grep` for `application/pdf|postscript|image/tiff|"eps"` across
    `frontend/**/*.ts{,x}` returns **nothing**. `services/artwork.accept_artwork` is the **single**
    decision point T5 will call — without it the row would be decorative, displayed in one place and
    enforced from another, which is the same drift wearing a database row.
  - **Six format codes for §9's seven names**, because AI is not independently switchable —
    removing `pdf` removes both. The seed row's own description says so, so the six do not read as
    a missing format.
  - **The fallback direction is a decision, not an accident.** A missing, empty or unparseable
    `upload.accepted_types` falls back to **all six**, and an unknown name in the row is ignored
    rather than raising: the row is shop-editable, and a typo must narrow the list, never take the
    upload product offline. `upload.max_bytes` falls back the same way to
    `settings.upload_max_bytes` (§9's stated 50 MB) — the Setting-first/`core.config`-fallback shape
    `resolve_currency` already uses for the currency scale. Both directions are parameterised tests.
  - **BigTIFF is deliberately not accepted** (version 43, `II+\0` / `MM\0+`). Nothing in the stack
    can read it, so T3 could not preflight it and the customer would get an accepted file nobody can
    check. Classic TIFF, both byte orders, is.
  - **What T2 does not do.** No model change (D10 answers where the artwork attaches; **T5 builds
    it**), no upload route, and therefore no customer wording for the two `artwork.*` codes — no
    route can raise them yet, and **T6 owns their message keys** with the widget that first shows
    them.
  - **Verified.** `make lint` green; `make test` green at **1204** backend (up from 1154) + **285**
    frontend. Live on `nibras_scratch` (read-only over HTTP, so no walkthrough data was written):
    `GET /meta` returns the six formats with `pdf` carrying `["pdf","ai"]` and `max_bytes`
    52428800; editing the two rows directly then re-reading `/meta` narrowed the list to
    `["pdf","png"]` and moved the cap to 60000000 with **no restart and no deploy** — Rule 4
    demonstrated rather than asserted. Scratch reset afterwards.
- **T1 (Phase 7) — The cross-axis overshoot and the silent unit loss** (2026-09-04). The phase's
  **launch blocker**, both halves in one session as the plan required. Six of the sixty stoles in the
  §15 acceptance order had no cut file and nothing anywhere said so; they do now, and they no longer
  need to.
  - **The root cause, measured rather than inferred.** The editor reserved a text object's cross axis
    as `max(fabricHeight, ascent + descent)` measured **down from the object's `left`/`top` pivot** —
    local y in `[0, ascent+descent]`. The renderer puts the first baseline at `fontSize × 1.13` and
    inks from `baseline − ascent` to `baseline + descent`. **The same height, offset by
    `fontSize × 1.13 − ascent`.** For the four seeded faces at 50 mm:

    | face | hhea asc / desc (mm) | editor band | renderer band | offset |
    |---|---|---|---|---|
    | **Amiri** | 56.20 / 31.70 | [0, 87.90] | **[0.30, 88.20]** | **+0.30** |
    | Cairo | 65.15 / 28.55 | [0, 93.70] | [−8.65, 85.05] | −8.65 |
    | Tajawal | 32.15 / 17.85 | [0, 50.00] | [24.35, 74.35] | +24.35 |
    | Roboto | 46.39 / 12.21 | [0, 58.59] | [10.11, 68.71] | +10.11 |

    A side print is turned 90°, so that offset **is canvas x**. Amiri's +0.30 mm is the "tenth of a
    millimetre" recorded at T12/T16. Reproduced through the server's own `measure_design` on the
    seeded STANDARD stole (LEFT panel x = [0, 250]) at the editor's placement:

    | | old placement `left = 87.9` | fixed placement `left = 88.2` |
    |---|---|---|
    | «إبراهيم الشريف» | x = **[−0.204, 67.100]**, panel **NONE** | x = [0.096, 67.400], panel LEFT |
    | the ten `NAME_POOL` names | **1 of 10 off-panel** | **0 of 10** |
    | the sixty-row acceptance roster | **6 of 60 refused/lost** | **0 of 60** |

    It is not a rounding error to be padded away — it is a different quantity, and for Cairo it is
    **negative**, ink *above* the pivot, which the old model got wrong in the other direction too.
  - **Half B — the placement.** New shared twin `core/textfit.cross_axis_band` ⇄
    `lib/canvas/text-fit.crossAxisBand`, with `FABRIC_FONT_SIZE_MULT` / `FABRIC_DEFAULT_LINE_HEIGHT`
    moved into `core/textfit` (the renderer re-exports them, so no importer changed) and the formula
    itself pinned by `test_textfit.py` reading the TypeScript source — the discipline `test_curve.py`
    keeps for `MAX_CURVATURE`. In `StoleCanvas`, `textHeight` became `inkBand`, `boxOf` turns that
    band about the pivot through the existing `rotatedBoundsAbout`, `addText` centres by the
    **rotated ink box** instead of `getScaledWidth()` (which is the *unrotated* width and describes
    nothing about where a side print sits), and the auto-fit cap charges the band. All of it in the
    imperative controller at creation time (Rule 6); no React effect writes coordinates.
    **Nothing is migrated** (D4): re-opening a stale design re-clamps it and saving re-places it,
    which is exactly what `design.stale_placement` tells the customer to do, so
    `STALE_PLACEMENT_TOLERANCE_MM` keeps its job and its test (criterion (e)).
  - **Half A — the loss, made impossible to miss.** Three locks, because the unit was lost three
    times over:
    1. **The row verdict gained the other axis.** `personalization_rows._placement_issue` asks
       whether the *substituted* ink still lands on a panel, with the same `panels.panel_of` the
       validator uses — new code **`personalization.row_off_panel`**, severity `error`, carrying
       `off_panel_mm`. Because it is an error, `materialise_units` already refuses it: the refusal its
       own docstring has promised since T7 and could not make, since the only thing it could refuse on
       was the *run-length* verdict.
    2. **The renderer refuses to drop geometry.** `production._refuse_orphan_geometry` raises
       `RenderFailed` when any path or image lands on no panel — the case `subset_by_panel` silently
       dropped and its docstring wrongly claimed could not happen. Verified: the sixty-unit test at
       the old placement now **fails loudly** instead of writing 54 cut files.
    3. **No cut file, no weeding guide.** The orphan guide is what made the loss invisible — the ZIP
       had a folder and a PDF for every graduate, so it looked complete. A genuinely ink-free
       (plain-garment) order still gets its §6 proof and job sheet.
  - **A third silent-loss path, found by the fix and closed with it.** Guarding the weeding guide
    turned a unit that inks nothing from an orphan PDF into *no artefacts at all* — sixty arriving
    fifty-nine strong, from the other direction. A name that is not empty but draws no glyphs (a lone
    RLM, a zero-width joiner pasted out of a spreadsheet) now earns **`personalization.row_no_ink`**
    at the table, and `_class_order_artefacts` raises `RenderFailed` naming the unit if one ever
    reaches the renderer.
  - **Cost, kept.** The two new codes are decided from `render/scene.text_ink_bound` — a cheap
    over-estimate built on `shaping.bounding_extent` (harfbuzz glyph extents, no outlines) that
    **shares the renderer's own `_lines_of` / `_align_offset` / `_placement`**, so there is no second
    layout implementation. It is used only as a filter: *inside a panel* proves the ink is, *outside*
    proves nothing and is re-asked of `measure_design`. **No graduate is ever refused on the
    estimate** — a false refusal at a quarter of a millimetre would be this same defect aimed at the
    customer. Measured: a correctly placed sixty-row table costs **21 ms** (the module's stated
    budget) against ~350 ms of scene builds; a table about to be refused pays the full price, which
    is the right way round.
  - **`bounding_extent` is a bound, not an equality, and that is measured.** It matches `text_extent`
    to the last bit on Cairo, Tajawal and Roboto, which store tight glyph boxes; **Amiri stores
    control boxes and is up to 1.2 mm wider at 50 mm** — the very face the class flow is drawn in, so
    the containment discipline above is not theoretical. Pinned both ways in `test_shaping.py`.
    `text_ink_bound` also outsets by `_EMIT_ROUNDING_MM = 0.002`, because `_fmt` emits with `%g` and
    `path_bounds` measures the *emitted* string: across 1920 placements the largest such drift was
    0.0008 mm, and without the allowance a design flush to a panel edge could bound inside while its
    path bounds outside.
  - **`panels.overshoot_mm` promoted** out of `design_validation`, where it was private. Two callers
    now need "by how much", for different reasons: D4's stale/dragged discriminator, and the
    millimetres the class table shows a representative.
  - **Verified.** `make lint` green; `make test` green at **1154** backend (up from 1074) + **285**
    frontend (up from 280) across 19 files; `make test-e2e` green at **6 desktop + 2 mobile**, with
    `class-order.spec.ts` passing on its **unchanged** `NAME_POOL` (criterion (d)). Live on
    `nibras_scratch` over `make dev-api-scratch`: a side-panel text object at `left = 87.9` is refused
    `design.stale_placement` and at `left = 88.2` saves (criterion (c)); a roster row whose ink leaves
    the yoke is flagged `personalization.row_off_panel` at **9.98 mm** in the table and refused at
    checkout as `{"code": "personalization.row_off_panel", "row": 2, "field": "name"}` (criterion
    (b)). Criterion (a) is now a permanent test rather than a walkthrough —
    `test_sixty_side_panel_graduates_yield_sixty_cut_files_and_sixty_guides` asserts **60 cut files
    and 60 guides, one of each per unit index**, and fails loudly at the pre-fix placement.
  - **The e2e fixture's workaround is gone, and inverted into a guard.** `class-master.ts` typed a
    deliberately alef-free sample with a comment explaining the bug; it now types **«إبراهيم»**, so a
    regression in `crossAxisBand` breaks the class flow in a browser rather than hiding.
  - **`test_message_parity.py` now covers `personalization.row_*`** against `Personalization.rowIssues`,
    the forcing function it already applies to `design.*` and `ProductionFileKind`. T1 added two codes
    at once, which is the moment to make the file say so rather than trust whoever adds the third.
  - **Test fixtures that were quietly invalid.** `test_personalization_rows._field` placed its master
    at `left = 60` with Cairo at 40 mm, whose band reaches 68.0 mm across — a master whose substituted
    names land off the platen. Moved to 70 (and its RIGHT-panel twin 310 → 320). Nothing measured that
    axis before, which is why it sat there.
- **T16 (Phase 6) — Phase-6 verification + docs + BUILD_STATE** (2026-09-04). The closing task:
  the §15 acceptance run live at sixty units, the acceptance made repeatable in the T11 harness, the
  one defect earlier tasks assigned here, and the docs brought through the phase.
  - **The §15 Phase-6 acceptance, clause by clause.** Run on `nibras_scratch` (`make scratch-reset`,
    `make dev-api-scratch` + `make dev-worker-scratch`), the browser half in a headless Chromium at
    1280 px and the shop half over the API as staff.

    | §15 clause | State | Evidence |
    |---|---|---|
    | a class representative **uploads 60 names** | **PASS** | `PUT /personalization-sets/{id}/rows` returns `row_count: 60`; the table shows the server's count, not its own |
    | **sees warnings for three that overflow the field** | **PASS** | exactly 3 rows flagged, each carrying `personalization.row_text_shrunk`, on the 3 rows the long names went into — measured at 1215.6 / 1216.5 / 1318.8 mm against 960.0 mm of run |
    | **corrects them** | **PASS** | re-saving the three shortened names returns `flagged_count: 0` |
    | **checks out as one order** | **PASS** | one cart line, quantity 60, no stepper (Q5); `NB-2026-0003`, one order number for sixty stoles |
    | the production ZIP contains **60 correctly named subfolders plus a master index** | **PASS as written; see the defect below** | the archive re-opened with `zipfile`: 117 members, 60 `{index}_{name}` folders in Arabic, order-level `master_index.pdf` + `proof_left.pdf` + `job_sheet_left.pdf`, no empty member, `testzip()` clean |

    The last clause passes as written and **six of the sixty units are nevertheless
    unmanufacturable** — 54 `vinyl_cut` files, not 60. That is the pre-existing alef overshoot, it
    is a launch blocker for the class flow, and it is written up in full under "Known gaps /
    deferred" with the measurements. T16 was asked to confirm that gap "does not affect the §15
    acceptance"; **it does, and the confirmation is withdrawn.**
  - **The defect T13 assigned here is fixed, and fixing it is what made the acceptance
    manufacturable at all.** A derived canvas used to keep the master's placeholder-hugging box, so
    the renderer wrapped every longer name at it. Measured before and after, through
    `design_metrics` on the frozen units: **before**, «سارة المبروك» inked to x = −110.6 mm and
    «محمد بن إبراهيم الورفلي» to x = −326.4 mm — off the platen, on no panel, no cut file. **After**,
    54 of 60 land on the panel and the remaining six fail for the unrelated 0.104 mm reason. The
    order used to be almost entirely unfulfillable and nothing said so.
  - **Two things the fix turned up that its one-line description did not predict** — the room had to
    be bounded by the box's anchor as well as by the ink (a wrapped placeholder overstated it, and a
    name shrunk to fill the overstatement measured 1630.9 mm down a 1600 mm strip), and hugging to
    the run's advance is not sufficient because the renderer's wrap measures *prefixes* and a shaped
    Arabic advance is not monotonic in prefix length. Both are written up under the resolved T13
    entry. `render/scene.single_line_width_mm` is new and exported for the second.
  - **The acceptance is now repeatable** — `e2e/class-order.spec.ts`, the mistake T15 recorded,
    closed. It carries the millimetres its three overflowing names were measured at and the margin
    that makes them robust, and it deliberately does **not** work around the alef gap, so the
    six-unit loss reproduces on demand. It stops at the order: generating production files needs the
    §8 proof approved, and the proof token is not exposed on any admin response by design, so a
    browser cannot reach it. That clause is covered by `tests/test_admin_production_api.py` and by
    the live run.
  - **Found while running the gates, and fixed:** a failed `make test-e2e` used to turn `make lint`
    red. Playwright writes `playwright-report/` and `test-results/` into the working tree; they are
    gitignored, but eslint and prettier walk the tree rather than the index, so a failing browser run
    left hundreds of `no-undef` errors in a vendored minified CodeMirror and no way back but deleting
    a directory. Both are now ignored by `eslint.config.mjs` and by a new `frontend/.prettierignore`.
  - **Docs:** `docs/ARCHITECTURE.md` gains a Phase-6 section (the set as the second kind of cart
    line; why substitution is server-side; how room is measured and why it now also sizes the box;
    the nested artefact layout) and its "Not yet built" is corrected. `docs/CONVENTIONS.md` gains
    **§9 "Bulk personalisation (Phase 6) — realised patterns"**, with the old §9/§10 renumbered to
    §10/§11. `.env.example` was checked key by key against `core/config.py` — **41 settings, 41
    keys, zero drift in either direction**, so it is recorded rather than edited. `SETUP.md`'s
    Playwright prerequisites were verified as written at T11 and needed no change.
  - **Gates:** `make lint` green (ruff + `ruff format --check` + eslint + `tsc --noEmit`),
    `make test` **1071** backend + **280** frontend green, `make test-e2e` green at **6 desktop +
    2 mobile**, `make build` green and inside the §14 bundle budget.
- **T15 (Phase 6) — Admin: the §11 personalisation table and per-unit production files**
  (2026-09-04). §11 lists what an order detail carries — *"customer info, rendered proof, itemised
  price breakdown, **personalisation table**, one-click production file generation and ZIP
  download"* — and the personalisation table had never existed. T8 taught the renderer to emit one
  artefact set per graduate under `{index}_{name}` and closed with *"the §11 per-unit admin surface
  is T15"*; until now the staff side did not know that had happened. A sixty-name class order showed
  as one line reading "× 60", and its production panel was a flat list of 123 rows where "Vinyl cut
  file" appeared sixty times with nothing saying which graduate each belonged to.
  - **The folder is the column that makes it a table.** A staff member reads this with the ZIP open
    on the press-floor machine, matching a directory to a garment — so each row carries the exact
    `{index}_{name}` the archive files that graduate under, not just their name. The customer's
    §13.7 tracking view keeps the names without it, because they have no archive to match. The
    columns themselves are the snapshot's own `fields` list (Rule 4): a master carrying a department
    or a year grows a column with no code change, and `PersonalizationTable.tsx` names no field.
  - **One home for the folder rule, because there are now two surfaces that must agree.** The
    primary-field rule lived inside `production._frozen_units` and the `{index}_{name}` composition
    inside `api/admin/production._member_name`; the table would have been a third copy. They are now
    `production.folder_label` / `folder_width` / `unit_folder`, called by the renderer, the ZIP's
    member paths and the admin detail alike. Asserted rather than assumed: a test opens the archive
    and compares its member folders to the listing's `unit_folder` values as sets.
  - **The table is derived, not read off `ProductionFile`.** It has to name a graduate's folder
    **before** anything is generated — which is exactly when the shop checks the roster — and must
    still say the same thing after a regeneration. So it is composed from the frozen snapshot each
    time, which is also what keeps it correct for an order whose files were never made.
  - **Rule 3, asserted the way T8 asserted it for the renderer.** `_admin_item` builds on
    `services/orders._item_detail`, so there is still exactly **one** reader of
    `design_json["personalization"]` and the staff table can never describe a different roster than
    the customer's tracking page. A test creates a live `PersonalizationSet` with every graduate
    renamed to `VANDAL` and asserts the response is unchanged.
  - **`ProductionFileOut` gains `unit_index` / `unit_folder`.** The folder is composed
    **server-side** against the order-wide padding width, so the panel's group heading and the
    downloaded archive cannot disagree; the client does no composition. §13.5 is untouched — a
    folder is the archive's layout, not a storage address, and the bytes still come from the by-id
    route behind the role check. Both null on the order-level documents (proof, job sheet, master
    index — Q15) and on every artefact of an ordinary single-garment order, which then renders
    exactly as it did before, one group with no heading.
  - **Found and fixed: `master_index` had no label in either message file.** T8 added the kind; the
    frontend's `PRODUCTION_FILE_KINDS` and both `AdminOrders.production.kind` bags stayed as they
    were, so §7's master index reached staff as the raw machine string and sorted last by accident.
    `tests/test_message_parity.py` — which already guards the `design.*` codes — now guards this
    enum the same way, in both directions and across both locales: a new artefact kind fails the
    suite until it can be named in Arabic and English.
  - **Tests:** **+7** in `tests/test_admin_orders.py`, **+4** in `tests/test_admin_production_api.py`,
    **+5** in `tests/test_message_parity.py`. `make lint` green (ruff + eslint + `tsc --noEmit`);
    `make test` **1051** backend (up from 1036) + **273** frontend green; `make build` green and
    inside the §14 bundle budget (`/configure` first load 167 kB / 180 kB).
  - **And run live on `nibras_scratch`** (`make scratch-reset`, `make dev-api-scratch` +
    `make dev-worker-scratch`), on a twelve-name vinyl class order carrying the three cases the
    folder rule has to survive. The **admin detail over HTTP**: twelve rows, `01_سارة_الطرابلسي` …
    `12_ياسين_المصراتي`, `04` where a name was nothing but a right-to-left mark, `07_etcpasswd`
    where a name was `../../etc/passwd` — with the full unsanitised value still in the name column —
    and `02_أحمد_المصراتي` / `09_أحمد_المصراتي` where two graduates share a name. Then generation
    through the real queue and worker: **26 artefacts in 13 groups**, the listing's folders equal to
    the ZIP's 26 member folders as a set, the three documents carrying no unit. The queue filter
    re-checked with the class order in it — `print_method=vinyl` returns **one** row, not sixty.
    Finally the **UI itself**, in a headless Chromium against the production build: the table, the
    grouped panel, the master index labelled «الفهرس الرئيسي» rather than `master_index`, `dir=rtl`,
    and at a **393 × 727** viewport the wide table scrolling inside its own box with the page's own
    horizontal overflow measured at **0**.
- **T14 (Phase 6) — The class link page + cart / checkout / group-status display** (2026-09-03).
  §7's two *supporting features* — *"a shareable design link … classmates enter their own names into
  a form and the entries collect into the set automatically"* and *"a group order status page, a
  public tracking page keyed by order number and phone"* — get their surfaces, and §7 item 5's cart
  line gets the only route into it. Everything the server needed had existed since T7/T9; **nothing
  called any of it.** A representative could mark a master, fill a table and read every verdict, and
  then had no link to send anyone and no button that put the class in a cart. One backend change
  (the tracked order's unit list); the rest is frontend.
  - **A route group, so the class link has no shop chrome.** `SiteHeader` was rendered in
    `app/[locale]/layout.tsx`, which put the storefront's navigation on every page under the locale,
    and a nested layout cannot *remove* a parent's chrome. So every existing route moved into
    `app/[locale]/(shop)/`, the header moved to `(shop)/layout.tsx`, and the class link sits directly
    under the locale layout. **URLs are unchanged** — a route group is not a path segment — and the
    build measures the difference: `/[locale]/class/[token]` first-loads **152 kB** against the shop
    routes' 161 kB, which is the header counted as its own absence. `not-found.tsx` became two files
    over one shared `components/NotFoundView`, because a not-found renders inside the layouts *above*
    it and the two groups now have different ones. `proof/[token]` deliberately stays in `(shop)`:
    changing its chrome is not this task's to change, and Phase 5 shipped it that way.
  - **The classmate's page is a form, and what is missing from it is the design.** No session, no
    login, no cart, no roster. The public payloads carry no row list, no row count, no set id and no
    master `canvas_json` (Q11/Q12), so there is nothing on the page to filter — and the browser spec
    asserts that against `page.content()` rather than against a component: **no other graduate's name
    appears anywhere in the bytes**, before or after submitting. "No session" is asserted by
    comparison rather than by name: the storefront session is an **httpOnly** cookie (§13.7), the
    representative's jar has one and the classmate's has none.
  - **"That person's own preview" is the stole's thumbnail plus their stored values plus the
    server's fitted-size verdict — not a drawn canvas**, and that is a decision, recorded under
    "Phase 6 decisions". T13's `RowPreview` substitutes into the master's own `canvas_json`, which it
    reads through the **owner-scoped** `/designs/{id}`; handing that to whoever holds a forwarded
    link is precisely the capability Q11 kept the two tokens apart to prevent. What a classmate needs
    from a preview — *"this will be pressed smaller than the design drew it"* — is the verdict, and
    it is rendered by the same `RowVerdicts` the representative's table uses.
  - **One shot (Q13):** a successful submission *replaces* the form rather than resetting it. A
    second empty form invites someone to fix a typo by adding a second stole to their class's order.
  - **The cart line has no stepper (Q5)** — `Cart.names` reads "60 names" where the quantity input
    is on every other line. The server has refused `PUT /cart/items/{id}` on a personalised line with
    `cart.quantity_derived` since T7, and `Cart.errors` had no message for that code, so the refusal
    reached the customer as *"Something went wrong."* Checkout's three `personalization.row_*`
    blocking refusals were in the same state (§13.1) and now have wording in both locales.
  - **The group order status page is §13.8's existing one, with the roster on it.**
    `OrderItemOut.personalization` carries `fields`, `unit_count` and one `{unit_index,
    field_values}` per graduate, read out of `design_json['personalization']` — **the frozen
    snapshot, never the live `PersonalizationEntry` rows** (Rule 3), asserted by a test that edits an
    entry *after* the order and reads the same names back. The units' `canvas_json` stays in the
    snapshot: sixty substituted canvases in a tracking response is §13.3's mistake in a new place,
    and a test greps the whole response body for `canvas`/`objects` to keep it that way.
  - **The one thing with no UI at all was ordering.** `POST /cart/items` has accepted a
    `personalization_set_id` since T7 and no frontend function sent one, so §7 item 5 — and §15's
    "checks out as one order" — were unreachable from a browser. The class table now offers it on a
    saved, unblocked table (the set's id is the entire payload: no quantity, Q5; no price, Rule 2),
    beside the class link built from the set's own `share_token` on the browser's own origin.
  - **Found while running the harness, and not a code defect:** the API's `cors_allow_origins`
    defaults to `http://localhost:3000` alone, so serving the built frontend on any other port makes
    every request fail CORS and the symptom is a permanently disabled "add to cart" button. Recorded
    here because the diagnosis cost a run: if `make test-e2e` ever has to move off :3000, the API
    needs `CORS_ALLOW_ORIGINS` moved with it.
  - **Files:** new `frontend/lib/api/class-link.ts`,
    `frontend/components/personalization/NameEntryForm.tsx`,
    `frontend/app/[locale]/class/[token]/page.tsx`, `frontend/app/[locale]/(shop)/layout.tsx`,
    `frontend/components/NotFoundView.tsx`, `frontend/app/[locale]/not-found.tsx`,
    `frontend/e2e/class-link.spec.ts`, `frontend/e2e/fixtures/class-master.ts` (the master-building
    helper lifted out of `class-table.spec.ts` so both specs build one the same way); edited
    `backend/app/schemas/order.py`, `backend/app/services/orders.py`, `backend/tests/test_orders.py`,
    `frontend/components/{cart/CartLineItem,orders/OrderDetail,personalization/ClassTable}.tsx`,
    `frontend/lib/api/{cart,orders,queries}.ts`, `frontend/app/[locale]/layout.tsx`,
    `frontend/messages/{ar,en}.json`, `frontend/e2e/class-table.spec.ts`; moved — 16 route files into
    `app/[locale]/(shop)/`.
  - **Gates:** `make lint` green. `make test` **1036** backend (+4 tracking-page tests) + **273**
    frontend green. `make build` green and inside the §14 bundle budget (configure 13.0/22.0 kB
    route, 167/180 kB first load; shared 103/115 kB — all unchanged). `make test-e2e` green from a
    reset `nibras_scratch`: **7 passed** — 5 desktop + 2 mobile.
- **T13 (Phase 6) — Per-row preview** (2026-09-03). Closes §7 item 3: *"Show a per-row preview with
  warnings"*. T12 shipped the warnings — a representative reads *"printed smaller than the design,
  at 29.6 mm"* — and had no way to see what that means on a stole. Selecting a row now draws the
  master's canvas with that graduate's values substituted, each field at the size the server solved
  for it, on the §5.6 composite. Frontend only; the one backend file touched is a test.
  - **The client substitutes for the screen; the server substitutes for the press.**
    `lib/canvas/row-preview.ts` is the twin of `app.services.personalization.derive_canvas`, and is
    written as one: same three substitution rules (every object carrying the key, a missing value
    keeps the master's text, never write `text` onto a non-text object), same auto-shrink-never-grow
    application of `fitted_sizes` by canvas-object index, same refusal to touch anything but
    `fontSize`. Its test runs the **same cases** as `backend/tests/test_personalization.py`, asserted
    the same way — by diffing the two documents rather than reading the interesting object — and a
    new parity test in that file reads `row-preview.ts` and pins its `TEXT_TYPES` against
    `core/fabric.TEXT_TYPES`, the discipline `MAX_CURVATURE` and `lib/arabic.ts` already keep.
  - **Its own surface (Rule 6).** A `StaticCanvas` on the preview's own element: no selection, no
    controller, no history, and `RowPreview.tsx` imports neither `useConfiguratorStore` nor any
    editor component — the claim is made by absence, and by the fact that the class table is a route
    with no editor on it. Fabric is `await import("fabric")`ed **inside the effect**, so no server
    render loads it and it stays out of the route's first download (§14; the class route is not in
    `bundle-budget.json`, and `shared` is unchanged). It registers the same `ShapedTextbox` the
    editor registers, so Arabic measures and wraps here exactly as it does there.
  - **It draws; it decides nothing (Rules 1/3).** Values and sizes both arrive on the row. Nothing
    here measures text, prices anything or judges fit; the verdicts beside the picture are rendered
    by the same `RowVerdicts` the table's warnings column uses. The derived canvas is handed to
    Fabric and to nothing else — never uploaded, quoted or ordered — and the browser spec asserts
    that as an absence: every non-GET request from the moment the preview opens is collected, and
    the expectation is an empty list.
  - **Offered only on a checked row**, for the reason T12 shows "not checked yet" instead of a stale
    flag: a fitted size is the server's measurement of the *stored* value, so drawing an edited row
    would show a name at a size measured for what used to be there. The selection clears on an edit,
    a save, and an import arriving or being discarded. An import under review can be previewed —
    those rows come back measured — which is the point of reviewing before keeping.
  - **One mapping, not three.** `styleLayoutOf` now lives in `lib/configurator/catalogue.ts`;
    `ConfiguratorCanvas` and `StylePicker` were each carrying their own copy of the API-row →
    `StyleLayout` conversion and now share it. A third copy is exactly the drift that would have the
    preview draw a different platen from the editor.
  - **The live run, on `nibras_scratch`** (reset, scratch API, built frontend, headless Chromium).
    A master carrying one marked field, two rows: «سارة المبروك» → `ok`, and a 95-character name →
    `warning` with `fitted_sizes {"0": 29.6177…}` against the master's 50 mm. Both previews drew —
    609 × 1680 device px, ~830 k painted pixels each — the §5.6 silhouette and fold overlay on both
    panels, the dashed print area per panel, and the name at the master's size in row 1 and visibly
    smaller in row 2, at the millimetre figure its own warning names.
  - **And the preview immediately earned its keep**: it showed a name broken across lines mid-word,
    which turned out to be true of the **production** render as well. See "A substituted name wraps
    at the master's placeholder-hugging box, mid-word" under "Known gaps / deferred" — a real
    Phase-6 defect in what gets pressed, found by the first surface that draws a derived design.
    Not fixed here: it is a change to `derive_canvas`, i.e. to the bytes a shop presses, and it
    needs a decision rather than a display task.
  - **Files:** new `frontend/lib/canvas/row-preview.ts` + `row-preview.test.ts`,
    `frontend/components/personalization/RowPreview.tsx`; edited
    `frontend/components/personalization/ClassTable.tsx` (the per-row action + the selection),
    `frontend/lib/api/queries.ts` (`designQuery`), `frontend/lib/configurator/catalogue.ts` +
    `catalogue.test.ts` (`styleLayoutOf`), `frontend/components/configurator/{ConfiguratorCanvas,
    StylePicker}.tsx` (switched to it), `frontend/messages/{ar,en}.json` (a `Personalization.preview`
    bag), `frontend/e2e/class-table.spec.ts` (the preview step),
    `backend/tests/test_personalization.py` (the parity test — the only backend change).
  - **Gates:** `make lint` green. `make test` **1032** backend (+1 parity) + **273** frontend
    (+32 `row-preview`, +1 `catalogue`) green. `make test-e2e` green from a reset `nibras_scratch`:
    **5 passed** — 3 desktop + 2 mobile.
- **T12 (Phase 6) — The class table: inline entry, import, per-row warnings** (2026-09-03).
  §7 item 2 (*"uploading a CSV/XLSX, or filling an inline editable table"*) and item 3 (*"show a
  per-row preview with warnings"*) get their surface. T5's API has answered both since 2026-08-31;
  until now nothing called it, so a representative could mark a master and then had nowhere to put
  the names. Frontend only — no backend file changed.
  - **Its own route, not a panel in the editor** (Q16). `/[locale]/configure/class/[setId]`, reached
    from a button in `DesignActions` that appears **only once the design carries a marked field**
    — absent rather than disabled, because a greyed control invites a hunt for the switch that
    enables it instead of pointing at the text tool where the mark is made. Sixty rows with warnings
    is a full page of work, the person doing it is often not the person who drew the design, and the
    Phase-5 bottom sheet has no room for a table on a phone. The button reuses `DesignActions`'
    existing `doSave()` rather than adding a second save path: a set is created from a saved
    `design_id`, so an unsaved master has nothing to reference.
  - **The page decides nothing, and that is the design.** No price and no quantity (Rule 2 — a
    personalised line's quantity *is* the row count and the server derives it, Q5). No verdict: all
    four `personalization.row_*` codes are the server's harfbuzz measurement against the master's
    panel geometry, and the client has no cheaper copy of that question (Rule 3). No counting —
    `row_count` / `flagged_count` / `blocks_checkout` are **printed** from the response, never
    derived from the rows on screen, so the header cannot disagree with the server about whether the
    table can be ordered. No field keys, no row cap, no cell cap in TypeScript (Rule 4). Asserted by
    grep as well as by review: `grep -nE "formatMoney|currency|quote|measure|fontSize|Math\."` over
    `components/personalization/` and `lib/api/personalization.ts` matches **nothing outside a
    comment** — the one arithmetic expression it did find (a hand-rolled `Math.round(x*10)/10` for
    millimetres) moved into `formatNumber` as a `maximumFractionDigits` option, which is where §12
    already says every digit decision lives.
  - **A stale verdict is worse than none** — the one piece of state that needed deciding. The table
    is editable and the verdicts describe it *as the server last measured it*, so a row the
    representative has since edited shows **"not checked yet"** rather than the flag that described
    what used to be in it. The edited copy is held as `draft ?? serverRows` rather than copied into
    state by an effect, so there is no second source to go stale.
  - **Paste is what makes sixty names a gesture rather than sixty clicks.** Pasting a multi-line
    clipboard into a cell fills that column downward and grows the table. The client **only splits
    lines**: it does not trim a name, judge a blank, cap the count or decide anything about what it
    split — an empty cell is a `row_field_empty` verdict the server issues, and a list over
    `personalization.max_rows` is refused by the server with the cap it actually holds. Trailing
    blank lines are dropped (a copied spreadsheet column always ends in one); interior blanks are
    **kept**, because those are rows still to fill in and hiding them would hide the warning.
  - **Import previews, and "nothing was committed" is asserted at the boundary** (Q16). A file goes
    straight to `POST /{id}/import`; not one byte is parsed in the browser, and the `accept`
    attribute is a file-picker hint with no authority — the server decides the format from the bytes
    (§13.6). The parsed table comes back measured, behind a Keep / Discard bar. The spec proves the
    set is untouched during review by **asking the server** (`GET /personalization-sets/{id}` still
    reports sixty rows while three are on screen), not by trusting the sentence that says so.
    Committing goes through the same single `PUT /rows` write path as inline entry.
  - **`ApiError` now carries `detail`, and the importer is why.** The parser deliberately locates its
    refusals — `row` and `column` ride along on `personalization.import_*` — because *"row 34, column
    `name`"* is what lets someone fix a spreadsheet while "invalid file" sends them back to the shop
    (§13.1). The client was dropping that. `extractDetail` keeps the whole detail object; `code` and
    every existing caller are unchanged (the two `new ApiError(...)` sites outside `apiFetch` take
    the new third argument's default).
  - **RTL, numerals and the phone.** Logical properties only (the lint rule covers it); row indices
    and both header counts go through `formatNumber`, so §12's numeral decision applies here as
    everywhere; cells are `dir="auto"` because a name is Arabic and a year is not, while a **field
    key renders `dir="ltr"`** in both locales — it is a lowercase-ASCII identifier, shown the way
    T10's editor chip shows it. The table scrolls inside its own box so the page body never scrolls
    sideways, which is the honest form of "usable at 393 px" and is what the mobile spec asserts.
  - **Two `e2e/` specs on T11's harness, one per project.** Desktop: draw a master, mark a field,
    open the class list, paste sixty values (fifty-seven names and three blanks), save — and the
    page shows **60 and exactly 3 flagged**, the counts first checked against the response bytes and
    then against the DOM, with the three flags carrying the message for the server's own
    `personalization.row_field_empty` rather than a sentence composed from noticing a blank box.
    Then reload (still sixty), then the import round-trip above. Rule 2 is asserted as an absence:
    every `/pricing` request from the moment the table opens is collected and the expectation is an
    empty list — attached *after* the editor phase, because `/configure` quotes on every edit and is
    supposed to. `@mobile`: the same master at 393 × 727, saved, and
    `documentElement.scrollWidth <= clientWidth`.
  - **The spec had to work around a real editor defect, recorded below rather than papered over.**
    The first draft typed «اسم» as the field's sample and the design would not save. It is not the
    length: «اسم» (62.5 mm box) is refused and «سارة المبروك» (203.9 mm) is accepted. Measured
    through the server's own `measure_design` against the seeded stole, the LEFT panel is
    x=[0, 250] and the ink of an **alef-initial** string lands at **x = −0.10 mm** — a tenth of a
    millimetre past the platen — at the editor's own default placement for a new rotated text
    object, which the customer never touched. See "Known gaps / deferred".
  - **Files:** new `frontend/lib/api/personalization.ts` (the Zod mirror of
    `backend/app/schemas/personalization.py`, owner routes only — the public `/class` shapes are
    T14's), `frontend/components/personalization/{ClassTable,ImportDropzone,RowVerdicts}.tsx`,
    `frontend/app/[locale]/configure/class/[setId]/page.tsx`, `frontend/e2e/class-table.spec.ts`;
    edited `frontend/lib/api/queries.ts` (two session-scoped, non-prefetched, `retry: false` query
    factories), `frontend/lib/api/client.ts` (`ApiError.detail` + `extractDetail`),
    `frontend/lib/format/numerals.ts` (`maximumFractionDigits`),
    `frontend/lib/store/configurator.ts` (`personalizationSetId`, cleared whenever `designId`
    changes), `frontend/components/configurator/DesignActions.tsx` (the entry point),
    `frontend/messages/{ar,en}.json` (a `Personalization` namespace — table copy, an `errors` bag
    covering all nine `personalization.import_*` codes plus the eight `personalization.*` ones, and
    a `rowIssues` bag for the four `row_*` codes; the two files verified key-for-key identical at
    584 keys).
  - **Not in this task, and deliberately:** no share-link affordance — the set's `share_token` opens
    `/[locale]/class/[token]`, which **T14** builds, and a copy button now would ship a link to a
    404; no per-row preview (**T13**, which depends on this); no cart or checkout surface (**T14**).
  - **Gates:** `make lint` green (eslint + `tsc --noEmit`). `make test` **1031** backend + **240**
    frontend green and **unchanged** — this task adds no `lib/**/*.test.ts`, and the browser specs
    are not collected by vitest (Q17). `make test-e2e` green from a reset `nibras_scratch`:
    **5 passed** — 3 desktop + 2 mobile.
- **T11 (Phase 6) — Playwright harness + the existing happy paths** (2026-09-02). Closes
  `docs/phases/phase-6.md` §1 finding 4 and the second of §14's two "non-negotiable" testing
  clauses: *"Playwright for the checkout and configurator happy paths"*, which had never existed.
  Built **before** the phase's own frontend so T12–T14 can each add a spec, and so T16 can re-run
  the §15 acceptance with it instead of writing another throwaway script — the mistake the Phase-5
  T15 entry recorded. Adopted at Q17: the harness lands in Phase 6, and it stays **out of**
  `make test`. Frontend + Makefile + SETUP only; no product code changed.
  - **The proof it is worth its maintenance, run once for the record.** Reverting the Phase-5 T15
    fix in `frontend/lib/api/cart.ts` — the five variant fields back to required — and re-running
    `make test-e2e` fails `configurator.spec.ts` at *"the resumed design goes into the cart"*: the
    success line never appears and the panel shows **"حدث خطأ ما. حاول مرة أخرى."** to a customer
    whose design the server had in fact accepted. `checkout.spec.ts` passes in the same run, because
    a variant line still parses. **That asymmetry is the whole story of the defect**: every
    hermetic test the project had, and every path a developer exercises by habit, is the variant
    path. The fix was restored and the run is green again — `3 passed`, 6.4 s of browser time.
  - **`make test-e2e` owns the world the specs need; it does not trust the one you have open.** It
    refuses while anything holds port 8000, then rebuilds the frontend, then resets `nibras_scratch`,
    then starts the API against it and stops it again on the way out. Neither of the first two is
    tidiness. `NEXT_PUBLIC_API_BASE_URL` and every component are **inlined at `next build`**, so a
    run against a stale `.next` grades yesterday's code — which would have quietly reported the
    revert above as green, on the one check that justifies the harness. And `make dev-api` and
    `make dev-api-scratch` bind the same host and port, so a harness that trusted whatever was
    listening could not tell `nibras_dev` from `nibras_scratch` — and these specs place real orders
    (CONVENTIONS §3). Refusing a busy port is what turns that convention into a guarantee. The port
    check runs **before** the build, so the refusal costs nothing. No worker is needed: these paths
    place an order, they never render a production artefact.
  - **The specs name message keys, never copy, and never a colour, style or method.** Selector text
    resolves through `e2e/fixtures/messages.ts` against the same `messages/{ar,en}.json` next-intl
    loads, so a re-wording moves both together and a typo fails at the first call rather than
    becoming a selector that never matches. Selections are positional — the first style, the first
    **enabled** colour, whichever method the rule engine pressed — which is Rule 4 and also the only
    honest way to test §15's *"adding a new stole colour to the database changes the UI with no code
    deployment"*: a spec that clicked a named swatch would need editing every time the shop edited
    its inventory. Panels are addressed by the `aria-labelledby` anchors they already carry.
  - **Both specs run in `ar`.** This is an Arabic-first product, so the primary locale is the one
    the happy path has to hold in: `dir="rtl"` is asserted on both entry pages, the checkout form is
    filled in Arabic, and the text typed on the canvas is joined Arabic script.
  - **Identifiers come from the response bytes, assertions from the page.** `waitForApiJson` (matched
    on **pathname**, so the harness does not care whether the build spells the API host `localhost`
    or `127.0.0.1`) lifts the design id out of `POST /designs` and the order number out of
    `POST /checkout`. Scraping either from localized prose would have made the specs depend on
    wording, and the saved-design assertion is then about **what the server stored**, not about what
    the canvas happens to be drawing.
  - **`configurator.spec.ts` — the §15 Phase-3 acceptance in a browser.** Pick a style and a colour;
    the canvas mounts and exactly one method button is `aria-pressed` with no click (§5.1); pick a
    printable colour; type **«دفعة النور»** on the canvas; the debounced canvas→store sync bumps
    `designRevision` and the re-quote request is what the spec waits on, rather than sleeping through
    the 300 ms debounce; the price panel shows the server's total with no alert; save, and the
    Arabic is in the stored `canvas_json`; resume by `?design=`, and it is still there when read back
    on this session's own cookies; add to cart from the resumed page; the cart lists the line with
    its method subtitle and a total, and `main` holds no alert.
  - **The colour step is not scenery.** The first draft added text straight after picking a stole
    and the quote came back **422** — the text tool's default fill is not a stocked vinyl colour, so
    the design was unpriceable. That is the product behaving correctly; the spec was wrong. It now
    picks a colour first, as a customer does, and it does so without naming a method: it waits for
    whichever colour tool the rule engine put on screen — the vinyl palette's stocked swatches or
    sublimation's free hex picker — and clicks the swatch if that is the one.
  - **`checkout.spec.ts` — the §15 Phase-2 acceptance in a browser.** Product page → quantity 2 →
    cart → checkout → a real Tripoli address resolving real shipping options → place order → the
    order number and the §10 bank-transfer details. Then §13.8, both halves: the order number with a
    **wrong** phone is refused with `orders_not_found`, and only number **plus** phone opens the
    order. No money value is ever asserted (Rule 2) — pytest owns whether the arithmetic is right;
    what a browser can prove is that the figure the server sent is the figure on screen.
  - **A mobile lane, live from today.** §14 is explicit that a large share of customers design on a
    phone, and below `md` the toolbar is a *different component* — a fixed bottom sheet with a
    collapse handle that nothing running at 1280 px ever touches. Two Playwright projects split by
    tag (`grep` / `grepInvert` on `@mobile`): `desktop` at 1280 × 800 and `mobile` at 393 × 727 with
    touch. One `@mobile` spec asserts the sheet opens expanded and folds away. T12 and T14 both name
    a 393 px viewport in their verify clauses; the lane is there for them.
  - **Two harness bugs found and fixed while writing it, both worth recording.** Next's route
    announcer is a permanent `role="alert"` outside `<main>`, so an unscoped "no alert" assertion can
    never reach zero on any page in this app — every such assertion is now scoped to `main` or to a
    panel. And `getByText` on the order-status *label* was ambiguous with the §8 timeline's own
    heading; it now matches the composed `label: value` chip.
  - **Files:** new `frontend/playwright.config.ts`, `frontend/e2e/{checkout,configurator}.spec.ts`,
    `frontend/e2e/fixtures/{global-setup,messages,api,checkout-data}.ts`;
    `frontend/package.json` (`@playwright/test` pinned to 1.62.1, `test:e2e` / `test:e2e:ui`);
    `Makefile` (`test-e2e`); `SETUP.md` (§1 the browser prerequisite, §7 what the target does and why
    `make dev-api` must be stopped); `.gitignore` (report/trace output).
  - **Gates:** `make lint` green (eslint + `tsc --noEmit` now cover `e2e/` and the config — they are
    `.ts` under the existing `include`, deliberately not excluded). `make test` **1031** backend +
    **240** frontend green and **unchanged** — vitest's `include` is `lib/**/*.test.ts`, so no
    `e2e/*.spec.ts` is collected, which is Q17's "not in `make test`" made structural rather than
    promised. `make test-e2e` green: 2 desktop + 1 mobile. The busy-port refusal was exercised
    deliberately (exit 2, no build run) and the API is confirmed torn down after a normal run.
- **Audit fix — two silent defaults and a lint rule that only looked in one place** (2026-09-02).
  The 2026-09-01 spec audit's three remaining *code* findings, all Low, all the same shape: a rule
  the codebase enforces everywhere else, not enforced here.
  - **`jobsheet.py` compared the print method to a bare `"vinyl"` string** (Rule 4,
    CONVENTIONS §1.4). Every other method comparison in the tree reads `PrintMethod.vinyl.value`
    (`production.py`, `inventory.py`, `design_validation.py`). Not a bug today — the enum's value
    *is* `"vinyl"` — but it is the exact literal Rule 4 names as a review blocker, and the line it
    guards is the one that decides whether the operator's press order gets printed at all. Now
    `facts.method == PrintMethod.vinyl.value`.
  - **A frozen snapshot missing its stole hex printed a white stole instead of failing** (§13.1).
    `_order_facts` defaulted `hex` to `"#ffffff"` and `method` to `""` — twenty lines below two
    deliberate `RenderFailed`s for a missing font and an unreadable asset. The asymmetry was the
    finding: a white swatch on the proof and the job sheet is a *wrong instruction* handed to the
    shop floor, and an empty method silently drops the vinyl layer list from the sheet the operator
    works to. Both now raise `RenderFailed`, naming the missing key. The two stole **names** keep
    their empty-string fallback deliberately — a blank caption is a blemish, not a wrong
    instruction. Checkout writes all four for every configured line, so reaching this is a corrupt
    row, which is precisely when a loud failure is worth more than a plausible one.
    `test_a_snapshot_missing_an_output_fact_fails_loudly` covers both keys and asserts no artefact
    is written.
  - **The Rule-5 ESLint rule policed `className` attributes only** (Rule 5, §12). The regex covered
    `ml`/`mr`/`pl`/`pr`/`left`/`right`/`text-left`/`text-right` and the selector was
    `JSXAttribute[name.name='className']`, so `border-l-2`, `rounded-tr`, `float-right`,
    `origin-left`, `object-right`, `bg-left` and `scroll-pl-` were unguarded — and *any* class
    string built in a `const`, a helper or a variant map escaped the rule entirely, whatever it
    contained. **No actual violations existed**; this was an enforcement gap, closed before it
    became a breach. The regex now has three branches (valued scales, sides/corners with an
    `(?![a-z])` guard that keeps `rounded-lg` and `border-red-500` out, and the keyword utilities),
    and the selector is every `Literal`/`TemplateElement` in the tree. Block-axis classes
    (`mt-`/`top-`/`border-t`/`rounded-t`) are deliberately still allowed: `dir` flips the inline
    axis only. Fabric geometry is untouched — it names `left`/`right` as bare keys and values, never
    as a hyphenated class token (§12: canvas coordinates do not flip with `dir`). Verified both
    ways: `make lint` is green across the tree, and a probe file carrying `border-l-2 rounded-tr-lg`
    in a `const` plus `text-left` in a template literal raised two errors while its logical
    equivalent raised none.

  `make lint` green; `make test` **1031** backend (+2) + **240** frontend green.
- **Audit fix — the §5.1 colour cap is enforced, and design errors reach the customer by name**
  (2026-09-01). Three findings from the same audit, closed together because they are the same
  failure seen twice: the editor knew a rule and did not apply it, and the server applied a rule the
  editor could not explain.
  - **The vinyl colour cap now blocks, as §5.1 says it must.** *"Enforce a configurable maximum
    distinct vinyl colours per design (default 4). **Block** adding a fifth with an explanatory
    message."* The editor rendered the message at `usedCount >= max` and left the apply-colour button
    and `recolourActive` unconditional, so a fifth colour painted freely and the only refusal was
    `design.too_many_colors`, arriving asynchronously on the next debounced quote — a customer could
    build a whole design past the cap before anything said no. Phase 3 was marked complete with this
    open.
  - **`VinylPalette` is the enforcement point because it is the only door.** There is no hex picker
    for vinyl (§5.1 hides it), so every fill and every §5.7 stroke a vinyl design can carry is an
    `activeColor` some swatch put in the store — `TextTool`, `ClipArtPicker` and `recolourActive` all
    read it and none can invent one. A swatch that would introduce an (n+1)-th colour renders
    `disabled` with the cap message as its title; a swatch already in the design is **never** blocked,
    because repainting in a colour the design carries changes no count and blocking it would strand a
    customer at the cap with no way to rearrange what they have.
  - **The gesture is decided on the live canvas, the grid on the store.** New
    `CanvasController.usedColors()` runs `deriveUsedColors` against Fabric *now*; the store's copy is
    pushed by the debounced canvas → store sync and is up to one interval behind. That is fine for
    rendering a counter and wrong for allowing a gesture — two quick paints inside one interval would
    both see the same stale count and both be permitted. So the grid renders from the store (which is
    what re-renders the component) and `setActiveColor` re-checks against the controller.
  - **`isColorBlockedByCap` is a pure rule with its own tests** (`lib/canvas/color-cap.ts`), counting
    the way `deriveUsedColors` and `services/design_validation._check_vinyl_colors` count: distinct
    lowercase fills **and painted strokes**, whole-design. A non-positive `max` blocks nothing — that
    is the config query still in flight, and refusing colours because a query has not answered would
    be a worse failure than allowing one the server will reject by name. The cap is the
    `configurator.max_vinyl_colors` Setting through the config query, never a constant (Rule 4), and
    the server stays the authority; this makes the editor agree with it instead of discovering it a
    quote later. The `vinyl.max` message was reworded to explain the *block*, not just report the
    count.
  - **A shared `DesignErrors` bag ends the `generic` fallthrough.** `services/design_validation` can
    raise **27** `design.*` codes; `Configurator.errors` covered 12 and `Cart.errors` covered
    **none**, so `useApiErrorMessage` fell through to *"Something went wrong. Please try again."* for
    an out-of-stock vinyl colour, a retired stole, a fifth colour, every §5.8 Arabic refusal and an
    unrenderable design. §13.1 requires the server to *"reject with a specific error"* and the last
    step was throwing that specificity away. All 27 now live in one top-level bag in **both** locales.
  - **`useApiErrorMessage` resolves in three steps, not one:** the surface's own bag, then
    `DesignErrors`, then `<namespace>.generic`. A surface keeps its better wording by winning step 1
    — the editor says *"Move it inside and try again"*, which the cart cannot say because there is
    nothing to move there — and inherits the rest. One shared bag rather than the same 27 strings
    copied into two, and nothing to keep in step. `Cart.errors` needed no new keys: `CartView` and
    `AddToCartControl` now name every design failure a cart re-price (`services/cart.py`) can hit.
  - **Three editor-only codes went in too** — `design.not_found`, `design.thumbnail_too_large`,
    `design.thumbnail_unsupported_type` from `api/designs.py`. They are not validator codes and can
    only happen in the editor, so they went into `Configurator.errors` rather than the shared bag,
    but they were the same defect and it would have been odd to leave them.
  - **`tests/test_message_parity.py` is the forcing function.** The codes are Python constants and
    the messages are frontend JSON, so like `test_capability_parity` the invariant belongs to neither
    module and is asserted against both at once: every `design.*` constant enumerated **off the
    module** has a message in `ar` and `en`, no stale key survives a deleted code, the two locales
    carry the same set, and none is blank. A new validator code fails this file until both locales
    can say what it means.
  - Verified: `make lint` green, `make test` **1029** backend + **240** frontend green. **Not yet
    verified live** — the palette wiring has no automated coverage, because component tests do not
    exist in this repo and the Playwright harness is Phase-6 T11, still unbuilt. The pure rule, the
    message parity and the types are covered; a browser run over the editor is outstanding and should
    fold into T11.
- **Audit fix — production files are no longer publicly reachable** (2026-09-01). A spec audit
  against §13.5 found the **highest-severity finding so far**: the API mounted the *whole* local
  storage root at `/media`, and `services/production.generate_for_order` writes every artefact under
  `production/{order_number}/{index}/…`. So `GET /media/production/NB-2026-0001/1/transfer.pdf`
  returned an order's sublimation transfers, per-colour cut files, weeding guides and job sheets
  **with no session at all** — and `_next_order_number` makes order numbers sequential, printed on
  the customer's own confirmation, so nothing had to be guessed. `core/storage.get_storage` raises
  for any backend but `local`, so no deployable configuration avoided it. §13.5 is categorical:
  *"Production files are never publicly reachable."*
  - **The mount is now one route per public prefix, never the root.** `PUBLIC_STORAGE_PREFIXES` in
    `core/storage.py` lists the five prefixes a browser may fetch — `assets`, `designs`, `fonts`,
    `products`, `receipts` — beside the code that writes those keys, and `app.main._mount_local_storage`
    mounts each one separately. An unlisted prefix has **no route**, rather than a route that checks
    and refuses: a 404 from a missing mount cannot later be broken by editing the check. `production`
    is not on the list, and `is_public_key()` is the one function that answers "could a browser fetch
    this?" — asserted directly in the tests so nothing joins the list unnoticed.
  - **Two guarded doors replace the open one.** Staff read an artefact through
    `GET /admin/orders/{order_number}/production-files/{id}`, behind the router's existing
    `require_role(admin | production_staff)`; the file is looked up **within the named order**, so a
    guessed id cannot cross an order boundary, and a mismatch answers the same
    `production.file_not_found` as a missing row. The customer reads their proof through
    `GET /proof/{token}/file` — the same §8 capability token, the same per-IP rate limit and the same
    **uniform 404** as the three routes beside it, because a distinct answer would make the file
    route the token oracle the others refuse to be.
  - **`ProductionFileOut` carries no address at all.** Not a changed URL — no URL. A row arrives
    described (kind, colour hex, timestamp) and identified (`id`), and the id is useless without a
    staff session. Handing back `file_url` was what made the storage address the real access control;
    the column stays as the server-side record of where the object went, and is now documented as
    never leaving the process.
  - **The admin panel fetches instead of linking.** `ProductionPanel` had `<a href={file_url}>` and
    `<iframe src={file_url}>`; both now go through `fetchArtefact` with `credentials: "include"` and
    an object URL, which is the pattern the ZIP download already used and argued for (a bare link
    renders the backend's 404 as raw JSON instead of a localized message). The proof preview revokes
    its object URL on unmount and on a re-proof — the file list polls while a job runs, and a preview
    that never revoked would leak a PDF per poll. `production.file_not_found` got its own key in
    **both** locales rather than falling through to `generic`.
  - **Responses are `attachment` + `nosniff` on the staff side** (§13.6) — half these artefacts are
    SVG cut files, which a browser would otherwise render as a document. The customer's proof is
    `inline`, because embedding it *is* the approval page; it is a PDF this codebase rendered, not
    user-uploaded bytes, so `nosniff` is the control in play there.
  - **What this does not close.** The five public prefixes still owe §13.5's signed, expiring URLs
    and §13.6's separate domain — Phase-7 hardening, and the deviation recorded for them stands. This
    narrows the mount to the uploaded-content case that deviation actually covers.
  - Verified: `make lint` green (ruff + eslint + `tsc --noEmit`), `make test` **1021** backend +
    **233** frontend green. New `tests/test_media_mount.py` holds the shape — `production` is not a
    public prefix, `/media` itself is not mounted, the same probe file is served under a public
    prefix and 404s under `production/`, and a `../` walk out of a public prefix is refused. New
    cases in `test_admin_production_api.py` (401 without a session, bytes match storage, attachment +
    nosniff, an id from another order is a 404) and `test_proof_api.py` (the token serves the PDF,
    the storage key is not public, and an unknown or superseded token is the same flat 404).
- **T10 (Phase 6) — editor: marking a text object as a personalised field** (2026-09-01). §7 item 1
  is where the whole phase starts — *"the customer designs one master design with one or more fields
  marked as personalised"* — and until now **nothing in the editor could create the mark**. T1 put
  the reader in both tiers and taught the validator four refusals; T3 measured rows against it; T5,
  T7 and T8 read, materialised and filed the fields. Every master any of them was tested against was
  a canvas-JSON fixture with `personalizationField` written in by hand. This is the customer's one
  gesture. Frontend only; the class table is T12.
  - **The mark is one entry in `CUSTOM_PROPS`, and that is the whole persistence story.**
    `StoleCanvas` serialises `canvas.toObject(CUSTOM_PROPS)` **once** per debounced sync and hands
    the same bytes to the store's quote payload, the §5.3 history stack and (through
    `DesignActions`) the save — so adding `PERSONALIZATION_FIELD_KEY` to that one list is what makes
    a marked field survive the quote, undo/redo, a resume and a style switch. There is no second
    path to keep in step, which is exactly why leaving it out would have lost the mark silently on
    the first undo.
  - **Unmarking deletes the property, it does not blank it.** An empty string is still a *claim* to
    both readers (`personalization_field` deliberately does not drop one — T1), so a blanked object
    would reach the validator as `design.field_key_invalid` on a design the customer believes is
    plain text. Asserted live against the request bytes: after an unmark, one of the two objects
    carries no `personalizationField` key at all.
  - **`deriveFieldKeys` is the twin of `fields_in` with one deliberate difference**
    (`lib/canvas/fields.ts`): it drops a claim the key syntax refuses, and `fields_in` returns every
    key as claimed. The two lists answer different questions — "what does this master declare",
    which must not hide a malformed key from the validator about to reject it, versus "which fields
    can be put on another panel with one click", where a key the server will refuse has no business
    being on a button. Neither is a verdict; `validate_design` is, on every quote (Rule 3).
  - **Reuse chips, not a key list** (Q1 made reachable). The keys already on the design are pushed
    canvas → store beside `usedColors` and offered as buttons, so the graduate's name lands on the
    second side panel under the key it already has instead of under a typo. **No field-key enum in
    TypeScript and no `if (key === "name")`** (Rule 4) — the chips come from the customer's own
    design, and the cap on how many fields a master may have stays the server's
    `personalization.max_fields` row.
  - **Rule 6 held the same way the Phase-3 and Phase-5 controls hold it.** The control writes through
    `CanvasController.setPersonalizationField` from a click handler; the store learns of the mark
    only on the canvas's own push. `TextTool` still contains **no `useEffect`** (grep run and
    recorded). The canvas re-checks `isFieldKey` and the object type for itself rather than trusting
    the disabled button, the way `setCurve` re-checks §5.8-4 (Rule 3).
  - **The badge is drawn, never added** (`lib/canvas/field-badge.ts` + an `after:render` handler). A
    marked box looks exactly like ordinary text, so a dashed frame and a key chip say which one the
    class list overwrites. A Fabric badge object would have been four more things to get right —
    repositioning on every drag, `excludeFromExport`, `deriveUsedColors`, the scene restack — each a
    way for editor chrome to reach a design. The handler runs **only on the live lower context**:
    Fabric fires `after:render` for the selection overlay *and* for the off-screen element
    `toDataURL()` renders into, so `ctx !== canvas.getContext()` is what keeps the badges out of the
    saved thumbnail (Rule 1). The chip is fixed screen pixels over a `boxOf` frame — the same
    rotation-aware ink extent the §5.4 clamp holds inside the platen — and its placement (flip below
    the top edge, clamp into the element) is pure and unit-tested, because a badge for an object at
    the top of a panel is the common case, not a corner.
  - **The four T1 validator codes got their strings.** `design_field_key_invalid`,
    `design_field_on_non_text`, `design_field_per_char_styles` and `design_too_many_fields` in both
    locales, so the live quote's `PricePanel` says what is wrong instead of falling back to
    `generic`.
  - **Verified live on `nibras_scratch`** (`make scratch-reset` + `make dev-api-scratch` + a headless
    Chromium driving `/ar/configure` and `/en/configure`), asserting the **request bytes** rather
    than the toolbar: marking writes `["name"]` into the quote payload; the reuse chip makes it
    `["name","name"]` on two objects (Q1); `Name`, `name 2`, `2name` and `الاسم` each leave the
    button disabled while `dept_2` enables it; an unmark leaves one object with no claim; undo →
    `["name",null]`, redo → `["name","name"]`; the save payload carries both keys and a fresh
    `?design=` resume comes back with them; a design with fields quotes **200**; and the **sixth**
    distinct key trips the seeded `personalization.max_fields` of 5 and the price panel shows
    *"That is more personalised fields than this design can have"* rather than a generic error. The
    control renders in both locales, RTL-mirrored with logical properties, with the key itself
    `dir="ltr"` because it is an identifier and not prose.
  - `make lint` green, `make test` **1012** backend + **233** frontend green (+18: `deriveFieldKeys`
    and its style-switch survival test, plus the badge placement maths).
- **T9 (Phase 6) — the class link: self-service name entry** (2026-09-01). §7's "shareable design
  link": the representative sends one URL to the class and each graduate types their own name into
  it. `PersonalizationSet.share_token` had existed since T5 and `entries_open` had been closed by
  checkout since T7, and **nothing read either** — there was no route the token opened. Backend
  only; the page is T14.
  - **A second router in `api/personalization.py`, not a per-route exemption.** `public_router`
    (`GET /class/{share_token}`, `POST /class/{share_token}/entries`) carries no
    `require_csrf` and resolves no owner, because the token *is* the capability (§13.8) — the shape
    `api/proof.py` has taken for the §8 proof link since Phase 4. Making it a separate router object
    means the representative's CSRF guard cannot be lost by editing this one, and a route added to
    the wrong block is visibly in the wrong block.
  - **What a classmate may see is decided by a type, not by a router remembering to omit things**
    (Q12). `services.personalization.ClassLink` is a frozen dataclass with no rows in it, and
    `ClassLinkOut` is its projection: the field list, the stole's two names, the master thumbnail,
    `entries_open`. **Absent on purpose**, each one a disclosure: the rows, the **row count** (it
    tells a stranger how large the class is and how many have already answered), the set id, and the
    master's id and `share_token`. A submission answers with `ClassEntryOut`, which is deliberately
    **not** `PersonalizationRowOut` — `row_index` is a running count of the class, so it goes, and
    `design_id`/`source` go with it. The test asserts the privacy claim against the response
    **bytes** and pins both key sets exactly, so re-adding a field has to be deliberate.
  - **A blocking row is refused rather than stored — the one place the class link deliberately
    differs from the representative's table** (decided with the product owner, 2026-09-01). The
    table stores a blocking row and lets checkout refuse it (T7's `RowRejected`), because the
    representative can see it and fix it. A classmate cannot: Q13 makes their submission one-shot
    with no edit credential, so a stored blocking row would be one only the representative can
    repair, that the person who typed it is never told about, and that silently blocks the whole
    class's checkout. `EntryRejected` hands the one chance back to the only person holding the
    correct spelling, and carries the **whole verdict** in the 422 detail so the form can say *what*
    to change. Q9's first tier is unaffected: a name that fits by shrinking is stored, and the
    fitted size comes back to the person while they can still shorten it.
  - **Every bound is re-checked at this door** (Rule 3). It is a different entry point for the same
    data, and "the form only sends what it should" is not a defence: the row cap
    (`personalization.max_rows`), the master's field-key allowlist, the per-cell cap
    (`personalization.max_cell_length`, refused and never truncated), and the fit — shaped with
    harfbuzz against the master's own panel geometry, never from a client width (§5.8-5). A
    classmate sends **values**; the canvas is derived server-side at checkout (Q6), so a sixty-first
    design cannot be injected and no text can reach a print file that did not come from a validated
    row.
  - **Its own rate-limit bucket** (`ratelimit:class-link:{ip}`, `CLASS_LINK_RATE_LIMIT_MAX=30`/min).
    §13.4 names this form explicitly. Separate from the roster's because the two audiences have
    different shapes — a class arriving through one campus NAT versus one person driving a table —
    and a shared counter would let either deny the other. 30/min is ~15 classmates a minute from a
    single address (each costs a load and a submit). Both directions are tested.
  - **Three refusals, three statuses**, because they are three different situations for the person
    holding the link: `404` it does not exist (unknown *and* malformed alike — the token is the only
    credential, so a distinguishable answer is an oracle), `409 personalization.entries_closed` it
    exists and checkout has closed it, `422` the submission itself is wrong. A closed link still
    answers `200` on the `GET` with `entries_open: false`, so the page can say "this class has
    already ordered" instead of showing a broken link.
  - **The set's token is not the master's** (Q11), asserted in both directions: the design token
    still resumes the design and 404s at the class link, and the two values differ. A design token
    opens the *editor* on the whole design; this one opens a name form.
  - **`_issues_out` factored out of `_row_out`** so the representative's table and the classmate's
    single row describe a bad name the same way rather than drifting apart.
  - `tests/test_personalization_public.py` (15 tests) is built on `tests/personalization_factory`,
    so every fit number is the same back-yoke measurement T5 and T7 assert against. Two clients over
    one app and **one** fakeredis: `rep` holds a guest session, `visitor` never calls `/auth/guest`
    — both look like the same client IP, which is what makes the bucket-separation claim real.
- **T8 (Phase 6) — nested production output + the master index PDF** (2026-08-31). T7 froze N
  substituted canvases into `OrderItem.design_json` and **nothing read them**: `_render_item`
  rendered one artefact set per order item, so a sixty-name class order manufactured one stole's
  worth of files. §7 item 6 — the artefact half of the §15 Phase-6 acceptance — now has an
  implementation. Backend only; the §11 per-unit admin surface is T15.
  - **One artefact set per graduate, and the documents not multiplied** (Q15). Per unit, per
    pressed panel: the transfer, or the cut files and the weeding guide. At the order level and
    **once**: the proof, the job sheet and the new `master_index.pdf`. The reasoning is who
    consumes the file — the press operator works garment by garment, while §8 is *one* approval and
    the job sheet is *one* briefing. A non-personalised item's filename list is byte-identical to
    before, which the whole pre-existing suite still asserts.
  - **`ProductionFile` gains `unit_index` / `unit_label`** (nullable, migration `b7d3f1a9c2e6`,
    which also widens the `production_file_kind` CHECK with `master_index`). Columns rather than
    something parsed back out of `storage_key`, because the ZIP layout is **composed** from them:
    the storage key keeps its flat `production/{order}/{item}/{unit}/…` namespace and §7's
    `{index}_{name}` is the **member path**, which is what the shop actually opens (Q14). Both null
    on an order-level document, which is exactly what every pre-Phase-6 row already means — the
    migration cannot change what an existing order downloads as.
  - **Q14's sanitiser keeps Arabic Arabic.** `production.unit_label` strips path separators and the
    Windows-illegal set, drops Unicode `Cc`/`Cf` (which is what removes an RLM smuggled into a
    name, and rejects a name that is *only* one), collapses whitespace to `_`, refuses the Windows
    device names, caps at 40 characters, and returns `None` when nothing survives — the folder is
    then the padded index alone. Transliterating was rejected: the press operator reads the folder
    against the garment. Two graduates with the same name can never collide because the **index**
    is the part that is always present and always unique.
  - **The master index is the authority the folder name is not.** A folder can lose information; the
    PDF carries every graduate's **full, unsanitised** value beside it. `render/index_sheet.py` is
    built on the existing `document.py` kit, so it is outlines only (Rule 1) and bilingual by the
    same two-mirrored-column construction as the proof. The **field key is its own column header** —
    keys are lowercase ASCII precisely so one can be a folder component and a CSV header (Q1), so a
    key→word table would have been the hardcoded rule Rule 4 forbids. A cell that would overflow its
    column is **shrunk, never truncated**, measured with harfbuzz.
  - **`pypdf` moved from `[dev]` to `[project.dependencies]`** — the phase's second dependency, and
    a decision taken with the product owner before any code (see "Phase 6 decisions"). `cairosvg`
    emits one page per SVG, and neither a 60-row index nor a 60-name proof fits on A4. Rejected: one
    tall page (210 × 1 960 mm at the 200-row cap is not a printable document) and replaying the
    `Scene` onto a `reportlab` canvas (a second renderer that can silently disagree with cairosvg on
    the same geometry). The merge lives in one place, `document.render_pages`.
  - **The proof gained §6's per-unit personalisation list.** §6 names it in the proof's field list
    and Q15 gives the reason: one approval gates all sixty, so the customer must see all sixty names
    on the thing they approve. Rows flow onto continuation pages; the mockup stays the **master**,
    because that is what was drawn. Without `units` the proof is the one-page document Phase 4 built.
  - **Artefacts stream.** `_render_item` became the async generator `_item_artefacts`: each artefact
    is rendered, stored and recorded one at a time, so 60 units × 2 panels of PDF bytes are never all
    resident. §13.1's "no half-written set" is kept in two places instead of one — every live
    dependency (fonts, clip art, images, the layout, the method profile) is resolved **before the
    first byte is written**, and anything already written is deleted if a later artefact fails.
    `_previous_files` is deliberately read *before* the new rows are added: `db.execute` autoflushes,
    and a SELECT issued afterwards would have made regeneration delete its own output.
  - **The §8 proof gate no longer renders the job to produce its own input.** `services/proof.py`
    consumed `_render_item`'s whole list to pick one artefact out of it. It now abandons the
    generator at the proof — which the emission order puts first — so sending a class order's proof
    renders one document and **zero** graduates' cut files. Asserted rather than assumed.
  - **The ZIP is streamed.** 60 units is 123 members and 2.6 MB here, and several hundred on a
    two-panel multi-colour order; `buffer.getvalue()` on a whole `BytesIO` is where that stops
    fitting. Members are emitted in member-name order, so the zero-padded folders list in order.
  - **Tests:** new `tests/test_index_sheet.py` (13) and `tests/test_render_document.py` (12, the
    three shared primitives), **+13** in `tests/test_production.py`, **+6** in
    `tests/test_admin_production_api.py`, **+5** in `tests/test_proof.py`, **+1** each in
    `test_proof_api.py` and `test_models.py`. `make lint` green; `make test` **997** backend (up
    from 936) + **215** frontend green. Migration round-tripped `downgrade base` / `upgrade head`.
  - **And run live on `nibras_scratch`** (`make scratch-reset`, `make dev-api-scratch` +
    `make dev-worker-scratch`) on the seeded THREE_PLACE / White stole, vinyl, sixty Arabic names:
    one cart line at quantity **60**, 60 × 167 000 = **10 020 000**, order `NB-2026-0002`, proof
    approved on the token alone, then the ZIP opened and re-parsed — **123 members**: 60 folders
    `01_سارة_الطرابلسي` … `60_زينب_الدرناوي`, each with its cut file measuring **250 × 1600 mm** and
    **zero** `<text>` elements across all sixty; `master_index.pdf` **2 pages**, the proof **3**
    (the roster's continuation pages), the job sheet **1**, all A4 with **no embedded font and no
    text operator**; `07_etcpasswd` where a name was a path, `12` where a name sanitised to nothing,
    and `01_…` / `21_…` where two graduates share a name — **59 distinct cut geometries out of 60**,
    which is exactly the duplicate. **Rule 3, the harsh version:** the master's canvas emptied and
    all **420** roster cells rewritten to `VANDAL` *directly in the database*, then regenerated — all
    60 cut SVGs came back **byte-identical** (the 61 PDFs that moved differ only in `/CreationDate`,
    which is why the SVG is the deterministic evidence).
- **T7 (Phase 6) — the set through cart and checkout: N designs materialised and frozen**
  (2026-08-31). The join T1–T6 were built around and none of them crossed: `PersonalizationSet` had
  never been written onto a cart line, no code derived a quantity from a row count, and
  `PersonalizationEntry.design_id` was null on every row that would ever exist. §7 item 4 ("the
  system generates N `Design` records derived from the master") and item 5 ("a single line item
  referencing a `PersonalizationSet`") now both have an implementation, and the §15 acceptance's
  "checks out as one order" has something under it. Backend only — the class table and the cart
  display are T12/T14.
  - **A roster is one line whose quantity is the roster** (Q5). `POST /cart/items` takes a
    `personalization_set_id` **alone**: no `design_id` (the set knows its master) and no quantity —
    and a quantity sent beside a set is **refused**, not overwritten, because silently correcting
    `quantity: 5` to 60 is the one thing §13.1 names. The count is re-derived by
    `cart.sync_personalization_quantities` at the top of every price, not only at the add, because
    it moves afterwards (a classmate submits through the class link, the rep fixes three names); the
    stored column is a cache of that derivation exactly as `unit_price` is a cache of the price.
    `update_item` refuses outright (`cart.quantity_derived`). Adding the same roster twice is still
    one line; **adding the master on its own is a separate line** — `add_design_item` now merges
    only into lines with no set, which Q19 ("a design with marked fields is still an ordinary
    design") makes a real flow rather than a hypothetical one.
  - **The N designs are materialised at checkout, inside the freezing transaction** (Q6), by the new
    `personalization.materialise_units`. Three steps in a load-bearing order: every row is
    **re-measured** against the master's *current* geometry and the shop's *current*
    `configurator.min_text_height_mm` (a verdict is never stored — T5 — so this is a real §13.1
    re-check, not a cached judgement being trusted); the **first blocking row stops the order**
    with its own code and index before a single `Design` is written; and only then does each entry
    become a `Design` from `derive_canvas`. The refusal shape is
    `{"code": "personalization.row_text_overflow", "row": 59, "field": "name"}` — a class of sixty
    arriving fifty-nine strong is precisely the failure it exists to prevent.
  - **`derive_canvas` bakes Q10's shrink into the canvas.** `substitute` plus the `fitted_sizes` the
    verdict solved with harfbuzz, written to `fontSize` and nothing else — the box `width` is left
    as the master drew it, because a shrink only ever makes the run shorter and rewriting the box
    would move where a right-aligned name sits. Verified live: the three long names are frozen at
    **35.33 / 24.15 / 20.71 mm**, the same numbers the table showed the representative.
  - **The derived designs are built directly, not through `design_service.create_design`**, whose
    contract is to run the full `validate_design`. That would be sixty scene builds (~1 s)
    re-checking geometry belonging to the **master**, which the same request has already validated
    while re-pricing the line. What varies per row is the text, and the verdict pass *is* its
    server-side re-validation — measured with harfbuzz against the panel the name prints on, which
    is what §13.1's bounds rule asks for. Documented at the call site so the omission reads as a
    decision rather than an oversight.
  - **`OrderItem.design_json` gains a `personalization` block** beside the master canvas and the
    frozen panel geometry: `set_id`, `fields`, and one `units` entry per graduate carrying a
    **1-based `unit_index`** (Q14's folder index, which T8 zero-pads), `field_values`, the
    substituted `canvas_json`, and `design_id`/`entry_id` as provenance rather than as things to
    read back. Self-contained for the same reason `stole_layout.freeze_style` is — production never
    dereferences a live row. `product_snapshot` gains the same facts in miniature (`set_id`,
    `fields`, `unit_count`) so the §11 admin table and the documents need not open `design_json`.
    Every existing consumer (`orders._item_detail`, `proof._out`, `production._order_facts`) reads
    the snapshot by key and is untouched; an ordinary configured line freezes byte-identically to
    before, which the pre-existing exact-equality test still asserts.
  - **Two decisions taken with the product owner this session** (see "Phase 6 decisions"):
    a roster a cart line is sold against **may not be emptied** (`personalization.set_in_cart`,
    422), and **checkout closes the class link** (`entries_open = false`).
  - **Q20 confirmed rather than assumed:** `services/inventory.py` decrements by `OrderItem.quantity`
    at `in_production`, and that quantity is now the row count, so sixty names is sixty stoles off
    the shelf with no inventory change at all. Asserted in a test because this is the first time
    that number is large enough for an off-by-one to empty a shelf.
  - **Tests:** new `tests/personalization_factory.py` (the three-place cut, the real Cairo binary
    and its hash, the Rule-4 rows, and the master/roster helpers — the `stole_factory.py` precedent),
    then **+10 in `tests/test_cart.py`** and **+6 in `tests/test_checkout.py`**. `make lint` green;
    `make test` **936** backend (up from 920) + **215** frontend green.
  - **And run live on `nibras_scratch`** (`make scratch-reset` + `make dev-api-scratch`, a real
    cookie jar and CSRF token) on the seeded THREE_PLACE / White stole: 60 names in, 3 flagged at
    35.33 / 24.15 / 20.71 mm; **one** cart line at `item_type: personalized`, quantity **60**,
    unit price 165 000 (150 000 base + 10 000 sublimation + **5 000 personalisation**), line total
    9 900 000; a quantity beside the set refused and `PATCH` refused with `cart.quantity_derived`;
    the roster cut to 58 and the cart following it to 58 with no request; `PUT /rows []` refused
    with `personalization.set_in_cart` while the roster kept its 58; a blanked name refusing
    checkout as `{"code": "personalization.row_field_empty", "row": 7, "field": "name"}` with the
    cart intact; then **`NB-2026-0001`, 60 x 165 000 + 15 000 shipping = 9 915 000**, `entries_open`
    false, all 60 rows carrying distinct `design_id`s, 60 `Design` rows present, and every frozen
    unit canvas equal to the `Design` row it was written to. **Rule 3, the harsh version:** the
    master's canvas emptied and every roster row rewritten *directly in the database*, and the
    order's `design_json` came back **byte-identical** (same md5), unit 1 still reading سارة.
- **T6 (Phase 6) — bulk pricing: quantity tiers on configured lines + `personalization_fee`**
  (2026-08-31). The phase's inherited debt, cleared: **both of §4's unbuilt terms now exist.**
  `apply_quantity_tier` had never applied to a configured stole (`_price_design_line` was
  `unit_price * quantity + setup_fee`) and `personalization_fee` had never existed at all, so §7
  item 5 — "the class order is priced with its quantity tier and its personalisation fee" — had
  nothing under it. A configured line is now
  `base_price + quantity_tier + method_surcharge + printed_area_cost + press_pass_cost +
  personalization_fee`, per unit, itemised. Nothing about the cart, checkout or the row *count*
  moves here (T7).
  - **`StoleStyle.product_id`** (nullable FK → `product`, `ondelete="SET NULL"`, migration
    `a3c5e7b9d1f4`) — the phase's only schema change (Q2), and the edge that makes §4's "tiers come
    from `PriceTier` rows" literally true for a design. A design references a `StoleBase`, which
    had no product, so there was no ladder to read. The shop now edits a class order's volume
    breaks in the catalogue CRUD it already has. **Unset → no tiers, which is exactly the pre-T6
    behaviour**, so the migration cannot move a price on its own. SET NULL rather than the
    configurator's usual RESTRICT: a style whose product is deleted still cuts stoles, it only
    stops having a volume break. Carried to the pricing service on
    `ValidatedDesign.tier_product_id` — resolved off a row the validator has already loaded, so
    the ladder costs one indexed read and no extra join.
  - **The tier moves the `base` term and nothing else** (Q3). The method surcharge, the inked area
    and the press passes are per-unit consumption that does not fall because sixty were ordered — a
    vinyl colour is still cut, weeded and pressed sixty times — so tiering them would hand the
    customer a volume discount on ink and press labour. Asserted explicitly
    (`test_tier_moves_the_base_term_only`, with the area term deliberately switched **on**, since
    that is the term most easily tiered by accident) because it is the part of this task a reader
    doubts.
  - **The ladder is read as the *shape* of the break, not as an absolute price** — a refinement of
    Q3 taken with the product owner this session, and the one thing live verification forced. Q3
    said the tier *replaces* `base`; that was written before the pair/cut mismatch was visible. A
    configured stole's price hangs on the **pair** (style × colour, the 2026-08-28 "price on the
    pair" decision) while a `PriceTier` ladder hangs on the **cut**, so an absolute band silently
    overrules the more specific row: on `nibras_scratch` the seeded Maroon standard stole, which
    carries a deliberate 10 LYD colour premium, priced *identically to White* — and it did so at
    **quantity one**, where there is no volume at all. So
    `adjustment = tier_price(quantity) − tier_price(lowest band)`: the pair keeps its own price and
    the ladder moves only what a break is for, by the same money whichever colour is chosen. The
    reference is the ladder's **lowest** band (its price before any discount), whether or not that
    band starts at 1; a quantity matching no band adjusts by nothing, which is the existing
    gap-in-the-ladder rule unchanged. See "Deviations from spec" — `PriceTier.unit_price` now means
    absolute on the catalogue-variant path and relative-to-the-list-band on the configured path,
    and that divergence is the cost of the fix.
  - **`pricing.component.quantity_tier` is a signed component.** The break is itemised beside the
    pair's list price rather than folded into a quieter `base`, because a breakdown whose job is to
    say *why* it costs what it costs should not hide the reason the price fell. It is the first
    negative `PriceComponent.amount` in the project — noted in `schemas/pricing.py` so a renderer
    does not assume components are positive — and the components still sum to `unit_price`
    (asserted). It is **absent, not zero**, at a quantity the ladder does not discount.
  - **`pricing.personalization_fee`** (Q4) — a flat per-**unit** charge on every line carrying a
    personalisation set, itemised as its own component, read from a `Setting` row and seeded at
    5 LYD as demo data (Rule 4: raising the row moves the quote with no deploy, asserted in a test
    and live). Not conditional on the names actually differing: sixty rows is sixty designs to
    derive, validate, render and file whether or not two graduates share a name. Absent row = 0.
  - **Naming a set is the only thing the client gets to say about it** (Rule 2/3).
    `QuoteDesignLineRequest.personalization_set_id` is re-resolved through
    `personalization.get_set` under the caller's ownership, so **a foreign set answers the same
    generic 404 as a missing one** (`personalization.set_not_found`, wired at `api/pricing.py`) —
    never a quote that quietly drops the fee (§13.1, reject rather than silently correct). The row
    *count* is not read here either: a personalised line's quantity is server-derived at the cart
    (Q5, T7).
  - **`_tier_for` is now shared** by the catalogue path (`_resolve_unit_base`) and the configured
    path (`_configured_tier_adjustment`), so "a quantity in a gap between tiers matches nothing"
    cannot come to mean two different things in two places. What the matched price *means* is what
    differs, and only there.
  - **Seed:** `pricing.personalization_fee`, and the **STANDARD** cut wired to the existing
    `custom-graduation-stole` product, whose 120 / 105 / 90 LYD ladder was seeded in Phase 1 and has
    been unread ever since. Only that cut is wired, and that is a shop decision rather than a
    technical one — a three-place stole is three pressings and a band is one, so how steeply each
    cut discounts is a different question per cut. (`personalization.max_rows`, which the phase plan
    put here, was already seeded at T5.) Two message keys in both locales; the frontend needed no
    component change — `CartLineItem` / `PricePanel` already resolve a component code to its
    `Cart.components` key and `Intl.NumberFormat` already renders a negative amount.
  - **Verified:** `make lint` green; `make test` **920** backend (up from 910, +10 in
    `tests/test_pricing.py`) + **215** frontend green — the tier boundary asserted at **49/50** the
    way the Phase-2 tier tests assert theirs, the fee absent from a line carrying no set *while the
    rate row is non-zero*, a style with no product priced identically at 1 and 60, and every
    pre-existing pricing test untouched and green. **And run live on `nibras_scratch`**
    (`make scratch-reset` + `make dev-api-scratch`, a real cookie jar and CSRF token): White and
    Maroon standard stoles quoted at 1 / 9 / 10 / 49 / 50 — the premium intact at every quantity and
    the break identical for both — a 60-row-capable set adding exactly 5 LYD × 60, the same quote
    without the set carrying no personalisation component, the fee following its `Setting` row from
    5 to 9 LYD with no restart, and both an unknown and a foreign set answering
    `personalization.set_not_found`.
- **T5 (Phase 6) — the personalisation set API: create, replace rows, per-row verdicts**
  (2026-08-30). The seam T1–T4 were built for: the class roster becomes something a browser can
  actually call, so §7 item 2's *"upload a CSV/XLSX **or** fill an inline table"* and item 3's
  *"per-row preview with warnings"* are live behaviour rather than four services nothing reaches.
  Session-scoped exactly like `/designs` — CSRF-guarded, guest or registered owner, and **a foreign
  set answers the same generic 404 as a missing one**, the anti-enumeration boundary designs and
  assets already hold. No price, cart or checkout is touched (that is T6/T7).
  - **`app/api/personalization.py`** (new, prefix `/personalization-sets`) — `POST ""`,
    `GET /{id}`, `PUT /{id}/rows`, `GET /{id}/rows`, `POST /{id}/import` (multipart). Registered in
    `app/main.py`. **`PUT /rows` is the one write path**: inline entry and a reviewed import both
    land there, so there is exactly one place a row becomes a stored row and one set of rules it
    passes. `POST /import` only *reads* the file — it parses (T4), measures (T3) and hands the
    table back for review; nothing about the set has changed when the response is written (Q16).
  - **`app/services/personalization.py`** grew its second half. The T1 primitives (`fields_in`,
    `substitute`) stay pure above a divider; below it live `create_set` / `get_set` /
    `replace_rows` / `verdicts_for` / `parse_import`, the owner scoping and the `Setting` reads.
    A set **reuses `services.design.DesignOwner`** rather than declaring a third owner type: it is
    created from a design the same owner owns, and `create_set` resolves the master through
    `design_service.get_design`, which is what gives the foreign-master 404 for free. The set's
    `share_token` is minted here and is **its own**, never the master's (Q11).
  - **`app/schemas/personalization.py`** (new) — the preview and the committed table share
    `PersonalizationRowOut`, so T12 renders one component for a table it is reviewing and one it
    has saved. `PersonalizationRowsOut` carries `flagged_count` and `blocks_checkout`: the two
    numbers the table header shows, and the ones the §15 acceptance counts.
  - **`design_validation.resolve_geometry()` + `DesignGeometry`** (new, public) — the layout,
    fonts, clip-art geometry and image metadata a design must be *measured* with, raising the same
    `design.*` codes. `validate_design` is deliberately **not** refactored onto it: its check order
    is load-bearing (the first failure is what the customer is told), and hoisting `_panels_of`
    above the §5.8 / §5.4 checks would change which code a doubly-broken design gets. Also
    `_threshold_mm` → **`threshold_mm`** (public), so the row verdicts read
    `configurator.min_text_height_mm` through the validator's own reader and "no row means the hard
    tier is off" means one thing in both places (Rule 4).
  - **Six refusals, each with its own code** (§13.1 — reject, never silently correct):
    `personalization.set_not_found` (404, never 403), `master_has_no_fields`, `too_many_rows`,
    `unknown_field`, `cell_too_long`, `rate_limited` (429), plus `import_<cause>` from T4's parser
    carrying the **row and column** it sits at. A master whose font or stole has since gone stale
    keeps its own `design.*` code — the rows are fine, the design they would print from is not.
  - **Verdicts are re-measured on every read, never stored.** A verdict depends on the master's
    geometry and on `configurator.min_text_height_mm`, both of which the shop can change after the
    row was typed; a cached verdict would be a promise about a stole nobody can keep. Cost is T3's
    measured budget — one scene build per request plus a shaping advance per row, not a scene build
    per row — which is why `GET /rows` is rate-limited alongside the writes on one per-IP budget
    (`personalization_rate_limit_max`, default 20/min, §13.4) and the cheap `GET /{id}` is not.
  - **Three decisions taken with the product owner before any code** (see "Phase 6 decisions"):
    the import preview carries verdicts, not just parsed rows; a row carrying an undeclared key is
    **refused naming it** rather than silently trimmed; and `personalization.max_rows` (200) and
    `personalization.max_cell_length` (200) are **seeded now**, in `scripts/seed.py`, because T5 is
    the first code that reads them (the phase plan had put them in T6).
  - **Verified:** `make lint` green; `make test` **910** backend (up from 896, +14 in
    `tests/test_personalization_api.py`) + **215** frontend green. The acceptance shape is asserted
    **at the API boundary**, not in the service: sixty names over HTTP → sixty verdicts →
    **exactly three flagged**, and the three are the long ones, each carrying the size it will be
    pressed at. **And run live on `nibras_scratch`** (`make scratch-reset` + `make dev-api-scratch`,
    a real cookie jar and CSRF token): a three-place stole with a name field on the 450 × 450 back
    yoke at 40 mm, 60 rows in, 3 flagged at 35.33 / 24.15 / 20.71 mm, a UTF-8-BOM CRLF CSV
    previewed with its warnings while the stored table stayed at 60, and the three refusals
    answering `import_unknown_column` (row 1, column `الاسم`), `unknown_field` and a 404 for
    another session.
- **T4 (Phase 6) — CSV / XLSX import: parsing only** (2026-08-30). §7 item 2's other half of
  "supply the variable data": a class representative sends whatever their phone's spreadsheet app
  exported, and this turns those bytes into the rectangular table T5 stores and T3 judges — **or
  refuses them with a specific code** (§13.1, Rule 3). Pure, DB-free and HTTP-free, the posture
  `core/svgclipart`, `core/imagetype` and `core/fonttype` already take at the other upload
  boundaries, which is what lets every hostile and clumsy shape be exercised from bytes alone.
  Nothing is reachable over HTTP yet — T5 opens `POST /personalization-sets/{id}/import`.
  - **`app/core/tabular.py`** (new) — `parse_table(data, *, fields, max_rows, max_cell_length,
    max_bytes) -> ParsedTable`, plus `TableRejected` carrying `code`, `detail`, and the `row` /
    `column` the failure sits at. Nine codes, one per cause: `too_large`, `not_tabular`,
    `unknown_column`, `duplicate_column`, `missing_column`, `empty`, `too_many_rows`,
    `cell_too_long`, `malformed` — surfaced by T5 as `personalization.import_<code>`, the shape
    `ClipArtRejected` established at the admin boundary.
  - **`openpyxl>=3.1`** joins the backend dependencies (Q7), used **only** in `read_only=True` +
    `data_only=True`: the sheet is streamed rather than loaded, and a formula yields the value
    Excel **cached** — it is never evaluated. A formula no spreadsheet has opened has no cached
    value, reads as an empty cell, and becomes T3's `row_field_empty` rather than a broken import.
  - **The format is what the bytes are** (§13.6). ZIP magic → XLSX, OLE2 → refused with *"re-save
    it as .xlsx"* (the mistake a rep actually makes), otherwise text → CSV. A `.csv` whose bytes
    are a ZIP is read as a workbook and a `.xlsx` that is really text is read as CSV; the filename
    is never consulted. A NUL in the decoded text is the tell that cp1256 was willing to "decode" a
    binary file, and refuses it.
  - **The decoding ladder is UTF-16-BOM → `utf-8-sig` → cp1256**, and the order is the point:
    `utf-8-sig` covers both plain UTF-8 and the BOM Excel writes on an Arabic Windows (consumed, so
    no BOM glyph leaks onto the first header), while **cp1256 is last because it decodes almost any
    byte sequence** — trying it earlier would turn a UTF-8 file into mojibake instead of failing.
    The delimiter is sniffed across `,;\t`, because Windows exports CSV with the locale's list
    separator and that is `;` on an Arabic install.
  - **Two decisions taken with the product owner** (see "Phase 6 decisions"): every column must
    name a declared field, refused by name rather than guessed at; and a cell past
    `personalization.max_cell_length` (default 200) refuses the file rather than being truncated.
  - **Bounded while reading, not after** (§14). `max_bytes` before a parser sees anything;
    `max_rows` raises on the row that exceeds it, before it is kept; the cell cap raises on the
    cell. The XLSX reader takes only `len(fields) + 1` columns, so a 16 384-column sheet is not
    walked, and **a run of 100 blank rows ends the read** — which is what bounds a decompression
    bomb that declares a million-row sheet dimension in a few kilobytes.
  - **What it refuses to decide.** Blank rows are skipped as spreadsheet padding, a short row's
    absent cells become `""`, and every returned row carries every declared field. Whether an empty
    cell, a long name or an undrawable character is acceptable stays entirely with T3 — this module
    answers only *"is the file readable"*.
  - **Verified:** `make lint` green; `make test` **896** backend (up from 861, +35 in
    `tests/test_tabular.py`) + **215** frontend green. The claims are asserted against bytes, not
    fixtures-by-eye: a UTF-8-BOM/CRLF Arabic export resolves its header with no BOM leak, its
    cp1256 twin parses to the identical rows, a 10 000-row file raises `too_many_rows` **with
    nothing returned** (a parser that quietly keeps the first 200 is a class order with 9 800
    graduates missing), a formula cell with a cached value yields the cache and never the formula
    text, and the §15 acceptance's own 60-row shape parses to 60 rows keyed by field.
- **T3 (Phase 6) — row verdicts: fit, font coverage, empty cells** (2026-08-30). §7 item 3, the
  server's answer to *"will this graduate's name print"*. Pure — no ORM, no HTTP, no rendering —
  so the thing that decides what a hundred strangers' names do to a garment is exercisable
  exhaustively without a database. Three of §7 item 3's four checks; the fourth, the **row count**,
  belongs where rows arrive (`personalization.max_rows`, Q8, T4/T5).
  - **`app/services/personalization_rows.py`** — `field_slots()` resolves the master once,
    `verdict_for_row()` / `verdicts_for_rows()` judge each row. Four codes:
    `personalization.row_field_empty`, `row_unsupported_characters`, `row_text_shrunk` (warning),
    `row_text_overflow` (error). A `RowVerdict` carries its issues, a derived `status`
    (`ok` | `warning` | `error`), `blocks_checkout`, and **`fitted_sizes`** — object index → the
    font size T7 bakes into the derived canvas (Q10).
  - **The room a name has is the panel's run, capped by where the field sits** (decided with the
    product owner 2026-08-30 — see "Phase 6 decisions"). Recorded there rather than only here
    because it is the one modelling choice in the task.
  - **Two overflow tiers, meeting exactly at `configurator.min_text_height_mm`** (Q9). A name that
    fits only by shrinking but stays at or above the minimum is a warning the representative may
    accept; one that cannot fit even at the minimum is a row error carrying the size it *would*
    have needed. A blocked row's `fitted_sizes` records the **floor**, not the unusable size, so a
    T13 preview shows the smallest legible type rather than a hairline. The seeded minimum is 0,
    which turns the hard tier off — absent configuration is a shop state, not a customer error,
    the same reading `design_validation._threshold_mm` already gives a missing row (Rule 4).
  - **The shrink is solved, not searched.** A run's advance is *proportional* to the font size —
    harfbuzz advances are font units and Fabric's `charSpacing` is 1/1000 **em**, so the tracking
    scales too — which makes the fitted size `size × room / advance` in closed form. Verified by
    re-measuring, with at most three hair's-breadth nudges so a float's last bit cannot leave a
    name a micrometre over the platen. A test asserts the result is the **largest** size that fits,
    not merely a safe one.
  - **An empty cell is an error, not a warning** (decided with the product owner 2026-08-30).
    `substitute()` leaves an unfilled field exactly as the master drew it, so a blank cell does not
    print blank — it prints the *placeholder*. A stole reading "اسم" is unfixable once the press has
    closed.
  - **Every problem in a row is reported at once**, unlike `design_validation`, which stops at the
    first failure. The validator guards one submission and should name the most actionable thing;
    the representative is fixing a table of sixty and wants the whole row in one pass.
  - **`unsupported_characters()` in `render/shaping.py`** — the shaped run's `.notdef` glyphs
    (glyph id 0, fixed by the OpenType specification), mapped back through the existing
    `_cluster_spans` to the **source characters**, distinct and in source order. §7 item 3 is only
    actionable if the customer is told *which* characters to change; and a cmap lookup cannot say
    which characters a failing ligature swallowed, which is why this asks the shaper.
  - **`app/core/textfit.py`** — the backend twin of `frontend/lib/canvas/text-fit.ts`, carrying
    `platen_run_length` (the twin's `fitBoxWidth` is deliberately **not** ported: sizing the derived
    box is T7's). `tests/test_textfit.py` ports the frontend test's cases so the tiers agree
    numerically. Not in the phase plan's file list; added because the fit decision needs the
    editor's own number and a second copy of it is how two tiers drift.
  - **`render/scene.py`: `_resolve_direction` → `resolve_direction`, `_letter_spacing_mm` →
    `tracking_mm`** (public; no behaviour change). A name is measured with the direction and the
    tracking it will be *drawn* with, read from the renderer rather than restated. Renamed rather
    than merely un-underscored because `letter_spacing_mm` is also the keyword every call site
    passes, and a module function of that name shadows itself at the one place that calls it.
  - **Measured cost.** `field_slots` builds **one** scene for the whole set (~99 ms cold while the
    sfnt is parsed, 0.1 ms warm); each row then costs a shaping advance only. **60 rows in 0.71 ms;
    200 rows — Q8's cap — in 1.97 ms**, against the ~3.5 s Q8 projected from a scene build per row.
    A loose 1 s ceiling is asserted in the tests as a regression guard against that build creeping
    back per row, not as a benchmark.
  - **Verified:** `make lint` green; `make test` **861** backend (up from 815) + **215** frontend
    green. The §15 acceptance's own shape asserted at this level: sixty rows in, sixty verdicts out,
    **exactly three flagged**. The measurement is proved to be harfbuzz and not `len()` by a
    lam-alef string — eight characters shaping into four ligatures — measuring 103.0 mm against
    155.2 mm for eight characters that do not ligate, with the verdicts following the ink.
- **T2 (Phase 6) — `PersonalizationSet` + `PersonalizationEntry` + migration + the cart FK**
  (2026-08-30). The storage layer under §7: T1 taught the server how to *fill in* a field, T2 gives
  it somewhere to keep the roster. Schema only — two tables, one activated foreign key, a
  hand-written additive migration (`f7a1c4e6b9d2`), and tests. Nothing is reachable over HTTP yet
  (T5 opens the routes, T6 prices the line, T7 materialises the derived designs).
  - **`personalization_set`** — one class order: `master_design_id` (RESTRICT — a set is meaningless
    without the design it derives from, and the master outlives it, the same edge
    `design.stole_base_id` has), the `user_id` / `session_id` guest-owner pair `Design` and `Cart`
    already use, `share_token`, `entries_open`.
  - **The set carries its own `share_token`, never the master's** (phase-6 Q11). A design token opens
    the *editor* on a whole design; a class link opens a *name form* only. Different capabilities,
    different audiences, and revoking one must not revoke the other.
  - **No owner-present CHECK, deliberately** — unlike `Cart`, like `Design`. `Cart.user_id` is
    CASCADE, so a deleted account takes the cart with it; a SET NULL owner column *plus* an
    owner-present CHECK would make deleting a registered user fail on every set they own. Ownership
    is a service-layer boundary (T5, where a foreign set 404s like a foreign design), not a DB one.
  - **No `quantity` column** (Rule 2 / Q5). A personalised line's quantity *is* its row count,
    derived server-side. A stored copy could disagree with the table, and "sixty names at
    quantity 2" is a state with no correct reading.
  - **`personalization_entry`** — one graduate: `set_id` (CASCADE), `row_index` unique within the set
    (§7 item 6's zero-padded folder index is derived from it, Q14), `field_values` JSONB, `source`,
    and `design_id` **SET NULL** — null until checkout materialises the unit (Q6), and SET NULL
    rather than CASCADE because losing a derived design must never delete a graduate out of the
    roster.
  - **The cart FK is activated, CASCADE** (decided with the product owner 2026-08-30). The column
    has been a bare, FK-less UUID since Phase 2 T1. CASCADE mirrors `cart_item.design_id`: a
    personalised line's identity *is* its set, so a line whose roster is gone is unfulfillable and
    goes with it. SET NULL was rejected — it would silently turn a sixty-stole line into a one-stole
    line of the master, which is a price change nobody asked for (Rule 2).
  - **The §3 XOR is untouched.** A personalised line carries `design_id` = the **master** *and*
    `personalization_set_id` = the set; `ck_cart_item_variant_xor_design` is between *variant* and
    *design*, so it holds exactly as written. Asserted both ways: the constraint text does not
    mention the new column, and a real line carrying both flushes cleanly.
  - **`entries_open` defaults to open** (decided with the product owner 2026-08-30). The token is
    unguessable and only reaches classmates when the representative deliberately shares it, so "open"
    and "closed-until-shared" behave identically; the representative closes entries once the roster
    is complete. Asserted through the **server** default, not the Python one.
  - **Two naming corrections the phase plan did not anticipate**, both found by writing the tests:
    the values column is **`field_values`**, not `values` (SQLAlchemy's `ColumnCollection` already
    has a `.values()` method, so `table.c.values` silently yields the *method* — a column of that
    name is unreachable through the metadata API); and the entry-source enum member is
    **`EntrySource.import_`** with the value `import`, since `import` is a Python keyword. The column
    is built with `values_callable` so the database stores `import` — the first enum in the codebase
    where name and value differ, and there is a DB test that reads the stored string back as raw SQL
    to prove it.
  - **Verified:** `make lint` green; `make test` **815** backend (up from 798) + **215** frontend
    green. Migration round-trip on a throwaway database: `upgrade head` from empty, `downgrade base`
    leaving only `alembic_version` and **zero orphan PG enum types**, then `upgrade head` again —
    plus a single-step down/up on the seeded scratch DB, which is the one that exercises the
    downgrade with a live `cart_item` FK in place. 10 new DB tests assert the relational edges
    against real Postgres (missing master refused, set delete taking its rows and *only* its rows,
    derived-design delete nulling the link, row_index unique per set but not across sets, share
    token unique, cart line cascade), 7 new metadata tests the shape. deps: —
- **T1 (Phase 6) — personalised fields: the shared reader, server-side substitution, validator
  rules** (2026-08-30). Phase 6's first task and the primitive every later one stands on: a way for
  a text object to say *"I am the name field"*, and a way for the server to fill it in. Backend plus
  the frontend twin; nothing is reachable over HTTP yet.
  - **The canvas carries a key, never the substituted text** (Rule 3, phase-6 Q1) — the same shape
    `clipArtId` and `curvature` established in Phase 5. `core/fabric.PERSONALIZATION_FIELD_KEY`
    (`personalizationField`) plus `personalization_field()` and `is_field_key()`; the substituted
    string is written server-side from a validated row value (T7), so a customer can never author
    what a field prints, only say which field an object is.
  - **The key syntax is `^[a-z][a-z0-9_]{0,31}$`** — the key is *machinery*: it identifies one field
    across the canvas, the row table, the derived design and, via §7 item 6, a production folder
    name, so it stays ASCII and free of anything a path or a header would escape. Recorded in the
    docstring so **T4 cannot inherit the wrong assumption**: an imported sheet headed `الاسم` is
    expected, and mapping that header onto a key is the import step's job — nothing may assume
    header == key.
  - **`services/personalization.py` (new, pure)** — `fields_in()` and `substitute()`. Deep-copies,
    so one master feeding sixty rows cannot leak the first graduate's name into the second;
    substitutes **every** object carrying the key, because a stole hangs as two panels and the name
    belongs on both (Q1 — a key names a *field*, not an object); leaves a key absent from the values
    alone, because an empty cell is a row verdict §7 item 3 requires the customer to *see*, not
    something a substitution quietly papers over; and guards on `is_text` so a stray key on a clip-art
    path can never have `text` written onto it.
  - **Four validator rules, each with its own code** (§13.1 — reject, never silently correct),
    checked immediately after the object-type check because "can this be personalised" is the same
    kind of structural question as "can this be printed": `design.field_on_non_text`,
    `design.field_key_invalid`, `design.field_per_char_styles`, `design.too_many_fields`.
  - **The per-character-styles rule is an addition beyond the phase plan's three codes, and it is
    necessary.** Fabric indexes `styles` by character position, so substituting a different name
    moves the styling onto arbitrary letters — a design that validated, priced and froze, then
    printed wrong. §5.8 item 1 already requires uniform styling; the existing validator enforced it
    only for *Arabic* content (`ARABIC_PER_CHAR_STYLES`), so a Latin master with per-char styles was
    accepted. A field needs the rule whatever the script, because its text is not what was typed.
    Changes behaviour for no existing design — none has fields.
  - **The field cap is a `Setting`** (`personalization.max_fields`, seeded at 5), read exactly the
    way `configurator.max_vinyl_colors` is, default standing in when the row is absent or malformed
    (Rule 4). It counts **distinct keys, not objects**, so the two-panel name is one field.
  - **A two-tier divergence found and closed while writing the tests — the reader must not
    stringify.** The first cut coerced any non-string claim with `str(value)` / `String(value)`.
    `str(True)` is `"True"`, which fails the key syntax; `String(true)` is **`"true"`, which passes
    it** — so `{"personalizationField": true}` would have been a valid field to the editor and a
    malformed one to the validator: the same design, two answers. Both tiers now read a non-string
    claim as the **empty key**, unusable everywhere by construction. The near-miss has its own test
    on each side rather than only a comment. This is precisely what the twin-parity discipline
    exists for, and it was caught by the frontend test failing, not by review.
  - **Verified, and the guards checked for vacuity.** The substitution claim is asserted by
    *diffing* the derived canvas against the master — identical but for the substituted `text` —
    rather than by reading the interesting object. Two mutations were run to prove the tests bite:
    making `substitute` stop after the first match fails
    `test_every_object_carrying_the_key_is_substituted` (the two-panel bug), and widening the
    frontend key pattern fails the parity test. `make lint` green, `make test` **798** backend
    (+55) + **215** frontend (+25) green.
  - **Deliberately not done:** `StoleCanvas`'s `CUSTOM_PROPS` is untouched, so the property does not
    yet serialise — that belongs with T10's field-marking control, which is also what will add any
    `Configurator.errors.*` string. No message-file changes: all four codes are structurally
    unreachable from the UI, the same reason `design.unsupported_object` and `design.arabic_curved`
    carry none today.
  - **Files:** `backend/app/core/fabric.py`, `backend/app/services/personalization.py` (new),
    `backend/app/services/design_validation.py`, `backend/scripts/seed.py`,
    `frontend/lib/canvas/fields.ts` (new), `frontend/lib/canvas/fields.test.ts` (new),
    `backend/tests/test_personalization.py` (new), `backend/tests/test_design_validation.py`,
    `backend/tests/test_seed.py`. deps: —
- **T15 (Phase 5) — Phase-5 verification + docs + BUILD_STATE** (2026-08-29). The phase's closing
  task: prove §15's acceptance on a running system, write down what Phase 5 established, and record
  the state. Feature code was limited to **Q16** by the phase plan; two live defects surfaced during
  the run and were fixed, because the acceptance could not otherwise pass.
  - **§15 Phase-5 acceptance — run live, end to end, and it passes.** SPEC asks for *"a customer
    designs a complete stole on a phone, using clip art and rotated Arabic text, without desktop
    assistance"*; `phase-5.md` adds *ordered, proof-approved and manufactured*, because the artefacts
    are the only real proof the phase did not outrun its pipeline. Both halves were run on
    `nibras_scratch` after `make scratch-reset`, through `make dev-api-scratch` +
    `make dev-worker-scratch` (CONVENTIONS §3/§7).
    - **The editor half, 20/20, driven entirely by touch** at a Pixel-5 viewport (393 × 727,
      `dir=rtl`) in headless Chrome for Testing 151. Taps are touch events, the pinch is a two-finger
      `Input.dispatchTouchEvent` sequence over CDP, and the run asserts **zero mouse presses** —
      compatibility mouse events after a tap are counted and ignored, because a real phone fires
      those too; what a phone never produces is a pointer event of type `mouse`. The path: pick a cut
      and a colour → vinyl auto-selected from the stole's `allowed_methods` → insert the graduation
      cap → add text, tap it twice to open Fabric's editor, type `خريجو 2026` → rotate → recolour to
      a second stocked vinyl → save → add to cart → checkout → order.
    - **Every §15 clause has its own check.** The clip-art object carries `clipArtId=1`, not path
      data (Q3). The text object is at 90° (the panel's own side default — §15's "rotated"). The
      curve slider is `disabled` with the explanation carrying **both languages in one string**,
      Arabic-first on `/ar` and English-first on `/en` — verified by resuming the saved design in the
      other locale on the same phone. The pinch takes the zoom 0.2576 → 0.9790 while
      `canvas.toJSON()` stays **byte-identical** (1674 bytes) and the viewport matrix stays
      `[0.979, 0, 0, 0.979, −182.753, −565.063]` — uniform scale plus translation, Rule 6 by
      construction.
    - **Rule 2 observed, not asserted from the client.** Adding the second vinyl colour moved the
      server-computed price from 132,000 to 137,000 dirham, entirely through the press-pass component
      (7,000 → 12,000). The cart page shows the itemised server breakdown; nothing client-side
      computes it.
    - **The shop half, 16/16, ending in artefacts that were measured.** Bank transfer verified →
      `payment_confirmed`; production generation **refused with 409 `production.proof_not_approved`**
      before the gate; proof sent; the customer approved on the **token alone** — no session, no
      CSRF, no account; generation accepted; the scratch worker rendered. Out of the one-click ZIP
      (268,195 bytes), re-parsed rather than eyeballed (CONVENTIONS §7): `cut_1_c9a227_left.svg` and
      `cut_2_c0392b_left.svg`, each **250 mm × 1600 mm**, each carrying **exactly one fill** and
      **no `<text>` and no `@font-face`** — glyph outlines only, which is what a cutter can consume.
      Plus the weeding guide at 250 × 1644 mm and the proof and job sheet as A4 PDFs.
    - **What the run does not prove, stated plainly.** It is Chromium-on-Linux. **Q2 — the Safari
      desktop + iOS shaping gate — remains open and is now a launch gate rather than a background
      risk**, because §15's own acceptance is designing on a phone and on iOS every engine is WebKit.
      No Apple hardware became available during the phase (ADR-001 updated to say so). The §14
      "interactive in 3 s on a mid-range Android over 4G" device claim and the sublimation
      colour-table calibration likewise still need hardware.
  - **Defect found and fixed #1 — a configured stole could not be seen in the cart, and the cart page
    would not load at all.** `frontend/lib/api/cart.ts` `cartItemSchema` required
    `variant_id` / `product_id` / `product_slug` / `variant_sku` / `variant_attributes`, but the
    backend's `CartItemOut` has made all five nullable since Phase 3, because a **design line carries
    the design identity instead**. So the 201 from `POST /cart/items` failed Zod validation, the
    promise rejected, and the customer saw "حدث خطأ ما" for an item that *had* in fact been added —
    and from then on `GET /cart` failed the same way, so the cart page showed a generic error
    forever. Both were reproduced live before the fix. The mirror now matches the server contract
    (nullable variant fields, plus `item_type`, `design_id`, `stole_base_id`, `method`,
    `thumbnail_url`), and `CartLineItem` renders a design line properly: the stole name, and the
    print method where a variant line shows its SKU, rather than interpolating `null`. This is a
    **Phase-3-era regression that nothing caught** — it is precisely the gap the missing §14
    Playwright harness would have closed (recorded under Known gaps).
  - **Defect found and fixed #2 — `tsc --noEmit` had been failing on `main`.**
    `lib/canvas/curve.test.ts:257` passed `GraphemeBBox[]` where `readonly PlacedGrapheme[]` was
    wanted; Fabric types the three placement fields optional because a *flat* textbox never writes
    them. Nothing caught it: `make lint` ran eslint only, which does not typecheck, and vitest
    transpiles without checking. The filter is now a type guard (which is the honest expression of
    what it does), and **`make lint` runs `npm run typecheck`** so a TypeScript-strict project
    (CLAUDE.md) can no longer carry a type error indefinitely.
  - **Defect found and fixed #3 — a latent flake in the test suite.** `tests/test_production._seed_order`
    numbered its orders `NB-2026-{uuid4() % 10000}`, and `order_number` is uniquely indexed. The new
    Q16 test is the first to seed **two** such orders inside one transaction, which raised the
    collision odds enough to hit a real `IntegrityError` on a full-suite run (and only sometimes —
    three subsequent runs were clean, which is what a flake looks like). Now a module-level
    `itertools.count(5000)`: unique by construction, and starting high so a seeded order can never
    meet the `NB-2026-0001…` a real checkout allocates from `OrderNumberCounter` in the same test.
  - **Q16 — §11's print-method filter on the order queue** ("filterable by method, so the vinyl
    operator sees only vinyl jobs"), the only feature code this task was scoped to carry. Print
    method is not a column: checkout freezes it per line into `OrderItem.design_json`, which is the
    **same field `services/production` renders from**, so the operator's filter and the renderer
    cannot disagree about what a job is. `_has_print_method` is an EXISTS over the relationship (an
    order with two vinyl lines is still one row), applied to the counts *and* the list exactly as
    `payment_method` already was. A standard catalogue line has `design_json = NULL` and is therefore
    excluded by any method filter — right, because it is not a print job. The queue row also carries
    `print_methods`, so a filtered queue says what it was filtered on; the labels reuse the existing
    `Configurator.method.*` keys rather than adding a second admin-only translation to drift from
    them. Verified twice: a new API test (three orders — vinyl, sublimation, catalogue), and live on
    the scratch queue during the acceptance run.
  - **Docs.** `docs/ARCHITECTURE.md` now describes **through Phase 5**: a new "Rich design tools"
    section covering the capability registry as an *enforced* invariant (with the concrete failure it
    closes — an order quoted, paid and frozen for a design the renderer refuses), a table of the four
    new object types across all three tiers, why clip art is a reference and why a stroke costs a
    press pass, undo/redo and templates as one `loadFromJSON` mechanism, and the viewport matrix that
    cannot record a moved object; plus the extended `Setting` list and the `printed_area_cost` term.
    `docs/CONVENTIONS.md` gains **§8 "Rich design tools (Phase 5) — realised patterns"** (Working
    agreement → §9, Commands → §10). `docs/decisions/ADR-001-arabic-text.md`: the curved-Arabic item
    was already closed on 2026-08-24 and needed nothing; the *Safari/iOS* item gained a dated Phase-5
    status. `SETUP.md`: the phase note said **Phase 1**, and the prerequisites never mentioned the
    Cairo/Pango system libraries `make install` has needed since Phase 4 (`cairosvg`) and the `canvas`
    dev dep — a clean machine following that file would have failed at `make install`. Both fixed.
  - **`.env.example`: checked key by key against `core/config.py` and complete** — Phase 5 added no
    configuration key at all, because its tunables are `Setting` rows (Rule 4). Deliberately
    untouched rather than churned.
  - **Files:** `backend/app/services/admin_orders.py`, `backend/app/schemas/admin_order.py`,
    `backend/app/api/admin/orders.py`, `backend/tests/test_admin_orders.py`,
    `frontend/lib/api/cart.ts`, `frontend/components/cart/CartLineItem.tsx`,
    `frontend/lib/api/admin-orders.ts`, `frontend/lib/api/queries.ts`,
    `frontend/components/admin/orders/AdminOrderQueue.tsx`, `frontend/lib/canvas/curve.test.ts`,
    `frontend/messages/{ar,en}.json`, `backend/tests/test_production.py`, `Makefile`, `SETUP.md`,
    `docs/ARCHITECTURE.md`,
    `docs/CONVENTIONS.md`, `docs/decisions/ADR-001-arabic-text.md`, `docs/BUILD_STATE.md`. deps: all.
- **T14 (Phase 5) — mobile: touch handling, bottom-sheet toolbar, and the §14 budget** (2026-08-29).
  §14's three demands for this surface — "mobile-first", "functional touch handling — pinch-zoom,
  drag, and a bottom sheet toolbar rather than a desktop side panel", and "interactive within 3
  seconds on a mid-range Android device over 4G. Lazy-load Fabric and the clip-art library" — the
  last of which is a device claim this environment cannot make, so it became a budget that fails the
  build instead.
  - **Q12 resolved — one responsive `ToolPanel`, not a second mobile tree.** `ToolPanel.tsx` is a
    shell that renders `children` exactly once: a static side column from `md` up (`md:static
    md:order-1 md:flex-1`), a `fixed inset-x-0 bottom-0` sheet with a collapsible body below it. The
    tools inside do not know which one they are in and were not modified. The sheet's handle is
    `md:hidden` rather than conditionally rendered, so crossing 768 px does not remount the control
    tree and lose, say, a half-typed clip-art search. Open by default, because before a stole is
    picked the panel *is* the page — the style, colour and template pickers all live in it.
  - **Q14 resolved — an enforced bundle budget plus a documented Lighthouse target.**
    `frontend/bundle-budget.json` carries the numbers and, in a `_why` block, the reasoning;
    `frontend/scripts/bundle-budget.mjs` runs `next build`, streams its output through unchanged,
    parses the route table and **exits non-zero** on a breach; `make build-web` calls it, so `make
    build` is the gate. Measured at this commit: `/[locale]/configure` **14.9 kB** route JS /
    **165 kB** first load, shared **103 kB**, against budgets of 22 / 180 / 115. Verified by
    lowering the ceiling to 100 kB and re-running: `make build` exited 2 naming the route and the
    overage. The first-load ceiling is the load-bearing one — Fabric alone is ~350 kB, so a
    regression that pulls it (or the clip-art / template / image chunks) into the initial download
    clears the budget by a wide margin rather than creeping past it. `make lighthouse-configure` is
    the timing half: mobile form factor, simulated throttling, run on demand against a production
    build. Deliberately **not** a dev dependency and **not** in `make test` — it needs a Chrome on
    the box and is not reproducible across machines, and a number measured on a desktop over
    localhost would be worth nothing.
  - **Pinch-zoom and two-finger pan are viewport-only, and that is Rule 6 made structural.**
    `lib/canvas/viewport.ts` is pure and off-DOM (CONVENTIONS §3, the `bounds.ts` pattern): it owns
    the fit sizing, the pinch/pan maths and both clamps, and **every function returns
    `[z, 0, 0, z, tx, ty]`** — a uniform scale plus a translation, a matrix with nowhere to record a
    moved object. So `canvas.toJSON()` is byte-identical across a zoom by construction rather than
    by discipline, and the tests assert the shape for gestures nobody thought to try. Pinch and pan
    are one function: the scene point under the pinch midpoint is held under it as the midpoint
    moves, so fingers that spread are a zoom, a midpoint that travels is a pan, and the ordinary
    gesture — always a bit of both — needs no arbitration. Zoom is clamped to
    `[fit, fit × 4]`; the *clamped* ratio anchors the translation, so a pinch past a stop keeps
    panning instead of sticking. Single-finger touches were left entirely to Fabric, which already
    maps them to drag / scale / rotate — §14's "drag" needed no new code, only bigger handles.
  - **Three real mobile defects closed, all found by reading the canvas rather than from the task.**
    (1) `MAX_DISPLAY_WIDTH = 360` was a fixed constant and the pad was *added* on top of it, so the
    canvas element rendered up to 384 px wide inside a 328 px content box on a 360 px phone — the
    page scrolled sideways. It is now sized from the frame's measured `clientWidth` with the pad
    taken *out* of the space available, and a `ResizeObserver` (plus a `window.resize` listener, for
    the height-only changes a mobile URL bar makes that no observer on the frame would report)
    re-fits on rotation. (2) There was no way to magnify at all: a 250 mm platen in ~330 px makes
    10 mm lettering about 13 px tall. (3) The §5.4 print-area guides were stroked at `1.5 / scale`
    mm — right at the fit scale, wrong at any other, so at 4× the dashed border would have been a
    6 px band over the ink it exists to bound. `restrokeGuides` now divides by the *live* zoom after
    every viewport change.
  - **Two documented touches into Fabric's internals, both required for a correct pinch.** The
    listeners sit on Fabric's own wrapper div in the **capture** phase — the only place a two-finger
    gesture can be taken cleanly, since Fabric binds `touchstart` on the inner upper canvas and,
    from the first touch onwards, `touchmove`/`touchend` on the *document*. (a) `endCurrentTransform()`
    is public but dereferences the protected `_currentTransform` without a null check and there is
    no public way to ask whether a drag is in flight, so the guard reads that one field; the drag is
    **committed** rather than dropped, because finger one may genuinely have moved the object and
    `object:modified` is what records it in the §5.3 history and re-quotes. (b) Fabric enters text
    editing when a tap *ends* on an already-selected textbox, and the release finishing a pinch is
    such a tap as far as it can tell — it never saw the moves we swallowed, so its click flag is
    still set. Clearing the object's `selected` flag at gesture start makes that release re-select
    instead of opening the on-screen keyboard; the next real tap still edits.
  - **The final release is deliberately allowed through, and this is the subtle one.** A pinch
    swallows every touch until the last finger lifts (a finger left behind by a half-released pinch
    would otherwise hand Fabric a drag whose start it never saw, and the object would jump by the
    whole gesture's travel) — but the *final* `touchend` is not stopped. Fabric's own `_onTouchEnd`
    is what removes the document listeners it added and clears `mainTouchId`; swallow it and that id
    stays stale, every later single touch fails Fabric's "is this the main touch" test, and dragging
    an object stops working for the rest of the session.
  - **A re-fit resets the zoom rather than preserving it.** A frame of a different size shows a
    different amount of stole, so carrying the old magnification across would mean guessing which
    part of the design the customer was looking at. The "reset view" control is rendered only while
    zoomed — a customer who pinches in otherwise has no way back — and is driven imperatively; the
    only thing flowing the other way is a boolean the gesture handler pushes into React, canvas →
    React like every other sync.
  - **§12 on the surface where it bites.** The sheet mirrors with `dir` purely by using logical
    properties, so there is nothing in it to flip by hand; the canvas inside the page does not
    mirror. `inset-x-0` and `bottom-0` are axis-neutral and block-axis, so neither is a Hard Rule 5
    violation. New keys: `Configurator.canvasView.{reset,zoomHint}` and
    `Configurator.toolPanel.{title,expand,collapse}`, Arabic and English.
  - **Not re-done here:** §14's lazy loading already landed with the tasks that introduced each
    surface — `StoleCanvas` is `dynamic(…, { ssr: false })` from `ConfiguratorCanvas`, and the
    clip-art picker, the template picker and the image tool are each `dynamic()` in
    `ConfiguratorView`. T14 documents the budget those imports buy and makes a regression fail the
    build.
  - **Files:** `frontend/lib/canvas/viewport.ts` + `viewport.test.ts` (new, 15 tests),
    `components/configurator/ToolPanel.tsx` (new), `StoleCanvas.tsx`, `ConfiguratorView.tsx`,
    `messages/{ar,en}.json`, `frontend/bundle-budget.json` + `scripts/bundle-budget.mjs` (new),
    `frontend/package.json`, `Makefile`. deps: T5, T6, T7, T10, T12, T13.
  - **Handed to the shop, both needing hardware this environment does not have:** the real-device
    "interactive in 3 s on a mid-range Android over 4G" measurement, and the still-open **Q2**
    Safari-desktop/iOS shaping gate. §15 named T14 as the place to run `spike/arabic-canvas.html`
    plus the shipped editor *if any Apple hardware became available during the phase*. None did, so
    it stays exactly what it was: a pre-launch gate held by the shop, with `HarfbuzzShaper` ready at
    the `TextShaper` seam. This matters more now than it did at Phase 3 — §15's Phase-5 acceptance
    is designing on a phone, and on iOS every browser engine is WebKit.
- **T13 (Phase 5) — undo / redo: a bounded serialised stack** (2026-08-29). §5.3, verbatim: *"a
  bounded stack of serialised canvas states (cap at 30 entries), not via mutation replay"*. The
  `history: { canUndo, canRedo }` stub that had sat in the store since Phase 3 is now a real derived
  fact.
  - **Why serialised states and not replay, stated once in the module.** This editor's gestures are
    not individually invertible: a drop re-stamps the panel's defaults, a rotation re-fits the box
    against a different run length, a text edit re-wraps and re-clamps, and the §5.4 snap-back can
    move an object the customer never touched. Each of those is a *consequence* the canvas applies
    after the fact, so the only honest thing to step back to is the whole state. §5.3 had already
    decided this; `lib/canvas/history.ts` records why.
  - **It hangs off the sync that already existed.** The 300 ms debounced `canvas.toObject(CUSTOM_PROPS)`
    is serialised **once** per window and handed to both consumers — the store's quote-feeding
    snapshot and the stack. That is §5.3's "capture on the same events that drive the sync", and the
    coalescing comes free: a burst of typing is one entry, not one per keystroke. Because the
    snapshot is `toObject`, every `excludeFromExport` scene layer is already absent, so no §5.6
    preview object can reach the stack (Rule 1).
  - **A restore is the resume path, not a second mechanism.** `loadCanvasJson` gained a mode:
    `"replace"` (resume / carry-across / template) re-seeds the stack at the loaded design;
    `"restore"` (undo/redo) does not. Both run `applyLoadedDesign`, so a restored canvas gets the
    §5.6 scene re-seated behind it, the runtime state a snapshot cannot carry (control visibility,
    the soft-wrap bypass, the panel defaults) put back, and a re-clamp to the platen — and its
    trailing sync is what re-syncs `usedColors` and re-quotes.
  - **Two independent guards on capture, both load-bearing, both mutation-tested.**
    - *Suppression while restoring* (§5.3's own wording). A restore's `loadFromJSON` fires
      `object:added`/`object:removed`, which schedules the ordinary sync; recording it would push
      the **pre-undo** state back onto `past` and empty `future`. The customer would see redo grey
      out one tick after every undo, with nothing on screen to explain it. Only an *effective*
      undo/redo arms the flag, so a no-op undo at the bottom of the stack cannot lie in wait and
      swallow the next real edit.
    - *An unchanged design is not an edit.* The canvas syncs on every add, and the §5.6 preview
      assets add themselves whenever they finish decoding — so without this the editor came up with
      a no-op undo step already on the stack.
    Each was deleted in turn and the suite re-run: mutant 1 (drop the suppression) fails 5 tests,
    mutant 2 (drop the unchanged check) fails 2, and no test fails for both. Writing that check is
    what caught the first draft of the *pure* suppression tests being useless — they captured a
    byte-identical snapshot, so the unchanged-design check swallowed it and the suppression went
    untested. They now capture a re-stamped snapshot, which is what `applyLoadedDesign` actually
    leaves on the canvas.
  - **Tested at both levels, per the T12 lesson.** `history.test.ts` (12 cases) drives the pure
    stack as *sequences* of the calls the canvas makes — the 35-edits-then-30-undos cap from the
    phase-5 verify, redo invalidation, the restore tail, the oldest-end eviction. `history-restore.test.ts`
    (4 cases) drives the **real pinned Fabric** in Node with the events wired, because "what
    `loadFromJSON` does to the canvas's own event stream" is exactly the class of question T12's
    verification got wrong by not wiring them. It pins that `loadFromJSON` fires the events that
    drive the sync, that a `toObject` snapshot round-trips stably (an entry that drifted would make
    every undo land somewhere slightly different), and that a delete and a move walk back to where
    the customer left them.
  - **Q13 — resolved: canvas state only, cap 30; a style or method change clears the history, a
    colour change does not.** The first two halves are the recommended answer. The third is a
    deliberate refinement of it: Q13 was written before the stole was split into style + colour
    (2026-08-28), and only the **style** half remounts the canvas. So a style change clears the
    stack for free (it lives with the canvas instance); a **method** change clears it explicitly
    from `MethodSelector` — Q13's own rationale, that an older snapshot restored after a switch to
    vinyl would resurrect objects in colours the method forbids — at *both* sites the method can
    change, the button and the auto-switch effect. A **colour** change clears nothing: it remounts
    nothing, changes no platen and invalidates no snapshot, and the design itself deliberately
    survives it (the 2026-08-27 fix). Clearing there would destroy the customer's undo history for
    a swatch click that costs them nothing else.
  - **Template loads reset the stack** (Q13 is silent on them). A template also switches the stole
    and the method under the design, so undoing across one would restore coordinates drawn for a
    different platen while the configuration stayed switched.
  - **Rule 6 holds by construction.** The stack lives inside the canvas mount effect, not in the
    store; only two booleans travel, canvas → store, pushed after every capture and restore and
    guarded on a real change (zustand hands out a fresh object on every `set`, and an unguarded push
    would re-render the toolbar three times a second while the customer types). The buttons and the
    keyboard shortcuts call the imperative `CanvasController`. No new `useEffect` writes Fabric from
    store state.
  - **Shortcuts stand down inside a field.** Ctrl/⌘+Z, Ctrl/⌘+Shift+Z and Ctrl+Y are ignored when the
    event target is an `input`/`textarea`/`contenteditable` — which is what leaves the browser's own
    character-level undo in charge while a Fabric textbox is being edited (Fabric edits through a
    hidden `<textarea>`). Reverting the whole canvas because someone wanted the last three letters
    back would be the more surprising behaviour by far.
  - Files: new `frontend/lib/canvas/history.ts` + `history.test.ts` + `history-restore.test.ts`;
    new `frontend/components/configurator/HistoryControls.tsx`;
    `frontend/components/configurator/StoleCanvas.tsx` (capture in the sync, the `"restore"` load
    mode, `undo`/`redo`/`clearHistory`), `frontend/lib/canvas/controller.ts`,
    `frontend/lib/store/configurator.ts` (`setHistory`, `HistoryFlags`),
    `frontend/components/configurator/MethodSelector.tsx`, `ConfiguratorView.tsx`,
    `frontend/messages/{ar,en}.json` (`Configurator.history`).
  - `make lint` green; `make test` 742 backend + **175** frontend (159 + 16) green; `make build`
    green, `/configure` at 14.5 kB. (A pre-existing `tsc --noEmit` error in
    `lib/canvas/curve.test.ts` — Fabric's `GraphemeBBox.renderLeft` being optional — is untouched by
    this task and predates it; confirmed by re-running against a stashed tree.)
- **Fix (against T12) — a template load painted the stole silhouette over the design** (2026-08-29).
  Reported from the live editor: after loading a template the text object was there and selectable,
  but its glyphs were invisible, at **every** stole colour, and the colour picker appeared to do
  nothing.
  - **What was on top of the text was the stole.** After a template load the scene came out as
    `… DESIGN DESIGN silhouette silhouette fold fold contact contact guide guide contact contact` —
    every §5.6 layer present **twice**, with the second, opaque, stole-tinted silhouette above the
    design. That is why no stole colour helped: changing it recoloured the very thing covering the
    text.
  - **Cause: Fabric's stacking calls are unconditional.** `sendObjectToBack` and
    `bringObjectToFront` are `removeFromArray` + `unshift`/`push`, and `removeFromArray` no-ops on
    an absent object — so **calling either on an object the canvas does not hold adds it**.
    `loadFromJSON` clears the canvas and then adds the design objects one at a time, each firing
    `object:added` → `restack()`, which ran while the scene objects were out of the canvas and put
    them back; `applyLoadedDesign`'s `addScaffold()` then added them again (`canvas.add` of an
    object already present pushes a second reference to the same instance, and it is drawn twice).
  - **This was the same trap twice.** T12 identified it for the placeholder rects and gated them on
    `placeholderLive` — and left the three preview layers exposed to it. So the ordering policy and
    its containment checks now live in a module of their own, `lib/canvas/scene-stack.ts`
    (`restackScene` + `addMissing`), stated in terms of what the canvas *currently holds*.
  - **Tested off-DOM against a fake with Fabric's real semantics**, traps included — a tidier fake
    would prove nothing, since the bug *is* those three calls behaving surprisingly. 7 cases,
    including the full sequence (composite live → template load → scaffold re-seated) and an
    explicit assertion that no scene layer ever sits above a design object. Writing them caught a
    second, latent ordering fault: sending a layer's members to the back in order **reverses the
    layer**, invisible only because a layer's members are disjoint today (one silhouette per panel).
  - Why T12's own verification missed it: the off-DOM replay done at the time called `restack()`
    only for an explicit text add, never wiring it to `object:added` — so it never reproduced the
    one path that matters, a restack firing *during* `loadFromJSON`. The new test wires it.
  - Files: new `frontend/lib/canvas/scene-stack.ts` + `scene-stack.test.ts`;
    `frontend/components/configurator/StoleCanvas.tsx` (`restack`/`addScaffold` delegate to it).
- **Fix (against T11/T5) — side-panel text now runs along the strip, and the seeded templates are
  legible** (2026-08-29). Reported from the live editor: "the template should have text ready on
  them, but nothing appears on the three templates."
  - **The templates were never empty.** `POST /designs/from-template` returned both text objects
    with correct coordinates, and the editor loaded them. They rendered at **10.4 px, in the top 3%
    of a 664 px canvas** — invisible in practice on a white stole. Not a T12 regression and not the
    load path; verified by replaying the real payload onto the composite at the editor's own display
    scale (540 x 1600 mm at scale 0.4).
  - **Root cause: the editor was not honouring `ALONG_LENGTH`.** `backend/app/core/panels.py`
    defines it as *"a side print: the text is turned 90° and runs down the strip, so the run it has
    to fit is the panel's height"*, `panels.ts` repeats it, and `text-fit.platenRunLength` is built
    on it — but `applyPanelDefaults` set the angle from `store.textAngle`, which started at **0**.
    So side-panel text laid out horizontally across a 250 mm strip, bounded by the cross axis
    instead of the 1600 mm run, and `SINGLE_LINE_AUTOFIT` then shrank it further to dodge a wrap.
    The seed's 26 mm was a symptom: at 250 mm wide, "Class of 2026" *cannot* be much bigger.
  - `defaultTextAngle(panel)` in `lib/canvas/panels.ts` (pure, tested — including a check that it
    agrees with `platenRunLength` about which axis bounds the run). `textAngle` becomes
    `number | null`, null meaning "whatever this panel implies"; the customer's own choice still
    wins once made, and the canvas pushes the first panel's default out at mount so the toolbar's
    rotation control is not showing 0 while `addText` creates text at 90 (canvas → store, Rule 6).
  - **A second defect, found while fixing the first: a loaded design lost its rotation.**
    `applyLoadedDesign` re-stamped the angle on every object, so a design saved at 45° came back
    straightened and a template could not express a rotation at all. The angle is design data the
    payload owns, so the load path now preserves it (`preserveAngle`); a horizontal panel still
    forces upright, because that is the panel's rule rather than a preference.
  - **Templates re-seeded** (`backend/scripts/seed.py`): authored as side prints — `angle: 90`,
    50 mm on the strips (the size the editor itself starts new text at) and 45 mm on the yoke, the
    run anchored to centre the line across the strip's width. `test_seeded_templates_are_loadable_designs`
    still passes, so every re-seeded template validates through the real validator.
  - Left alone: the picker tiles still show a named grey tile rather than a preview, because all
    three seeded templates have `thumbnail_url: null`. That is T11's deliberate choice — real
    template thumbnails are a shop deliverable, and a fake preview would misrepresent the product.
- **T12 (Phase 5) — layered stole preview with the multiply texture overlay** (2026-08-29). §5.6 has
  said since the spec was written that a flat fill "looks synthetic and undersells the product", and
  the configurator had been rendering exactly that: one `Rect` per panel, filled with the stole's
  hex, with the design floating on a solid colour field. The editor read as a diagram of a stole
  rather than a stole. This is the three-layer composite §5.6 actually asks for.
  - **The composite, per panel** (`frontend/components/configurator/StoleCanvas.tsx`): an SVG
    silhouette tinted from `stole_base.hex`; the fold/shadow overlay drawn over it with
    `globalCompositeOperation = "multiply"`; the dashed print guide; the design; and then a second,
    weaker pass of the **same** overlay on top. One overlay asset serves every colour, as §5.6
    requires, and that works because the asset is authored **near-white** — multiply against white
    is a no-op, so it darkens where a fold is and leaves the tint alone everywhere else. Measured on
    the real assets: a white stole reads 193–231, a dark navy `#0b1f3a` shifts only ~14 levels. A
    mid-grey asset would have washed every colour out and made the dark stoles unreadable.
  - **§5.6's layer 3 is a second overlay pass, not an opacity on the design** — a Rule 1 decision,
    not a stylistic one. §5.6 words it as "the customer's design objects on top, with a subtle warp
    or opacity treatment". `opacity` is a *serialized* Fabric property: writing it onto a customer's
    text would carry a preview effect into `canvas.toJSON()`, through the §13.1 validator and into
    the §6 production render, where it would come out as a faded print. Drawing the same folds again
    above the design gets the identical read — the folds darken the lettering exactly as they darken
    the cloth around it — while touching no design object at all. Confirmed with the product owner
    before implementation.
  - **Rule 1, verified rather than asserted.** Every object the preview builds is
    `excludeFromExport: true`, which the sync loop, the remount staging (`canvas.toObject`) and
    `deriveUsedColors` already skip. Replayed through fabric's node build — init, assets arriving,
    a text object added, then a `loadFromJSON` template load — `canvas.toObject().objects` is
    `["Textbox"]` at every step. No silhouette, no image, no `globalCompositeOperation`.
  - **Z-order is stated, not inherited from add order.** The assets resolve at an arbitrary moment,
    possibly after a design has already loaded, so "last added is on top" is not a usable rule here.
    A `restack()` seats each layer explicitly and the `object:added` handler re-runs it for
    non-scaffold adds, so a text object added later cannot land above the contact pass. Two traps
    found and closed while building it: `addScaffold()` — which `applyLoadedDesign` re-runs after
    *every* `loadFromJSON` — would re-add the retired placeholder rects, and `sendObjectToBack`
    `unshift`s unconditionally, so calling it on an object the canvas no longer holds silently puts
    it back. Both are gated on one `placeholderLive` flag. The four-state sequence was replayed
    off-DOM: exactly one of each layer per panel after a template load, design still beneath the
    contact pass.
  - **The overlays are clipped to the silhouette's own shape** (a clone, `absolutePositioned`).
    `multiply` against the transparent canvas outside the silhouette paints the overlay's bare grey —
    an artefact the current rectangular placeholder happens to hide and shaped artwork would not.
    Clipping is what makes Q10's "replacing the two files is the whole change" true for a real
    outline rather than only for a rectangle.
  - **The flat `Rect` survives as a placeholder and a fallback.** It paints immediately, is removed
    the instant the silhouette is in, and is *kept* if the SVG fails to parse — so a shop that drops
    in a broken asset degrades to the pre-§5.6 look, not to an empty canvas.
  - **Q10 — resolved: placeholders, with real artwork as a pre-launch shop deliverable.** Nobody has
    produced stole artwork, and building the compositing against placeholders is correct; pretending
    the placeholders are the product is not. `frontend/public/stole/` holds a plain silhouette SVG
    and a procedurally-generated fold PNG (24 KB, 8-bit greyscale), emitted by
    `frontend/scripts/gen-stole-assets.mjs` (`npm run gen:stole-assets`, pure Node — the PNG encoder
    is ~40 lines over the built-in `zlib`, so a placeholder costs the project no dependency). The
    script exists so "these are placeholders" is a fact anyone can re-derive rather than a claim in a
    comment. `public/stole/README.md` states the deliverable and the five things a replacement must
    satisfy. The only thing the code knows is the two paths, in
    `frontend/lib/canvas/stole-preview.ts`.
  - **One asset, two very different panels.** `fitToPanel` stretches non-uniformly, deliberately: a
    side strip is 250 × 1600 and the back yoke 450 × 450 — a 6.4:1 against a 1:1 — and §5.6 requires
    one overlay for every stole, so no single asset preserves both aspects. Soft gradients and simple
    outlines survive the stretch; the README says so. Per-panel-role artwork would be a code change,
    not an asset swap.
  - **A colour click still does not remount the canvas.** The 2026-08-27 Rule-6 exception carries
    over from the flat backdrop to the silhouette: the tint arrives as a *prop from TanStack server
    data*, never from the store, so there is no store→Fabric path. `tintSilhouette` recurses, because
    setting `fill` on a `Group` does nothing — Fabric renders a group by rendering its children. A
    `stoleHexRef` covers the race the flat rect never had: a swatch clicked *while* the assets are
    decoding would otherwise have been overwritten by the mount-time colour when they landed.
  - Files: new `frontend/lib/canvas/stole-preview.ts` + `stole-preview.test.ts` (6 tests — the fit on
    both seeded panel shapes, the placed origin, the zero-size guard, and a guard on the Q10 two-file
    contract), new `frontend/public/stole/{silhouette.svg,fold-overlay.png,README.md}`, new
    `frontend/scripts/gen-stole-assets.mjs`, `frontend/package.json`,
    `frontend/components/configurator/StoleCanvas.tsx`, and `ConfiguratorCanvas.tsx` (the
    `backdropHex` prop is now `stoleHex` — the old name had stopped being true).
  - **Not done, on purpose:** no garment margin around the print area. The silhouette covers exactly
    the panel rect, the extent the flat backdrop occupied; giving the cloth a border beyond the print
    area would change what `canvasSize` spans and the viewport maths with it. §5.6 does not ask for
    it.
- **T11 (Phase 5) — templates: model, admin CRUD, and customer load** (2026-08-29). *Backend
  complete; §11's admin **screen** for template CRUD is unbuilt and deferred to Phase 7 — see
  "Known gaps / deferred". The customer-facing half (loading a template in the editor) ships here.*
  §5.7's last
  unbuilt design asset, and the one that is pure catalogue content rather than a drawing tool: a
  `DesignTemplate` is a stole design the shop authored, and loading one is the fastest path from
  "I want a stole" to a priced cart line.
  - **A new table, and a §3 deviation** (Q9, recorded below). §3 names no template table. Flagging
    `Design` rows was the alternative and was rejected: it would put shop content in the
    customer-designs table and make `user_id` nullability and `share_token` mean two different
    things depending on the row.
  - **Promoted from a saved design, never from a posted canvas** (decided with the product owner,
    2026-08-29). `POST /admin/configurator/templates` takes a **`design_id`**; the server reads that
    row's stole, method, canvas and thumbnail. So shop catalogue content cannot carry client-supplied
    geometry (Rule 3), and the admin workflow is the obvious one — design it in `/configure`, then
    promote it. Two gates before the row exists: no customer **image** objects (an `UploadedAsset` is
    scoped to the session that uploaded it, so a template referencing one is one nobody could load —
    refused at authoring time with `admin.template_image_not_supported` rather than shipping a row
    that fails for every customer who clicks it), and the source must pass the **real validator**,
    whose `design.*` code is returned verbatim so the admin is told what to fix.
  - **The template wins** (product owner, 2026-08-29). Loading one switches style, colour **and**
    method to the ones it was drawn for, so the whole library is browsable at any time rather than
    filtered down to whatever the customer clicked first. The alternative — offering only templates
    matching the current selection — hides most of the library behind a choice the customer has not
    made yet. Work already on the canvas is named and confirmed away first, on the same terms as a
    style switch.
  - **The copy is server-side, and validated like any other save.** `POST /designs/from-template`
    takes only an id. It is deliberately `services/design.create_design` underneath, so the
    stole-active check, the method-allowed check and the full §13.1 re-validation are *the same
    code*, not a second implementation: a template whose stole was retired, or whose vinyl colour
    ran out, is rejected with the specific `design.*` code a hand-made design would get. The result
    is a **new row the customer owns**; there is no FK back to the template, because the design is a
    copy — which is what lets the shop edit or retire a template without reaching into work already
    saved.
  - **Only offerable templates are listed.** `GET /configurator/templates` requires the template,
    its stole, and both halves of that stole (colour and style) to be active, *and* the template's
    method to still be in the fabric's `allowed_methods`. Both filters answer one question — can a
    customer load this? — so a card that would answer 422 on click is never drawn. Cards carry no
    `canvas_json`: the design arrives only when a template is chosen (§14).
  - **`CanvasController.loadDesign` — the piece that is easy to get wrong.** `ConfiguratorCanvas`
    keys the canvas on **`style.id`**, so a template drawn for the cut the customer is already using
    causes **no remount**, and the existing `pendingResumeJson` path would silently never run. The
    controller gained an imperative `loadDesign` (Rule 6 — a click handler, not an effect), and the
    mount path's post-load block was extracted into one `applyLoadedDesign` both callers share, so
    "a design has just been loaded" has exactly one definition. The picker branches on three real
    states: a different cut (stage + switch, the canvas remounts and consumes it), the same cut with
    a live canvas (load in place), and the same cut with no canvas yet — the customer's *first*
    action being a template — which stages it for the mount like a resume.
  - **Seeded templates are placed from the platen, not from constants.** `_seed_templates` positions
    text against each stole's own `StolePanel` rows via `stole_layout.layout_of_stole`, so a shop
    that re-measures its platens gets templates that still sit inside them. `test_seed` runs the
    **real validator** over all three, which is what turns that from a claim into a check —
    hardcoded coordinates would drift off the print area the first time a panel changed size.
    `thumbnail_url` is left null and the picker renders a named tile: template artwork is a shop
    deliverable, and a fabricated preview would misrepresent the product.
  - Files: new `app/models/template.py`, migration `c1e4a7b9d2f5`, new
    `frontend/components/configurator/TemplatePicker.tsx`; `app/core/fabric.py` (`_objects` promoted
    to the shared `canvas_objects`), `app/services/admin_configurator.py`,
    `app/api/admin/configurator.py`, `app/services/configurator.py`, `app/api/configurator.py`,
    `app/services/design.py`, `app/api/designs.py`, `app/schemas/{admin_configurator,configurator,
    design}.py`, `scripts/seed.py`, `frontend/lib/api/{configurator,designs,queries}.ts`,
    `frontend/lib/canvas/controller.ts`, `frontend/components/configurator/{StoleCanvas,
    ConfiguratorView}.tsx`, `frontend/messages/{ar,en}.json`, and tests in
    `test_{admin_configurator,configurator_api,designs,seed,models}.py`.
  - Verified live on `nibras_scratch`: a guest loaded a seeded template, edited it, saved, and the
    line priced at 130 000 dirham in the cart while the template row stayed byte-identical; an admin
    promoted that edited design to a new template and it appeared in the public list with its own
    category chip; deactivating the stole removed both templates built on it from the list and made
    loading one answer `design.stole_inactive`; promoting an off-platen design answered
    `design.object_out_of_bounds` and one carrying an image `admin.template_image_not_supported`.
    Migrations round-trip `upgrade head` / `downgrade base` cleanly on an empty database.
- **T10 (Phase 5) — image objects: validator rules, sublimation scene embedding, threshold
  background removal** (2026-08-29). T9 built the input half and deliberately stopped at the canvas.
  This is the commit that lets an image *be* a design object, and it is one commit because it has to
  be: T1's parity invariant says a type reaches the validator and the renderer together, so a rule
  and a builder for `image` land here or not at all.
  - **A reference, never an address** (decided with the product owner before implementation). The
    object carries `assetId`; Fabric's own `src` is what the *browser* fetches to draw the bitmap and
    **both server tiers ignore it entirely** — the validator resolves the row by id, the renderer
    reads bytes through `storage_key`. This is the exact `clipArtId` precedent (Fabric serializes a
    `Path`'s geometry too, and the server re-resolves it from the row), and it is *stronger* than
    matching `src` against `stored_url`, which was T9's stated plan: nothing anywhere dereferences a
    client URL, so the SSRF case is closed structurally rather than by recognising a bad address, and
    a design survives the shop relocating its storage. Demonstrated rather than asserted — every
    image fixture in the suite and the whole live walkthrough carry
    `src: "http://169.254.169.254/latest/meta-data/…"`, and the design validates, renders and prints
    correctly *with it there*. A forged `src` changes only what the customer's own screen draws; the
    server-rendered proof they approve at the §8 gate is built from the referenced asset.
  - **Owner-scoped, and that has a cost worth stating.** An image may only reference an asset this
    session owns, so `asset_owner` is threaded through `pricing.quote` to the quote, cart and
    checkout paths (the quote route gains an *optional* session; it stays unauthenticated). Four
    distinct failures — no `assetId`, a malformed one, an unknown id, and **another customer's** row
    — all answer one `design.image_asset_not_found`, because a distinguishable "exists but not
    yours" would make the public quote endpoint an enumeration oracle. **A design carrying an image
    cannot be quoted without an owner at all**, which is the safe direction and unreachable from the
    editor. Consequence, recorded as a deviation below: a design opened through its §3 `share_token`
    by a *different* session can no longer be quoted while it carries an image.
  - **The DPI floor is enforced at the placed size, which is the only size that means anything.**
    The same 1200 px file is 304.8 DPI across 100 mm and 129.7 across 235 mm; *scaling it up in the
    editor* is what makes it unprintable, so the check lives after the measurement and reads the
    placed size off the built scene. Under rotation that is **not** the bounding box — a 45°-turned
    100 x 66.7 mm image occupies a ~118 mm box and still prints 100 mm wide — so
    `design_metrics.ImagePlacement` reports the transformed basis vectors, which are
    rotation-invariant. Below the floor is a **block** (phase-5 Q7); `warn` between 150 and 300
    still prints, and surfacing that is the editor's job.
  - **A raster is ordinary ink for everything that already existed.** It is bounds-checked against a
    panel, assigned to a panel, and priced by area like any object — and the area term is where it
    shows: 100 x 66.7 mm of full coverage priced 333 dirham on the scratch run where the same design
    without it priced 0. That is §1 finding 3's point ("clip art and photographs make inked area vary
    by an order of magnitude") arriving in the quote.
  - **`Scene` grew a second kind of content, and the seams held.** `paths` is outlined vector
    geometry; `images` is raster. Keeping them apart is what makes `subset_by_color` — the vinyl
    separation — *structurally* incapable of putting a bitmap in a cut file, and `vinyl.py` raises
    loudly on top of that. The §6 mirror needed no special case: `transformed()` composes it onto
    each raster's placement matrix and a negative determinant flips the pixels. Emission interleaves
    images into the path list by `object_index` (an insertion, not a sort), so a design's z-order is
    honoured **and** an image-free scene emits byte-identically to before.
  - **`production` asked the wrong question.** Its per-panel loop skipped a panel with `not
    scene.paths`; a panel carrying only a photograph inks a great deal while emitting no path, so it
    would have been treated as blank and the customer would have received a plain garment. Now
    `scene.is_empty`.
  - **The §6 correction table applies to rasters too**, through the per-channel curve
    (`ColorCorrection.apply_raster`). The measured-swatch map stays fill-only and is documented as
    such: swatches name *design colours* a shop measured, and a photograph has none. The table ships
    identity, and identity returns the source object untouched — so the ordinary render **never
    decodes an image** and a decompression bomb never reaches the worker; only a calibrated shop
    reaches the decoder. Without this, a calibrated shop would press corrected text beside an
    uncorrected photograph on the same sheet with nothing in the artefact saying so.
  - **Background removal is twenty lines of Pillow and its limits are the feature** (phase-5 Q8).
    A pixel goes transparent when all three channels clear a threshold; both the flag
    (`configurator.background_removal`, shipping **off**) and the level
    (`configurator.background_removal_threshold`, 240) are `Setting` rows. It produces a **new**
    asset and retains the original, because the method is lossy and any design already referencing
    the original must keep rendering. On the scratch run a logo on white came back with 840 000 of
    960 000 pixels transparent and the mark itself untouched; a busy photograph came back with
    `{255}` as its only alpha — nothing removed. That second result is asserted in the suite as
    *behaviour*: it is the evidence Q8 named as the trigger for the Phase-7 model, not a defect.
  - **Verified live on the scratch API + worker** (`make scratch-reset`, `make dev-api-scratch`,
    `make dev-worker-scratch`, per CONVENTIONS §3/§7 — the walkthrough writes): a 1200x800 upload;
    the design quoted at 100 mm with a non-zero `printed_area`; `422
    design.image_not_allowed_for_vinyl` on vinyl; `422 design.image_resolution_too_low` at 235 mm;
    one `UPDATE setting SET value='400'` turning the *unchanged* 100 mm design from priced to
    refused and back with no restart (Rule 4); the missing / malformed / unknown / **second guest
    session's** asset all `422 design.image_asset_not_found`, and the same design with **no session
    cookie** likewise; removal `409` while off and `201` once switched on with the original still
    `200`. Then the whole §8 pipeline: save → cart → checkout → verify payment → proof. The proof
    PDF carries the 1200x800 raster and **no embedded font**, and the customer approved it. The
    sublimation transfer's media box is **256 x 1606 mm** (the 250 x 1600 platen + 3 mm bleed on
    four edges) and, walking the PDF's own CTM stack, the raster sits at **x 113.0–213.0,
    y 123.0–189.7 mm at 100.0 x 66.7 mm with a negative determinant** — the mirror-plus-bleed
    prediction (`x → 3 + 250 − x`) to the tenth of a millimetre.
  - **Also in this commit, because the feature is unusable without it:** nothing served the local
    storage root, so `STORAGE_LOCAL_BASE_URL` named a path that 404ed. Invisible while nothing had
    to *load* a stored file; fatal once Fabric must fetch a bitmap to draw it. A `StaticFiles` mount
    guarded on the local backend (§13.5/§13.6 remain Phase 7) — recorded as a deviation below.
  - `make lint` green, `make test` **726** backend (+39) + **143** frontend green, `make build`
    green.
- **T9 (Phase 5) — `UploadedAsset` + customer image upload with a DPI report** (2026-08-29).
  §5.7 lets a customer put their own image on a stole and states the manufacturing limit —
  *"minimum 150 DPI at placed size; warn below 300"*. Nothing could hold one until now. T9 is the
  input half: the table, the upload, and the measurement. **It deliberately stops short of the
  canvas** — an image cannot yet appear in a design, because T1's capability-parity invariant means
  the object type must reach the validator and the renderer in the same commit, and that commit
  is T10.
  - **The report is a function of the placed size, so it cannot be settled at upload.** The same
    1200 px image is 305 DPI across 100 mm and 122 DPI across 250 mm; *scaling it up in the editor*
    is what makes it unprintable. So `preflight_result` records what the **file** is — its pixels,
    the thresholds that were in force, and the same arithmetic inverted: the widest placement the
    floor allows (203.2 mm here) and the widest free of the warn (101.6 mm), which is exactly what
    the T10 editor needs to size and clamp the object on insert. The verdict comes from
    `GET /assets/{id}/dpi-report?width_mm&height_mm`, and again — this is the enforcing copy — from
    the T10 validator on every quote. A client that never calls the route cannot thereby submit an
    under-resolution design (Rule 3).
  - **Below the floor is a block, not a warning** (phase-5 Q7). §9 says preflight results are
    warnings, but §9 governs *upload products*; a photograph pressed at 120 DPI onto a stole is a
    reprint, and §5.4's "it must be impossible to submit" is a manufacturing principle, not a
    text-height one. `warn` between the two thresholds still prints.
  - **`effective_dpi` is the worse axis.** A placement stretched more in one direction is only as
    sharp as that direction, and that is the axis the press shows: 1200x240 px placed at 50x100 mm
    is 610 DPI across and 61 down, and it fails.
  - **Rule 4, demonstrated live rather than asserted.** The floor, the warn level and the byte cap
    are `configurator.min_image_dpi` / `warn_image_dpi` / `max_image_bytes`. On the scratch API, one
    `UPDATE setting SET value='400'` turned the *same stored asset at the same placed size* from
    `ok 304.6 DPI (floor 150)` to `fail 304.6 DPI (floor 400)` with no restart. Note the deliberate
    contrast with the §5.4 minimums, which ship at **0 = check off** because what is too small to
    press is measured on the shop's own equipment: 150 and 300 ship at the spec's numbers and a
    *missing row falls back to them* rather than disabling the check, because SPEC §5.7 states
    them — the same shape as `configurator.max_vinyl_colors`.
  - **§13.6, both directions.** The type is decided by `core/imagetype.sniff_image` — the seam the
    product-image, receipt and thumbnail paths already share — so a PNG renamed `photo.pdf` and
    declared `application/pdf` is accepted as `image/png`, and `not an image at all` renamed
    `logo.png` is `415`. The sniff only reads the first bytes, so a **truncated PNG gets past it**;
    Pillow then fails to parse the header and that is a `422 asset.unreadable`, not a 500.
  - **Nothing is decoded.** `Image.open` reads the header and stops, which is all the pixel
    dimensions need — so a decompression bomb never allocates. The byte cap bounds the *file* but
    not the pixel count, and a few megabytes of PNG can declare a gigapixel canvas.
  - **Guests can upload** (a deviation from §3, recorded below): `UploadedAsset` carries a nullable
    `session_id` beside `user_id`, mirroring `Design` (Phase-3 Q6). Requiring an account to place an
    image would put a login wall in the middle of the configurator when §13.8 permits guest
    checkout. A foreign asset returns the **same** `404 asset.not_found` as a missing one — the
    anti-enumeration boundary `services/design` already sets, verified live against a second guest
    session.
  - **`virus_scan_status` is `pending` and stays there.** ClamAV is Phase 7 (§9); the column exists
    so the scanner has somewhere to write, not because anything scans. Signed, expiring asset URLs
    (§13.5) are Phase 7 with it.
  - **Verified live on the scratch API** (`make scratch-reset` + `make dev-api-scratch`, per
    CONVENTIONS §3, since the walkthrough writes): a 1200x800 PNG → `201` with `virus_scan_status:
    "pending"` and a URL (no base64 in the body); the same bytes as `photo.pdf` → `201 image/png`;
    a text file as `.png` → `415`; 11 MiB against the seeded 10 MiB cap → `413`; the one asset at
    100/140/250 mm → `ok 304.6` / `warn 217.7` / `fail 121.9` DPI; a second guest session → `404`,
    byte-identical to the missing-id `404`. Migration `b4d6f8a1c3e5` round-trips
    `upgrade head → downgrade base → upgrade head` clean on an empty DB.
  - `make lint` green, `make test` **687** backend (+15) + **143** frontend green.
- **T8 (Phase 5) — curved text in the production render: glyphs along the path** (2026-08-28).
  T7 put the glyphs on the arc; T8 fixed *which* glyphs and *how far apart*. The line is now shaped
  **once**, as one harfbuzz run, and only then split into placeable pieces — so the kerning between
  neighbours and every cross-character ligature are already resolved before anything is positioned.
  - **The upgrade point T7 named, taken.** `_curved_line_paths` used to call `shape_text` on each
    grapheme, which is what Fabric's `_measureChar` measures with — correct as a mirror of the
    editor, wrong as a print file. Measured on the seeded Roboto at 20 mm: `AVATAR Wave` ran 4.2 mm
    long, `waffle AVATAR Wave` **5.9 mm** long, and `waffle` lost its `ffl` ligature entirely. §6
    makes this render, not the preview, what gets cut and pressed, so that error was going onto
    fabric.
  - **A new primitive, not a new geometry.** `shaping.shape_clusters` hands the string to harfbuzz
    whole and groups the shaped glyphs by **harfbuzz's own cluster** — so a ligature is one cluster
    covering several characters and a combining mark shares its base's — returning each with its own
    outlines (drawn from its own pen start) and its share of the run's advance. The arc's
    parameterisation is unchanged: anchors a step apart, each turned to its tangent, wrap-around
    past the path end, `_merge_line` collapsing the line into the one `ScenePath` §6's
    personalisation list needs. Only the steps changed, from isolated advances to real ones.
  - **`shape_text` and `shape_clusters` cannot drift**, because they share the pen: one private
    `_place_glyphs` walks the buffer and both draw the glyphs it positions, differing only in how
    many pens receive them. The invariant is asserted as exact equality, not a tolerance —
    `sum(cluster advances) − tracking == shape_text(...).advance_mm`, and the areas and contour
    counts sum too.
  - **Straight text is untouched, byte for byte.** The single-pen loop had to stay single-pen
    (per-pen output concatenates without a separator, so splitting the pens would change the `d`
    string). `test_a_straight_object_is_untouched_by_the_curve_branch` still passes unchanged, and
    the whole Phase-4 baseline with it.
  - **What the tests pin.** A 2 % arc must emit the *same contours, in the same order, at the same
    x* as the straight render of the same string (±0.5 mm) — one assertion that catches a lost
    ligature, a mis-ordered run and a drifted advance at once — with the 5.9 mm per-character drift
    asserted alongside so the test cannot pass if the measurement regresses. At full curvature the
    contour starts are projected back onto the arc and required to travel forward along it. The
    artefact level: a curved transfer PDF carries no `BT`/`Tj` and no embedded font, a curved cut
    SVG no `<text>` and no `textPath`, and the same curved scene's **proof mockup and cut file agree
    on the arc's proportions** — the customer approves at the §8 gate what the operator is handed.
  - **The editor is deliberately not touched.** Fabric still steps per character on screen, so a
    curved Latin line now sits a few tenths of a millimetre differently in the preview than on the
    artefact. That is the ordinary §5.5 two-tier divergence — *"where the two disagree, the server
    render is correct by definition"* — and the proof gate is what surfaces it before material is
    consumed. Re-parameterising Fabric's text-on-path would mean leaving the ADR-001 `shortCut` fast
    path the Arabic architecture rests on, for a preview-only gain.
  - **Verified** by the render pipeline directly (read-only, no HTTP, no data touched):
    `waffle AVATAR Wave` renders 36 contours curved and straight, max |Δx| 0.294 mm at 2 %,
    clusters `['w', 'a', 'ffl', 'e']`, one `ScenePath` carrying the whole line, a 21 KB cut SVG with
    zero `<text>`/`textPath` and a 6 KB `%PDF-1.7` transfer. `make lint` green, `make test` **672**
    backend + **143** frontend green.
  - Files: `backend/app/services/render/shaping.py`, `backend/app/services/render/scene.py`,
    `backend/tests/test_shaping.py`, `backend/tests/test_scene.py`,
    `backend/tests/test_sublimation.py`, `backend/tests/test_proof.py`.
- **T7 (Phase 5) — curved/arc text, Latin only: editor control, Arabic gating, path-aware bounds**
  (2026-08-28). §5.7's *"curve/arc along a path (very common on stoles)"*, end to end and
  **Latin only** (§5.8 item 4 — Q1, product owner 2026-08-24: curved Arabic is not demanded, so
  ADR-001 is not re-opened and there is no flag, no fallback and no branch for it anywhere).
  - **The canvas carries a number, not geometry.** A curved text object serializes a `curvature`
    percentage (`core/fabric.curvature`, tolerant + clamped, `bool`/NaN refused) and — incidentally
    — the `Path` Fabric drew it along. **Both tiers ignore that path** and re-derive the arc from
    the scalar plus the object's own box width. Same Rule-3 shape as phase-5 Q3's clip art, where
    the object carries a `clipArtId` and the server re-resolves the row's geometry: a customer
    cannot inject path data into a print file, and the arc the shop manufactures cannot drift from
    the arc the platform knows how to build. The §5.8-4 validator rule refuses **both** spellings on
    Arabic (`curvature` and a forged `path`), both `design.arabic_curved`.
  - **The arc, stated once and held twice.** `render/curve.py` and `lib/canvas/curve.ts`:
    `θ = (c/100)·π`, `R = L/θ` signed, `φ(s) = s/R − θ/2`, `P(s) = (R sin φ, R(1−cos φ))`, tangent
    angle `φ(s)`, apex at the origin, y-down mm. `L` is the **textbox's width**, which is the choice
    that keeps the two tiers honest: the arc comes from a number already in the payload, so no
    `measureText`/harfbuzz parity question enters the geometry at all. The bbox is closed-form (the
    sweep is capped at a half turn, so |φ| ≤ π/2 and sin/cos are monotonic), and Fabric centres a
    text path by its bbox (`pathOffset`), which `Arc.apex_in` mirrors. The TS twin emits cubics
    rather than an `A` command so neither tier has to reproduce the other's arc conversion;
    `tests/test_curve.py` reads `curve.ts` and asserts the shared constants match, the same parity
    discipline `app.core.arabic` / `lib/arabic.ts` keep.
  - **The renderer places the arc, so the bounds check follows it for free** (decided with the
    product owner before implementation). `design_metrics.measure_design` measures by *building the
    design through the production renderer*, and CONVENTIONS §6 forbids a second way to size an
    object — so "bounds computed along the path" was delivered by teaching `render/scene` to lay a
    curved line's glyphs along the arc, not by adding a curved estimate beside the flat one. The
    validator gained no bounds code at all: an arc that swings past the platen is now
    `design.object_out_of_bounds` while the object's own box sits comfortably inside it. It also
    means there is no window in which a curved design measures curved and renders flat.
  - **One `ScenePath` per line, not per grapheme.** Placement is grapheme by grapheme (each anchored
    at its own centre on the arc and turned to the tangent, mirroring Fabric's `_measureLine` +
    `_setGraphemeOnPath`, including the wrap-around past the path end), but the transformed `d`
    strings are concatenated and the areas summed before the line is emitted — `ScenePath` is *"one
    laid-out line"* and `document.design_text_lines` reads `text` for §6's per-unit personalisation
    list, which one path per character would have turned into forty entries. The §5.7 stroke rides
    the same path: dilated per grapheme, merged, emitted before the fills. Every line rides the
    *same* arc, because Fabric restarts `positionInPath` per line — reproduced rather than
    invented. A curved Arabic object reaches `SceneError`, not a best-effort render.
  - **Straight text is untouched.** `curvature` absent, 0, or malformed all mean *no arc* — modelled
    as `arc_for(...) → None` rather than approximated by a huge radius — so a straight object takes
    the original layout branch and emits byte-identical paths (asserted).
  - **The editor.** `TextTool` gains a curve slider (±100 %, step 5, with a "straighten" reset) that
    calls the imperative controller's new `setCurve` (Rule 6 — an event handler, never a
    store→Fabric effect); `StoleCanvas.applyCurve` derives the arc `Path` and sets it through
    `set()` so Fabric's `setPathInfo()` runs, re-running after **every** auto-fit because the box
    width *is* the arc length. The §5.4 clamp reads the real extent from Fabric's own `__charBounds`
    (`curvedInkBox` + the new `rotatedBoundsAbout`, which rotates a box **offset from** the pivot —
    `rotatedBounds` could only rotate one starting at it): Fabric sizes a text object from the flat
    text and never moves that box with the path, so clamping by it would have left real ink off the
    platen with the very feature that moves ink furthest. That placement contract is pinned against
    real Fabric through `fabric/node` — anchors, tangents and the centre-relative offset the
    server's `apex_in` mirrors.
  - **§5.8-4 in three places.** The tool disables the slider on Arabic and shows the explanation in
    **Arabic and English together** (both locale files carry both languages, which is what §15's
    acceptance clause asks for and what makes it pass in either locale); `enforceArabic` straightens
    a curved box on the first Arabic keystroke, so `ShapedTextbox` never drops out of its shaped-run
    measurement; and the validator refuses the combination outright. The client is never the
    authority (Rule 3) — `setCurve` re-checks `isArabic` itself rather than trusting the tool.
  - **Verified live** (scratch API, seeded stole 4 / sublimation): the same Latin object at the top
    of the panel quotes fine flat and returns `design.object_out_of_bounds` arched at 100 %; arched
    with room, it quotes normally; `curvature` on Arabic and a forged `path` on Arabic both return
    `design.arabic_curved`. `make lint` green, `make test` **660** backend + **143** frontend green,
    `make build` green.
  - Files: `backend/app/services/render/curve.py` (new), `backend/app/core/fabric.py`,
    `backend/app/services/render/scene.py`, `backend/app/services/design_validation.py`,
    `frontend/lib/canvas/curve.ts` (new), `frontend/lib/canvas/bounds.ts`,
    `frontend/lib/canvas/controller.ts`, `frontend/components/configurator/StoleCanvas.tsx`,
    `frontend/components/configurator/TextTool.tsx`, `frontend/lib/store/configurator.ts`,
    `frontend/messages/{ar,en}.json`, `backend/tests/test_curve.py` (new),
    `frontend/lib/canvas/curve.test.ts` (new), `backend/tests/test_{scene,design_validation,
    design_metrics}.py`, `frontend/lib/canvas/bounds.test.ts`.
- **Feature — stole styles as a first-class product dimension** (2026-08-28). Product owner brief:
  three physical cuts — `STANDARD` (two side panels), `THREE_PLACE` (the sides plus a 450 x 450 back
  panel across the yoke) and `AMERICAN` (a single 250 x 1600 band) — with style chosen **before** the
  canvas opens, price on the **style x colour** pair, and switching styles that never silently wipes
  a design. Delivered as the brief's seven steps; the two dimensions the brief left blank (back
  panel 450 x 450, American band = a side panel) were supplied by the owner before step 2.
  **A spec amendment**, recorded under *Deviations*: §3 gave `StoleBase` one print area, §5.4 drew
  one dashed rect, §6 emitted one artefact set.
  **Step 2 — panels are descriptors, not dimensions.** `core/panels` gained `PanelRole`
  (LEFT/RIGHT/BACK/BAND), `TextOrientation`, `LinePolicy`, `TextAlign` and `CrossAlign` as enums, and
  `PanelSpec`/`Panel` carry a panel's size **and its text behaviour** — a side strip runs text along
  its length and must never wrap, the yoke is horizontal, centred and wraps on purpose. Structural
  facts are enums; **dimensions stay DB rows** (`stole_style` + `stole_panel`, migration
  `d7f1b3c5e9a4`), the same split `PrintMethod`/`allowed_methods` already use — a new platen is a
  row, not a deploy (Rule 4). Three judgments were raised for review and taken: `px-per-mm` stayed a
  derived viewport value (§5.4 scales the *viewport*, and a per-panel scale would draw the yoke at a
  different scale from the sides); dimensions stayed data; and §5.8 keeps *direction* content-derived
  while *alignment* comes from the panel.
  **Step 3 — wrapping differs per panel, deliberately.** The back panel sets `splitByGrapheme` off,
  so tokens are words and each candidate line is measured as one shaped run on **both** tiers
  (`ShapedTextbox._wrapLine`, `render/scene._wrap`). Pinned to arithmetic, not a snapshot:
  `مبروك للخريجين` is 372.8 mm at 60 mm and fits the 450 mm yoke, `+ دفعة` is 524.2 mm and does not,
  so it breaks to `["مبروك للخريجين", "دفعة ٢٠٢٦"]`; a companion test asserts the isolated-glyph sum
  *would* have broken it earlier, so the test cannot pass if measurement regresses.
  **Step 4 — style x colour, with price on the pair** (owner's choice over price-on-style).
  `stole_colour` holds the fabric facts — including `allowed_methods`, since "sublimation does not
  work on dark fabrics" is a property of the cloth, not of where it is printed — and `stole_base`
  **keeps its name and every primary key** and becomes the matrix: one row per pair the shop sells,
  carrying that pair's price (migration `e9b2d4f6a8c1`). That last point is what makes it safe:
  `Design`, `OrderItem.design_json` and the quote request all name a stole by that id. **The §4
  formula needed no change at all** — it already read `base_price` off the resolved row, which is now
  the pair. **Availability is the presence of a row**, so there is no flag to fall out of step.
  The editor gained a `StylePicker` (three buttons) and a `ColourPicker` (four swatches, greying a
  colour the chosen cut is not offered in rather than hiding it); `selectedStoleId` is *derived*
  from the pair, never stored beside it.
  **Step 5 — the yoke is top-aligned**, as a `stole_style.cross_align` column rather than a code
  constant, so flipping it to CENTER is a row edit. Asserted on both tiers, along with the display
  budget: the widest cut is 1030 x 1600 mm and still fits the editor's 360 x 640 px surface.
  **Step 6 — switching a style never silently wipes.** `lib/canvas/style-switch` is a pure module:
  content is carried **by role** (LEFT→LEFT — panel *index* would move a side print onto the yoke),
  placement is **dropped rather than remapped** (a rotation that suited a 1600 mm strip is not a fact
  about a 450 mm yoke), and anything on a role the target cut lacks is discarded **only after a
  confirm that names the text**. `planStyleSwitch` answers "what would be lost" without mutating, so
  the warning is computed from the same code that performs the switch. Objects now carry a
  `panelRole` custom prop — an **editor hint, never trusted by the server** (Rule 3) — with a
  geometry fallback so designs saved before it still switch.
  **Step 7 — per-style export.** One artefact set per panel, named by **role** (`_left`/`_right`/
  `_back`, untagged for a one-panel cut). Asserted per style, including that the yoke's cut file is
  450 x 450 while the same design's side file is 250 x 1600, and that the wrap the editor showed is
  the wrap in the pressed file.
  **Backwards compatibility.** Both migrations preserve geometry exactly — `d7f1b3c5e9a4` creates one
  style per *distinct* geometry actually present rather than assuming one platen, and refuses to
  downgrade a style whose panels differ rather than truncating a yoke to a side panel.
  `services/stole_layout` reads all three frozen-snapshot shapes, so orders placed before panels,
  before styles, and after both all still render. Both round-trip on live `nibras_dev`.
  **A bug only the new geometry could expose:** `nearestPanel` scored by centre-to-centre distance,
  which works only while panels are the same size — a side panel's centre is at y=800 and the yoke's
  at y=225, so any object near the top of a tall side panel was captured by the yoke. It now scores
  by clamp distance, which is independent of panel height.
  **Tests: 589 → 605 backend, 90 → 113 frontend.** New: `test_panels.py` + `panels.test.ts`
  (heterogeneous layout, containment, cross-align, the display budget), `catalogue.test.ts` (the
  matrix), `style-switch.test.ts` (carry by role, drop placement, name the losses), the back-panel
  wrap pair in `test_scene.py`, the per-style export set and the two legacy-snapshot renders in
  `test_production.py`, and the matrix round-trip in `test_admin_configurator.py`.
  **Seed prices are demo data** (100/120/150k by cut, +10k for maroon, and maroon deliberately not
  offered as a band so the picker's availability path is exercised by the catalogue). The shop's real
  numbers and gaps go in through the admin API.
- **Feature — a stole has two sides: two print areas, two pressings** (2026-08-28). Product owner:
  *"the stole typically has two sides so i want you to add another one next to it so one is left
  side and the other is right side"*, and, asked what the second panel is for, chose **a real second
  print surface** (its own content, printed) over a mirror or a preview — plus **a press pass per
  colour per panel** and **one artefact set per panel**.
  **SPEC is silent on this and the change is a spec amendment**, recorded under *Deviations*: §3's
  `StoleBase` carries one print area, §5.4 draws one dashed rect, §6 emits one artefact set. The
  physical fact it was missing is that `print_area_*_mm` is the platen limit of **one pressing**,
  not of the garment.
  **`core/panels.py` + `lib/canvas/panels.ts` — one definition of where a panel sits**, mirrored
  across the tiers under the same rule as the §5.8-7 Arabic block list. Panel *i* occupies
  `x ∈ [i*(w+gap), i*(w+gap)+w]`, `y ∈ [0,h]` in the canvas mm space `canvas.toJSON()` already uses.
  **The defaults are the identity**: `panel_count=1, panel_gap_mm=0` reproduces the pre-panel
  geometry exactly, which is why no design, no frozen order and no artefact filename changed shape.
  **DB (Rule 4, migration `c5e7a9b1d3f2`).** `stole_base.panel_count` / `panel_gap_mm`, both
  `NOT NULL` with server defaults, so no backfill. The gap is *canvas layout, not a physical
  dimension* — the panels are pressed separately and nothing is ever printed in it — but it must
  still be a row, because both tiers derive panel positions from it and a design's coordinates are
  meaningless without it. Seeded stoles are now `2 × 40 mm`; admin create/update and both read
  schemas carry the pair. Round-tripped `upgrade`/`downgrade`/`upgrade` on live `nibras_dev`.
  **Validator.** `_check_bounds` became `_assign_panels`: every inked object must lie wholly inside
  **one** panel. Ink past a platen edge and ink stranded in the gap are the same answer to the
  customer — *this will not print where you put it* — so they share `design.object_out_of_bounds`
  rather than splitting a distinction nobody can act on differently. The mapping it returns is the
  input to the press-pass count, so it is built once rather than re-derived.
  **Pricing.** `press_pass_prices` is now one price per colour **per panel it appears on**: the same
  white on both panels is two pressings, because the press closes twice. The **colour cap stays a
  whole-design rule** — it is an inventory and complexity limit, so repeating a colour on the second
  panel must not consume cap headroom. Verified live: one panel 5 000, both panels 10 000.
  **Renderer.** `Scene.subset_by_panel` filters to a panel's paths and re-origins them to its
  top-left, shrinking the page to the panel — the same shape as `subset_by_color`, so the two
  compose. That is what let sublimation, vinyl, proof and job sheet stay **panel-agnostic**: what
  reaches them is indistinguishable from a single-panel scene. `path_bounds` moved into `scene.py`
  and `design_metrics` now imports it, so the extent the validator gates on and the extent the split
  reads are one function.
  **Production.** One artefact set per panel, filenames tagged `_panel1`/`_panel2` (and *untagged*
  when the stole has one panel — nothing to distinguish). An empty panel is skipped: a blank cut
  file is a blank sheet to weed. A design that inks *nothing anywhere* still yields one unsuffixed
  proof + job sheet, exactly as before — a cleared canvas is a plain-garment order, not a failure.
  The frozen `design_json` gains the layout, read **tolerantly** (unlike the platen, which still
  raises): an order placed before the columns existed carries none and was single-panel by
  definition, and history must not fail a render the shop was already paid for.
  **Editor.** A backdrop + a dashed print rect per panel; the display scale now fits the whole
  surface (250×1600 → 540×1600 for two panels), so each panel keeps its previous on-screen size and
  the second appears beside it. `constrain` clamps into the panel the object is *on* — resolved by
  centre distance — so dragging between panels works and an object released over the gap is pulled
  onto whichever panel it mostly covers. New text and marks land on the first panel.
  **Tests: 568 → 589 backend, 83 → 90 frontend.** `test_panels.py` + `panels.test.ts` (mirrored
  layout/containment, including the gap); validator — both panels accepted, gap-stranded and
  past-the-far-edge rejected, one colour on two panels is two passes, two objects of one colour on
  one panel is still one, and eight pressings still counts as four colours against the cap; scene —
  `subset_by_panel` re-origins and drops the other panel's ink; production — a set per panel, a cut
  file that measures one panel wide (not 540 mm), an empty panel skipped, unsuffixed single-panel
  filenames, ink-free design still papered; admin — the layout round-trips to the public list.
  **Verified live** against `nibras_dev`: seed, migration round-trip, `/configurator/stoles` carrying
  the layout, and quotes accepting both panels while rejecting ink in the gap and past the far edge.
- **Fix — the renderer wrapped Arabic on its isolated glyphs, so every fitted design was refused as
  out of bounds** (2026-08-28). Product owner: the Arabic text box "is working perfectly good now
  but even tho i can clearly see the text inside the stole perfectly, not a single line is even
  touching the edges, it says in the price that *Some text is outside the print area*".
  **Cause: ADR-001 / §5.8-5 again, one tier late.** The 2026-08-27 fix taught the *editor* to
  measure Arabic as a whole shaped run; `render/scene._wrap` still measured each grapheme in its
  **isolated** form and summed them, which for the seeded faces overshoots the joined run by
  15-40 % (Cairo `خريج`: 116.0 mm summed vs 91.5 mm shaped). Since the editor now hugs a box to the
  run's shaped width, *every* Arabic text object arrived at a box the summing wrap declared too
  narrow — so the server broke a four-letter name onto a second line, **mid-word**. That phantom
  line stacks one line-height further along the object's cross axis, which for the usual side print
  (turned 90° on a 250 x 1600 platen) is straight off the platen: `design_metrics` measured ink at
  x = −38 mm and `_check_bounds` refused the quote, correctly, for geometry no customer could see
  and no customer had asked for. Verified against all three seeded faces before the fix: 9/9 realistic
  designs re-wrapped, 9/9 out of bounds.
  **Fix: `_wrap` now measures the candidate line as one shaped run**, mirroring
  `ShapedTextbox._wrapLine` exactly — greedy accumulation, break when the *joined* candidate exceeds
  `max(box width, widest token)`. Both tiers now break on the width of the same run, so line breaks
  agree wherever harfbuzz and the browser agree on that run's advance; a hair's difference on a
  boundary token remains the §5.5 divergence the proof gate exists to surface.
  **`shaping.advance_mm` — a shaping-only measurement path.** Wrapping asks for the width of every
  prefix of every line, and `shape_text` answers by drawing each glyph into three fontTools pens:
  measuring one 38-glyph line's prefixes that way costs **137 ms**, which is not a thing to put on
  the quote path. `advance_mm` shapes and sums advances without touching an outline — the same
  38 prefixes in **0.23 ms** — and returns bit-identical numbers to `text_extent(...).advance_mm`
  (both accumulate through the same `_shape_buffer`/`_spacing_units` helpers; asserted in
  `test_shaping.py`). A full `measure_design` of a multi-line Arabic design: ~13 ms, in line with the
  ~17 ms the module already documents.
  **Note on print files, not just quotes.** The refusal was the visible half. The other half is that
  a design which *did* pass would have been printed with the name broken across two lines — the
  §5.5 "server render is the authority" failure mode, caught before any material was consumed.
  **Tests: 562 → 568.** `test_scene.py` — an Arabic run in a box hugging its shaped width stays on
  one line, with the isolated sum asserted larger than the box so the test cannot pass by accident.
  `test_design_validation.py` — the reported symptom end to end: a rotated Arabic name in a fitted
  box, placed with clear margin on the platen, validates. Both fail on the pre-fix renderer
  (`['خري', 'ج']`, and `design.object_out_of_bounds`). `test_shaping.py` — `advance_mm` equals
  `text_extent(...).advance_mm` exactly, over every prefix of three runs at three sizes, and tracks
  letter spacing the same way.
- **Fix — Arabic wraps where the ink runs out: shaped measurement inside Fabric, and a run length
  that knows which way the text is turned** (2026-08-27). Product owner: Arabic "wraps to a second
  line well before it visually fills the text box… one more typed letter triggers the wrap even
  though there is obvious empty space left", Latin fine in the same box.
  **Two independent causes, and the previous fix had only bounded the first.**
  *(1) The ADR-001 divergence, still live inside Fabric.* The 2026-08-27 fix below sized the *box* from the
  whole-string measure and monkey-patched `_wrapText` off, but Fabric itself still measured by
  summing per-character widths — so every path that fix did not cover stayed wrong: wrapping
  whenever the text exceeded the platen, `_getLineLeftOffset` for `rtl`+left/centre (which the fit
  had to refuse to hug at all, `canHugShapedInk`), and `__charBounds`, which positions the caret,
  the selection rectangles and pointer hit-testing.
  *(2) A geometry bug the measurement fix could never reach.* `autoFitWidth` capped every box at
  `widthMm` — the platen's **narrow** axis. The seeded stoles are 250 x 1600 mm and a side print is
  text turned 90°, so a rotated box was limited to 250 mm of a 1600 mm run and wrapped roughly six
  times too early, in Arabic and Latin alike.
  **Fix (1): `lib/canvas/shaped-textbox.ts` — a `Textbox` subclass that measures Arabic as a run.**
  The load-bearing override is `_measureLine`, not `getLineWidth`: it is what populates
  `__charBounds`, and everything else (line width, alignment offset, caret, selection, hit-testing)
  reads either those bounds or the width it returns, so one override fixes them together. Per-index
  offsets come from the advance of each prefix, clamped monotonic; the total is exact because it is
  one measurement of the whole run. `_measureWord` and `_wrapLine` are also overridden — **`_measureWord`
  alone cannot fix wrapping**, because under `splitByGrapheme` Fabric hands it one isolated letter at a
  time, which is the very thing that over-measures; `_wrapLine` re-measures the candidate line as a
  whole run at each step instead. `getLineWidth` is deliberately **not** overridden: a one-measurement
  fast path there would answer correctly and leave `__charBounds` empty, and the caret would silently
  collapse to the start of the line. Non-Arabic falls straight through to `super`. Measured at
  `CACHE_FONT_SIZE` and scaled, mirroring Fabric's own `fontMultiplier`; memoized per
  (font shorthand, direction, string), so an N-character name does not cost O(N²) `measureText` calls.
  A factory rather than a bound class, because `fabric`'s package exports map the `node` condition to
  `null` and a module importing the browser build could not be unit-tested. No shaping dependency
  added: in the browser `ctx.measureText` *is* the engine that will paint the run, so it is exact by
  construction; the `TextShaper` seam remains the ADR-001 escalation path.
  **Fix (2): `platenRunLength(w, h, angle, crossAxis)` in `text-fit.ts`**, the platen extent along
  the text's own baseline — the platen width at 0°/180°, its *length* at 90°/270°,
  `min(w/|cos|, h/|sin|)` off-axis with the cross-axis charged against both. Applied on insert, on
  edit, on a font/size change, and on rotation — `updateActiveText` and `rotateActive` did not
  re-fit at all before, so bigger type wrapped inside a box sized for smaller type and a turn never
  reconsidered its ceiling.
  **What this let us delete.** The two-width arbitration, the `softWrap` flag, the `_wrapText`
  monkey-patch and the `rtl`+left/centre carve-out are all gone: Fabric now wraps on the same
  numbers the fit uses, so its wrap pass is simply left alone. `boxOf` no longer re-measures width
  either — `getScaledWidth()` is the shaped advance now.
  **Also fixed while in here.** *Vertical clipping (§5.4):* the bounds box took its height from
  Fabric's `fontSize * 1.13 * lineHeight` em-box estimate, which does not cover Arabic descenders or
  tashkeel; it now takes the face's own `fontBoundingBoxAscent/Descent`, as a **maximum** against
  Fabric's value so a Latin box is never shrunk and the clamp never loosened. *Font loading:*
  `designFontsReady()` now awaits `document.fonts.load()` for every family at every shorthand the
  editor measures and renders with, plus `document.fonts.ready` — `FontFace.load()` alone resolves
  before the font set settles — and on arrival clears **both** measurement caches (Fabric's
  `charWidthsCache` and the run memo) and re-fits, so a substitute face's metrics cannot outlive it.
  *Script switching (§5.8-7):* direction and alignment are now derived from content on every edit, so
  a field going Arabic ↔ Latin flips both and re-measures rather than laying out on the old script's
  cached width. *The §5.8 constraints:* `charSpacing`, per-character styles and text-on-path each
  break shaping, so `ShapedTextbox` detects them and stands down to Fabric's per-glyph path (which is
  then the *correct* measure, since Fabric leaves its one-`fillText` shortCut), with a dev-time
  `console.error` naming the rule. The style check reads `styles` directly rather than calling
  `isEmptyStyles(lineIndex)` — that override needs `_styleMap`/`_textLines`, and the wrapping path
  calls into measurement *while building them*, which throws.
  **Resumed designs.** `classRegistry.setClass(ShapedTextbox)` so `loadFromJSON` enlivens the
  subclass; it inherits Fabric's static `type`, so the payload is still `"Textbox"` and the T5 server
  validator is untouched (Rule 3). Asserted in the suite.
  **Tests: 45 → 83 (+38).** `shaped-textbox.test.ts` drives real `fabric@6.9.1` over node-canvas: the
  acceptance test **renders the run, scans the pixel bounding box and compares it to
  `getLineWidth()`** at every offered size. **The report's "~1px" is asserted as ~2 % + 1px, and the
  gap is the side bearings, measured not guessed** — an advance and an ink box are different
  quantities (glyphs paint inside their advance box, here a steady ~1.6 %), and layout must use the
  advance or the last glyph's bearing is clipped. It still fails hard on any non-shaped measure: the
  naive per-glyph sum is 42 % out here, ~8.7 % in a browser. Latin is pinned as **exactly** equal to
  stock Fabric — same wrap points, same line widths, same `__charBounds` — not approximately. Also
  covered: mixed Arabic/Latin/digits, caret monotonicity and end-of-line agreement, the constraint
  fallbacks, memo isolation across sizes, the script switch, and the composed platen fit at 0° vs 90°.
  **What node cannot tell us, restated.** Fabric does not sum bare glyphs, it sums *kerned couples*,
  and Pango recovers most of a two-glyph ligature that way — stock Fabric lands within 0.05 % here
  where a browser showed ~+8.7 % (a couple-wise sum cannot recover a ligature spanning three or more
  glyphs). So the suite asserts stock is *not* the run measurement, never the size of its error. The
  ADR-001 browser/Safari-iOS gate is unchanged and still open.
  Verified: `make lint` green, `tsc --noEmit` clean, `next build` green, `make test` 562 + 83.
- **Tooling — the real Fabric can now be driven in Node; auto-fit extracted and tested**
  (2026-08-27). The product owner installed the cairo/pango headers, closing the gap that had made
  every text-layout fix a guess-and-check round-trip.
  **Getting there needed a dependency bump, not just headers.** `canvas@2.11.2` — the version
  `fabric@6.9.1` declares as an optional dep — fails to compile on Node 26: `src/Canvas.cc` calls
  `v8::Context::GetIsolate`, removed from V8. `canvas@^3` is now a frontend **dev** dependency
  (3.2.3 builds cleanly), and `fabric/node` loads against it. Dev-only; `make build-web` verified
  unaffected.
  **The first thing measuring did was disprove the mechanism I had assumed.** Driving the pinned
  faces through node-canvas, Fabric's per-character sum vs a whole-string `measureText` agree to
  **0.3 %** for Cairo and differ by **−15 %** for Amiri (whole-string *wider*) — neither resembling
  the ~+8.7 % ADR-001 measured in a browser. **node-canvas shapes through Pango/Cairo and is not a
  proxy for the browser's engine.** The fix still stands, because it is correct *by construction*
  rather than by that ratio: Fabric paints an unstyled line with one `fillText`, so sizing the box
  from the same whole-string measure makes box = painted width whatever the engine does, and the fit
  handles the gap in either direction. But the divergence's *size* remains a browser-spike question,
  and this is recorded in `CONVENTIONS.md` so nobody later mistakes node-canvas for a shaping oracle.
  **The decision is now a pure module with tests.** `lib/canvas/text-fit.ts` — `fitBoxWidth()` and
  `canHugShapedInk()` — holds the logic that was buried in the Fabric effect, which is where the
  CONVENTIONS rule says it belongs. Suite **31 → 45 (+14)**: nine pure cases for the fit decision
  (including the rtl+centre alignment guard and the whole-string-is-wider direction), and five
  driving **real Fabric** to pin the two mechanical claims the fix rests on — that a box narrower
  than Fabric's own line width *does* wrap, and that `_wrapLine` sets `dynamicMinWidth` which
  `initDimensions` uses to push the width back up. Those are the reasons the wrap bypass exists, and
  they were previously only asserted by reading the dist.
  Verified: `make lint` green, `tsc --noEmit` clean, `make build-web` green, `make test` 562 + 45.
- **Fix — the Arabic text box is sized from the shaped ink, not Fabric's per-character sum**
  (2026-08-27). Product owner, after the placeholder change: "on english it's perfectly but on
  arabic it still shows empty space" — the discriminator that identified this precisely.
  **Cause: the ADR-001 divergence, reappearing as a layout bug.** Read from the pinned dist: Fabric
  renders an unstyled, `charSpacing`-0 line through its `shortCut` branch — **one `fillText` for the
  whole line**, which is the fast path §5.8 deliberately keeps text in, so the browser shapes it and
  the painted width is the *whole-string* width. But `getLineWidth()`, which the auto-fit sized the
  box from, is the **sum of per-character measurements**, and isolated Arabic glyphs do not ligate,
  so that sum runs several percent over (ADR-001 measured ~8.7 % on `الله`). Latin does not ligate,
  so Latin hugged perfectly and only Arabic showed the gap — exactly the report.
  **Fix: size from `shaper.measureWidth` (the whole-string measure) and bypass Fabric's wrap pass.**
  The bypass is required, not incidental: Fabric decides wrapping from the same per-character sum, so
  a box sized to the shaped ink would immediately wrap — and worse, `_wrapLine` sets `dynamicMinWidth`,
  which `initDimensions` uses to force the width back up to the over-measure. An auto-fit box never
  soft-wraps by definition (it grows instead), so `_wrapText` is replaced on the instance with a
  plain `graphemeSplit` per logical line. Explicit newlines still split — they come from
  `super._splitTextIntoLines`, before the wrap pass.
  **Guarded on alignment, which is where this could have gone wrong.** `_getLineLeftOffset` positions
  a line by `this.width - getLineWidth(i)`, so shrinking the box below Fabric's line width is only
  safe where that offset collapses to zero. It does for **rtl + right** (verified in the dist: the
  rtl branch sets `leftOffset = 0`), and for ltr the two measures agree anyway. **rtl + left/center
  would shift the text out of its own box**, so those keep Fabric's measure and the old behaviour.
  Text too long for the platen also falls back, because then it genuinely must wrap.
  **Two lifecycle cases the naive version would have got wrong.** The wrap bypass is a *function on
  the instance*, so it does not survive `toObject()` — a resumed design would re-wrap on its stored
  (shaped) width until next edited, so every resumed textbox is re-fitted after load. And text
  measured before its pinned face is registered is measured against a substitute (§5.8-6: the shipped
  binary *is* the metric), so textboxes are re-fitted once `loadDesignFonts()` resolves.
  **The print was never wrong.** The server aligns with harfbuzz advances against the box width, so
  production output already hugged correctly; this was an editor-only artefact. Verified: `make lint`
  green, `tsc --noEmit` clean, `make build-web` green, `make test` 562 + 31 green.
  **Still not machine-verifiable here** — `npm rebuild canvas` needs cairo/pango headers and `sudo`
  is password-gated in this environment, so Fabric cannot be driven in Node and this reasoning is
  from the pinned source plus the product owner's Latin-vs-Arabic discriminator. Installing
  `build-essential pkg-config libcairo2-dev libpango1.0-dev libjpeg-dev libgif-dev librsvg2-dev`
  would let text layout be measured and regression-tested directly.
- **Fix — placeholder text on insert, larger default type, box fitted before display**
  (2026-08-27). Product owner: "add text" produced an empty box that read as oversized empty space,
  and the default size was too small for stole lettering.
  **Add text now inserts a localized placeholder** (`Configurator.textTool.placeholder` —
  "Text here" / "النص هنا", threaded through `addText({ text })` so no literal enters the canvas
  layer, §12), created **already selected** via `selectAll()` so the first keystroke replaces it.
  `autoFitWidth` + `constrain` now run *before* the object is drawn and the box is re-centred on its
  fitted width, so a new object is never shown at the provisional starting width.
  **`DEFAULT_FONT_SIZE_MM` 30 → 50.** The 30 mm default dated from Phase 3, when the conservative
  pre-T2 bounds estimate made large text prone to false rejection; with harfbuzz-exact bounds that
  reason is gone, and 30 mm on a 250 mm platen reads as a caption rather than stole lettering.
  **What this does *not* remove, and why.** A text box is always at least one line tall, and Fabric's
  `calcTextHeight` gives a single line `fontSize × _fontSizeMult` (1.13) — read from the pinned dist.
  Cap height is roughly 0.7 em, so **~20–25 % of the box height is ascent/descent space above and
  below the glyphs**, and that is inherent to text metrics, not padding this code adds; removing it
  would mean clipping the very glyphs that need it (Arabic descenders especially). Horizontally the
  box now hugs to within `CARET_SLACK_MM` (2 mm), which exists so the caret and final glyph are not
  clipped and so a rounding difference cannot re-trigger a wrap. If space remains after this change
  it is vertical and inherent; if it is horizontal, the fit calculation is the place to look.
  **Not verifiable here.** `npm rebuild canvas` fails on this machine (the prebuilt binary targets a
  different Node ABI and the source build needs cairo/pango headers), so Fabric cannot be driven in
  Node and this layer still cannot be measured or tested automatically — the reason the last two
  attempts at the box fit each needed a manual round-trip to correct. Verified: `make lint` green,
  `tsc --noEmit` clean, `make build-web` green, `make test` 562 + 31 green, ar/en key parity checked.
- **Fix — a stole *colour* change no longer rebuilds the canvas (Hard Rule 6 exception, approved)**
  (2026-08-27). The structural fix behind the two disposal crashes rather than another guard on them.
  `ConfiguratorCanvas` keyed `StoleCanvas` on `stole.id`, so picking a different swatch tore the
  canvas down, serialised the design, rebuilt, and reloaded it through `loadFromJSON` — a round-trip
  that produced first a `clearRect` crash and then an "already been initialized" crash. But a colour
  change does not change the drawing surface: **all four seeded stoles share the same 250×1600
  platen**, and only the backdrop swatch differs. The canvas is now keyed on the **platen
  dimensions**, so a colour click causes no remount at all — no teardown, no serialise/reload, and
  the design simply stays because it was never disturbed. A future stole row with a different platen
  still gets a clean re-init, and the staging path carries the design across it.
  **The Hard Rule 6 exception, and why it is one.** The backdrop is recoloured in place by a small
  `useEffect` on `backdropHex` — a React value writing a Fabric property, which is the letter of
  Rule 6. It was put to the product owner rather than taken silently, and approved. The reasoning
  recorded at the call site: Rule 6's subject is *design geometry and configuration* — Fabric owns
  geometry, Zustand owns config, and the sync runs canvas → store precisely so a store→Fabric effect
  cannot start a render loop. The backdrop is neither. It is scene scaffolding
  (`excludeFromExport: true`, so it never reaches `toObject()`, `deriveUsedColors`, the quote or any
  production artefact — Rule 1), and its colour arrives as a **prop from TanStack server data, not
  from the store**, so there is no store→Fabric path and nothing this writes can be read back. It
  stays a Fabric object rather than a CSS background because `toThumbnailDataUrl` renders the canvas
  and the saved thumbnail has to show the stole the design sits on.
  **One consequence worth naming.** With no remount, the previous `selectStole` — which cleared
  `activeText`/`activeClipArtId`/`activeObjectId` — would have left the toolbar reporting "nothing
  selected" while the canvas still drew handles around the live object. `selectStole` now sets only
  `selectedStoleId` + `isDirty`, and the **canvas** reports selection on every fresh mount
  (`pushActiveText()` after controller registration), so a remount cannot leave a stale selection
  either. That moves selection fully onto the canvas → store direction Rule 6 actually asks for.
  Pricing is unaffected: the quote's query key already carries `stoleBaseId`, so a colour change
  re-quotes without the canvas being involved.
  Verified: `make lint` green, `tsc --noEmit` clean, `make build-web` green, `make test` 562 + 31
  green. As with the two crashes it removes, this is canvas-lifecycle behaviour the vitest suite does
  not reach — it needs the live walkthrough.
- **Fix — dispose synchronously and cancel the load instead of deferring dispose** (2026-08-27).
  My previous fix for the `clearRect` crash deferred `canvas.dispose()` until the in-flight
  `loadFromJSON` settled. That traded one race for another: **"Trying to initialize a canvas that
  has already been initialized"**. Read out of the dist — `createLowerCanvas` throws when the
  element already carries a `data-fabric` attribute, and only `dispose()` removes it — so with
  dispose deferred, React's dev double-invoke (which re-runs the effect on the **same** element
  immediately after the cleanup) hits an element the previous canvas still owns.
  **The right lever was Fabric's own cancellation, not ordering.** `loadFromJSON(json, reviver,
  { signal })` passes the signal to `enlivenObjects`, which subscribes to it and **rejects** on
  abort — so the internal `.then` that calls `clear()` → `clearContext(this.contextContainer)` never
  runs. Cancelling first therefore removes the reason dispose had to wait, and dispose goes back to
  being synchronous, which is what the next mount needs. Both crashes come from the same root:
  the load's trailing `clear()` and the element's `data-fabric` attribute pull in opposite
  directions, and only cancellation satisfies both.
  **Why this surfaced now:** before the design-persistence change, `pendingResumeJson` was set only
  by an explicit `?design=` resume, so `loadFromJSON` almost never ran; now every stole change
  resumes, so every stole change exercises this path — twice, under StrictMode.
  **Not automatically covered.** Both of these are Fabric-lifecycle bugs in a `useEffect`; the new
  vitest suite is scoped to pure `lib/` modules and would not catch either. Verified by reading the
  pinned dist for the exact guards (`createLowerCanvas`, `enlivenObjects`, `StaticCanvas.clear`) plus
  `make lint` / `tsc --noEmit` / `make build-web` / `make test` (562 + 31) — the behaviour itself
  needs the live walkthrough.
  **Open follow-up, not taken unilaterally (Rule 6 judgement, product owner to decide):** a stole
  **colour** change does not actually need a canvas rebuild — all four seeded stoles share the same
  250×1600 platen, and only the backdrop swatch differs. Keying `ConfiguratorCanvas` on the platen
  dimensions instead of `stole.id`, and updating the backdrop `Rect` imperatively, would remove the
  remount, the serialise/reload round-trip and this whole class of disposal race from the common
  path. It is held back because it means writing one Fabric property from a React prop, which is
  the letter of Hard Rule 6 — even though the target is `excludeFromExport` scaffold rather than
  design geometry, and the rule's stated concern is the store→Fabric render loop.
  **RESOLVED — the product owner approved it the same day; see the entry above.**
- **Fix + tooling — two regressions from the editor-usability change, and the frontend test runner**
  (2026-08-27). Both regressions were mine, reported on the next manual pass.
  **1. `TypeError: Cannot read properties of undefined (reading 'clearRect')` on a stole change.**
  Read out of the pinned dist rather than guessed: `loadFromJSON` resolves its async
  `enlivenObjects` and *then* calls `this.clear()`, which does `clearContext(this.contextContainer)`
  — and `dispose()` deletes that context. So disposing while a load is in flight tears the context
  out from under the load. The previous change made this the **normal** path: before it,
  `pendingResumeJson` was only set by an explicit `?design=` resume, and now every stole change
  stages a design, so every stole change resumes — and React's dev double-invoke (mount → cleanup →
  mount) disposes the first canvas mid-load every time. Fixed by holding the load promise and
  **aborting the load** (see the follow-up below) and disposing synchronously. Two related holes
  closed at the same time: a resume that never
  finished would have staged the *empty* canvas over the payload it was still loading (so the design
  would vanish anyway), and a `loadInFlight !== null` check would have kept re-staging the stale
  payload after the load completed, discarding every later edit — hence a separate `loaded` flag,
  with the canvas becoming the source of truth once the objects are actually in it.
  **2. The box was still wider than the text, and text wrapped to a new line under it.** The
  auto-fit measured with `shaper.measureWidth` (a whole-string `ctx.measureText`), but **wrapping is
  Fabric's decision, made from its per-character metrics, and those run wider** — that gap is
  precisely what §5.8-5 is about. Sizing the box from the narrower measure hands Fabric a box it
  immediately wraps inside. Now measured Fabric's own way: set the box to the full platen width so
  nothing soft-wraps, `initDimensions()`, read `getLineWidth(i)` over the resulting `textLines`
  (which are then the *logical* lines), then shrink to fit. Confirmed safe from the dist —
  `Textbox.initDimensions()` documents that, unlike its superclass, it does **not** update width, and
  it handles the editing cursor itself. **The split is deliberate:** Fabric's measure owns the *box*
  (a layout question only Fabric can answer); the shaper still owns the *print bounds* in `boxOf`,
  where ligature-exact width is a manufacturing question. The cost is that an Arabic box may sit a
  few percent wider than the ink — cosmetic, and the bounds check is unaffected.
  **3. The frontend test runner now exists** (product owner asked for it; it was the open caveat on
  the two previous fixes). **vitest**, `make test-web`, folded into `make test`. Deliberately narrow:
  the **pure** modules under `frontend/lib`, in vitest's `node` environment, so the runner adds one
  dev dependency and needs no jsdom or browser. **31 tests** covering exactly the code that has to
  agree with the server — `lib/canvas/bounds.ts` (the §5.4 clamp, including a regression case
  asserting that the unrotated box reads as inside while the rotated one does not, which is the bug
  that shipped), `lib/canvas/used-colors.ts` (the §5.1 colour count incl. the T6 stroke-as-a-colour
  rule), and `lib/arabic.ts` (the §5.8-7 detector, asserted at every block boundary the backend
  declares, so a drift in either tier's list fails). `docs/CONVENTIONS.md` records the scope and the
  rule that keeps it useful: **keep this maths in `lib/` as pure functions rather than inside the
  Fabric component.**
  **Honest limit:** both bugs above were *Fabric-interaction* bugs — a disposal race and a
  measurement mismatch — and neither would have been caught by this suite. Component and
  canvas-integration tests need a DOM and are not set up; that class of bug still needs the live
  walkthrough. What the suite does buy is that the geometry both tiers depend on can no longer drift
  silently.
  Verified: `make lint` green, `tsc --noEmit` clean, `make build-web` green, `make test` **562
  backend + 31 frontend** green.
- **Fix (Phase 3 editor usability, found at T6 acceptance) — box fit, rotated typing, distortion
  lock, design persistence** (2026-08-27). Four defects reported by the product owner while laying
  out a real stole. Frontend only; the backend is untouched (562 green throughout). Every root cause
  was read out of the pinned `fabric@6.9.1` dist or measured, not assumed.
  **1. The text box was far wider than its text.** `addText` hardcoded `width: widthMm * 0.6` — 60 %
  of the platen whatever you typed — so a short word sat in a huge selection rectangle. The box now
  auto-fits: on insert and on `text:changed` its width becomes the widest **unwrapped** logical
  line's measured ink, clamped to the platen, and auto-fit stands down permanently once the user
  drags the `ml`/`mr` width handle (Fabric reports that as `action === "resizing"` — the deliberate
  "this is the width I want" gesture), tracked as a serialized `autoFitWidth` prop so the choice
  survives save/resume and a stole change. **Measuring the *unwrapped* lines is the whole trick:** an
  earlier cut of this measured Fabric's wrapped `textLines`, which is circular — with
  `splitByGrapheme` a narrow box wraps to one character per line, so the measured width can never
  exceed the box and it never grows. Both scripts go through one path, `shaper.measureWidth`, whose
  §5.8-5 whole-string native measure is *required* for Arabic ligatures and simply correct for Latin.
  **2. No way to type already-rotated.** Stole prints run along the side, so every object had to be
  turned by hand after typing. `TextTool` gains a rotation block — 0/90/180/270 presets plus a
  numeric angle — driving a new `CanvasController.rotateActive(angle)`. It sits **outside** the
  selection branch on purpose: with nothing selected it sets the store's `textAngle`, which is the
  angle `addText` creates the next object at, so you set 90° once and keep typing rotated. Rotation
  is deliberately not part of `TextProps` — it belongs to every object type, not just text — and
  `rotateActive` re-clamps after the turn, because a rotation moves an object's real extent exactly
  as a drag does.
  **3. Dragging to resize stretched the text.** `createObjectDefaultControls()` gives `mt`/`mb` the
  `scalingYOrSkewingX` handler — vertical-only scale, i.e. distortion. The other handles were already
  right: corners are `scalingEqually` (and `Canvas.uniformScaling` defaults to `true`), and
  `createTextboxDefaultControls()` overrides `ml`/`mr` to `changeWidth`, which reflows. So the fix is
  to hide exactly those two via `setControlsVisibility`, on text **and on clip-art marks** (product
  owner's call), and re-apply them after a resume since controls are runtime state, not serialized
  data. Corner-drag-to-enlarge and side-drag-to-set-width both still work; squashing is now impossible.
  **4. Changing the stole colour deleted the whole design.** Two causes, both live:
  `ConfiguratorCanvas` keys `StoleCanvas` on `stole.id`, so a colour click **remounted and discarded
  the canvas**, and `selectStole` additionally cleared `canvasJson`/`usedColors`/`activeColor`. Now
  `StoleCanvas` stages its objects into the existing `pendingResumeJson` in its unmount cleanup and
  the mount path consumes them — reusing the resume machinery rather than inventing a second one —
  and `selectStole` clears only the *selection* (`activeText`/`activeClipArtId`/`activeObjectId`),
  which genuinely does not outlive the remount. Staged live from `toObject` rather than from the
  debounced `canvasJson`, so the last few hundred ms of typing survive too. Objects are re-clamped
  after the load, so a stole whose platen is smaller cannot leave ink outside it (all four seeded
  stoles are 250×1600 today, but the row is free to differ).
  **A precedence rule the obvious version gets wrong.** Staging on unmount must not overwrite a
  resume someone staged *deliberately*. `ConfiguratorView` restores a saved design with
  `selectStole(...)` then `setPendingResume(saved)` inside one handler; the remount cleanup runs
  afterwards, so a naive `setPendingResume` there would clobber the design being restored with the
  one being replaced — you would ask for design A and get design B. Hence a separate
  `stageDesignForRemount`, which only fills `pendingResumeJson` when it is empty.
  **§5.1 and Rule 4 untouched.** `allowed_methods` still comes from the DB row (Black is
  `["vinyl"]`), and `MethodSelector`'s auto-switch, disabled state and `disabled_reason` tooltip are
  unchanged. **Colour clash on switch (product owner's decision):** a design carrying free
  sublimation hex colours keeps them across a switch to a vinyl-only stole; the live quote reports
  `design.vinyl_color_out_of_stock` and the customer recolours. Nothing is silently remapped — §13.1
  requires rejecting with a specific error rather than correcting.
  **Reported as a fifth item but needed no change:** changing the *print method* already preserved
  the design — nothing keys on the method, `selectMethod` only sets `selectedMethod`/`isDirty`, and
  neither colour picker resets `activeColor`.
  Verified: `make lint` green, `tsc --noEmit` clean, `make build-web` green, `make test` 562 green,
  ar/en message-key parity checked, Hard Rule 5 checked (no physical horizontal classes added).
  Still no frontend test runner — see the `ac582a2` caveat; this change is guarded by the live
  walkthrough plus typecheck/lint/build.
- **Fix (Phase 3 regression, found at T6 acceptance) — the print-area clamp ignored rotation**
  (2026-08-27). Reported by the product owner while exercising T6: rotated text "sticks to the left
  side and doesn't move freely", and a design that looks fully on the stole still reports ink out of
  bounds. Both symptoms, one cause. `StoleCanvas.boxOf()` built the clamp box from
  `object.left`/`top` plus `getScaledWidth()`/`getScaledHeight()`. Fabric derives those from
  `_getTransformedDimensions()`, which applies scale, skew and `strokeWidth` but **never `angle`**
  (read from the pinned `fabric@6.9.1` dist, not assumed) — and under the default top-left origin
  `left`/`top` is the rotation **pivot**, not the visual corner. So the box was angle-blind: measured
  live, it reported the identical extent `[20,100 .. 170,133.9]` at 0°, 30°, 45°, 90° and 180° while
  the server's real ink swung from x=+21.4 to x=−89.1. The clamp therefore fought the drag (using an
  extent that never turned) and still let real ink off the platen — and the server, which *does*
  rotate (`render/scene._placement` = `translate(left, top) · rotate(angle) · scale(...)`), rejected
  it with `design.object_out_of_bounds`. This silently broke the **primary** stole layout: side
  prints are rotated.
  **Fix:** a pure `rotatedBounds(box, angleDeg)` in `lib/canvas/bounds.ts` (kept Fabric-decoupled
  like the rest of that module) turns the local box about the same `left`/`top` pivot the server
  uses and returns its axis-aligned extent; `boxOf` now passes through it. The §5.8-5 Arabic width
  correction is applied to the *local* box first, so the shaper's whole-string measure still wins
  over Fabric's ligature-wrong bbox — using Fabric's own `getBoundingRect()` would have been the
  one-line fix but would have thrown that correction away.
  **This restores a documented invariant**, not just the UX: `design_validation._check_bounds` states
  that "the editor already clamps by the object box, which is the more generous measure — so anything
  the editor allowed is comfortably inside what this checks". That was false for any rotated object.
  Verified by compiling the **shipped** `bounds.ts` and checking its output against the server's
  measured ink at 0/15/30/45/90/135/180/270/315°: the client box now contains the server ink at
  **every** angle (it did not at any angle but 0° before), and a 90° object hanging 13.9 mm off the
  platen snaps back on. `make lint` green, `tsc --noEmit` clean, `make build-web` green, `make test`
  562 green (backend untouched).
  **Caveat — no frontend test runner exists** (`package.json` has no vitest/jest), so `bounds.ts`'s
  "unit-checkable off-DOM" comment is still aspirational and this fix is guarded only by the manual
  verification above. Adding a runner is a real gap but a separate decision, not folded in here.
- **T6 (Phase 5) — Text stroke: editor, validator, and both output families** (2026-08-27). §5.7's
  optional decorative stroke, which had never been buildable: the validator refused any stroked
  object (`design.unsupported_property`) and `build_scene` raised "text outline (stroke) is not
  reconstructed". deps: T2. Suite **532 → 562 (+30)**.
  **A stroke is not a stroke attribute — it is a second piece of vinyl.** §6 is blunt that a cutter
  cannot interpret text objects, and it cannot interpret a `stroke` attribute either. So (phase-5
  Q6) a stroked letter is **two cut layers**: the fill colour and the stroke colour, each its own
  SVG, each stock-checked, each counting toward the §5.1 cap and each costing a press pass. For
  sublimation a stroke is simply paint. New `services/render/stroke.py` does the conversion as a
  **shadow silhouette** — the outline dilated outward by the stroke's half-width, cut solid in the
  stroke colour and layered *under* the fill glyphs so only the border shows, which is how outlined
  vinyl lettering is physically produced.
  **The dilation carries no new dependency, which is why this shape was chosen.** A true two-sided
  stroke ring needs boolean clipping; the render stack has none and a clipper is a large dependency
  to add for one control. A Minkowski sum does not need one: emit the original contours, one
  outward-extruded rectangle per boundary edge, and one polygonal disc per vertex, all under the
  **nonzero** fill rule. Every helper shape is positively wound and lands only where the base is
  empty, so helpers can only add area, never punch a spurious hole. Contours are re-oriented by
  even/odd nesting depth and each edge extruded toward the empty side (a per-edge point-in-polygon
  probe), so **counters survive**: an "o" keeps a shrunken hole and the stroke reads as an outline
  rather than a blob. `tests/test_stroke.py` asserts that by sampling the winding number, not by eye.
  **Nothing downstream needed a stroke branch.** `_stroke_path` returns an ordinary `ScenePath` in
  the stroke colour, placed with the *same* transform as the fill line it borders — so vinyl
  separation splits it into its own cut file by fill, sublimation mirrors it, `design_metrics` sums
  its area into `inked_area_mm2`, and the bounds check covers it, all through existing code. The
  stroke's priced area is the **band** (`perimeter × width`), not the silhouette's own area, which
  would re-charge the glyph interior the fill layer already covers.
  **The regression guard is explicit.** Strokes are collected apart from fills and returned first,
  so an unstroked object's path list is exactly what Phase 4 produced;
  `test_an_unstroked_design_is_unchanged_by_t6` asserts SVG equality against the same design with
  the stroke properties absent.
  **A correction to T2, agreed with the product owner.** `_stroke_width_mm` scaled by
  `max(|scaleX|, |scaleY|)`. Fabric does not set `strokeUniform` on design text, so a non-uniformly
  scaled object draws a band thin on two edges and thick on the other two — scaleX 1.0 / scaleY 0.15
  turns a 2 mm stroke into a 0.3 mm sliver top and bottom. `max` reported the *widest* part, so a
  hairline band cleared the weeding threshold. Now `min`: weeding fails at the narrowest point, and
  §5.4 says such a design must be impossible to submit. Strictly more conservative — it rejects
  designs T2 accepted, never the reverse.
  **One new validator rejection, closing the hole the feature opened.** A stroke *colour* the
  pipeline cannot name is as unmanufacturable as an unnameable fill: `_check_vinyl_colors` skips
  non-hex values, so without a guard a stroked design could dodge the stock and cap checks entirely
  by sending `rgb(0,0,0)`. A painted stroke with a non-hex (or missing) colour is now rejected
  `design.unsupported_property`, the same rule the fill already had. A `strokeWidth` of 0 draws
  nothing and is ignored throughout — no phantom cut layer, no press pass the customer never asked
  for.
  **Editor parity is a deliberate non-decision: `strokeUniform` is never set.** Fabric's default
  (the stroke scales with the object) is exactly what the server's dilation reproduces by placing
  the silhouette with the object's own transform. Setting `strokeUniform` would have made the editor
  and the cut file disagree about the border. `deriveUsedColors` now counts a stroke colour when
  `strokeWidth > 0`, mirroring the validator — otherwise the palette would show fewer colours than
  the server enforces and a customer would hit the §5.1 cap with no warning from the UI. The tool
  applies the picker's existing `activeColor` to the outline, so vinyl snapping falls out of the
  method-conditional rendering with no new colour path, and applying a colour to a width-0 outline
  gives it a visible width in the same gesture.
  Deviation from the plan's file list: `services/design_metrics.py` was named but needed **no
  change** — it measures by building the scene, so the stroke's area and extents flowed through
  unmodified, which is the seam working as designed.
  Verified: `make lint` green (ruff + `ruff format --check` 157 files + eslint); `make test`
  **562 green**; `tsc --noEmit` clean; ar/en message-key parity checked. The manufacturing claims
  are asserted by **re-parsing the emitted artefacts**, never by eye: a stroked letter emits two cut
  files in press order (stroke sheet first), neither containing a live text object or the substring
  `stroke=`, every design contour closed with `Z`, the stroke sheet's re-parsed extents exactly 3 mm
  outside the fill sheet's for a 6 mm stroke, and both sheets mirroring together for HTV while the
  registration marks stay put.
- **T5 (Phase 5) — Public clip-art API + searchable picker + insert / recolour / vinyl snapping**
  (2026-08-25). The customer-facing half of the clip-art slice — the editor at last emits the
  `clipArtId` reference T4's validator/renderer already consume. deps: T4. Suite **526 → 532 (+6)**.
  **The mark the browser draws and the reference the server reads are two objects, on purpose.** The
  picker renders each mark's normalised mm `svg_path` as an inline SVG thumbnail and, on insert,
  builds a `fabric.Path` from that same geometry — but the canvas then carries only `clipArtId` +
  placement + fill, and the server ignores the serialized `path` array and re-resolves the geometry
  from the row (phase-5 Q3 / Rule 3). The browser copy is a *display + insert convenience*, never the
  print authority. Proven live: a quote payload whose object declares a fake 1×1 `path` at `left=240`
  is rejected `design.object_out_of_bounds` — because the server bounds-checks the mark's **real**
  100 mm row geometry (240 + 100 > 250), not the client's box.
  **Two Fabric-serialization facts settled by probing, not assumption.** (1) `canvas.toJSON()` takes
  no arguments and drops unknown properties, so `clipArtId` would never reach the server; the
  canvas→store sync now serialises with `canvas.toObject(["clipArtId"])`. (2) A fresh `Path` created
  with the default `strokeWidth: 1` inflates its bbox by 0.5 mm and reports `left = -0.5`, which would
  desync from `render/scene._placement`'s `translate(left, top)` over row geometry whose bbox
  top-left is `(0, 0)`; clip-art paths are created with `strokeWidth: 0` so client placement equals
  server placement exactly. `Path.fromObject` was confirmed to restore the custom `clipArtId`, so a
  saved design resumes and re-saves without losing the reference.
  **Recolour reuses the colour the method already constrains — no new colour path.** The vinyl
  palette only surfaces in-stock swatches and sublimation shows the hex picker; both write the store's
  single `activeColor`. The picker's "apply selected colour" applies exactly that to the selected
  mark, so "snapping to the vinyl palette when vinyl is active" (§5.7) falls out of the existing
  method-conditional rendering with zero extra logic. A new one-way store fact, `activeClipArtId`
  (pushed by the canvas beside `activeText`, symmetric and never written back — Rule 6), gates the
  recolour control so it lights up only when a mark is selected. Inserting/recolouring flows through
  the same debounced canvas→store sync, so `deriveUsedColors` picks up the mark's fill, the vinyl
  press-pass counter moves, and the live quote re-fetches — all existing wiring.
  **Endpoint shape.** `GET /configurator/clip-art?locale&q&category&limit&offset` — active-only,
  locale-resolved (`_pick` fallback, §12), `q` ILIKE-searches **both** `name_ar` and `name_en` (the
  search term is `%`/`_`/`\`-escaped so a literal isn't a wildcard). The response carries `items`,
  `total` (full match count, for pagination) and `categories` — the **unfiltered** distinct active
  set, so the picker's chips stay stable as a search narrows the visible marks. `PublicClipArtOut`
  drops the admin-only `content_sha256`/`is_active` and resolves the bilingual pair to one `name`,
  deliberately not reusing `schemas/admin_configurator.ClipArtOut`.
  **§14 lazy-load, verified in the build output.** `ClipArtPicker` is mounted through
  `dynamic(() => import("./ClipArtPicker"), { ssr: false })`; the built bundle puts the component's
  JSX (`clip-art-heading`) in an async numbered chunk, **not** the `/configure` page chunk.
  Deviation from the plan's file list: none of substance — every named file was touched
  (`schemas/services/api` configurator, `test_configurator_api.py`, `lib/api/{configurator,queries}`,
  `lib/store/configurator`, `lib/canvas/controller`, `StoleCanvas`, new `ClipArtPicker`,
  `ConfiguratorView`, `messages/{ar,en}`). No admin/validator/renderer code changed — T5 is purely
  the read + editor half over T3/T4's foundations.
  Verified: `make lint` green (ruff + `ruff format --check` 155 files + eslint); `make test`
  **532 green**; `make build` green with the picker split into its own chunk; `tsc --noEmit` clean.
  Live on `nibras_scratch` (`make scratch-reset` + `make dev-api-scratch`): the five seeded marks
  list with mm geometry + integer extents; an Arabic `q=نجمة` finds the Star by `name_ar`;
  `category=graduation` returns four marks while `categories` still lists `["graduation","shapes"]`;
  `limit=2&offset=2` returns `total: 5` with `[Mortarboard, Tassel]`; a design quoting the seeded
  mortarboard in gold vinyl prices **base 120000 + method 5000 + one press_pass 7000 = 132000** (the
  server re-resolved and press-pass-counted the mark's colour from row 1), and the out-of-bounds
  probe above is rejected from the real row geometry.
- **T4 (Phase 5) — Clip art through the validator and the production scene** (2026-08-25). The
  manufacturing half, written **before** the editor can place a mark — so the platform can build one
  before a customer can buy one. deps: T3. Suite **501 → 526 (+25)**.
  **What a clip-art object is, decided here.** `{"type": "Path", "clipArtId": 7, "fill": "#c9a227",
  "left": …, "top": …, "scaleX": …, "angle": …}` — Fabric v6 serializes a `Path` as `"Path"`, and
  within this platform a path object *is* a placed mark, because nothing else creates one.
  **The reference is the entire payload the server reads.** A Fabric `Path` also serializes its own
  `path` array; both tiers ignore it completely and re-resolve the geometry from the row (phase-5
  Q3). That is Rule 3 in its strongest form — a customer cannot inject arbitrary geometry into a
  print file, and a placed mark cannot drift from the library it was chosen from. A test states it
  directly: an object whose declared `path` says one thing and whose row says another renders **the
  row**.
  **Placement is the text placement, and that is what T3's normalisation bought.** The row's
  geometry is already millimetres with its bounding box's top-left at `(0, 0)` — the same top-left
  local space `render/scene` lays text out in — so a mark gets the identical
  `translate(left, top) · rotate(angle) · scale(sx, sy)`, with no baseline offset. The duplicated
  transform in the text branch became a shared `_placement(obj)`.
  **Two resolution codes where fonts have one.** `design.clip_art_not_found` is tamper-only (the
  picker offers active marks; nothing is ever hard-deleted), so it falls back to `errors.generic`.
  `design.clip_art_inactive` means the shop retired a mark a saved design still uses — an ordinary
  situation, not an attack, because §3 designs are first-class and resumable — so it gets bilingual
  copy (`Configurator.errors.design_clip_art_inactive`, locales diffed key-for-key).
  **The validator requires an active row; the renderer deliberately does not.** `production` and
  `inventory` resolve marks by id with **no** `is_active` filter: an order already placed carries
  its mark forever and must still render after the shop retires it, which is exactly why T3
  soft-deletes. If the render tier filtered on `is_active`, the shop could make its own paid orders
  unmanufacturable with one click in the admin UI. Both directions are tested.
  **Most of the rules came free, and the tests say so rather than the code.** A mark's fill needed
  no special case to join the vinyl colour set, the stock check, the colour cap and the §4
  `press_pass_cost` — `_check_vinyl_colors` reads every object's fill. Bounds became path-aware the
  moment the renderer emitted the mark, because T2 already measures through `build_scene`. The new
  code is a resolution step and a builder; the rest is coverage proving the existing rules reach it.
  **A real defect found while building: area measurement cannot be borrowed from glyphs.**
  `shaping` measures a glyph with a plain `AreaPen` and that is correct — a font winds its counters
  against its outer contour, so the hole in an "o" subtracts. Clip art has no such guarantee: its
  contour directions come from whatever tool the shop exported from. Measured on the seeded marks,
  the signed sum reports the **laurel sprig — two mirrored leaves wound in opposite directions — as
  zero ink**, which would price a whole mark as free coverage (§4), and the mortarboard at 907 mm²
  of a real ~3 400. `scene._ContourAreaPen` now sums each contour's **magnitude**: exact for
  separate shapes (the ordinary case) and over-reporting only a mark with a genuine enclosed hole,
  by that hole — bounded, small, and in the safe direction. A test pins it with two oppositely-wound
  squares that must measure 200 mm², not 0.
  **`SUPPORTED_OBJECT_TYPES` gained `path`, and `tests/test_capability_parity.py` is the proof it
  was safe to.** T1's forcing function requires every registry member to survive validation *and*
  produce geometry, so `path` could only move out of its `_UNSUPPORTED` list once both halves
  existed. That is the whole point of the registry, exercised for the first time.
  **Deviation from the plan's file list, stated rather than slipped in.** `design_metrics` was
  slated to grow an "inked area of a path" helper; the area belongs beside the geometry that
  produces it, in `scene.py`, exactly as text area comes from `shaping` — so `design_metrics` is a
  pass-through only. Conversely the plan omitted `production.py`/`inventory.py`, which **had** to
  inject clip art at their `build_scene` calls: `scene.py` alone would have left every real order
  containing a mark failing at render, the accept-but-unbuildable gap T1 exists to prevent.
  Verified: `make lint` green; `make test` **526 green**; `make build` green. Live on
  `nibras_scratch` (`make scratch-reset` + `make dev-api-scratch` + `make dev-worker-scratch`):
  a design with Arabic text in white and the seeded mortarboard in gold quotes at **12 000 press
  pass against 5 000 for the text alone** — the mark's colour is a second pass; with the coverage
  rate at 20 dirham/mm² the same design's `printed_area` goes **17 370 → 35 502**, and at half scale
  → 21 903, a quarter of the mark's ink; the mark at `left=240` on the 250 mm platen returns
  `design.object_out_of_bounds` **from its real path geometry** while an object declaring
  `width: 2` and its own tiny `path` is measured from the row regardless; an unknown `clipArtId`
  and a path object with no reference both return `design.clip_art_not_found`; deactivating the
  mark makes the same design return `design.clip_art_inactive`, and reactivating it restores the
  quote. Then the whole order end to end — design saved → cart → checkout `NB-2026-0002` → payment
  verified → proof sent → **customer approved over the tokenised link** → production files: **five
  artefacts, two cut files**, and re-parsing them shows the gold sheet carrying the mark at
  **100.00 × 59.17 mm at x 90–190, y 400–459** (mirrored for heat transfer: 250 − 60 − 100 = 90),
  the white sheet carrying only the shaped Arabic, each file holding **exactly one colour** and
  **zero `<text>` elements**.
- **T3 (Phase 5) — `ClipArt` model, admin CRUD, SVG sanitisation and normalisation**
  (2026-08-25). *Backend complete; §11's admin **screen** for clip-art CRUD is unbuilt and deferred
  to Phase 7 — see "Known gaps / deferred".* The last of SPEC §3's four configurator-inventory
  tables, left to Phase 5 by Phase-3 T1. deps: T1, T2. Suite **460 → 501 (+41)**.
  **The task is really one question: what is a clip-art mark, once it is inside the platform?**
  An SVG upload is not an answer — it is an *executable document format* that can carry script,
  event handlers, remote references and entity bombs, and none of it is manufacturable. The answer
  this task settles is: a mark is **closed-contour geometry in millimetres**, and nothing else about
  the uploaded file survives. `app/core/svgclipart.py` (new) is where that reduction happens, once,
  at admin-upload time.
  **Why once, at upload — the decision that shapes everything else.** Phase-5 Q3 has the customer's
  canvas carry a *reference* (`clipArtId`), never artwork, with the server re-resolving the path
  from the row at validation and render. That only pays off if resolving is cheap: the validator
  runs on **every quote**, so a column read is right and a storage fetch plus an SVG re-parse per
  quote would be an internet-facing parser on the hot path. So the sanitiser runs where an *admin*
  supplies the bytes, and the design tier never parses SVG at all. This is Rule 3 applied one tier
  earlier than usual.
  **`svg_path` holds the path `d` string itself, not a file URL** — a reading of §3's column name,
  recorded under "Deviations from spec" as an interpretation. The same decision means the uploaded
  document is **discarded**: nothing unsanitised is stored, servable, or available to be re-served
  later by a future feature that forgets why the column exists.
  **Reject, never silently strip** (§13.1's principle at the admin boundary). Each cause gets its
  own code — `active_content` (script, `foreignObject`, `style`, `on*`, a `javascript:` URI,
  animation), `external_reference` (`<image>`, `<use>`, any `href`), `entity`, `unsupported_element`
  (live `<text>`, gradients, filters), `invalid_geometry`, `empty`, `too_complex`, `not_svg` — so an
  admin is told *what to fix*. The alternative, quietly dropping what we cannot manufacture, ships a
  mark with a hole in it and the shop finds out at the press.
  **The entity guard is explicit, and that is deliberate.** Probed against the stdlib parser this
  runs on: `xml.etree.ElementTree` **expands internal entities** (a billion-laughs document is
  expanded) while external ones raise. Rather than depend on that behaviour — or add `defusedxml`
  for it — any `<!DOCTYPE`/`<!ENTITY` is refused before parsing. No mark needs one.
  **Normalisation — the contract T4/T5 will read.** Geometry comes out in **millimetres** (1 unit =
  1 mm, §5.4, so the browser and `svgwrite`/`cairosvg` consume one string with no scale factor
  anywhere), uniformly scaled so the longest side is exactly `NORMALISED_LONGEST_SIDE_MM = 100`
  (aspect exact — a circle stays a circle), translated to put the bounding box's top-left at
  `(0, 0)` (the same top-left local space `render/scene` places text in), with **every contour
  closed** (a cutter cuts contours; an open subpath is not a shape). `view_width_mm`/
  `view_height_mm` are those extents rounded **up** to whole millimetres: integers keep the schema
  float-free, and rounding up means the declared box can never under-report the ink — the safe
  direction for the bounds check T4 adds. The source file's own `width`/`height`/`viewBox` therefore
  influence *only* the aspect ratio; an admin never authors physical dimensions in their drawing
  tool (confirmed with the product owner before implementing, alongside discarding the original).
  **Transforms are flattened here, not left to `fontTools`.** `svgLib`'s `PathBuilder` understands
  only an element-level `matrix(...)` and does not accumulate an ancestor `<g transform>` — and a
  group chain is exactly how every drawing tool exports a grouped mark, so the seam had to be
  written: `translate/scale/rotate(a)/rotate(a cx cy)/matrix/skewX/skewY`, composed down the tree
  and baked into the emitted coordinates, so the stored path carries no transform for a downstream
  consumer to misread (the same principle `Scene.transformed` follows).
  **`content_sha256` is the mark's identity**, the role `DesignFont.file_sha256` plays for a font
  binary: the same drawing exported at any scale normalises to the same string and so the same hash.
  **What this task deliberately did *not* do: enable an object type.** `SUPPORTED_OBJECT_TYPES` is
  untouched and `tests/test_capability_parity.py` is unchanged and green — `path` is still in its
  `_UNSUPPORTED` list. T1 exists precisely to stop a tag being added before both halves exist, and a
  row in a table is not a half. T4 enables the type, with the validator rule and the scene builder.
  **Seeded:** five graduation-appropriate marks (mortarboard, tassel, star, laurel sprig, diploma
  scroll) authored as minimal SVG documents and pushed through **the same sanitiser the admin upload
  uses**, so a seeded row and an uploaded row are identical in shape — the starter library is not a
  special case. They are placeholders the shop replaces with its own artwork; simple single-outline
  paths keep them readable in review. `SeedSummary` gains `clip_art`.
  **No frontend in this task**, matching the plan: there is no admin configurator UI yet (the
  existing `admin.font_family_taken` and friends have no message keys either), and the customer
  picker is T5. The new codes get their copy when a UI reaches them.
  **Tests (+41), and how they argue.** New `tests/test_svgclipart.py` (31, DB-free) splits into the
  safety half — one test per rejection cause, including an internal *and* an external entity
  declaration — and the geometry half, which asserts the normalisation contract **by re-parsing the
  emitted path with `fontTools.svgLib.path.parse_path`** (CONVENTIONS §7; a `d` string's `H`/`V`
  commands take a single operand, so string-matching or "the numbers alternate x, y" silently
  mis-measures). Containment claims carry a 1e-3 mm tolerance — the emitted path's own three-decimal
  precision, half a micrometre, four orders of magnitude below anything a press can resolve — stated
  rather than hidden in a rounding. `test_admin_configurator.py` adds the upload→row loop (bilingual
  round-trip; **nothing written to storage**), the `<script>`/remote-`<image>`/non-SVG rejections
  with no row left behind, metadata PATCH leaving geometry untouched, soft delete, and Rule 4 stated
  as a test: a category this codebase has never heard of round-trips. `test_models.py` and
  `test_seed.py` cover the table set, the integer-mm columns and the seeded rows' geometry.
  Verified: `make lint` green; `make test` **501 green**; migration `upgrade head` → `downgrade
  base` → `upgrade head` clean (run against `nibras_scratch`, never the dev DB). Live on
  `nibras_scratch` (`make scratch-reset` + `make dev-api-scratch`): the five seeded marks list with
  closed geometry and integer mm extents; a 512×512 crest with a nested `translate`+`scale` group
  uploads and normalises to 100×85 mm; **five hostile or unmanufacturable uploads each return their
  own code** — `admin.clip_art_active_content` (script), `admin.clip_art_external_reference` (remote
  `<image href>`), `admin.clip_art_entity` (`<!ENTITY>`), `admin.clip_art_unsupported_element` (live
  `<text>`), `admin.clip_art_not_svg` 415 (PNG bytes in a `.svg` filename) — and **not one left a
  row**; a bilingual PATCH updates the Arabic name and category while `svg_path`/`content_sha256`
  stay byte-identical; DELETE returns `is_active: false` with the row and its geometry intact
  (phase-5 Q3 — a frozen order must still resolve its mark); an unknown id returns
  `admin.clip_art_not_found`.
- **T2 (Phase 5) — Harfbuzz-exact bounds, the §5.4 minimum thresholds, and `printed_area_cost`**
  (2026-08-25). Three pieces of debt that had each been *decided* and never built, bundled because
  they share one input: exact server-side metrics. deps: none. Suite **431 → 460 (+29)**.
  **1. §13.1's harfbuzz recomputation, two phases late.** §13.1 requires the validator to
  "re-measure the shaped text with harfbuzz metrics". `design_validation._estimate_extent` was still
  a character-count heuristic (`0.7` advance, `×1.3` for Arabic) carrying a comment promising the
  real metrics in Phase 4. They arrived in Phase-4 T5 and nothing was switched over. **The number
  that shows why it mattered:** `مبروك للخريجين` at 40 mm inks **243.92 mm** and fits the 250 mm
  platen; the heuristic called it **509.60 mm** and refused it. Arabic joins and ligates, so
  character count is a bad proxy for width — every design between those two numbers was rejected
  for a reason that did not exist.
  **2. §5.4's minimums, which did not exist at all.** Deferred out of Phase 3, adopted as Phase-4
  decision Q6, never built — and `CONVENTIONS.md` §7 had been *claiming* they existed. Now
  `design.text_too_small` (effective `fontSize × scaleY`) and `design.vinyl_stroke_too_thin`, both
  `Setting`-backed, enforced on the save, quote, cart-add and checkout paths.
  **3. §4's `printed_area_cost`, whose input was being computed and thrown away.** `ScenePath`
  already carried `area_mm2`. It is now a breakdown component: measured mm² of ink × a per-mm² rate.
  **The design decision worth arguing with: the validator measures by *building the scene*.**
  `services/design_metrics.py` (new) is the seam, and it calls the production renderer's
  `build_scene` rather than deriving extents from `text_extent`. The alternative would have been a
  second layout implementation — wrapping, alignment, multi-line stacking — sitting beside the
  renderer's and free to drift from it. Measuring through the renderer means the validator checks
  **the geometry that will actually be printed**, which is the strongest reading of §13.1, and it
  makes validator/renderer agreement structural instead of a list somebody maintains. The price is
  real and measured: **~17 ms per quote** (warm) against ~5 ms for a metrics-only path, plus ~240 ms
  once per font per process to parse the sfnt. Quotes are debounced 300 ms client-side and
  rate-limited, so that is affordable; the numbers are in the module docstring so the next profiling
  decision starts from evidence rather than a guess.
  **A deliberate semantic change: bounds are now ink, not boxes.** "Does the ink fit the platen" is
  the manufacturing question; "does the client's declared box fit" was a proxy for it. This is more
  permissive — a textbox may overhang if its glyphs do not — and it is safe, because the editor
  clamps by the object box (`lib/canvas/bounds.ts`) and is therefore stricter than the server.
  **Two decisions taken with the product owner before implementing** (both recorded in the plan):
  stroke gets its §5.4 threshold **and** the property-level parity gate; a font whose binary cannot
  be resolved is rejected at the quote rather than silently falling back to an estimate.
  **Three more accept-but-unbuildable gaps found while building, all the T1 bug one level down.**
  T1 closed object *types*; these are properties, and each was accepted by the validator and refused
  by `build_scene`: (a) a **stroke** or **flip** — now `design.unsupported_property`, with the
  §5.4 threshold checked *first* so a hairline stroke gets the specific `vinyl_stroke_too_thin`
  message rather than the generic one; (b) a **text object naming no font** — now
  `design.font_not_found`, because "no font" is the actionable thing to say; (c) a **non-hex fill**
  — now `design.unsupported_property`, and this one was not merely unrenderable:
  `_check_vinyl_colors` skips anything that is not a hex string, so **before T2 a vinyl design could
  send `rgb(170,178,189)` and dodge the stock check, the colour cap and the press-pass count
  entirely**, being priced as though it used no vinyl at all. Two of the three were found by the new
  `design.unrenderable` backstop firing in the test suite, which is precisely the job it was added
  for — and each was then given its own specific code rather than left to the backstop.
  **`normalise_hex_fill` moved into `core/fabric.py`** so the validator and the renderer share one
  judgement about which fills are printable (the module already exists to stop exactly this drift).
  A side effect worth having: `#fff` and `#FFFFFF` are now one colour to the stock lookup, the
  colour cap and the cut-file separation alike, where before the validator would have called the
  shorthand an unknown colour while the renderer expanded it.
  **Seeded at 0, deliberately.** All three new `Setting` rows (`configurator.min_text_height_mm`,
  `configurator.min_vinyl_stroke_mm`, `pricing.printed_area_rate`) ship at 0 — thresholds off, area
  pricing off — following the `pricing.setup_fee` precedent. What counts as too small to press or
  too thin to weed is measured on the shop's own press and cutter, and what coverage is worth is the
  shop's pricing call; inventing either here is the hardcoded rule Rule 4 exists to prevent. A
  missing or malformed row likewise disables the check rather than refusing orders.
  **Copy:** `Cart.components.printed_area` plus `Configurator.errors.design_text_too_small` and
  `design_vinyl_stroke_too_thin` — the two codes a customer reaches by shrinking text. The
  tamper-only codes (`unsupported_property`, `font_unavailable`, `unrenderable`) fall back to
  `errors.generic`, consistent with T1's policy. Locale parity asserted key-for-key.
  **Test-fixture changes, stated rather than slipped in:** four `DesignFont` fixtures gained a real
  `file_sha256`, and `test_designs._canvas()` gained `fontFamily` and `fill`. None of these weaken
  an assertion — they were unrealistic rows (the seed and the admin upload have always recorded a
  hash; the editor always sets a family and a fill) that only passed because the validator never
  looked. Every other existing expectation is untouched, including the `test_pricing.py` tier
  boundaries, which the 0-rate default leaves unmoved.
  Verified: `make lint` green; `make test` **460 green**; `make build` green. Live on
  `nibras_scratch` (`make scratch-reset` + `make dev-api-scratch`): the 243.92 mm Arabic string
  quotes where Phase 3 refused it and the same string at `left=100` still returns
  `design.object_out_of_bounds`; a 4 mm object quotes with no threshold row and returns
  `design.text_too_small` once the shop sets 6 mm; a 0.2 mm vinyl stroke returns
  `design.vinyl_stroke_too_thin` against a 1 mm minimum while a 3 mm one returns
  `design.unsupported_property`; `flipX` and `rgb(...)` fills both return
  `design.unsupported_property`; and with the rate at 20 dirham/mm² the breakdown gains
  `printed_area: 17370` for `مبروك` and `39312` for `مبروك للخريجين` — more ink, more cost. **The
  Rule-3 re-validation contract shown end to end:** a 4 mm design saved while the threshold was off
  was then refused at **cart-add** with `design.text_too_small` after the shop tightened it.
  **Found, not fixed — logged for a later task.** Admin-uploaded fonts are stored through the
  `StorageBackend` under `fonts/<uuid>.woff2`, but `resolve_font` reads
  `assets/fonts/<family>.woff2`, so **only the four seeded families resolve**. This is a Phase-4 T4
  gap, not a T2 regression: such a font already failed at proof-render time. T2 moves the failure
  forward to the quote (`design.font_unavailable`), which is the better place for it but makes the
  gap immediately visible. Fixing it means deciding where design fonts live; see "Known gaps".
- **T1 (Phase 5) — Design-capability parity: validator allowlist ⇄ renderer registry**
  (2026-08-25). The first Phase-5 task, and deliberately not a feature: it closes a **live defect**
  before the phase starts adding the object types that would make it dangerous. deps: none.
  **The defect, as found and as proven.** Phase-5 planning probed it against `nibras_test` rather
  than inferring it: a design carrying `{"type": "image", "src": "http://…", …}` was **accepted** by
  `services/design_validation.py` `validate_design` — there was no object-type rule anywhere in the
  validator; `_estimate_extent` fell back to the client-declared box for a non-text object, the font
  and Arabic checks skipped it, and on a sublimation design no fill check applied — and then
  **refused** by `services/render/scene.py` `_object_paths` with `SceneError`. So the design was
  quoted, added to a cart, checked out and **frozen onto the order**, and the failure surfaced only
  when `send_proof` tried to render it: the order jams at `proof_sent` and the shop's only move is
  to cancel. The exposure was small only because the shipped editor makes text objects and nothing
  else — which is exactly what Phase 5 changes.
  **`SUPPORTED_OBJECT_TYPES` (`app/core/fabric.py`)** — one frozenset naming every Fabric type the
  platform can carry **end to end**, and the only answer to "can we manufacture this?". Both tiers
  read it: the validator rejects anything outside it, the renderer refuses it too. It sits in
  `core/fabric.py` because that module already exists to stop these two tiers drifting on how a
  serialized Fabric object is read (the §5.8 item-7 principle applied to object types). Today it
  **is** `TEXT_TYPES` — the sets are equal now and separate as Phase 5 proceeds. Structural
  capability, not a business rule, so it is code rather than a DB row (Rule 4 governs colours,
  methods and prices, all still rows). **No `path`/`group`/`image` tags were pre-added**: the phase
  plan lists them as later additions, and a tag in the registry without both halves does not
  "enable" anything, it re-opens the gap.
  **Validator** — new `design.unsupported_object`, raised by `_check_object_types` as the **first**
  object check, ahead of fonts, bounds and the Arabic constraints. Ordering is deliberate: every
  later check reads properties whose meaning presumes a kind we understand, so answering
  `font_not_found` for an object that can never reach a print file points the customer at the wrong
  thing (asserted by a test). An object with **no `type`** is rejected too — `object_type` yields
  `""`, which is not in the registry, and an untyped object is as unmanufacturable as an unknown
  one. One change covers **save, quote, cart-add and checkout**, because all four route through
  `validate_design` (`services/design.py`, `services/pricing.py`, with each router mapping the code
  to a 422).
  **Renderer** — `_object_paths` now gates on the registry instead of its own `is_text`, plus a
  second branch for "in the registry but no builder here". That branch is unreachable today and
  exists because the alternative to raising is returning `[]`, i.e. **silently dropping an object
  from a print file** — the failure this module's docstring says it refuses to allow. **One
  deliberate asymmetry, commented at the call site:** the `visible is False` early return stays
  *above* the type gate, so a hidden unsupported object still yields no paths. The safety property
  runs one way — everything the validator accepts must be buildable — and the validator rejects an
  unsupported type regardless of visibility, so the renderer being more permissive about invisible
  content is unreachable rather than a hole.
  **`tests/test_capability_parity.py` (new) — the forcing function, and I verified it actually
  fires.** A cross-tier invariant belongs to neither module, and it needs a `db_session` that
  `test_scene.py` (deliberately DB-free) does not have, so it gets its own file. `_SAMPLES` must
  cover `SUPPORTED_OBJECT_TYPES` exactly, and each sample must pass validation **and** produce
  geometry. Proven by temporarily adding `path` to the registry: with no sample and no builder,
  three tests fail naming what is missing; with a sample but no builder, the round-trip test fails
  with *"type 'path' is in SUPPORTED_OBJECT_TYPES but this renderer has no builder for it"*. Working
  tree restored after each. A guard that has never been seen to fail is not a guard — and this one
  is what makes T4/T6/T8/T10 safe, since each must extend both tiers before its type can be ordered.
  **No frontend change, deliberately.** `design.unsupported_object` is unreachable from the shipped
  editor; it is a tampering/bug signal. `useApiErrorMessage` falls back to
  `Configurator.errors.generic` for unmapped codes, which is how the other tamper-only codes
  (`design.arabic_char_spacing`, `design.vinyl_color_not_found`, `design.font_not_found`) already
  behave. A message key would imply a UI state that cannot occur; when T4/T10 make an object type
  real, any *reachable* rejection gets its own copy then.
  Verified: `make lint` green; `make test` **431 green** (+24; the 407 baseline unchanged, and
  nothing existing was weakened — the additions to `test_scene.py` are purely additive, including
  the untouched hidden-object assertion). Live on `nibras_scratch` (`make scratch-reset` +
  `make dev-api-scratch`; the walkthrough is read-only but needs seeded rows, and the dev DB has
  none — seeding it was not mine to do): the finding-4 payload and an untyped object each return
  **422 `design.unsupported_object`** from `POST /pricing/quote`, where before this task the same
  request returned a priced quote, and an Arabic text design on the same stole still quotes
  normally at 130000 (base 120000 + sublimation surcharge 10000).
  **Not covered here:** the save/cart/checkout boundaries were verified through the shared
  `validate_design` in tests rather than over HTTP (they need a session + CSRF); the quote endpoint
  was the live one. The renderer half is asserted by unit tests, not by a full order-to-artefact
  run — Phase 4's pipeline is untouched by this task.
- **T13 (Phase 4) — Phase-4 verification + docs + BUILD_STATE** (2026-08-24). The phase gate. Twelve
  tasks had each been verified in isolation, but Phase 4 had never been **closed out**: §15's
  acceptance criteria had not been run end to end against the finished system, and §16's deliverable
  list still had a Phase-4-shaped hole in it. **No feature code** — the output is a verified
  acceptance run plus documentation. deps: all of T1–T12 (verified).
  **The gap that mattered: no sublimation order had ever been rendered live.** T7's mirroring and
  true-size claims were asserted by unit tests, and T12's walkthrough placed a *vinyl* order — so the
  one artefact §15 names explicitly ("with the sublimation transfer **mirrored**") had never come out
  of the real pipeline. T13 ran **two** orders, one per method, because the artefact families are
  disjoint and §15 names both. **§15 acceptance: PASSED**, every claim measured by re-parsing the
  artefacts **out of the downloaded ZIP** rather than out of the renderer:
  **Sublimation** (NB-2026-0001, 1 colour) — 3 artefacts; media box **256.00 × 1606.00 mm** (the
  250 × 1600 print area + 3 mm bleed on all four edges, exact to 0.01 mm); the design's x-extent
  `[112.05, 168.13]` images as `[84.87, 140.95]` = `bleed + (250 − x)`, i.e. **112.1 mm from the left
  edge becomes 112.1 mm from the right**, and the emitted PDF carries that scene to within 0.02 mm;
  y is offset by the bleed only, so a design at the top **stays** at the top (mirrored on X, not
  flipped). **Vinyl** (NB-2026-0002, 2 colours) — 5 artefacts; **exactly one cut SVG per distinct
  colour**, each `width="250mm" height="1600mm" viewBox="0 0 250 1600"`, each carrying **only its own
  fill** (`[#c9a227]`, `[#c0392b]`), plus the weeding guide. **Both** — generation refused with
  **409 `production.proof_not_approved`** before approval and accepted (202) after; the proof read
  and approved over the tokenised link with **no session and no CSRF**; and **no artefact contains a
  live text object or an embedded font** (Rule 1 / §6 "Both") across all 8 emitted files.
  **Two false alarms during verification, both mine, both instructive.** The first acceptance script
  asserted the transfer's glyphs span the full Textbox width (`left=20, width=150`) — they do not,
  because the text is `textAlign: right` in an RTL box, so it sits at the right-hand end. The second
  measured the scene by scraping numbers out of `path_d` and assuming they alternate x, y — glyph
  outlines contain **`V`** (vertical lineto, *one* operand), so that silently mis-measured every
  path. Both looked like a mirroring defect and neither was; the renderer was correct throughout. The
  fix was to check the claim as a **relationship** between two things measured from the system
  (`scene → sublimation_scene`, then artefact vs imaged scene) and to parse paths with
  `fontTools.svgLib.path.parse_path` + `BoundsPen`. **That lesson is now a convention** (§7) so the
  next person measuring an artefact does not repeat it.
  **Docs written.** `docs/ARCHITECTURE.md` — the **production-pipeline section** §16 asks for
  ("explaining the Fabric/Zustand boundary **and the production pipeline**"), which previously said
  only "not yet built": the one-way `frozen design_json → build_scene → Scene → artefacts →
  ProductionFile → ZIP` path and why the frozen snapshot is the input (Rule 3); why everything is
  outlined before it reaches a file, and the sha256-verified font twins; the proof gate as a state
  machine (only the customer opens it, uniform 404, enforced twice, and why the proof render itself
  is *not* gated); what is a `Setting` row and why; the worker seam. Stack line and the two-tier
  Arabic section updated from "Phase 4 will…" to what exists. `docs/CONVENTIONS.md` — new **§7
  Production pipeline realised patterns** (renumbering Working agreement/Commands to §8/§9), and §1's
  now-false "Rules 1, 3, 6 are dormant" note replaced: **all six rules are live as of Phase 4**.
  BUILD_STATE — a consolidated **Phase 4 decisions** section (Q1–Q11 were spread across the phase
  plan and thirteen task entries, which is not somewhere you can look a decision up), plus two stale
  "Known gaps" entries corrected (`ARCHITECTURE.md` is written; the server shaping stack was decided
  at Q1).
  **One real defect found and fixed:** `make dev-worker` reads `backend/.env`, so it binds to
  `nibras_dev` — meaning any scratch render walkthrough had the API on `nibras_scratch` and the
  worker on `nibras_dev`, and every render job silently failed to find its order. I hit this during
  T12. Added **`make dev-worker-scratch`** (same URL derivation as `dev-api-scratch`/`scratch-reset`),
  cross-referenced from `dev-worker`'s help text, and recorded the pairing rule in CONVENTIONS §7.
  `.env.example` and `deploy/` were re-verified rather than assumed and needed no change — the
  Phase-4 keys (`RENDER_FONTS_DIR`, `QUEUE_*`, `PROOF_RATE_LIMIT_*`, `PUBLIC_WEB_BASE_URL`) and the
  worker + proof-reminder units are complete, and the units already note that the api/web units,
  `Caddyfile` and `backup_db.sh` ship in Phase 7.
  Verified: `make lint` green; `make test` **407 green** (unchanged — T13 adds no code and no tests);
  `make build` green; and the §15 acceptance above, from `make scratch-reset` with a real RQ worker
  on the scratch DB, all mutations through `make dev-api-scratch` (CONVENTIONS §3).
  **Honest residue carried into Phase 5+:** the sublimation **colour-correction table ships as
  identity and is uncalibrated** — §6 requires calibrating it against a physical test print, which
  needs a printer and is a shop task, not a code task; **vinyl consumption is an estimate**, not a
  measurement (a stock count is the cure, not a better formula); the **ADR-001 Safari/iOS shaping
  gate is still unverified** (needs Apple hardware); and the §11 **low-stock alerting UI**, the order
  queue's production-day view, and the method filter for the vinyl operator remain unbuilt.
- **T12 (Phase 4) — Admin production UI + customer proof-approval page (frontend)** (2026-08-24).
  T10 and T11 built the entire production pipeline and proved it with a `curl` walkthrough, but
  **nothing in a browser could reach any of it**: no way to send a proof, no page for the customer to
  approve one, no generation button, no ZIP — and the `{public_web_base_url}/{locale}/proof/{token}`
  link T11 puts in the customer's WhatsApp message **404'd in Next.js**. T12 makes §8's gate operable
  by the people it was designed for. **Frontend + a small deliberate backend seam; the suite grows
  405 → 407 (+2).** deps: T10/T11 (verified). **The backend addition, stated plainly:**
  `AdminOrderDetailOut` gains `is_configured`, `proof_sent_at`, `proof_approved_at` and
  `allowed_transitions`, populated in `build_detail` from the **already-existing** `is_configured()`
  and `_allowed_targets()`. This was not optional dressing on a "frontend" task — the §11 order detail
  could not render the gate at all from the old contract: there are no proof stamps on it, and
  because `OrderItemOut` carries the frozen product identity and **not** `design_id`, a client
  genuinely **cannot tell a configured stole from a catalogue line**. `allowed_transitions` is the
  Rule-4 call: re-deriving the §8 graph in TypeScript would be a second copy free to drift from the
  one `transition` enforces, so the server serves the edge set and the dropdown renders exactly it.
  A side effect worth naming — the staff dropdown had been offering **`proof_approved`**, which the
  server *always* rejected with 409 because only the customer's token may set it; `_allowed_targets`
  already excluded it from both graphs, so the correct dropdown fell out for free. **`lib/api/
  production.ts`** (new): Zod mirrors of the T10 contract + `enqueueProductionFiles` /
  `listProductionFiles` / `downloadProductionZip`. The ZIP is fetched and blob-downloaded rather than
  linked with a bare `<a href>` — `apiFetch` only speaks JSON, so a raw link would render a 404
  `production.no_files` as a JSON page instead of a localized message; the blob is same-origin, so
  `download` is honoured even though the API is not. **`lib/api/proof.ts`** (new): the **only mutating
  client in the codebase that sends no CSRF token and depends on no session** — the token *is* the
  capability, and the file says why at the top so nobody "fixes" it later. **`ProductionPanel.tsx`**
  (new): mounted only for a configured order; shows the gate as timestamps (so staff see *why*
  generation is unavailable, not merely that it is), the **server-rendered** proof as a link plus an
  embed (the link is the dependable route — phones handle inline PDFs unevenly), the generate button
  disabled until `proof_approved_at` is set, and the artefact list with the vinyl `color_hex` as a
  swatch. The file list **polls itself** via `refetchInterval` while the RQ job is queued/started and
  stops when it settles. The UI gate and the server's 409 resolve to the **same message**, so the
  button and the pipeline can never contradict each other. **`ProofApproval.tsx` + `app/[locale]/
  proof/[token]/page.tsx`** (new): the §8 no-login surface — no session query, no CSRF, no server
  prefetch (a credential must not be baked into cacheable HTML). A dead token gets the server's flat
  not-found copy: T11 deliberately refuses to distinguish unknown/superseded/used so the endpoint is
  not an oracle, and the page **must not undo that** by being friendlier. Rejection **requires a note
  in the UI** though the API allows null — "change something" with no reason is unusable to the shop
  (the same UX-gate-with-server-authority shape as the mandatory cancellation note). **Copy:** new
  bilingual `AdminOrders.production.*` (headings, the five `ProductionFileKind` labels, RQ job-status
  labels) and a new top-level **`Proof`** namespace, each with its own error bag; method labels
  **reuse** `Configurator.method.*` rather than a third copy of the same two words. Every error key
  was cross-checked against the codes the backend actually raises — which caught two guesses
  (`proof.already_approved` and `production.not_found` do not exist; the real codes are
  `proof.not_pending` and `production.order_not_found`). Locale parity asserted key-for-key.
  **Incidental fix, outside T12's scope but found by it:** `test_generated_at_is_recorded` (T10) was
  intermittently failing under load. `ProductionFile.generated_at` is a `server_default=func.now()`,
  and Postgres `now()` is `transaction_timestamp()` — the moment the test's enclosing transaction
  opened, *before* its seeding runs — while the test compared it to a Python wall clock sampled
  *after* seeding, with only the one second of slack a `replace(microsecond=0)` bought. Both sides now
  read the same clock (`select(func.now())`); the semantics were verified directly against Postgres.
  **Tests:** `test_admin_orders.py` +1 (a standard order reports `is_configured: false`, no proof
  stamps, and the Phase-2 edge set — the proof/production states never appear on its menu);
  `test_order_lifecycle.py` +1 (a configured order's detail carries the stamps as they are set, and
  **`proof_approved` is absent from `allowed_transitions` at every stage of the pipeline** — that
  payload is now the only thing between staff and approving a proof on the customer's behalf).
  Verified: `make lint` green (ruff + `ruff format --check` [150 files] + eslint, which enforces
  Rule 5's logical-property ban); `make test` **407 green** (+2; existing 405 unchanged); `make build`
  green with `/[locale]/proof/[token]` routed; and a **live scratch walkthrough with a real RQ
  worker** (`make scratch-reset`, mutations via `make dev-api-scratch`) — configured order
  **NB-2026-0001** (3 × royal-blue vinyl stole) placed → detail reported `is_configured: true`,
  `allowed_transitions: [cancelled]` → payment verified → `[cancelled, proof_sent, refunded]`, with
  **`production-files` 409 `production.proof_not_approved`** and staff `→ proof_approved` **409
  `admin_orders.illegal_transition`** → `proof_sent` stamped `proof_sent_at` and minted token
  `AUx-TaUY…` → **`GET /proof/{token}` 200 with no cookie jar and no CSRF header**, returning every
  field the page renders; a wrong token **404 `proof.not_found`** → `/ar/proof/{token}` and
  `/en/proof/{token}` both **200** with `dir="rtl"` / `dir="ltr"` correct → customer approved with
  **no session** → gate opened (`allowed_transitions: [cancelled, in_production]`) → generation
  **202**, job **finished**, **4 artefacts** (`vinyl_cut #c9a227`, `weeding_guide`, `proof`,
  `job_sheet` — no sublimation transfer, correctly, for a vinyl order) → **ZIP 200** with
  `Content-Disposition: attachment; filename="NB-2026-0001-production.zip"` and all four members
  present; a second approve **409 `proof.not_pending`**; both GETs confirmed to work **cookie-only,
  no CSRF header** (what the client actually sends). **Not verified by machine:** the rendered look of
  the two new surfaces in a real browser — no headless browser is installed here, so the pages were
  confirmed to serve 200 with the correct `dir` and to type-check under `next build`, but the visual
  RTL/LTR pass and the click-through are a human step (see the §15 walkthrough in T13).
  **Deferred:** the §11 inventory/low-stock **UI** (still backend-only, per Q7 — *backend-complete /
  UI-deferred; assigned to Phase 7 at the 2026-09-02 triage, not launch-blocking, see "Known gaps /
  deferred"*); the order queue's production-day view (§11, not in T12's file list — Phase 7) ~~and
  method filter for the vinyl operator~~ (*the method filter was **delivered** at Phase-5 T15 under
  Q16; this clause was stale*); admin re-send of a proof beyond the existing `proof_sent`
  transition; and any customer-side editing of a placed design (out of scope per Q9).
- **T11 (Phase 4) — Configured-order lifecycle + proof gate + tokenised link + inventory
  (backend)** (2026-08-24). T10 built the door and the lock — production files refuse to generate
  unless `Order.proof_approved_at` is set — but **nothing set it**: no transition sent a proof, no
  token was minted, no customer could approve anything, and the §8 pipeline
  `payment_confirmed → proof_sent → proof_approved → in_production → quality_check → ready/shipped`
  was still the Phase-2 standard graph with the configured edges dormant. T11 makes the gate operable
  and adds the §11 inventory movement that "no material is consumed" actually refers to. **Backend —
  service + endpoints + one migration + a scheduler unit; the suite grows 385 → 405 (+20).** deps:
  T2/T3/T10 (verified). **Two deliberate design calls, both stated at their call sites:** (1) **the
  proof render is not behind T10's gate** — the gate protects *production files*, the artefacts that
  consume material, while the proof is the gate's own **input**; gating it would deadlock the pipeline
  (no proof → no approval → no proof), so `send_proof` renders exactly one artefact and touches no
  material; (2) **`proof_approved` is not an admin-reachable transition** — it is absent from
  `_CONFIGURED_TRANSITIONS` and set *only* by `POST /proof/{token}/approve`, mirroring the Phase-2 rule
  that `payment_confirmed` is reachable only through `verify_payment` ("so an order's status can't
  claim payment confirmed without the payment actually being verified"). Staff must not be able to
  click past the customer, or §8's hard gate is a formality. **`services/proof.py`** (new):
  `send_proof` (renders the T9 proof via `production._render_item`, stores it as a
  `ProductionFile(kind=proof)` replacing any previous one, mints `secrets.token_urlsafe(32)` — the
  `Design.share_token` precedent — stamps `proof_sent_at`, **clears any previous approval and reminder
  stamp**, appends the `OrderEvent` and enqueues the bilingual notification carrying
  `{public_web_base_url}/{locale}/proof/{token}`); `approve` (stamps `proof_approved_at`, event actor
  **`customer`**); `reject` (Q9 — back to `payment_confirmed`, **clears the token** so the rejected
  proof's link dies, records the note, notifies); `load_by_token`; and `due_reminders`/
  `send_due_reminders` (§8's "configurable auto-reminder if a proof sits unapproved for 24 hours",
  windowed by `notifications.proof_reminder_hours` and made **idempotent** by the new
  `proof_reminder_sent_at`). **`api/proof.py`** (new): three routes with **no session, no CSRF and no
  account** — the token *is* the capability. Unknown, superseded and cleared tokens all answer a flat
  **404 `proof.not_found`**, because a distinct "expired"/"already used" reply would turn the endpoint
  into an oracle for guessing tokens; rate-limited per IP (`proof_rate_limit_*`, the guest
  order-lookup precedent, §13.4). Responses are built **before** the commit, since a post-commit
  refresh expires the relationships and lazy-loads them outside the async context.
  **`services/inventory.py`** (new, §11/Q7): `consume_for_order` on `in_production` and
  `restock_for_order` on `cancelled`, in the **same transaction** as the transition so stock and status
  can never disagree. The stole count is **exact** (`stock_qty -= quantity`); the vinyl length is an
  **estimate** — per distinct colour, `(the colour's own bbox height + waste margin) × quantity`, the
  bbox taken from the **T6 scene rebuilt from the frozen design** (Rule 3), with
  `inventory.vinyl_waste_margin_mm` a Setting precisely because the margin is a guess until a shop
  measures its offcuts. Restock only runs for an order that actually reached production (the
  `OrderEvent` log is the record — no extra state), and stock floors at zero rather than going
  negative. The margin-change caveat is documented in the module docstring rather than hidden.
  **`services/admin_orders.py`** (edit): `_CONFIGURED_TRANSITIONS` alongside the **untouched**
  `_STANDARD_TRANSITIONS`, selected by a new `is_configured(order)`; `proof_sent` routes through the
  proof service (which owns that edge's event + notification), and `in_production`/`cancelled` call the
  inventory service. **Schema:** `Order.proof_reminder_sent_at` + migration **`f4a5b6c7d8e9`** — without
  it the hourly sweep would re-send on every tick; §8 asks for *a* reminder, not a drip.
  **Scheduler (Q8):** a **systemd timer**, not `rq-scheduler` — `app/reminders.py` (a `python -m`
  one-shot mirroring `app/worker.py`) + `deploy/nibras-proof-reminder.{service,timer}` (hourly,
  `Persistent=true`) + `make proof-reminders`. Rationale recorded in the module: rq-scheduler means a
  new dependency and a second supervised process for one hourly query, while a timer reuses the pattern
  the worker unit established — and the sweep's idempotency is what makes the cheaper option safe.
  **Copy + config:** four bilingual template pairs (`proof_sent`/`proof_approved`/`proof_rejected`/
  `proof_reminder`) in the backend registry (Rule 5 — no copy in Python); `public_web_base_url` +
  `proof_rate_limit_*` in `core/config.py` + `.env.example`; `notifications.proof_reminder_hours` (24)
  and `inventory.vinyl_waste_margin_mm` (20) seeded (Rule 4). **Tests:**
  `tests/test_order_lifecycle.py` (new, +10) — a configured order walks the **full** §8 pipeline with an
  `OrderEvent` per step (actors `admin` + `customer`); **staff cannot transition to `proof_approved`**;
  a standard order still cannot reach `proof_sent`; `in_production` takes exactly 3 stole units and a
  bounded vinyl length; cancellation **restocks exactly**; a cancel *before* production moves nothing;
  the cancellation note is still mandatory; movement is computed from the **frozen** design (editing the
  live stole row afterwards changes nothing); stock floors at zero. `tests/test_proof_api.py` (new,
  +10) — sending mints a token, stores a real PDF and puts the **tokenised link** in the notification;
  the customer reads and approves **with no session and no CSRF**; unknown/superseded tokens are a flat
  404; rejection returns to `payment_confirmed`, kills the link and records the Arabic note; a second
  approve is 409; **production generation is blocked until the token is used and works after**; a
  re-proof clears the previous approval; the reminder fires **once** and the window is a Setting; an
  approved proof is never chased. `tests/test_models.py`/`test_seed.py` extended. Verified: `make lint`
  green (ruff + `ruff format --check` [148 files] + eslint); `make test` **405 green** (+20; existing
  385 unchanged); a **migration round-trip** on scratch (clean both ways); `systemd-analyze verify` on
  both new units (only the VPS-only `ExecStart` path is flagged, as with the worker unit); and a **live
  scratch walkthrough with a real RQ worker** (`make scratch-reset`, mutations via `make
  dev-api-scratch`) — order **NB-2026-0001** placed → payment verified → `transition → proof_sent`
  **200** minting token `KB9Lowkkwn…` → staff `transition → proof_approved` **409
  `admin_orders.illegal_transition`** and `production-files` **409 `production.proof_not_approved`** →
  the customer `GET /proof/{token}` **200** (proof PDF URL served) and `POST …/approve` **200** with **no
  session**, a wrong token **404 `proof.not_found`** → `production-files` **202** and the worker wrote
  **4 artefacts** (`job_sheet`, `proof`, `vinyl_cut`, `weeding_guide`) → `in_production` moved stole
  stock **60 → 57** (exact) and vinyl **12000 → 11846 mm** (estimated) → `cancelled` restored both to
  **60** and **12000** → the reminder sweep sent **1** then **0** on a second run. **Deferred:** the
  admin production UI + the customer-facing `/proof/{token}` page this API backs (T12); low-stock
  *alerting* UI (§11 — the decrement is the acceptance-relevant part, per Q7); customer-side design
  editing of a placed order (out of scope per Q9); a movement ledger (a stock count is the cure for the
  documented margin-change drift).
- **T10 (Phase 4) — Production-file generation job + admin endpoint + ZIP (backend)** (2026-08-24).
  The wiring that makes the renderer real: T7–T9 could each render an artefact, but **nothing called
  them** — no endpoint, no worker job, no stored file, no `ProductionFile` row anywhere in the system.
  §6 specifies the shape (`POST …/production-files` "enqueues generation, returns a job id"; files
  "stored as `ProductionFile` rows and downloadable from the admin order view as a ZIP"), and §8
  supplies the rule the whole phase exists for: **"no production files are generated and no material is
  consumed until the customer has explicitly approved a rendered proof."** **Backend — service +
  endpoints + one migration; the suite grows 362 → 385 (+23).** deps: T2/T3/T7/T8/T9 (verified).
  **Two gaps closed first (both confirmed with the product owner):** (1) the renderer needs the stole's
  print area, but T1 froze only `{canvas_json, stole_base_id, method}` — the dimensions lived on the
  **live** `StoleBase` row, so a platen re-measure would silently change what an already-placed order
  prints. `services/checkout.py` now freezes `print_area_width_mm`/`print_area_height_mm` alongside the
  canvas (Rule 3), and the renderer reads only the frozen values. (2) `StorageBackend` was write-only
  (`save`/`delete`/`exists`/`url_for`) and `ProductionFile` recorded only `file_url`, so the ZIP had no
  way to get bytes back — a signed S3 URL cannot be reversed into an object. Added **`read(key)`** to
  the interface + local backend, and a **`storage_key`** column (migration **`e2f3a4b5c6d7`**, additive
  on head `d1a2b3c4e5f6`; no production files existed anywhere, so it lands NOT NULL without a
  backfill). **`services/production.py`** (new): `ProductionError` + `OrderNotFound`/`ProofNotApproved`/
  `NoConfiguredItems`/`RenderFailed` (machine codes, Rule 5); `generate_for_order(db, order_id, *,
  storage=None, fonts_dir=None)` — checks the §8 gate on `Order.proof_approved_at`, then for each
  `OrderItem` with a `design_id` rebuilds the scene (`build_scene` over the frozen canvas + frozen
  platen, each `fontFamily` resolved through `resolve_design_font` so the shipped binary is **hash
  verified** against its `DesignFont` row), renders by method (**sublimation** → the T7 transfer;
  **vinyl** → the T8 per-colour cut files + weeding guide) plus the T9 proof + job sheet for both,
  stores each under `production/{order_number}/{item}/{filename}` and writes a `ProductionFile` row;
  and `generate_production_files_job(order_id)` — the sync RQ job, which unlike T3's DB-free dispatch
  job opens its **own** `SessionLocal` (the worker has no request scope) and commits. **Everything is
  rendered before anything is written**, and regeneration **deletes the item's previous artefacts from
  storage *and* the DB first**, so a re-run after a design fix leaves no orphans and no stale duplicates
  in the ZIP. **`api/admin/production.py`** (new): the three routes under the existing
  `require_role(admin | production_staff)` + `require_csrf` admin router — POST (409 → 202 + job id),
  GET list (rows + the status of a job id the client passes back; the server keeps no job bookkeeping
  of its own), and the ZIP (`Content-Disposition: {order_number}-production.zip`, members named by the
  storage key minus its `production/` prefix, **404 `production.no_files`** when nothing exists).
  **The §8 gate is enforced twice deliberately** — at the boundary so staff get an immediate specific
  409 rather than a job that fails silently in the worker, and again in the service, because approval
  can be revoked while the job sits on the queue; the boundary check is a courtesy, the service check
  is the guarantee. **`schemas/production.py`** + `main.py` wiring; **`scripts/seed.py`**:
  `production.document_font = "Cairo"` (Rule 4 — the family the §6 documents are labelled in, changeable
  without a deploy). **Design decisions:** orders are addressed by **`order_number`**, the key the rest
  of the admin surface uses and the identifier staff actually hold (§6 writes `{order_id}`; same
  resource, established key — noted as a deviation); `file_url` *and* `storage_key` are both stored
  (§13.3 wants the public URL; the key is the internal handle); the ZIP is built in memory (these are
  small vector files) rather than streamed from disk. **Tests:** `tests/test_production.py` (new, +11,
  DB) — the gate blocks and **writes zero rows**; a vinyl order yields one cut file per colour (with
  `color_hex` set, and null on the whole-design artefacts) + guide + proof + job sheet, a sublimation
  order yields the transfer and **no** cut files; every stored artefact **reads back and parses**
  (`%PDF` / `<svg`) with the URL stored, not the bytes; a cut file **measures 250 × 1600 mm**;
  **the frozen platen wins over a later catalogue edit** (Rule 3, asserted by editing the `StoleBase`
  row mid-test); regeneration replaces rather than accumulates **and removes the superseded storage
  object**; only the design line of a mixed order is manufactured; an unresolvable font fails loudly
  **with no partial write**. `tests/test_admin_production_api.py` (new, +11, DB+HTTP) — 401 for a
  guest, **403 for `viewer`**, 202 for `production_staff`; 409 + **nothing enqueued** before approval;
  202 enqueues `generate_production_files_job` with the order's id; 404 for an unknown order; the list
  endpoint returns kinds + URLs and **never leaks `storage_key`**; the ZIP carries every artefact and a
  member **re-parses to a real A4 page**; 404 before generation. `tests/test_storage.py` (+1) covers
  `read`. **Deferred:** the lifecycle graph, the proof mint/send/approve/reject flow and the tokenised
  `/proof/{token}` link that will *set* `proof_approved_at` (T11 — T10 gates on the column T2 added);
  inventory decrement (T11); the admin/customer UI (T12); S3 storage (Phase 7). Verified: `make lint`
  green (ruff + `ruff format --check` [141 files] + eslint); `make test` **385 green** (+23; existing
  362 unchanged); a **migration round-trip** on scratch (`downgrade base` → `upgrade head` →
  `downgrade base`, clean both ways); and a **live scratch walkthrough with a real RQ worker** (fresh
  `make scratch-reset`, mutations via `make dev-api-scratch`, CONVENTIONS §3) — a guest configured a
  Gold-vinyl Arabic design on the White stole, checked out **NB-2026-0001** (396 000 dirham), staff
  `POST …/production-files` → **409 `production.proof_not_approved`** and the ZIP → **404
  `production.no_files`**; after approving the proof → **202** with a job id, the **worker rendered and
  stored 4 `ProductionFile` rows** (`vinyl_cut #c9a227`, `weeding_guide`, `proof`, `job_sheet`), the ZIP
  downloaded with all four members, the cut SVG measured **`width=250mm height=1600mm viewBox="0 0 250
  1600"` with `live text present: False`** (the §15 clause), and a **second generation left the row
  count at 4**. No UI, no lifecycle transitions, no inventory.
- **T9 (Phase 4) — Bilingual proof PDF + job sheet (backend)** (2026-08-23). The third §6 output
  family and the only one aimed at **people**: §6 requires a proof showing the composed mockup plus the
  order number, customer name, stole colour, method, quantity and the per-unit personalisation list,
  and a job sheet with "everything the press operator needs on one page". The proof is the
  load-bearing one — §8 gates production on the customer approving it, and §5.5 makes it the artefact
  that surfaces editor/server shaping divergence **before** material is consumed. **Backend only — the
  PDF bytes; storing them + the `ProductionFile` rows is T10; the suite grows 343 → 358 (+15).** deps:
  T6 (verified). **Q2 partly REVISED (measured, then confirmed with the product owner).** Q2's default
  routed these two documents through ReportLab "for easier bilingual text blocks". Tested against the
  shipped Amiri before planning: ReportLab renders `الله` as glyphs **[55, 84, 84, 87]** — the
  **isolated** cmap forms, in logical order — while harfbuzz shapes the same four codepoints to
  **[1348, 6128, 1346, 55]**, contextual forms including the lam-alef ligature, in visual RTL order.
  **ReportLab performs no Arabic shaping**, so the customer's approval document would have carried
  exactly the disconnected, reversed letterforms ADR-001 was written to prevent. Both documents
  therefore use the **same harfbuzz → outlines → SVG → cairosvg pipeline as T6–T8** — which also makes
  the proof shaped by the *same engine as the print*, so it genuinely surfaces divergence instead of
  inventing its own. §6's implementation note permits either library, so this stays within spec; Q2's
  cairosvg half is unchanged. **`services/render/document.py`** (new — the shared page kit, so the two
  pages don't each grow a copy): A4 constants, `PRODUCTION_CHROME` (moved from `vinyl.py`),
  `OrderFacts` (the frozen order facts both documents print, built by T10 from the `Order` row +
  `OrderItem.product_snapshot`, never a live row — Rule 3), `rect`/`rect_path`, **`text_path`** (shapes
  through T5 and anchors `start`/`end`/`middle` on the **exact harfbuzz advance** — `end` is what makes
  an Arabic line sit flush to a right margin, measured rather than estimated, §5.8-5), `fit_paths` (a
  250 × 1600 mm design reduced into a page box, aspect preserved, **returning the scale** so the page
  can state its own reduction), `hairline`/`title_row`/`metadata_row`/`mockup_paths`/
  `design_text_lines`. **`services/render/labels/{ar,en}.json` + `labels.py`** (new): every word on
  both pages, keyed flat, with the §12 graceful fallback to the default (Arabic) locale and a loud
  `UnknownLabel` when a key exists nowhere — mirroring the `notifications/templates` precedent, because
  CONVENTIONS §3 forbids user-facing copy inline in Python (Rule 4/5). **`services/render/proof.py`**
  (new): title band, the **composed mockup** (the design over the stole's own colour) with its **true
  size and reduction factor printed** (a mockup that doesn't say it is not to scale invites someone to
  measure it), the §6 metadata block, the personalisation list (the design's own lines, from
  `ScenePath.text`), and the §5.5 authority note. **`services/render/jobsheet.py`** (new): one A4 page
  — order number, customer, quantity, method, stole + swatch, print area at true size, then the **layer
  order from `Scene.colors()`** (so the sheet and T8's numbered cut files agree *by construction*, not
  by coincidence) or a single-transfer line for sublimation, plus the text lines and a thumbnail.
  **Bilingual layout (Rule 5):** both pages run **two mirrored columns** — English start-anchored on the
  left, Arabic **end-anchored on the right** — so each language reads outward from its own margin rather
  than one being bolted onto the other. Crucially, an Arabic row's **label and value are separate
  runs**: a single harfbuzz run is shaped in one direction, so an Arabic label concatenated with a Latin
  order number would come out **reversed** (T5's documented single-run limitation) — placing them
  separately is what a bidi engine would do and keeps every run single-script. For the same reason the
  stole colour is a **swatch**, not a hex string trapped inside an Arabic line. **Refactors:** `vinyl.py`
  moved onto the shared `rect`/`text_path`/`PRODUCTION_CHROME` (its 14 tests unchanged); the page kit
  was hoisted into `document.py` when `jobsheet.py` would otherwise have imported privates from
  `proof.py`. **Design decisions:** `label_font` is injected and must cover **both** scripts (the seeded
  Cairo/Amiri/Tajawal do; Roboto is Latin-only) — T10 passes Cairo; the personalisation lines are
  printed **once, centred**, rather than duplicated per column; the job sheet's mockup is a thumbnail
  (the operator is checking identity, not approving artwork). **Tests:** `tests/test_proof.py` (new,
  +10) and `tests/test_jobsheet.py` (new, +5), re-parsing the emitted documents — the proof's Arabic
  title outlines **match independently `shape_text`-produced outlines** *and* are **materially narrower
  than per-character shaping** (the joining proof: 43.76 mm shaped vs 62.14 mm isolated — the exact
  failure a non-shaping text layer produces); the two columns are flush to their own margins and stay in
  their own halves; an Arabic row's Latin value is a **separate run sitting left of its label**; all six
  §6 fields plus both design text lines are present; the mockup is inside its box with **aspect
  preserved** and the true size + reduction printed; the §5.5 note appears in both languages; the proof
  is **one A4 page with no `/Font` and no `Tj`/`TJ`** and no `<text>` in the SVG; a design with no text
  still renders; labels resolve per locale with the §12 fallback (probed, then restored) and raise on a
  missing key; a Latin-only label font demonstrably cannot produce the Arabic outlines. The job sheet is
  **exactly one page** with every run inside the margins; the operator fields are present; the **layer
  list equals the T8 cut files' `layer_index`/`color` pairs** (asserted against
  `render_vinyl_cut_files`); a sublimation job shows the single-transfer line and **no** layer list; and
  no live text reaches it either. **Deferred:** the generation job + admin endpoint + ZIP +
  `ProductionFile` rows + storage (T10); the proof token/mint/approve flow and the tokenised
  `/proof/{token}` page this PDF is served from (T11/T12); per-unit *lists* for bulk personalisation
  (Phase 6 — Phase 4 renders a single design); full bidi itemisation within one run (T5's standing
  deferral, sidestepped here by run-splitting). Verified: `make lint` green (ruff + `ruff format
  --check` [138 files] + eslint); `make test` **358 green** (+15; existing 343 unchanged); and a
  spot-check rendering both documents for the real Arabic+Latin design — each **1 page, 210.0 × 297.0
  mm**, `/Font: False`, `text ops: False`, the Arabic title spanning `151.52 → 194.47` mm (flush to the
  195 mm right margin) against the English `15.59 → 52.51` mm (flush to the 15 mm left margin), and the
  joining check `shaped 43.76 mm < isolated 62.14 mm`. **Handed to the user (visual, not headlessly
  checkable):** open `proof.pdf` / `job_sheet.pdf` — the Arabic must read joined and right-to-left.
  **Post-review fix (same day):** the user's visual check caught the one line that bypassed the
  run-splitting rule — the true-size caption was built as a single mixed string
  (`"250 × 1600 mm :المقاس الحقيقي"`), whose first strong character is Latin, so harfbuzz shaped the
  whole run as Latin and the Arabic printed **disconnected and reversed** (55.79 mm unjoined vs
  25.18 mm shaped). It now goes through `metadata_row` like every other bilingual line, with the
  measurement as its own run and the reduction factor as a third; the English-only "not to scale"
  note became bilingual at the same time (Rule 5). Guarded by a new **invariant test on both
  documents** — *no pipeline-placed run may contain both Arabic and Latin letters* — which flags the
  old string and passes the new one; the customer's own design lines are exempt, since splitting
  those needs full bidi itemisation (T5's standing deferral). Suite **358 → 362**. No endpoint, no
  stored file.
- **T8 (Phase 4) — Vinyl cut SVGs + weeding guide (backend)** (2026-08-23). The second §6 output
  family, and the one the seeded catalogue leans on (press-pass pricing, the `VinylColor` stock table,
  the §5.1 colour cap). A vinyl job is **not one file**: the cutter cuts one sheet per colour, the
  operator weeds each sheet, then presses the layers in order — so §6 asks for **one SVG cut file per
  distinct colour** (only that colour's paths, true size, **closed outlines** — a cutter cannot
  interpret a text object), a **registration-mark set on each** for multi-layer alignment, and a
  **`weeding_guide.pdf`** compositing all colours with the **layering order** for the operator. T6's
  `colors()`/`subset_by_color()` were built for exactly this and had no consumer until now. **Backend
  only — the SVG/PDF bytes; storing them + the `ProductionFile` rows is T10; the suite grows 329 → 343
  (+14).** deps: T6 (verified). **Two decisions confirmed with the product owner:** (1) **cut files are
  mirrored on X** — this shop presses *heat-transfer* vinyl, which is cut in mirror image and applied
  face-down, so cutting one flat ruins the material; §6 mandates mirroring only for sublimation and is
  silent here, so the flag is a `Setting` (`production.vinyl.mirror_cut`, **default on**) a shop moving
  to adhesive vinyl flips without a deploy — while the **weeding guide is never mirrored**, being the
  operator's picture of the finished stole rather than cutter input; (2) the guide's legend is
  **language-neutral** (swatch + press-order numeral + hex) so nothing on it can be half-translated —
  the bilingual operator copy belongs to T9's job sheet, which §6 names as the text-heavy document.
  **`services/render/vinyl.py`** (new): `VinylProfile` (`mirror_cut`/`mark_size_mm`/`mark_inset_mm`,
  all `Setting`-backed, Rule 4) + `load_vinyl_profile` (falls back to the **safe** default on a missing
  or malformed row — a typo must not silently flip the mirror and ruin every sheet cut after it);
  `vinyl_cut_scene`/`render_vinyl_cut_files` → a `VinylCutFile` per colour carrying `color`,
  `layer_index` (**1-based press order = the design's stacking order**, so layer 1 ends up underneath)
  and the SVG; `_plus_path`/`_registration_marks` (a **closed** 12-point plus at each corner, arms
  `size/3` wide — a cutter cuts every path in the file, so a mark has to be a closed outline, not a
  stroked cross — inset from both edges by the configured margin and **stamped in sheet coordinates
  after the mirror**, so the four marks are identical in every colour's file: that identity *is* the
  alignment feature); `weeding_guide_scene`/`render_weeding_guide_pdf` (the composited scene on a page
  extended by a `12 + 14·N + 4` mm legend band, one row per colour — a dark plate behind a swatch so a
  white vinyl still reads, the swatch, then the numeral+hex **shaped to outlines** via T5 `shape_text`
  with an injected `label_font` — plus an optional `background_hex` painting the **stole's** colour
  behind the design area, without which a white-on-white guide would show the operator nothing).
  Registration marks and legend chrome reuse `ScenePath` with a documented `object_index =
  PRODUCTION_CHROME (-1)` convention (design objects index from 0), so a cut file is *just a `Scene`*
  and goes out through the existing `Scene.to_svg()`. **`services/render/settings.py`** (new, small
  refactor): `load_setting_values`/`to_float`/`to_bool` — the shared `Setting`-reading mechanics, so
  "a malformed calibration row falls back rather than raising" is written once (documented as narrow:
  it applies to *calibration* values whose default is the no-op, **not** to the §13.1 posture for
  customer input); `sublimation.py` refactored onto it, its 10 tests unchanged. **`scripts/seed.py`**
  (edit): three Rule-4 rows (`production.vinyl.mirror_cut` = `true` with the HTV rationale in its
  description, `…registration_mark_size_mm` = `6`, `…registration_mark_inset_mm` = `5`).
  **Design decisions:** marks stamped after mirroring (not mirrored with the design) so the set is
  positionally identical across layers; marks filled in the layer's own colour so a cut file stays
  single-coloured and previewable; the guide's page grows rather than overlaying the legend on the
  design; `render_weeding_guide_pdf` takes the profile for call-site symmetry but deliberately ignores
  the mirror flag (documented in the docstring); no bleed on a cut sheet (bleed is a printing concept,
  T7's). **Tests:** `tests/test_vinyl.py` (new, +14; two `@pytest.mark.db`) — every claim re-parses the
  emitted SVG (`ElementTree` + `parse_path`/`BoundsPen`) or PDF (`pypdf`): an N-colour design → exactly
  **N cut files** with `layer_index` 1..N in stacking order; each file's emitted fills are **exactly
  its own colour** (the §6 separation — nothing leaks between layers) with the right path counts; the
  **four marks are byte-identical across every layer** and sit at the configured inset from all four
  corners; marks are **closed** (`Z`) and **sized from the profile** (12 mm when configured so); cut
  files are **mirrored on X only** (y untouched) and `mirror_cut=false` cuts as designed **with the
  marks unmoved either way**; a real shaped-Arabic design emits **no `<text>`/`<tspan>`** at
  `width="250mm"`; an empty design yields **no** cut files but still a valid guide; the guide keeps the
  design **unmirrored and byte-identical** to the scene, grows by the legend band, and carries one
  swatch per colour in press order; the guide PDF's media box matches the extended page; the guide has
  **no `/Font` and no `Tj`/`TJ`** while carrying both vinyl colours *and* the legend ink (Rule 1 for
  our own labels); the optional stole backdrop covers exactly the design area; and on the DB, the
  **seeded profile loads** (mirror on, 6 mm/5 mm), an edit is reflected, and a malformed row
  (`"maybe"`, `""`) falls back to the safe default. `tests/test_seed.py` (edit): the three keys join
  the Rule-4 set, with `mirror_cut == "true"` asserted. **Deferred:** the bilingual proof PDF + job
  sheet via ReportLab (T9); the generation job + admin endpoint + ZIP + `ProductionFile` rows + storage
  (T10); the lifecycle/proof gate + the Q7 vinyl-length inventory decrement, which will estimate
  consumption from these same bounds (T11); cut-order/path optimisation for the cutter and material
  nesting (not in §6 — a refinement if the shop asks). Verified: `make lint` green (ruff + `ruff format
  --check` [130 files] + eslint); `make test` **343 green** (+14; existing 329 unchanged); and a
  spot-check separating the real two-colour Arabic+Latin design (250 × 1600 mm) — **2 cut files**,
  `layer 1 #c9a227` and `layer 2 #ffffff`, each with `fills=[its own colour]` and `5 paths (design 1 +
  marks 4)`, the design's `21.17 → 168.13` mm span imaging to `81.87 → 137.95` (gold) and `108.31 →
  228.83` (white) — together exactly the predicted mirrored `81.87 → 228.83` — `<text> present: False`
  on both, **marks identical across layers** at `(5,5,11,11)`/`(239,5,245,11)`/`(5,1589,11,1595)`/
  `(239,1589,245,1595)` mm, and a **250.00 × 1644.00 mm** weeding guide carrying
  `['#000000', '#1b2a4a', '#c9a227', '#ffffff']` with `fonts: False` / `text ops: False`. The written
  cut SVGs read **backwards** and the guide reads **forwards** — which is each artefact being correct.
  No endpoint, no stored file.
- **T7 (Phase 4) — Sublimation PDF output (backend)** (2026-08-23). The first **manufacturing
  artefact** the platform emits: T6 reconstructs the design as outline geometry, but nothing turned it
  into a file a press can use. §6 is specific about what a sublimation transfer must be, and each
  property wastes a stole and a sheet of transfer paper per unit if it is wrong — **true physical
  size** (the operator prints at 100%, no scaling dialogue in the loop, §5.4), **3 mm bleed**,
  **horizontally mirrored** (the transfer is pressed face-down, so an unmirrored file prints the design
  backwards on the fabric), **outlines only** (no embedded font, no live text object — Rule 1), and
  every colour through a **configurable correction table** that §6 requires be calibrated against a
  physical test print. **Backend only — the PDF bytes; storing them + the `ProductionFile` row is T10;
  the suite grows 317 → 329 (+12).** deps: T6 (verified). **Q2 + Q5 confirmed at this task:** cairosvg
  for the true-size vector PDF (verified to emit an exact media box — 256 mm → 725.669 pt — vector path
  operators, and no text operators), and the correction table is **two-layered** (below). **Pipeline:**
  `scene → transformed(mirror + bleed) → recolored(correction) → SVG → cairosvg → PDF bytes`, each step
  reusing T6. **`services/render/sublimation.py`** (new): `ColorCorrection` (frozen — a `swatches` map
  of design hex → the hex that *prints* as it [the direct output of calibrating against a test print],
  consulted **first**, then a per-channel `gains`/`offsets` curve `clamp(gain·c + offset)` for
  everything else — sublimation lets a customer pick **any** hex from the picker, so a swatch map alone
  would leave most of the space uncorrected, while a curve alone could not pin a measured brand colour;
  plus `apply()` and an `is_identity` property); `SublimationProfile` (`bleed_mm` + `correction`);
  `load_sublimation_profile(db)` (the **only** DB-touching function — reads the eight `Setting` rows,
  falling back to the identity default on a missing/unparseable row, in the established
  `design_validation._max_vinyl_colors` style: an uncalibrated shop must still get a correct transfer,
  and a typo in one channel must not take the pipeline down); `sublimation_scene(scene, *, profile)`
  (mirror + bleed as **one** affine transform `translate(bleed + width, bleed)·scale(-1, 1)` baked into
  the path coordinates — `x → bleed + (width − x)`, `y → bleed + y` — so the page carries no group
  transform for a converter to misread, and because mirroring reverses every contour together the
  nonzero-winding fills inside glyph counters survive); and `render_sublimation_pdf(scene, *, profile)
  -> bytes` (pure: scene + profile in, bytes out). **`services/render/scene.py`** (T6, additive edit):
  two shared hooks — `Scene.transformed(transform, *, width_mm=None, height_mm=None)` (re-emits every
  path through the existing `_transform_path`, optionally re-sizing the page) and
  `Scene.recolored(correct)` (maps each fill through a callable); both are T8/T9 infrastructure too.
  **`scripts/seed.py`** (edit): eight Rule-4 rows, **all identity** — `production.sublimation.bleed_mm`
  = `3` (§6's figure lives in a row so a different press/paper needs no deploy),
  `…correction.swatches` = `{}`, and `…correction.{r,g,b}_{gain,offset}` = `1.0`/`0`; every
  `description` carries the §6 calibration warning, and the module docstring states plainly that the
  shipped table means *"no correction has been measured yet"*, not *"this printer needs none"*.
  **`pyproject.toml`** (edit): `pypdf>=4.0` in the **dev** extra — §14 requires geometric claims be
  re-parsed from the artefact, which for a PDF needs a reader (T9's proof/job sheet will reuse it);
  test-only, the renderer writes PDFs and never reads them. **Design decisions:** bleed on **all four
  edges** (`w + 2b`), which is what the phase-doc acceptance measures; **no trim or registration
  marks** — §6 puts registration marks on the *vinyl* cut files (T8); the correction applied at
  emission via `recolored` rather than inside `build_scene`, so the scene stays method-neutral and T8's
  vinyl separation sees the *design's* colours (a cut file is a colour of physical vinyl, not an ink
  mix); the renderer kept pure so T10 owns persistence. **Tests:** `tests/test_sublimation.py` (new,
  +10; two `@pytest.mark.db`) — every claim re-parses the emitted PDF through `pypdf` with a small
  content-stream walker (cairo opens the page `1 0 0 -1 0 H cm`, so its operands are already in the
  scene's top-left/y-down space and need only pt → mm; the walker also expands cairo's `x y w h re`
  rectangle shorthand, which it emits for axis-aligned paths): the **media box == (w + 6) × (h + 6)
  mm**; the design **mirrored on X and only on X** (the rect's left edge lands at `bleed + width −
  right`, while y is merely bleed-offset — the both-axes flip is the failure mode); **no `/Font`
  resource, no `Tj`/`TJ`, no text object** on a real shaped-Arabic scene, with the outlines present as
  path geometry (Rule 1); a correction change **shifting the printed `rg` colour** — identity emits the
  design's exact colour, a measured swatch and a channel curve each move it; swatch-over-curve
  precedence, clamping, identity, and passthrough of unparseable input; the **bleed coming from the
  profile** (a 10 mm bleed changes both the media box and the mirrored x); stacking order preserved
  through the mirror; an empty design still yielding a correctly-sized page; and — on the DB — the
  **seeded rows loading to identity** plus a calibrated edit (`bleed 5`, a gold swatch, `b_gain 0.5`)
  being reflected, and a **malformed** row (`"not json"`, `"abc"`, `""`) falling back to identity
  rather than raising or skewing colour. `tests/test_scene.py` (+2): `transformed` bakes the transform,
  resizes the page and carries fill/text/object_index along; `recolored` maps fills (normalised) and
  leaves geometry byte-identical. `tests/test_seed.py` (edit): the new keys join the Rule-4 key set,
  with the identity bleed/swatches asserted. **Deferred:** per-colour vinyl cut SVGs + registration
  marks + weeding guide (T8); the bilingual proof + job sheet, which will use ReportLab per Q2 (T9);
  the generation job + admin endpoint + ZIP + `ProductionFile` rows + storage (T10); the lifecycle/proof
  gate (T11); an ICC-profile-based correction (the per-channel curve + swatch map is a documented
  approximation — the honest answer for a shop calibrating with a test print and a colour meter).
  Verified: `make lint` green (ruff + `ruff format --check` [129 files] + eslint); `make test` **329
  green** (+12; existing 317 unchanged); and a spot-check rendering the real two-object Arabic+Latin
  design (250 × 1600 mm) to a PDF — media box **256.00 × 1606.00 mm**, the scene's x range
  `21.17 → 168.13` mm imaging to `84.85 → 231.83` mm (the mirror's predicted `84.87 → 231.83`, the
  0.02 mm being Bézier control points lying just outside the tight bounds), colours `['#c9a227',
  '#ffffff']` under identity and `['#b8930f', '#ffffff']` once the gold swatch is calibrated, and
  `/Font: False` / `text ops: False`. The written PDF opens and reads **backwards** — which is the
  artefact being correct. No endpoint, no stored file.
- **T6 (Phase 4) — `canvas_json` → SVG scene reconstruction (backend)** (2026-08-23). The step
  between T5's single-run primitive and the three output families: §6 requires the artefact to be
  **reconstructed from the canvas JSON server-side** — never a browser screenshot, never a
  client-generated file — with all text harfbuzz-shaped to **glyph outlines** so no output artefact
  contains a live text object (Rule 1). T5 outlines one run at the origin and explicitly leaves
  placement to T6; until this existed **nothing turned a whole design into a laid-out scene**, so
  none of T7 (sublimation PDF), T8 (vinyl cut files + weeding guide) or T9 (proof + job sheet) —
  which all consume **one shared scene** — could be built. **Backend only — the scene, no output
  file, no `ProductionFile` row, no endpoint; the suite grows 304 → 317 (+13).** deps: T5 (verified).
  **`services/render/scene.py`** (new): `SceneError` (raised loudly on anything unreconstructable);
  `ScenePath` (frozen — `path_d` in **absolute print-area mm** with the object's placement already
  baked in [so a consumer filters and re-emits paths with no group transform a cutter might misread],
  normalised lowercase `fill`, `object_index` [the design's stacking order], the source `text` for
  proof/job-sheet metadata, and the exact `area_mm2` that will feed the Q4 printed-area price);
  `Scene` (frozen — `width_mm`/`height_mm`/`paths` + `colors()` [distinct fills in first-seen
  stacking order — the §6 vinyl separation order], `subset_by_color()` [one cut file's paths at the
  same true size] and `to_svg()` [svgwrite, mm size + 1:1 viewBox]); and `build_scene(canvas_json, *,
  width_mm, height_mm, fonts)`. **Pure and DB-free (Rule 3):** the print area (§5.4) and the
  **verified** fonts are *injected* by the caller (T10 passes the item's `StoleBase` dims +
  `resolve_design_font` results) — no session, no live `Design` row, and **no client-supplied width
  is ever an extent** (§5.8-5). **Geometry — a deliberate mirror of Fabric, verified against the
  pinned `fabric@6.9.1` the editor ships** (`frontend/node_modules/fabric/dist/index.mjs`, read not
  recalled): baseline of line *i* = `top + i·fontSize·1.13·lineHeight + fontSize·1.13`
  (`_renderTextCommon` + `getHeightOfLineImpl`, with `ctx.textBaseline = 'alphabetic'` making that y
  the baseline; Fabric's synthetic `_fontSizeMult` metrics are used **in preference to the font's
  real ascent** precisely because the goal is agreeing with the editor preview); alignment collapses
  to **direction-independent** visual alignment in the top-left local box (Fabric's RTL branch moves
  the origin to the right edge *and* negates the offsets — the two cancel); placement =
  `translate(left, top) · rotate(angle) · scale(scaleX, scaleY)`, which is exactly Fabric's
  centre-origin transform over top-left local coordinates **and** the rotation-about-top-left the
  Phase-3 validator's `_rotated_aabb` already assumes — one geometry model for both tiers. Line
  advances are harfbuzz's. **Wrapping (user-confirmed):** Textbox wrapping is mirrored, not skipped —
  a design the customer wrapped in the editor must not print as one overflowing line — following
  `Textbox._wrapLine`'s greedy loop over *individually measured* tokens (graphemes when
  `splitByGrapheme`, else words + a measured space infix) breaking at `max(box width, widest token)`
  (the widest-token floor is what stops an unbreakable token wrapping forever); measurements are
  harfbuzz's rather than the browser's summed per-character widths, so a boundary-case break point
  can differ by one token — exactly what the §5.5 proof gate exists to surface. **Loud failures
  (§13.1, never a silent substitution):** unknown/missing `fontFamily`, a non-text object type, a
  fill that is not a hex colour (a gradient/named colour cannot be separated for vinyl or
  colour-corrected for sublimation), `flipX`/`flipY`, and a real `stroke` each raise `SceneError`; an
  object with `visible: false` is skipped before any of those checks. **A contradictory `direction`
  is not obeyed** — the editor stamps `direction` per object, but the browser still applies bidi, so
  Latin in an RTL-declared box would come out *reversed* if harfbuzz were handed the declaration
  literally; a declaration that disagrees with the content's script falls back to harfbuzz's script
  guess. **`services/render/shaping.py`** (T5, additive edit): `shape_text`/`text_extent` gain
  `letter_spacing_mm = 0.0` — the server twin of Fabric's `charSpacing` (1/1000 em; §5.8-2 locks it
  to 0 for Arabic, so it is a Latin-only concern, and the T10 TextTool exposes it). Applied **after**
  shaping so kerning and ligatures survive (Fabric does the same, `kernedWidth += charSpacing`) with
  the trailing gap excluded from `advance_mm` (Fabric's `measureLine` subtracts one) — a per-cluster
  re-shape was tried first and rejected: it lost 0.39 mm of kerning on a 75 mm run. **`core/fabric.py`**
  (new): `TEXT_TYPES`/`object_type`/`is_text`/`fnum` — one shared home for *how a server module reads
  a Fabric object*, since the validator decides what is accepted and the renderer decides what is
  printed and a drift between them means an accepted design that renders wrong (the §5.8-7 principle
  already applied to `core/arabic`); dependency-free, so `render/` stays ORM-free.
  **`services/design_validation.py`** (edit): uses the shared helpers, deleting its private
  `_TEXT_TYPES`/`_f`/`_is_text` twins — behaviour identical (all 304 prior tests unchanged).
  **`services/render/__init__.py`** (edit): re-exports `Scene`/`ScenePath`/`SceneError`/`build_scene`.
  **Design decisions:** absolute baked coordinates over group transforms (cutter-safe, and per-colour
  subsetting becomes a filter); a structured `Scene` rather than an SVG string, because T8 must
  separate by colour and T9 needs the source text; Fabric's synthetic vertical metrics over the
  font's real ascent (editor agreement); justified *stretching* deliberately not reproduced (Arabic
  justify is rejected outright by the validator); the scene carries **design content only** — no
  stole backdrop, no print-area rect (the transfer prints only the design; T9's proof composites the
  backdrop). **Tests:** `tests/test_scene.py` (new, +12, DB-free; every geometric claim re-parses the
  emitted vector through a `BoundsPen` or the SVG through an XML parser — the §14-non-negotiable
  rule) — two objects → exactly two `<path>`, **zero `<text>`/`<tspan>`**, root `250mm × 1600mm` with
  a 1:1 viewBox, each at its own mm position straddling its computed baseline; alignment (right −
  left == `box − advance`, centre == half, a right-aligned run ending at the box edge); hard breaks
  stacking by **exactly** `fontSize·1.13·lineHeight`; a long string in a 60 mm box wrapping to ≥3
  lines each within the box, with no word invented or dropped; `angle: 90` mapping `(x,y) → (−y,x)`
  about the origin; `scaleX/scaleY` scaling the bbox and the area; `colors()` first-seen + case-folded
  and `subset_by_color` filtering at unchanged true size; **the Rule-3 proof** — an Arabic run in a
  lying 240 mm box renders at the **harfbuzz** ink width (exact match to `text_extent`); a Latin run
  in an RTL-declared box emitting a byte-identical path to the LTR one (not reversed); `charSpacing`
  widening a Latin run by exactly 5 gaps; the five `SceneError` paths; and empty/invisible/
  whitespace-only content yielding an empty-but-valid SVG. `tests/test_shaping.py` (+1): the
  primitive's letter spacing adds exactly (glyphs − 1) gaps, grows the ink width, and leaves the
  outline area unchanged. **Deferred:** the sublimation PDF — true size + 3 mm bleed, horizontal
  mirroring, the `Setting`-driven colour-correction table (T7); per-colour cut SVGs + registration
  marks + weeding guide (T8); the bilingual proof + job sheet (T9); the generation job + admin
  endpoint + ZIP + `ProductionFile` rows (T10); the §5.4 min text-height / min vinyl-stroke
  thresholds (Q6 — validator work, its own later task) and the Q4 `printed_area_cost` that will read
  `ScenePath.area_mm2`; full Unicode-Bidi itemisation (T5's standing deferral); justified stretching;
  non-text objects (clip art/images are Phase 5). Verified: `make lint` green (ruff + `ruff format
  --check` [127 files] + eslint); `make test` **317 green** (+13; existing 304 unchanged); and a
  scene spot-check writing a real two-object SVG (Amiri `مبروك` right-aligned in a 150 mm box at
  `left 20` + Roboto `Class of 2026` at `left 20, top 300`, 250 × 1600 mm) — `"<text" not in svg`,
  `colors() == ('#d4af37', '#ffffff')`, the Arabic ink spanning `112.05 → 168.13` mm (right edge just
  inside the box's 170 mm edge, ink width **56.08 mm == `text_extent(...).ink_width_mm` exactly**)
  and straddling its `100 + 30·1.13 = 133.9` mm baseline. No output file, no endpoint, no DB.
- **T5 (Phase 4) — Harfbuzz text shaping → glyph outlines (backend, the core render primitive)**
  (2026-08-23). The primitive every downstream output (T6 scene → T7–T9) consumes: §6 mandates that
  **all text is shaped server-side with harfbuzz and converted to glyph outlines** — no output artefact
  may contain a live text object (Rule 1) — and §5.8-5 requires bounds recomputed with **exact harfbuzz
  metrics**, never the client-supplied widths (Fabric's bbox is wrong for Arabic ligatures; the Phase-3
  validator only uses a conservative estimate). T5 builds that shaping-to-outline core. **Backend only —
  no scene/placement, no output files (T6+); the suite grows 297 → 304 (+7).** deps: T4 (the verified
  fonts + `ResolvedFont.sfnt_bytes()`). **Pipeline:** `uharfbuzz` shapes the string against the T4
  font's decompressed sfnt (uharfbuzz can't decode woff2 glyphs), then each shaped glyph's outline is
  drawn through `fontTools`' glyph set into an `SVGPathPen` (the combined `d` string), with a
  `BoundsPen` + `AreaPen` alongside for the exact extent — **every glyph wrapped in a per-glyph
  `TransformPen`** carrying `(scale, 0, 0, -scale, scale·pen_x, -scale·pen_y)` that scales font
  units→mm (`scale = font_size_mm / face.upem`, handling upem 1000 and Roboto's 2048), flips to a
  **y-down** space, and offsets by the accumulated harfbuzz pen position. **`services/render/shaping.py`**
  (new): `Direction = Literal["rtl","ltr","auto"]`; `TextExtent` (frozen dataclass — `advance_mm` [the
  harfbuzz pen advance = true width], the ink bbox `ink_min/max_x/y_mm` relative to the baseline origin,
  `area_mm2` [filled outline area, holes subtracted by `AreaPen` winding], + `ink_width_mm`/
  `ink_height_mm` properties); `ShapedText` (frozen — `path_d` [one SVG path, mm/baseline-origin/y-down,
  `""` when nothing inked], `extent`, `ascent_mm`/`descent_mm` from `hhea` scaled, so T6 can place the
  baseline); `shape_text(text, font, *, font_size_mm, direction="auto")` (empty text → empty result;
  `hb.Buffer` with the declared direction set explicitly for rtl/ltr then `guess_segment_properties`
  filling script/language [and direction for "auto"]; `hb.shape`; iterate
  `glyph_infos`+`glyph_positions` `strict=True`, draw each glyph by `glyph_order[gid]`); `text_extent(…)`
  (thin wrapper → `shape_text(...).extent`, the metrics-only entry point the later Q6/Q4 rules call so
  the editor gate and server never disagree); and a module `_FONT_CACHE: dict[str, _ShapingFont]` keyed
  on `ResolvedFont.sha256` (parses the ~430 KB sfnt + builds the `hb.Font`/glyph set once per family —
  a pure function of the bytes, so no invalidation concern). **`services/render/__init__.py`** (edit):
  re-exports `shape_text`/`text_extent`/`ShapedText`/`TextExtent` alongside the T4 font API.
  **Coordinate contract (T6 relies on it):** outlines in mm, baseline at `y=0`, run start at `x=0`,
  y-down; placement (`left`/`top`/`angle`/`scale`, multi-line stacking) is **T6's** job, not the
  primitive's. **Design decisions:** single-run harfbuzz shaping in the object's declared direction —
  full Unicode-Bidi itemisation for mixed Arabic/Latin lines **deferred** (user-confirmed: §5.5 makes
  bidi an editor-tier concern, the proof gate surfaces divergence, and single-script lines — the common
  stole case — are fully correct; no `python-bidi` dep); the y-down/baseline-origin local space chosen
  so T6 places runs with a plain translate/rotate; `area_mm2` via `AreaPen` (exact, holes subtracted)
  rather than a bbox approximation, since the exact filled area is what Q4 area-pricing wants; the sfnt
  context cached per sha256 because a render shapes several lines of one family. **Tests:**
  `tests/test_shaping.py` (new, +7, DB-free; every geometric claim re-parses the emitted vector, the
  §14-non-negotiable rule) — `الله` (Amiri) outlines with SVG path commands + **no `<text>`**, its
  `advance_mm` equals an **independently recomputed** harfbuzz `Σx_advance × scale` **and** is materially
  **below** the Phase-3 `len×size×0.7` conservative estimate (the §5.8-5 shaping gain), ink height >
  font size (lam ascenders), area > 0; a Latin (Roboto) and a mixed (Amiri) string each outline to a
  non-empty `path_d`; `font_size` **scales advance ×2 / area ×4** on doubling; empty string → empty
  path + zero extent (but ascent/descent still populated); `direction` rtl vs ltr both outline (param
  honoured); `text_extent == shape_text(...).extent`; and the sfnt context is **cached** (same object on
  the second call). **Deferred:** the SVG scene + object placement + multiline layout (T6,
  `services/render/scene.py`); sublimation/vinyl/proof/job-sheet outputs (T7–T9); wiring `text_extent`
  into the Q6 min-size validator rules + the Q4 `printed_area_cost` pricing (their own later tasks); full
  bidi itemisation. Verified: `make lint` green (ruff + `ruff format --check` [124 files] + eslint);
  `make test` **304 green** (+7; existing 297 unchanged); a shaping spot-check (`shape_text("الله", …,
  40, "rtl")` → advance ≈ 38.16 mm, non-empty `path_d`, `"<text" not in path_d`). No HTTP/DB mutation,
  so no scratch walkthrough. No scene, no placement, no output file.
- **T4 (Phase 4) — Server-side design fonts + the Python render stack (backend)** (2026-08-23). The
  foundation the whole server-side renderer (T5–T10) stands on: Phase 4 renders manufacturing artefacts
  from the frozen `OrderItem.design_json` **server-side** (Rule 1), and §5.8-6/ADR-001 require the
  **byte-identical** font binaries on both tiers (a version mismatch is invisible until the print is
  wrong) — but the binaries lived **only** in `frontend/public/fonts/`, no render libs were installed, and
  nothing verified a server font against its `DesignFont.file_sha256`. T4 ships the binaries server-side,
  adds the hash-verifying resolver, and installs the render deps. **Backend only — no shaping, no output
  files (that is T5+); the suite grows 281 → 297 (+16).** deps: Q1/Q2 (Python renderer + `svgwrite`/
  `cairosvg`/ReportLab, confirmed). **Key empirical finding (drove the design):** `uharfbuzz` loads a
  `.woff2` blob but shapes **all `.notdef` (glyph id 0)** — the wheels lack woff2 glyph decoding.
  Decompressing woff2 → plain sfnt in-memory with `fontTools` (`TTFont(...).save()`, `flavor=None`) makes
  it shape **real glyph ids + ligatures** (verified on `الله`). So the **shipped** server binary stays the
  byte-identical woff2 (same sha256 as the frontend → §5.8-6, verified against `DesignFont.file_sha256`)
  and the resolver exposes a lazy sfnt view for the harfbuzz tier — decompression is lossless (same
  outlines), so shaping is identical. **Files:** `backend/assets/fonts/{cairo,amiri,tajawal,roboto}.woff2`
  (byte-identical copies of the four seeded families — sha256 confirmed equal to the frontend bundle +
  `seed.py file_hashes`) + a provenance `README.md` (mirror of the frontend bundle; regenerating a binary
  means re-recording its hash in `seed.py`); **`app/services/render/`** (new package) — `__init__.py`
  re-exporting the resolver API + `fonts.py`: `FontResolutionError` (raised **loudly** on a missing/
  tampered/non-font binary — never a silent fall-through, §5.8-6), a `ResolvedFont` dataclass
  (`family_name`/`supports_arabic`/`path`/`sha256`/`data` [the verified woff2] + a memoised `sfnt_bytes()`
  that decompresses woff2→sfnt via a **lazily-imported** `fontTools` so the hot verify path stays light),
  `resolve_font(family_name, expected_sha256, *, fonts_dir=None)` (locates `<family>.lower().woff2`,
  content-sniffs it via the existing `core/fonttype.sniff_font` [§13.6], requires sha256 ==
  `expected_sha256`), and `resolve_design_font(font, *, fonts_dir=None)` (takes a `DesignFont` row —
  imported under `TYPE_CHECKING` to avoid pulling the ORM into a pure resolver — carries `supports_arabic`,
  raises if the row's hash is null); `pyproject.toml` (render deps in `[project].dependencies`:
  `uharfbuzz>=0.39`, `fonttools[woff]>=4.50` [the `[woff]` extra pulls `brotli`, which fontTools needs to
  decode woff2], `svgwrite>=1.4`, `cairosvg>=2.7`, `reportlab>=4.0`); `core/config.py` +
  `.env.example` (`render_fonts_dir`, defaulting to the absolute `backend/assets/fonts`, anchored via
  `parents[2]` like `_ENV_FILE`; the resolver reads it when `fonts_dir` is not injected — tests inject).
  **Design decisions:** woff2 shipped server-side (byte-identity over convenience) with in-memory sfnt
  decompression, rather than shipping a second sfnt copy that could drift; the resolver verifies by
  **content hash**, not filename/extension (a tampered binary that keeps the woff2 magic still fails the
  hash); `fontTools` imported lazily inside `sfnt_bytes()` so merely resolving/verifying a font does not
  pay for the shaping stack; `render_fonts_dir` a `Setting`-free config key (a fixed shipped-asset
  location, like `storage_local_root`) not a DB row (Rule 4 is about business rules, not asset paths).
  **Tests:** `tests/test_render_fonts.py` (new, +16, DB-free) — all four families resolve with
  `ResolvedFont.sha256` == the seed hash constant (the on-disk guard twinning `test_seed`'s DB-row guard);
  a **tampered** binary (woff2 magic + wrong bytes) → `FontResolutionError` `hash mismatch`; a **missing**
  family → `not found`; **non-font** content → `not a recognised font`; `sfnt_bytes()` yields a valid
  reopenable sfnt (`sniff_font` → `ttf`, glyph count survives the round-trip, memoised) for all four; a
  **harfbuzz stack-wiring smoke** — the sfnt of each Arabic family shapes `الله` to **non-`.notdef`** glyph
  ids (proving binary + decompression + uharfbuzz work end-to-end); and `resolve_design_font` carries
  `supports_arabic` + rejects a null-hash row. **Deferred:** harfbuzz shaping → glyph outlines +
  `harfbuzz_extent` for exact Arabic bounds/area (T5); the SVG scene (T6); the sublimation/vinyl/proof/
  job-sheet outputs (T7–T9); the generation job + admin endpoint + ZIP (T10); no `Setting` rows, no
  migration, no endpoint here. Verified: `make lint` green (ruff + `ruff format --check` [122 files] +
  eslint); `make test` **297 green** (+16; existing 281 unchanged); an import smoke (`resolve_font('Amiri',
  <hash>)` → 149196 woff2 bytes → 431116 sfnt bytes). No HTTP/DB mutation, so no scratch walkthrough. No
  shaping, no scene, no output file.
- **T3 (Phase 4) — RQ worker + queue infrastructure (backend + deploy)** (2026-08-23). The
  independent-infra task that stands up the background worker the whole pipeline runs on: §1 names an
  RQ-over-Redis worker for **renders, thumbnails and notification dispatch**, but `rq`/`redis`/`fakeredis`
  were stack deps with **no queue module, no worker entrypoint, no worker deploy unit** wired, and Phase-2
  notification dispatch ran **inline inside the request**. T3 builds the queue + worker and moves dispatch
  behind it (Q8), so notifications (now) and the T10 renders run off the request path. **Backend + deploy
  — infra, no schema/model; the suite grows 278 → 281 (+3).** deps: none (independent of T1/T2). **Key
  design point:** the app's Redis client is **async** (`redis.asyncio`, `db/redis.py`) but **RQ is
  synchronous** — `Queue`/`Worker`/`Job` need a plain `redis.Redis`; so the queue owns its **own sync
  connection** from the same `REDIS_URL` broker. **`core/queue.py`** (new): `get_queue_connection` (sync
  `Redis.from_url`), `get_queue` (honours `queue_is_async`; connection injectable for tests),
  `enqueue(func, *args, connection=None, **kwargs)`, and `get_job_status(job_id) -> str | None`
  (`Job.fetch(...).get_status()`, `None` on `NoSuchJobError`) — the injectable style of
  `core/ratelimit`/`db/redis`. **`services/notifications/dispatch.py`** (new): `deliver_notification`
  (the **importable sync RQ job** — looks up the channel via the §10 registry and bridges to the async
  `channel.send` with `asyncio.run`, correct in the worker/sync-test with no running loop; receives all
  data as args so it **never touches the DB**, safe before the enqueuing request commits) +
  `enqueue_notification` (kwarg API the call sites use; passes args **positionally** to `queue.enqueue` so
  none collide with RQ's reserved kwargs). Re-exported from `services/notifications/__init__.py` after
  `get_notification_channel` is defined (the job imports the registry lazily → no import cycle). **Call
  sites:** `services/checkout.py` + `services/admin_orders._notify` now `enqueue_notification(...)` instead
  of `await get_notification_channel(...).send(...)` (the §10 abstraction is preserved — it just runs in
  the worker; Rule 5, no copy leaves the bilingual registry). **`app/worker.py`** (new): `main()` →
  `configure_logging` + `Worker([queue_name], connection=…).work()`; run via `python -m app.worker`
  (imports `app.models` so T10 render jobs can query). **Deploy/config (§16, Rule 4):**
  `deploy/nibras-worker.service` (new systemd unit — `ExecStart=.venv/bin/python -m app.worker`,
  `Restart=always`, `EnvironmentFile`, `After=redis`; api/web units + Caddyfile stay Phase 7),
  `Makefile dev-worker`, `.env.example` (`QUEUE_NAME`/`QUEUE_IS_ASYNC`/`QUEUE_DEFAULT_TIMEOUT`), and
  `core/config.py` (`queue_name="nibras"`, `queue_is_async=True` [false → inline, worker-less dev/test
  escape hatch], `queue_default_timeout=600`). **Design decisions:** a sync RQ connection separate from the
  async request client (RQ requirement); `asyncio.run` bridges the async channel interface (delivery is a
  logging stub — no live network) rather than duplicating channel logic; `queue_is_async` gives a
  worker-less inline path for dev/tests; the enqueued job is DB-free (data passed as context) so it can run
  before the checkout transaction commits (a post-commit outbox is a Phase-7 refinement). **Tests:**
  `tests/test_queue.py` (new, +3, sync `fakeredis.FakeStrictRedis`) — inline (`is_async=False`) run of
  `deliver_notification` → job **finished** (the fakeredis-backed-job verify; the `asyncio.run` bridge +
  WhatsApp stub work); `get_job_status` returns `finished` / `None` for a missing id; and
  `enqueue_notification` in async mode leaves a **queued** job whose stored `func_name`/`args` carry the
  right channel/template/recipient/context/locale (the call-site path enqueues without executing). The two
  existing notification tests (`test_checkout.py`/`test_admin_orders.py`) were **retargeted** from
  monkeypatching `get_notification_channel` to monkeypatching `enqueue_notification` — same coverage ("this
  transition fires a notification"), now asserting the enqueue (count unchanged). **Deferred:** server
  fonts + render stack (T4); shaping/scene/output families (T5–T9); the generation **job body** + admin
  endpoint + ZIP this queue will carry (T10); the lifecycle/proof + **24 h unapproved-proof reminder
  scheduler** + inventory (T11); the admin/customer UI (T12); the api/web systemd units + Caddyfile +
  `backup_db.sh` (Phase 7). Verified: `make lint` green (ruff + `ruff format --check` [118 files] +
  eslint); `make test` **281 green** (+3; existing 278 unchanged — no test touches real Redis, fakeredis
  injected / enqueue monkeypatched); a **live worker smoke** against local Redis — `Worker` boots, logs
  `*** Listening on nibras...`, runs `deliver_notification` (structured `notification enqueued` delivery
  log) → job **FINISHED**; and `systemd-analyze verify deploy/nibras-worker.service` parses the unit
  cleanly (the only note is the VPS-only `ExecStart` path, absent on the dev box). No DB/HTTP mutation, so
  no scratch walkthrough. No render code, no scheduler.
- **T2 (Phase 4) — `ProductionFile` + proof model + migration (backend)** (2026-08-23). The pure
  data-model task that unblocks the whole render pipeline: Phase 4 renders manufacturing artefacts
  server-side from the frozen `OrderItem.design_json` snapshot (frozen by T1), but **there was nowhere to
  record them and no proof-approval credential** — no `ProductionFile` table, no proof fields on `Order`.
  T2 adds both: the table the renderer writes to (T10 stores rows here) and the §8 tokenised-proof columns
  the lifecycle/proof gate uses (T11). **Backend only — model + migration + metadata tests; no service,
  no endpoint; the suite grows 273 → 278 (+5).** deps: T1 (verified). **`models/production.py`** (new):
  `ProductionFileKind` StrEnum (**five** families — `sublimation_transfer`/`vinyl_cut`/`weeding_guide`/
  `proof`/`job_sheet`; SPEC §3's example names three, the phase-4 T2 breakdown expands it because the
  weeding guide [T8] and job sheet [T9] are also stored as `ProductionFile` rows) + `ProductionFile`
  (`IntPKMixin` — an internal staff-facing row always reached via its parent `order_item`, like
  `OrderEvent`, so integer PK not UUID; the customer reaches the proof via `Order.proof_token`, never a
  `ProductionFile.id`): `order_item_id` UUID FK → `order_item.id` **CASCADE** [renders from the frozen
  snapshot, never a live `Design` — Rule 3; the files are meaningless without the item], `kind` non-native
  `Enum` (VARCHAR + CHECK, `name=production_file_kind`, clean downgrade like `order_status`/`print_method`),
  nullable `color_hex` `String(9)` [set only on per-colour vinyl cut files], `file_url` `String(1024)`
  [stored URL, never base64 — §13.3, like `Design.thumbnail_url`], `generated_at` (`server_default now()`;
  the single timestamp §3 names — an artefact is immutable once written, so no `TimestampMixin`/
  `updated_at`), and an `order_item` relationship. **`models/order.py`** (edit): `OrderItem` gains a
  `production_files` relationship (`cascade="all, delete-orphan"`, back_populates, `ProductionFile` under
  `TYPE_CHECKING` to avoid the import cycle); `Order` gains the §8/Q3 proof columns — `proof_token`
  (`String(64)`, unique, indexed, **nullable** — a proof is minted only at `proof_sent`, mirroring
  `Design.share_token`; one active proof per order, re-proof mints a new token + clears
  `proof_approved_at`), `proof_sent_at`, `proof_approved_at` (`DateTime(timezone=True)`, nullable).
  **`models/__init__.py`** (edit): exports `ProductionFile`/`ProductionFileKind`. **Migration
  `d1a2b3c4e5f6`** (new, hand-written, down_rev `c9e2d3f4a5b6` — the current head): `create_table
  production_file` (module-level `_PRODUCTION_FILE_KIND_ENUM`, FK CASCADE, index on `order_item_id`) +
  `add_column` the three `order` proof fields + a unique `ix_order_proof_token`; `downgrade` reverses in
  order (drop the order index/columns, then the table). **Design decisions:** integer PK (internal,
  parent-reached) over UUID; five `kind` values per the phase-doc breakdown, not §3's illustrative three;
  `proof_token` on `Order` (Q3) not a separate `Proof` history table (deferred until the shop needs proof
  revisions); an explicit `generated_at` rather than the created/updated pair (immutable artefact).
  **Tests:** `tests/test_models.py` (+5, all DB-free metadata assertions in the existing style, plus
  `production_file` added to the exact-table-set guard) — `ProductionFile` PK integer; FK → `order_item` +
  `file_url` present; `kind` a constrained non-native enum whose values are exactly the five families;
  `color_hex` nullable + `generated_at` present; `Order.proof_token` unique + the two timestamps present.
  **Deferred:** the RQ worker (T3); server fonts + render stack (T4); harfbuzz shaping/outlines (T5); the
  SVG scene (T6); the three output families (T7–T9) that *write* these rows; the generation job + admin
  endpoint + ZIP gated on `proof_approved` (T10); the lifecycle graph + proof mint/approve/reject +
  tokenised `/proof/{token}` + inventory decrement (T11); the admin/customer UI (T12). Verified: `make
  lint` green (ruff + `ruff format --check` [114 files] + eslint); `make test` **278 green** (+5; existing
  273 unchanged — the session fixture's `alembic upgrade head` against `nibras_test` exercises the new
  migration on every DB test); and a **live scratch migration round-trip** on a freshly `scratch-reset`
  `nibras_scratch` (pure DDL on the throwaway DB — no HTTP mutation, so no `dev-api-scratch` needed) —
  `alembic downgrade base` → `upgrade head` → `downgrade base` **clean both ways**, and `\d production_file`
  / `\d "order"` at head confirming the bigint PK + `production_file_kind` CHECK over the five values + the
  `order_item` CASCADE FK + the nullable `color_hex(9)` + `generated_at now()` default, and the three
  `order` proof columns with the **UNIQUE** `ix_order_proof_token`. No service, no endpoint, no render code.
- **T1 (Phase 4) — Checkout prices + freezes the configured-design snapshot (backend)** (2026-08-23).
  The first Phase-4 task and a prerequisite for the whole production pipeline: Phase 3 let a customer add
  a configured design to the cart, but **checkout could not process that line** — `services/checkout.py`
  re-validated every item as a variant (`_validate_variant(item.product_variant_id=None, …)`) and keyed
  the priced lines by `variant_id` (`priced_by_variant[None]`), so a design line **KeyError'd**. §15
  Phase-4 ("an order placed in Phase 3 produces a ZIP") needs the order to **carry** the design so the
  renderer (T4–T10) has an authoritative source. **Backend only — 3 files, no migration (`OrderItem.
  design_json` already exists); the suite grows 270 → 273 (+3).** deps: Phase-3 T6 (design cart lines) +
  T5 (design quote path), both verified. **`services/checkout.py`:** the re-validation loop now guards
  `_validate_variant` behind `if item.design_id is None` (design lines are re-validated **inside**
  `pricing.quote`, which routes a `QuoteDesignLineRequest` through the T5 `design_validation.
  validate_design` — Rule 3); the pricing call was already `_quote_request(cart, …)`-based (handles
  design lines) so an invalidated design raises `DesignValidationError` **before** any order row is
  added; and the `OrderItem` construction replaces the `priced_by_variant` dict + `cart.items` loop with
  the **positional `zip(cart_service._sorted_items(cart), breakdown.lines, strict=True)`** (the request is
  built from `_sorted_items` and `quote()` preserves order, so design lines — which can't be keyed by
  `variant_id` — align by position; **the exact pattern `cart.price_cart` already uses**), branching on
  `item.design_id`: a design line freezes `product_variant_id=None`, `design_id=design.id`, a
  `product_snapshot={"type":"configured_stole","stole_base_id","stole_name_ar/en","hex","method"}`, and
  the key new field **`design_json={"canvas_json": design.canvas_json, "stole_base_id": …, "method": …}`**
  (the Phase-4 render source — a re-editing snapshot, Rule 1, never rendered here) + `price_breakdown`/
  `quantity`/`unit_price`/`line_total`; the variant path is unchanged (its `design_id`/`design_json` stay
  `None`). **`api/checkout.py`:** `except design_validation.DesignValidationError → 422 {"code":
  exc.code}` (mirrors the cart-add boundary), so an invalid design at checkout surfaces its specific
  `design.*` code and the transaction rolls back with **no order written** (§13.1). **Design decisions:**
  reuse the proven `_sorted_items`/positional-zip pattern rather than a second alignment scheme;
  re-validation of design lines rides `pricing.quote` (one Rule-3 gate for both cart-add and checkout)
  rather than a separate call; the `design_json` snapshot is stored, never rendered (Rule 1's output half
  stays T4+). **Tests:** `tests/test_checkout.py` (+3, +a `StoleBase` in `_seed`) — a configured checkout
  freezes an `OrderItem` with `product_variant_id is None`, `design_id`, and `design_json == {canvas_json,
  stole_base_id, method}`; a design invalidated after add (stole `is_active=False`) → **422**
  `design.stole_inactive` with **no `Order` row**; a mixed variant+design cart → 201 with two correct
  `OrderItem`s. **Deferred:** `ProductionFile`/proof model (T2); the RQ worker (T3); the renderer (T4–T9);
  generation + proof gate (T10–T11). Verified: `make lint` green (ruff + `ruff format --check` + eslint);
  `make test` **273 green** (+3; existing 270 unchanged — the positional zip is behaviour-preserving for
  variant-only carts, being exactly what `price_cart` does in production); **live scratch walkthrough** on
  a freshly `scratch-reset` `nibras_scratch` (mutations via `dev-api-scratch`) — a guest creates a valid
  `White`+`sublimation` design, adds it, checks out → **`NB-2026-0001`** whose `order_item.design_json`
  carries the frozen `canvas_json`/`stole_base_id=2`/`method=sublimation` + a `configured_stole` snapshot
  at `unit_price 130000` (`base 120000` + seeded `method_surcharge 10000`); a **wrong**
  `expected_grand_total` → **409** `checkout.price_changed` (the Rule-2 price guard covers design lines
  too); and the **§13.1 proof** — a second design whose stole is then admin-**deactivated** →
  checkout **422** `design.stole_inactive` with the order count **unchanged** (no order written).
- **T11 (Phase 3) — Phase-3 verification + cross-browser Arabic gate + docs + BUILD_STATE**
  (2026-08-23). The **phase-closing task — no feature code**: record the Phase-3 conventions, resolve
  the ADR-001 cross-browser open item, seed `ARCHITECTURE.md` (§16), mark Phase 3 complete, and run the
  §15 Phase-3 acceptance. deps: all of T1–T10 (verified). **Two closure decisions confirmed with the
  product owner:** (1) **close Phase 3** as verified on Chromium/Firefox with the **Safari desktop +
  Safari on iOS gate handed to the shop** — the build environment has no browser binary and no Apple
  device, so per SPEC §15 + ADR-001 Q2 that leg is left as an explicit open acceptance item (run
  `spike/arabic-canvas.html` + the shipped `/configure` editor on real Apple hardware before launch;
  `HarfbuzzShaper` escalation ready via the `TextShaper` seam); (2) the §5.4 **min text-height / min
  vinyl-stroke thresholds** are **documented as a Phase-4 deferral** (not in the §15 acceptance path;
  the server bounds + §5.8 structural checks remain authoritative). **Docs:** `docs/CONVENTIONS.md` — a
  new **§6 "Configurator (Phase 3)"** capturing the realised patterns (Fabric↔Zustand one-way debounced
  sync + the imperative `CanvasController` + `key`-remount; the print-area-at-origin `[0,w]×[0,h]` mm
  space with display padding via `setViewportTransform`; the shared `isArabic` twin + `measureArabicText`
  + the `TextShaper` seam; configured-stole pricing `base+method_surcharge+press_pass` from Settings with
  `Cart.components` labels; keepalive-fetch autosave, not `sendBeacon`), plus pointers from §4/§5.
  `docs/decisions/ADR-001-arabic-text.md` — the open item updated (2026-08-23): guardrails now enforced
  in the shipped UI + canvas + T5 validator, Chromium/Firefox still the verified engines, Safari/iOS
  open + handed to the shop. `docs/ARCHITECTURE.md` (**new**, §16) — the two-tier Arabic model, the
  Fabric/Zustand boundary, configured-stole pricing, and the design→cart Rule-3 re-validation flow, for
  whoever maintains this next; the production pipeline is a short "Phase 4 — not yet built" pointer.
  `docs/BUILD_STATE.md` — position → Phase 3 complete; this entry; Deviations additions (below).
  **`.env.example`/`Makefile`:** audited against `core/config.py` — **no drift** (every Phase-3 key
  [`DESIGN_SAVE_RATE_LIMIT_*`, `QUOTE_RATE_LIMIT_*`, `STORAGE_LOCAL_BASE_URL`] already present; the
  configurator `Setting` rows are seeded, the fonts are shipped `public/fonts/` assets), nothing to add.
  Verified: `make lint` green (ruff + `ruff format --check` [113 files] + eslint); `make test` **270
  green** (incl. the non-negotiable rule-engine/validator tests — `test_pricing.py`,
  `test_design_validation.py`, `test_configurator_api.py`); `make build` compiles + prerenders
  `/[locale]/configure`; and a **live §15 Phase-3 acceptance curl pass** on a freshly `scratch-reset`
  `nibras_scratch` (mutations via `dev-api-scratch`, CONVENTIONS §3) proving every server-side clause —
  **(1)** dark `Black` `allowed_methods:["vinyl"]` (sublimation absent) + `GET /configurator/config`
  returns the bilingual `disabled_reason` (en "Sublimation does not work on dark fabrics" / ar
  "التسامي لا يعمل على الأقمشة الداكنة"); **(2)** a vinyl design's quote **rises as colours are added** —
  0 colours **125000** (base+method) → 1 (Gold) **132000** (+press 7000) → 2 (Gold+White) **137000**
  (+press 12000); **(3)** **save→resume→add-to-cart** — `POST /designs` **201** → `GET /designs/{id}`
  returns the same Arabic canvas → `POST /cart/items {design_id}` → a `design` line re-priced
  server-side to **132000**; **(4)** admin `POST /admin/configurator/stoles {Emerald}` → **appears in
  the public `GET /configurator/stoles`** with **no code change/redeploy** (the §15/Rule-4 data-driven
  proof); **(5)** the four §5.8 violations forced on Arabic text are **rejected by the API** — `422`
  `design.arabic_char_spacing` / `design.arabic_justify` / `design.arabic_curved` /
  `design.arabic_per_char_styles` (blocked in the UI **and** the server, §5.8). **Handed to the user
  (browser-only + the open gate):** `make dev-web` + a read-only API — Arabic renders with correct
  joining/ligatures/RTL, the letter-spacing control is hidden + justify/curve disabled, a
  `measureArabicText()`-centred design matches centre, an out-of-bounds drag snaps back, `/ar` mirrors
  the toolbar with canvas geometry fixed, **and the four spike strings on Safari desktop + iOS** (the
  open ADR-001 gate). **Phase 3 is complete; Phase 4 is next and not started.**
- **T10 (Phase 3) — Text tool + Arabic gating + save/resume + add-to-cart (frontend)** (2026-08-23).
  Closes the configurator loop on the T9 `/configure` page: add Arabic/Latin text, the §5.8 Arabic
  constraints gated in the UI (mirroring the T5 validator), out-of-bounds snap-back (§5.4), and
  save/resume/add-to-cart through the T6 `/designs` + cart APIs — the §15 "adds Arabic text that
  renders with correct joining → price updates as colours are added → saves → reloads → adds to cart"
  acceptance. **Frontend only; the 270-test backend suite is unchanged.** deps: T9 + T7 (fonts/shaper)
  + T6 (design/cart APIs), all verified. Six new files + several edits. **Canvas-controller seam:**
  `lib/canvas/controller.ts` (a `CanvasController` interface — `addText`/`updateActiveText`/
  `deleteActive`/`toThumbnailDataUrl`) + `components/configurator/CanvasControllerContext.tsx` (a
  context holding a `MutableRefObject` + `useCanvasController()`) let the sibling toolbar operate the
  Fabric instance StoleCanvas owns through **imperative event-handler calls** — never a `useEffect`
  syncing store→Fabric (Rule 6, the render-loop failure mode). **`lib/canvas/bounds.ts`** (new, pure):
  `clampDelta`/`isWithin` box math (unit-checkable off-DOM). **StoleCanvas refactor:** loads the pinned
  fonts (T7 `loadDesignFonts`) then re-renders so Arabic shapes; registers the controller (`addText`
  creates an RTL `Textbox` with default top-left origin + `enterEditing`, `updateActiveText` sets
  object-level props — **never `styles`**, §5.8-1); **Arabic enforcement** on `text:changed` (direction
  rtl, charSpacing 0, no justify — keeps Fabric's `fillText` fast path, ADR-001); **bounds snap-back**
  on `object:moving`/`modified` via `clampDelta`, Arabic width from the T7 `shaper.measureWidth` (not
  Fabric's ligature-wrong bbox, §5.8-5) + a warning-stroke flash; pushes `activeText` to the store on
  selection/text change; **resume** by consuming `pendingResumeJson` (`loadFromJSON` then re-seat the
  scaffold). **Coordinate fix (latent bug):** the print area now sits at the **origin** `[0,widthMm]×
  [0,heightMm]` — the exact space the T5 validator bounds-checks — with display padding applied via
  `setViewportTransform` (screen-px only, object coords unaffected), so `canvas.toJSON()` coordinates
  are print-area-relative with no margin offset (the prior 24 mm margin would have shifted every saved
  design's coords vs the server). **`TextTool`:** add text (fill = the T9 `activeColor`, closing the
  colour→press-pass loop); font-family `<select>` filtered by `supports_arabic` when the text is Arabic
  (§5.7); size; apply-colour; **letter-spacing hidden when Arabic** (§5.8-2); **justify disabled when
  Arabic** (§5.8-3); a **curve control disabled** (Phase-5 feature) with the bilingual §5.8-4 tooltip
  when Arabic; delete. **`DesignActions` + `lib/api/designs.ts`:** `createDesign`/`updateDesign`/
  `getDesign` + `keepaliveUpdateDesign`; `lib/api/cart.ts` `addCartDesignItem`; save is create-or-update
  (server-validated at create, Rule 3), **autosave every 30 s** when dirty, and an **unload save** via
  `fetch(keepalive:true)` — *the spec says `navigator.sendBeacon`, but the `/designs` PUT is
  CSRF-guarded and sendBeacon can't set the `X-CSRF-Token` header, so keepalive-fetch is the
  CSRF-compatible unload-survival equivalent*; add-to-cart saves first then posts the `design_id` line
  (T6 re-validates + re-prices, Rule 3/2). **Resume + page:** `ConfiguratorView` wraps the toolbar +
  canvas in `CanvasControllerProvider`, adds TextTool + DesignActions, and a once-only resume effect
  (`getDesign` → set stole/method/id + stage the canvas); `configure/page.tsx` reads `?design=`. **Store
  (small edits):** `activeText` + `pendingResumeJson` (+ actions); no Fabric refs (Rule 6). **Messages:**
  `Configurator.textTool.*`/`actions.*` + `errors.*` additions, both locales. **Design decisions:** the
  imperative controller (not reactive state) is how the toolbar edits Fabric without a render loop;
  print-area-at-origin so editor and server share one coordinate space; a modest 30 mm default text size
  so typical Arabic fits the platen under the T5 conservative bounds estimate; keepalive-fetch over
  sendBeacon for CSRF; the curve control is disabled in Phase 3 (curved text is Phase 5) but still
  carries the §5.8-4 Arabic tooltip. **Deferred:** curved/arc text + outline + clip art + image upload +
  templates + layered preview + undo/redo (Phase 5); bulk personalisation (Phase 6); **min text-height /
  min vinyl-stroke thresholds (§5.4 — noted for T11)**; the Safari/iOS ADR spike gate (T11 — this task
  *drives* it). Verified: `make lint` green (ruff + `ruff format --check` [113 files] + eslint); `cd
  frontend && npx tsc --noEmit` clean; `make build` compiles + prerenders `/[locale]/configure`
  (ar+en); `make test` **270 green** (backend unchanged); a **pure `bounds.ts` check** (inside → no
  move; past each edge → correct snap delta; oversized → pins to the start edge); and a **live scratch
  lifecycle** on a freshly `scratch-reset` `nibras_scratch` (mutations via `dev-api-scratch`, the exact
  requests DesignActions issues) — a guest `POST /designs` (White + vinyl, one Arabic `مبروك` textbox
  filled with the in-stock Gold vinyl hex, `fontSize 30` in bounds) → **201** with a `share_token`;
  `GET /designs/{id}` → the same canvas (resume); `POST /cart/items {design_id}` → a **design** cart
  line re-priced **server-side** to unit **132000** (`base 120000` + `method_surcharge 5000` +
  **`press_pass 7000`** — the Gold colour becomes a press pass, the §15 colour→price proof); a
  `fontSize 60` design → **422** `design.object_out_of_bounds` (the conservative bounds the snap-back
  mirrors); and a **forced** Arabic `charSpacing 5` → **422** `design.arabic_char_spacing` (the UI hides
  that control; the API rejects it if bypassed — the §5.8 "blocked in UI *and* rejected by API" clause).
  **Live browser walkthrough deferred to the user + the T11 cross-browser gate** (Arabic shaping/joining
  across Chromium/Firefox/Safari/iOS + `measureArabicText`-centred match are not headlessly checkable
  here): `make dev-web` + a read-only API → `/en/configure` add Arabic text (renders joined/RTL), the
  letter-spacing control is hidden + justify/curve disabled, drag past the dashed rect snaps back, Save
  → reload `?design=<id>` restores → Add to cart; `/ar` mirrors the toolbar with canvas geometry fixed.
- **T9 (Phase 3) — Rule-engine UI + method/colour selection + live price quote (frontend)**
  (2026-08-22). The **§5.1 rule engine** on the T8 canvas — pick a stole, choose a method (data-driven
  from `allowed_methods`, disabled methods explained), pick a colour (sublimation hex picker vs the
  in-stock vinyl swatch grid), and see a **live itemised quote** from `POST /pricing/quote` (§4) — plus
  the hosting page. This is where the §15 acceptance becomes visible (dark stole → sublimation disabled
  with a reason; a DB stole row reaches the UI with no code deploy). **One small backend addition +
  frontend; the suite grows 269 → 270 (+1 `/config` test).** deps: T8 (store/canvas/queries) + T5
  (validator/pricing/quote), both verified. **Backend — `GET /configurator/config`:** the Q9
  `disabled_reason` tooltips + the Q8 `max_vinyl_colors` cap are seeded Rule-4 `Setting` rows exposed
  by **no endpoint**, so `services/configurator.get_config` reads them (the cap via the **same**
  `MAX_VINYL_COLORS_SETTING` key the T5 validator reads — no drift; each method's reason resolved
  bilingually via the existing `_pick` §12 fallback) → `ConfiguratorConfigOut { max_vinyl_colors,
  method_disabled_reasons: {sublimation, vinyl}, locale }`, served by a thin public `GET /config`
  (`test_configurator_api.py` +1: cap 4 + English reasons, `?locale=ar` proving the vinyl `.ar`-absent
  → en fallback). **Frontend API:** `configSchema`/`getConfig` + `configQuery`; **`lib/api/pricing.ts`**
  (new) `quoteConfiguredDesign` → `POST /pricing/quote` with a `design` line (`item_type/quantity/
  stole_base_id/method/canvas_json`), a **design-aware `designQuoteSchema`** (a design line returns
  `variant_id`/`product_id` **null** with `stole_base_id`/`method` set — the checkout `priceBreakdownSchema`
  requires them as ints, so it can't be reused) parsed off the unauthenticated/no-CSRF endpoint;
  `designQuoteQuery` keys on `designRevision` + the config inputs and reads `canvasJson` in the queryFn
  (no payload hashing in the key). **Store (`lib/store/configurator.ts`, small edits):** adds
  `canvasJson`/`designRevision`/`activeColor`; the canvas sync becomes one `syncDesign(usedColors,
  canvasJson)` (bumps `designRevision` so the quote re-fetches); `StoleCanvas` now calls it with
  `canvas.toJSON()` (scaffold is `excludeFromExport` → clean design payload, Rule 1). Still no Fabric
  refs / no state→Fabric writes (Rule 6). **Components (`components/configurator/`):** `StolePicker`
  (T3 stole list; swatch = the stole's own `hex` inline style); `MethodSelector` (renders both Q10
  structural-enum methods from `printMethodSchema.options`, one absent from `allowed_methods` is
  `disabled`+`aria-disabled` with the `method_disabled_reasons[method]` `title`; an effect keyed on
  primitives auto-selects the first allowed method on an invalidating stole change + shows a
  non-blocking `aria-live` toast **only** when a previously-valid method was dropped); `SublimationColor`
  (`<input type=color>` + hex, the persistent "screen colours are approximate" note); `VinylPalette`
  (**hex hidden**; `stock_length_mm>0` swatches selectable → `setActiveColor`, out-of-stock greyed;
  "Colours used: N" counter from `usedColors`; the `max_vinyl_colors` message when at cap — server/T5
  authoritative); `PricePanel` (the live quote, itemised **components** labelled from the shared
  `Cart.components` bag prefix-stripped like `CartLineItem`, `formatMoney` — display only, Rule 2);
  `ConfiguratorView` shell (composes the controls + the T8 canvas in a logical flex row that mirrors
  under RTL while canvas geometry is fixed, §12). **Page + nav:** `app/[locale]/configure/page.tsx`
  (server component — `isValidLocale`→`notFound`, `setRequestLocale`, no route param; StolePicker drives
  selection) + a `SiteHeader` "Design a stole" link (`Common.designStole`). **Messages:** a full
  `Configurator` namespace + `Cart.components` gains `method_surcharge`/`press_pass` (both locales; the
  same server codes design lines carry) — no literals in components (§12). **Design decisions:** the
  live quote is keyed on a `designRevision` counter (reads the payload in the queryFn — bounded cache,
  no big-object hashing); `canvasJson` in the store is a *debounced serialized snapshot* for the quote
  (and T10 save/add-to-cart), not the reactive editing surface, so §5.2's "geometry not in the store"
  intent holds (no render loop); the config cap key is shared with the validator so the UI gate and the
  server can never disagree (Rule 4); the method auto-switch "toast" is a lightweight `aria-live` banner
  (no new dependency); the hosting page ships in T9 (approved) so the rule engine is verifiable now —
  T10 extends the same page. **Deferred:** the text tool + Arabic UI gating + bounds snap-back + min
  thresholds + autosave/`sendBeacon` + add-to-cart + per-stole deep-link route (T10); undo/redo + layered
  preview (Phase 5); the Safari/iOS spike gate (T11). Because there is **no text tool yet**, `usedColors`
  stays empty in T9 alone, so the "price rises as colours are added" + "5th colour blocked" clauses are
  exercised end-to-end in **T10/T11** — T9 wires the mechanism and proves the quote/counter/cap logic.
  Verified: `make lint` green (ruff + `ruff format --check` [113 files] + eslint); `cd frontend && npx
  tsc --noEmit` clean; `make build` compiles + **prerenders** `/[locale]/configure` (ar+en, SSR-safe);
  `make test` **270 green** (+1); **read-only API proofs** on a running scratch API — `GET
  /configurator/config?locale=en` → `max_vinyl_colors 4` + the English reasons, `?locale=ar` → the
  Arabic reasons (vinyl `.ar` absent → en fallback, §12); `POST /pricing/quote` with a `design` line on
  the dark `Black` stole + `vinyl` (empty `canvas_json`) → **200** `base 120000` + `method_surcharge
  5000` = unit **125000**, **0 press passes**, and `Black` + `sublimation` → **422**
  `design.method_not_allowed` (the exact rule `MethodSelector` mirrors). **Live UI walkthrough deferred
  to the user** (`make dev-web`): `/en/configure` — Black → sublimation disabled with its reason; vinyl
  → hex hidden + stock grid (Silver greyed); `/ar/configure` → toolbar mirrored, canvas geometry fixed.
  No text tool, no add-to-cart.
- **T8 (Phase 3) — Zustand configurator store + inventory queries + Fabric canvas (frontend)**
  (2026-08-22). The **first interactive configurator surface** and the substrate T9 (rule/colour UI
  + live quote) and T10 (text tool + save/add-to-cart) build on: the §5.2 Zustand session store, the
  TanStack fetchers for the T3 inventory read API, and the Fabric.js canvas itself with its **mm
  coordinate system, print-area rectangle, and one-way canvas → store sync** (Rule 6). **Frontend
  only — no design tools, no live quote, no hosting page, no artefact (Rule 1); the 269-test backend
  suite is unchanged (frontend has no runner).** deps: T3 (inventory API) + T7 (fonts/shaper), both
  verified. Four new files + three edits. **Dependency bump (Q1):** `frontend/package.json` bumps
  `fabric` `6.5.4` → **`6.9.1`** — the exact build ADR-001 verified the Arabic `shortCut` fast path +
  the four §5.8 breakages on (the spike file embeds 6.9.1); the pin now matches the verified build,
  and the full Safari/iOS cross-browser re-run stays the **T11** gate (Q2). Adds **`zustand`**
  (5.0.x — the app's first store). **`lib/api/configurator.ts`** (new): Zod mirrors of the T3
  `schemas/configurator.py` contract, following `lib/api/catalogue.ts` (money integer dirham straight
  through, Rule 2) — `stoleSchema` (incl. `print_area_width_mm`/`print_area_height_mm` — the dashed
  rect's dims — and `allowed_methods` kept as raw strings so an unknown future method never fails the
  parse, Rule 4), `stoleListSchema`/`vinylColorListSchema` (`{ …, currency, locale }`, reusing
  `currencySchema` from `cart.ts`), `vinylColorSchema` (`stock_length_mm` — the §5.1 `> 0` swatch
  rule), `fontSchema` (**`GET /fonts` returns a bare array**, no wrapper), and
  `printMethodSchema = z.enum(["sublimation","vinyl"])` + `PrintMethod` (the Q10 structural enum
  shared with the store + T9); fetchers `getStoles`/`getVinylColors`/`getFonts` via `apiFetch` +
  `queryString`. `lib/api/queries.ts` gains `stolesQuery`/`vinylColorsQuery` (locale-scoped keys) +
  `fontsQuery(supportsArabic?)` (the filter in the key), mirroring `categoriesQuery`. **`lib/store/
  configurator.ts`** (new): `create<ConfiguratorState & Actions>()` — the §5.2 shape **verbatim**
  (`designId`, `selectedStoleId`, `selectedMethod: PrintMethod | null`, `activeObjectId`,
  `usedColors: string[]`, `isDirty`, `lastQuote: PriceBreakdown | null` [reusing the type from
  `checkout.ts`; T9 populates it], `history: {canUndo,canRedo}`) — **session state only, no server
  data, no Fabric refs**; minimal setter actions the canvas→store sync (and later the pickers) call
  (`selectStole` clears the previous stole's derived facts, `selectMethod`, `setUsedColors`,
  `setDirty`, `setActiveObjectId`, `setQuote`, `reset`). The undo/redo **flags** exist but the
  bounded serialized stack is deferred to Phase 5 (Q13). **`lib/canvas/used-colors.ts`** (new): a
  **pure, Fabric-decoupled** `deriveUsedColors(canvas)` (distinct lowercase string fills of
  non-scaffold objects, first-seen order — scaffolding carries `excludeFromExport: true`) — one home
  for the §5.1 "colours used" rule, unit-checkable off-DOM. **`components/configurator/
  StoleCanvas.tsx`** (new, default export for `dynamic`): a single mount `useEffect` (deps: the
  dimension/hex props only) that creates `new Canvas`, sets `setZoom(scale)` so **1 unit = 1 mm**
  internally while the element is display-scaled (§5.4), draws the **hex backdrop** (§5.6/Q12) + the
  **dashed print-area rect** (both `excludeFromExport`/non-interactive), subscribes
  `object:added/modified/removed` + `text:changed` → **300 ms debounce** → `setUsedColors` +
  `setDirty` and `selection:*` → `setActiveObjectId` (immediate), reading store actions via
  `getState()` so they stay out of the deps; cleanup disposes the canvas + clears the timer. **No
  effect writes Fabric object props from store state** (Rule 6). **`components/configurator/
  ConfiguratorCanvas.tsx`** (new, host): resolves the active stole from the store's `selectedStoleId`
  + `useQuery(stolesQuery(locale))` (server data in TanStack, not copied into Zustand — §5.2) and
  renders `dynamic(() => import("./StoleCanvas"), { ssr:false })` (Fabric crashes SSR, §5.3) with
  **`key={stole.id}`** so a stole change **remounts** the canvas (clean re-init from props, not a
  state→Fabric effect); localized loading/no-stole notices. `messages/{ar,en}.json` gain a
  `Configurator` namespace (`canvasLoading`/`canvasLabel`/`selectStolePrompt` — no literals in
  components, §12). **Design decisions:** `key`-remount instead of a sync effect is how Rule 6 is
  honoured without a render loop; updating `usedColors`/`isDirty` **is** the re-quote trigger (T9's
  PricePanel keys its quote off the store — T8 wires no network quote); `deriveUsedColors` extracted
  to a pure module so the colour rule has one testable home; `excludeFromExport` (a real Fabric
  property) tags scene scaffolding out of both `usedColors` and any future `toJSON` (Rule 1); the
  print-area guide stroke is UI chrome, not a stole/vinyl colour (Rule 4). **Deferred:** StolePicker/
  MethodSelector/colour pickers/PricePanel + the live `POST /pricing/quote` fetch (T9); TextTool +
  Arabic UI gating + bounds snap-back + min text/stroke thresholds + autosave/`sendBeacon` +
  add-to-cart + the hosting `app/[locale]/configure/[stoleSlug]/page.tsx` (T10); undo/redo stack +
  layered multiply preview (Phase 5); the Safari/iOS ADR spike gate (T11). Verified: `make lint`
  green (ruff + `ruff format --check` [113 files] + eslint); `cd frontend && npx tsc --noEmit` clean;
  `make build` (`next build`) compiles green with `fabric@6.9.1` + the new modules (nothing broken);
  `make test` **269 green** (unchanged); the **`deriveUsedColors` pure check** — two objects
  `#ABCDEF`/`#abcdef` + a scaffold `#111111` + a null fill + a gradient collapse to
  `["#abcdef","#22cc33"]` (case-folded, scaffold/non-string excluded, first-seen order); and a
  **read-only `/configurator/*` key-parity** check against a running scratch API — `GET
  /configurator/stoles?locale=en` returns the seeded stoles at **250×1600 mm** (the exact dims the
  dashed rect consumes) + `currency LYD/1000`, and the stole/vinyl/font response keys match the Zod
  mirrors one-for-one (fonts a bare array, `?supports_arabic=true` → `[Amiri,Cairo,Tajawal]`, no
  Roboto). **Live canvas walkthrough deferred to T10/T11 by design** (T8 owns no route — the hosting
  page + text tool are T10 files; the Safari/iOS spike is the T11 gate): the print-rect-vs-mm, the
  drag→`usedColors`/no-render-loop, and the `/ar` toolbar-mirror-with-fixed-canvas checks run once
  T10 mounts the page + a tool. No design tools, no live quote, no hosting page.
- **T7 (Phase 3) — Design fonts + shared Arabic utilities + `TextShaper` interface (frontend)**
  (2026-08-22). The **frontend half of the two-tier Arabic architecture** (ADR-001) that every
  downstream configurator task (T8 canvas, T9 rule UI, T10 text tool) needs: the pinned font
  binaries the editor shapes from (and Phase 4's server shapes the *same bytes* from), the shared
  `isArabic()` twin so the UI gates on exactly the detection the T5 validator enforces, the
  ligature-safe `measureArabicText()`, and the `TextShaper` abstraction seam. **Frontend assets +
  utilities + one seed/test edit — no configurator UI (T8–T10), no server shaper/outlines (Phase 4);
  the 269-test suite is unchanged (the flipped seed assertion keeps the count).** deps: T1 (the
  `DesignFont` schema/hash column, verified). Seven new frontend files + two backend edits. **Font
  binaries** (`frontend/public/fonts/{cairo,amiri,tajawal,roboto}.woff2`): the four seeded
  `DesignFont` families — Cairo/Amiri/Tajawal (`supports_arabic=true`, Arabic **and** Latin cmap
  coverage so mixed strings shape) + Roboto (Latin-only), sourced from `google/fonts` (Cairo/Roboto
  variable → instanced to the Regular master `wght=400`; Amiri/Tajawal static Regular), converted
  TTF→**woff2** with `fontTools` (no subsetting — full coverage; ~288 KB total, §14 "fonts light"),
  all SIL OFL 1.1 with the copyright + license carried in each binary's `name` table (nameID 0/13/14,
  satisfying OFL §2 — so **no bundled `OFL.txt`**, provenance documented in
  `frontend/public/fonts/README.md`). **`lib/fonts/design-fonts.ts`** (new): the canvas loader —
  **not `next/font`** (that self-hosts DOM chrome; Fabric shapes on a `<canvas>` that only sees a
  family once its `FontFace` is `document.fonts.add`-ed), SSR-safe (`typeof document` guard →
  resolves on the server) and deduped per family+url in a module `Map`; a `BUNDLED_DESIGN_FONTS`
  manifest of the four shipped assets (a deployment manifest like `app/fonts.ts`, not Rule-4 data)
  + `loadDesignFont`/`loadDesignFonts` (T8 awaits before Fabric init; can also be fed API-derived
  `{family,url}` from the T3 `GET /configurator/fonts` rows). **`lib/arabic.ts`** (new): `isArabic`
  — the **exact twin** of `backend/app/core/arabic.py`, the same five inclusive code-point ranges
  (0600–06FF/0750–077F/08A0–08FF/FB50–FDFF/FE70–FEFF) as integer pairs compiled to a `u`-flag
  `RegExp` (parity by construction, §5.8-7) — plus `measureArabicText(text, font, ctx?)` (§5.8-5):
  the **whole-string** native `ctx.measureText().width` on a lazily-created shared offscreen canvas
  (SSR → 0), never Fabric's pairwise sum that mis-measures `الله` by +8.7%; exports a `TextFont`
  type + `cssFont()` shorthand. **`lib/shaper/`** (new): the ADR-001 boundary — `types.ts`
  (`interface TextShaper { id; measureWidth(text, font) }` — measurement is all the editor tier
  needs; outlines are the server's Phase-4 job, Rule 1), `native.ts` (`NativeShaper` delegating to
  `measureArabicText` — the single measurement home) and `index.ts` exposing `shaper: TextShaper =
  nativeShaper` (swapping in a `HarfbuzzShaper` is a one-line change here). **Edits:**
  `backend/scripts/seed.py` — `_upsert_font` gains a `file_sha256` param and the font loop supplies
  each shipped binary's sha256 from a `file_hashes` map (§5.8-6: a font's two-tier identity is its
  hash; regenerating a binary means re-recording it); `backend/tests/test_seed.py` — the stale
  `all(file_sha256 is None)` assertion flips to assert every font carries a 64-char lowercase-hex
  hash. **Design decisions:** woff2 Regular, full glyph coverage (a customer's Arabic string must
  print identically to the preview — subsetting would silently drop glyphs on both tiers); license
  satisfied via embedded name-table metadata rather than a bundled file; the shaped-fonts manifest
  is bundled-asset config, distinct from the DB-driven `DesignFont` rows (which the loader can also
  consume); **no frontend unit-test harness** (standing project convention, user-confirmed) — the
  isArabic parity is proven by compiling the real `arabic.ts` and running it over the backend string
  set, and `measureArabicText`/the four ADR spike strings are inherently the **T11 cross-browser
  gate** (they need a real canvas). **Deferred:** the Zustand store + Fabric canvas + inventory
  queries (T8); the rule-engine/colour/method UI + live quote (T9); the text tool + Arabic UI gating
  + save/resume/add-to-cart UI (T10); the cross-browser spike-string acceptance + `measureArabicText`
  visual-centre proof (T11, ADR-001 open item); the harfbuzz server shaper → glyph outlines
  (Phase 4). Verified: `make lint` green (ruff + `ruff format --check` [113 files] + eslint);
  `cd frontend && npx tsc --noEmit` clean; `make build` (`next build`) compiles every route + serves
  the woff2 as static `/fonts/*` assets; `make test` **269 green** (unchanged; `test_seed` now
  asserts 64-hex hashes); **isArabic parity** — the compiled `lib/arabic.ts` matches the backend
  `contains_arabic` on all 12 `test_arabic.py` strings (six Arabic/mixed → true, six
  Latin/digit/punct/empty → false); **font-hash parity** — `sha256sum frontend/public/fonts/*.woff2`
  equals the four seed constants; and a **live scratch proof** on a freshly `scratch-reset`
  `nibras_scratch` (seed reports 4 fonts) — the seeded `design_font` rows carry those exact hashes
  (`Amiri/Cairo/Tajawal` `supports_arabic=t`, `Roboto` `f`), each `file_path` under the media base.
  No configurator UI, no server shaper.
- **T6 (Phase 3) — Design save/resume API + add-configured-item-to-cart** (2026-08-22). The
  customer-facing save/resume/share surface over the T2 `Design` row + the T5 validator/pricing, and
  the wiring that lets a configured stole become a **cart line re-validated and re-priced
  server-side** — the §15 "saves the design, reloads the page, adds it to the cart" clause.
  **Backend-only — no configurator UI (T8–T10), no frontend cart rendering of design lines (T10),
  no font binaries (T7); the 258-test suite grows to 269 (+11).** deps: T5 (verified). Three new
  files + five edits, mirroring the Phase-2 cart/orders precedents (router thin + CSRF-guarded,
  service web-agnostic, domain errors → machine `{"code": …}`). **`schemas/design.py`** (new): the
  wire contract — `DesignCreateRequest` (`stole_base_id`/`method: PrintMethod`/`canvas_json:
  dict`/optional `thumbnail_data_url`), `DesignUpdateRequest` (bare `canvas_json` + optional
  thumbnail — autosave), `DesignOut` (`id`/`stole_base_id`/`method`/`canvas_json`/`thumbnail_url`
  [**URL only, never base64**, §13.3]/`share_token` [the resume/share credential]/timestamps).
  **`services/design.py`** (new; web-agnostic): `DesignOwner(user_id, session_id)` (guest-or-user,
  exactly like the cart, Q6); `create_design` **validates via the shared T5
  `design_validation.validate_design` before writing** (Rule 3) and mints a `secrets.token_urlsafe`
  `share_token`; `get_design` (owner-scoped — a design another owner holds returns the **same**
  `DesignNotFound` as a missing one, anti-enumeration), `get_design_by_token` (cross-session resume
  by the share credential), `update_design` (autosave — persists a possibly mid-edit draft, **not**
  re-validated; the Rule-3 gate is cart-add/checkout, §13.1). **`api/designs.py`** (new): `APIRouter
  (prefix="/designs", dependencies=[require_csrf])` (session on every method + CSRF on the writes,
  the cart guard stack); `POST` (201) + `PUT` are **saves, IP-rate-limited** via `core/ratelimit`
  under `ratelimit:design_save:{ip}` (§13.4, new `design_save_rate_limit_*` settings, default 30/60s
  → 429 `design.rate_limited`); `GET /shared/{share_token}` is declared **before** `GET /{design_id}`
  so "shared" isn't parsed as a UUID; **thumbnail handling** — `_store_thumbnail` decodes the `data:`
  URL, caps decoded bytes (2 MiB → 413 `design.thumbnail_too_large`), sniffs magic bytes via the T4
  `core/imagetype.sniff_image` (bad/undecodable → 415 `design.thumbnail_unsupported_type`, §13.6),
  `storage.save("designs/{uuid}.{ext}")` → the URL persisted (never base64, §13.3); maps
  `DesignValidationError`→422 (specific `design.*` code) and `DesignNotFound`→404 `design.not_found`;
  the `PUT` handler `db.refresh`es the row after commit so the server-computed `updated_at`
  (`onupdate`) doesn't lazy-load in the sync serializer (MissingGreenlet). **Edits:**
  `schemas/cart.py` — `AddItemRequest` now takes `variant_id | design_id` with an **exactly-one
  validator** (XOR); `CartItemOut` gains `item_type` + optional design fields (`design_id`/
  `stole_base_id`/`method`/`thumbnail_url`) and makes the variant fields optional (variant lines
  still populate them — the Phase-2 Zod mirror is unbroken). `services/cart.py` — eager-loads
  `items→design→stole_base`; `add_design_item` (owner-checked → `DesignUnavailable`, merges a repeat
  add like variants; the design is **not** re-validated here — `price_cart`'s quote path is the
  single Rule-3 gate); `_quote_request` now emits a `QuoteDesignLineRequest` per design line;
  `price_cart` **zips a stable-sorted item list with the priced breakdown by position** (design lines
  can't be keyed by `variant_id`) and builds a `design`-typed `CartItemOut` (locale-resolved stole
  name). `api/cart.py` — `add_item` routes to `add_design_item` when `design_id` is set; `_respond`
  gains `except DesignUnavailable → 404 cart.design_unavailable` and **`except
  DesignValidationError → 422 {code}`** (Rule 3 at the cart boundary). `core/config.py` +
  `.env.example` — the two `design_save_rate_limit_*` keys. `main.py` — wires the `designs` router.
  **Design decisions:** create validates but autosave does not (a draft may be legitimately
  mid-edit; the authoritative gate is cart-add/checkout per §13.1); thumbnails accepted as a `data:`
  URL and decoded+stored (never persisted/returned as base64, §13.3); design saves rate-limited by
  client IP (matching the quote/lookup limiters); the cart re-validates every design line on **every**
  cart response through the existing T5 quote path, so a design that was valid at save can still be
  rejected at add-time if DB state changed since. **Tests:** `tests/test_designs.py` (new, 11
  `@pytest.mark.db` — create→GET returns the same `canvas_json` + a `share_token`; a different
  session gets 404 on GET-by-id; resume by `share_token` crosses sessions; PUT autosaves; create of
  a dark-stole+sublimation design → 422 `design.method_not_allowed`; a **directly-inserted**
  dark+sublimation design added to cart → 422 (Rule 3 at the cart boundary, independent of save-time
  validation); a valid design → a `design` cart line whose `unit_price` is the server formula
  (base + method_surcharge); an unowned design → 404 `cart.design_unavailable`; save spam → 429; a
  PNG thumbnail stored as an `http…` URL not base64; a bad-magic thumbnail → 415). **Deferred:**
  font binaries + the shared frontend Arabic utils + `TextShaper` (T7); the Zustand store + Fabric
  canvas + inventory queries (T8); the rule-engine UI + live quote (T9); the text tool + Arabic
  gating + save/resume/add-to-cart **UI** incl. the 30 s autosave timer + `navigator.sendBeacon`
  (T10, §5.3 — this task ships only the PUT mechanism); the self-service share-link **form** (Phase 6,
  §7 — the token + resume-by-token exist now); signed/expiring thumbnail URLs + a media-serving
  route (Phase-7 hardening, §13.5). Verified: `make lint` green (ruff + `ruff format --check` [113
  files] + eslint); `make test` **269 green** (+11; existing 258 unchanged); **live scratch
  walkthrough** on a freshly `scratch-reset` `nibras_scratch` (mutations via a scratch-DB-bound API,
  never `dev-api`/`nibras_dev`, CONVENTIONS §3) — a guest creates a valid `White`+`sublimation`
  design (`share_token` minted, thumbnail null), `GET /designs/{id}` returns the same Arabic
  `canvas_json`, `PUT` autosaves a new canvas (GET reflects it), a **second** guest session resumes
  it by `share_token` (**200**) but gets **404** on GET-by-id; adding it to the cart yields a
  `design` line unit **130000** (`base 120000` + `method_surcharge 10000`, from `Setting` rows —
  Rule 2), subtotal **260000** at qty 2; `Black` (vinyl-only) + `sublimation` → **422**
  `design.method_not_allowed` at save; **the cart-boundary proof** — a design valid on `Royal Blue`
  at save is added to cart **after** an admin `DELETE /admin/configurator/stoles/3` and is rejected
  **422** `design.stole_inactive` (Rule 3 re-validates current DB state, §13.1); a PNG `data:` URL →
  a stored `http://…/media/designs/…png` URL (not base64), a non-image payload → **415**
  `design.thumbnail_unsupported_type`, and the **31st** save in the window → **429**
  `design.rate_limited`. No configurator UI, no font binaries, no design-line cart rendering.
- **T5 (Phase 3) — Design validator + configured-stole pricing + design quote path** (2026-08-22).
  The **Rule-3 server authority** (never trust the design payload) + the **§4 configured-stole
  pricing** — the two backend concerns the storefront (T8–T10) needs before it can quote a live
  design. **Backend-only — no cart/save/thumbnail (T6), no configurator UI (T8–T10), no ClipArt
  (Phase 5); the 225-test suite grows to 258 (+33).** deps: T1 (inventory) + T2 (`Design` columns),
  both verified. Per the resolved **Q3/Q4/Q5**: Phase-3 pricing = `base + method_surcharge +
  press_pass_cost` (rates are `Setting` rows), bounds are a **conservative server estimate**
  (harfbuzz-exact bounds + the proof-approval reconciliation land Phase 4), and
  `printed_area_cost`/`font_licensing`/`rush`/`personalization` are deferred. Two new modules + three
  extended files + one router edit. **`core/arabic.py`** (new): the **one shared Arabic-detection
  utility** (§5.8 item 7) — `contains_arabic(text)` over the Arabic Unicode blocks (0600–06FF /
  0750–077F / 08A0–08FF / FB50–FDFF / FE70–FEFF), built from explicit code-point ranges; its frontend
  twin is T7 and the detection tests are shared. **`services/design_validation.py`** (new;
  web-agnostic): `validate_design(db, *, stole_base_id, method, canvas_json) -> ValidatedDesign`,
  raising `DesignValidationError(code)` on the **first** failure (each a specific `design.*` machine
  key, never a silent correction) in order — stole exists (`design.stole_not_found`) + active
  (`design.stole_inactive`); `method.value ∈ stole.allowed_methods` (`design.method_not_allowed`);
  every text object's `fontFamily` ∈ active `DesignFont` (`design.font_not_found`); **print-area
  bounds** recomputed from `canvas_json` — **never client-trusted widths** (§13.1) — via a
  conservative extent estimate (`len × fontSize × 0.7`, ×1.3 Arabic margin; `lineCount × fontSize ×
  1.4` height; scaled) and the **exact rotated-rectangle AABB** about Fabric's top-left origin, inside
  `[0,print_area_width_mm]×[0,print_area_height_mm]` (`design.object_out_of_bounds`); the **§5.8
  structural rejections** for text objects whose content `contains_arabic` — non-empty `styles`
  (`design.arabic_per_char_styles`), `charSpacing≠0` (`design.arabic_char_spacing`), `textAlign
  ==justify` (`design.arabic_justify`), a `path` (`design.arabic_curved`); and **vinyl colours (vinyl
  method only)** — distinct object `fill` hexes matched case-insensitively to active `VinylColor.hex`:
  missing (`design.vinyl_color_not_found`), `stock_length_mm<=0` (`design.vinyl_color_out_of_stock`),
  distinct count > `configurator.max_vinyl_colors` Setting (default 4, Q8 — `design.too_many_colors`).
  Returns `ValidatedDesign(stole_base_id, base_price, method, press_pass_prices)` — exactly the pricing
  inputs; reads Fabric camelCase keys tolerantly; renders nothing (Rule 1). **`schemas/pricing.py`**
  (extended): `QuoteDesignLineRequest` (`item_type "design"`, `quantity`, `stole_base_id`, `method:
  PrintMethod`, `canvas_json: dict` — mirrors the `Design` columns); `QuoteRequest.lines` becomes a
  **smart union** `QuoteLineRequest | QuoteDesignLineRequest` (**not** discriminated — existing quote
  bodies omit `item_type`; the shapes have disjoint required fields `variant_id` vs
  `stole_base_id`+`canvas_json`, so Pydantic routes unambiguously, keeping Phase-2 clients + `cart.py`
  unbroken); `QuoteLineOut` gains `item_type`/`stole_base_id`/`method` and makes
  `variant_id`/`product_id` optional (standard lines still populate them — wire unchanged).
  **`services/pricing.py`** (extended): Setting readers `_method_surcharge`/`_setup_fee` (0 when the
  row is absent, Rule 4) over the seeded `pricing.method_surcharge.{sublimation,vinyl}` +
  `pricing.setup_fee`; component codes `COMPONENT_METHOD_SURCHARGE`/`COMPONENT_PRESS_PASS`;
  `_price_design_line` **validates then prices** `unit = base + method_surcharge +
  sum(press_pass_prices)` with per-unit components (base + method_surcharge + aggregate press-pass) and
  `line_total = unit × qty + setup_fee` (a one-off per configured line — Phase-3 single-design flow;
  true per-order handling deferred); `quote()` routes `QuoteDesignLineRequest` lines here, the variant
  path untouched (the existing 32 standard cases stay green). **`api/pricing.py`** (extended):
  `except DesignValidationError → 422 {"code": exc.code}` so an invalid design surfaces its specific
  key (client localizes). **Design decisions:** validation returns the pricing snapshot (one DB pass
  feeds both Rule 3 and Rule 2); press_pass_cost sums each **distinct** colour's `price_per_press` so
  adding a colour raises the quote (§15); bounds recomputed, never client-trusted (§13.1/Q3); the
  Arabic four are gated on `contains_arabic` per §13.1's explicit wording. **Tests:** `test_arabic.py`
  (12 — Arabic/mixed/presentation-forms True; Latin/digits/punct/empty False), `test_design_validation.py`
  (15 `@pytest.mark.db` — each rejection asserts its specific code incl. the parametrized §5.8 four,
  plus Latin-text-may-carry-charSpacing and two happy paths returning the `ValidatedDesign` snapshot),
  and `test_pricing.py` (+6 — a design line prices base+method+press, **N colours → N press passes**
  and adding one raises the quote, the breakdown sums to grand_total, a non-zero `setup_fee` adds once,
  and the endpoint returns a `design` line / a 422 `design.object_out_of_bounds`). **Deferred:** design
  save/resume/share API + add-configured-item-to-cart re-validation (T6); font binaries (T7); the
  configurator UI (T8–T10); `printed_area_cost` + harfbuzz-exact bounds (Phase 4);
  `font_licensing`/`rush`/`personalization` (Phase 4/6). Verified: `make lint` green (ruff + `ruff
  format --check` [109 files] + eslint); `make test` **258 green** (+33; existing 225 unchanged);
  **live scratch design-quote walkthrough** on a freshly `scratch-reset` `nibras_scratch` (the quote
  endpoint is read-only) driving `POST /pricing/quote` with `design` lines — dark `Black` (`["vinyl"]`)
  + `sublimation` → **422** `design.method_not_allowed`; `White` + `vinyl` + one in-stock colour →
  **200** unit **130000** (`base 120000` + `method_surcharge 5000` + `press_pass 5000`); a 2nd distinct
  in-stock colour (`Gold`, press 7000) → unit **137000**, aggregate press **12000** (the §15
  "price updates as colours are added" proof); the out-of-stock `Silver` → **422**
  `design.vinyl_color_out_of_stock`; an object at `left 240` past the 250 mm platen → **422**
  `design.object_out_of_bounds`; an Arabic textbox with `charSpacing 50` → **422**
  `design.arabic_char_spacing`. (The >cap `too_many_colors` path needs a 5th in-stock colour — seed has
  4 — so it is proven by the unit suite, not the seed walkthrough.) No cart/save, no UI.
- **T4 (Phase 3) — Admin configurator-inventory CRUD** (2026-08-22). The admin write surface over
  the T1 configurator inventory — the missing half of T3's read layer: stoles, vinyl colours and
  fonts could previously only change via the seed script or hand-edited DB rows. These rows **are**
  the §5.1 rule-engine data (Rule 4), so this is what lets an admin add a stole colour and have it
  reach the storefront with **no code deploy** (§15) — *but only in the narrow reading: this offers an
  **existing** fabric colour in an **existing** cut. A genuinely new stole style or stole colour has
  no write surface at all, not even an API, and still needs a seed edit or hand SQL; §11's admin
  **screen** over these routers is likewise unbuilt. Both deferred to Phase 7 — see "Known gaps /
  deferred", which is launch-blocking.*
  **Backend-only — no admin UI (not in T4's file
  list; Verify is pytest-only), no validator/pricing (T5), no `ClipArt`/templates (Phase 5); the
  215-test suite grows to 225.** deps: T1 (verified). Mirrors the Phase-1 catalogue admin CRUD
  (`api/admin/products` + `services/admin_catalogue` + `schemas/admin_catalogue`) exactly: router
  thin, service web-agnostic, domain errors → machine `{"code": …}`. Four new files + one wire.
  **`core/fonttype.py`** (new): the font twin of `core/imagetype` — `sniff_font(data)` recognises the
  sfnt/WOFF magic bytes (`\x00\x01\x00\x00`/`true`/`ttcf` → ttf; `OTTO` → otf; `wOFF` → woff; `wOF2`
  → woff2), returning `(content_type, extension)` or `None`; the one place §13.6 is enforced for font
  uploads. **`schemas/admin_configurator.py`** (new): the **bilingual passthrough** admin contract
  (both `*_ar`/`*_en`, `is_active`, raw stock — *not* the locale-resolved public schema) —
  `StoleCreate`/`StoleUpdate`(all-optional)/`StoleOut` (`allowed_methods: list[PrintMethod]` — the
  structural enum validates the strings, Rule 4; a shared `_Hex` `#RRGGBB(AA)` pattern; money `ge=0`
  integer dirham, Rule 2), `VinylColorCreate/Update/Out` (`finish: VinylFinish`), and for fonts a
  metadata-only `FontUpdate` + `FontOut` (exposes `file_path` + `file_sha256`); **font create has no
  request schema** — its fields arrive as multipart `Form` parts (same note as the products image
  upload). Reuses `PrintMethod`/`VinylFinish` from `models/configurator`. **`services/admin_
  configurator.py`** (new): `list/get/create/update/deactivate` for each of stole/vinyl/font;
  **soft-delete only** (`is_active=False`, never hard-delete — the catalogue precedent, and required
  because T2 made `Design.stole_base_id` RESTRICT); `_stole_fields` coerces `allowed_methods` to plain
  strings for the JSONB column; font `family_name` uniqueness guarded **two ways** (explicit pre-check
  → `FontFamilyTaken`, backed by an `IntegrityError` catch on the unique index, race-safe, exactly like
  `SlugTaken`/`SkuTaken`); domain errors `AdminConfiguratorError`/`StoleNotFound`/`VinylColorNotFound`/
  `FontNotFound`/`FontFamilyTaken`; no pricing math (Rule 2). **`api/admin/configurator.py`** (new):
  `APIRouter(prefix="/admin/configurator", dependencies=[require_role(admin), require_csrf])` (same
  guard stack as `api/admin/products`), error map → `admin.stole_not_found`/`admin.vinyl_color_not_
  found`/`admin.font_not_found` 404 + `admin.font_family_taken` 409; `GET/POST /stoles`,
  `GET/PATCH/DELETE /stoles/{id}` (+ the vinyl-colors mirror), `GET /fonts` + `GET/PATCH/DELETE
  /fonts/{id}`, and **`POST /fonts`** (multipart) — reads a capped body (`_MAX_FONT_BYTES` 10 MiB →
  413 `admin.font_too_large`), `sniff_font` → 415 `admin.unsupported_font_type` (no storage touched),
  `file_sha256 = sha256(data)`, `storage.save("fonts/{uuid}.{ext}")` → the URL persisted as `file_path`
  (never base64, §13.3), and on a late `FontFamilyTaken` deletes the just-saved object before re-raising
  (orphan cleanup, exactly like the image handler). Wired in `main.py` next to `admin_orders`.
  **Design decisions:** font update is **metadata-only** — the binary + its `file_sha256`/`file_path`
  are fixed at create (a replacement binary is effectively a new font: family + hash identity); no
  Verify step needs re-upload. Deactivate never hard-deletes (soft-delete + `is_active`, like the
  catalogue). `allowed_methods`/`finish` are structural enums (Q10) while the *data* they gate (which
  colours/methods exist) stays DB rows (Rule 4). **Tests:** `tests/test_admin_configurator.py` (new, 10
  cases — RBAC + CSRF (unauth 401 / customer 403 / missing-CSRF 403); stole create → **appears in the
  public `GET /configurator/stoles`** and deactivate → **disappears from it** (the §11/§15 proof) +
  unknown-id 404; vinyl create → public list + patch stock to 0 (still active) + deactivate removes it;
  font multipart upload with a WOFF2 magic header → 201 with an `http…` URL (not `data:`), a 64-char
  `file_sha256`, bytes on disk under `tmp_path`, and presence in the public font list; a bad-magic
  upload → 415 + storage untouched; a duplicate `family_name` → 409 with only the first object left).
  **Deferred:** the design validator + configured-stole pricing consuming the T3 `Setting` rates (T5);
  design save/resume/share + add-configured-to-cart (T6); font binaries + `file_sha256` in the seed
  (T7); the admin configurator **UI** (later); `ClipArt`/template CRUD (Phase 5). Verified: `make lint`
  green (ruff + `ruff format --check` [105 files] + eslint); `make test` **225 green** (+10; existing
  215 unchanged); **live scratch walkthrough** on a freshly `scratch-reset` `nibras_scratch` driving
  the real endpoints as admin (`admin@nibras.ly`) — `POST /admin/configurator/stoles {Emerald}` → 201,
  `GET /configurator/stoles?locale=en` → `[…,'Emerald']` (**no code change**, §15), `DELETE` → Emerald
  **gone** from the public list; `POST /admin/configurator/vinyl-colors {Teal}` → 201 + public list,
  `PATCH stock_length_mm:0` → still active; **font upload** (multipart WOFF2) → 201 with a
  `http://…/media/fonts/…woff2` URL + a 64-hex `file_sha256`, appears in `GET /configurator/fonts?
  supports_arabic=true`; a **non-font payload** → 415, a **duplicate family** → 409
  `admin.font_family_taken`; create **without** `X-CSRF-Token` → 403, as a **guest** → 401. No admin
  UI, no validator/pricing.
- **T3 (Phase 3) — Configurator inventory public read API + seed data** (2026-08-22). The read +
  seed layer that makes the T1 configurator inventory browsable and drives the §5.1 rule engine:
  **pure DB reads + seed rows only — no admin CRUD (T4), no validator/pricing (T5), no design/cart
  (T6), no `ClipArt` (Q11 → Phase 5); the 208-test suite grows to 215.** deps: T1 (verified). Three
  new backend modules + one router wire + a seed extension + two test files, all mirroring the
  Phase-1 catalogue read layer. **`schemas/configurator.py`** (new): the locale-resolved public
  contract — `StoleOut` (`id`/`name`/`hex`/`fabric_type`/**`allowed_methods: list[str]`** [the §5.1
  rule input, passed straight from JSONB]/`print_area_width_mm`/`print_area_height_mm`/`base_price`
  [int dirham passthrough, Rule 2]), `VinylColorOut` (…/`finish: str`/`price_per_press` [int
  dirham]/**`stock_length_mm: int`** [passed straight from the model — the same minor-unit-on-the-wire
  convention as money/dirham: the client derives metres for display, exactly as `formatMoney`
  divides dirham; keeps the whole stack integer-typed and float-free, and §5.1 only needs `> 0` to
  grey a swatch]), `FontOut` (`id`/`family_name`/`supports_arabic`/`google_font_name`/
  `file_path`), and the list wrappers `StoleListOut`/`VinylColorListOut` (each `+ currency: CurrencyOut
  + locale`). Reuses `Locale` from `schemas.catalogue` and `CurrencyOut` from `schemas.pricing`.
  **`services/configurator.py`** (new; web-agnostic): a local `_pick` (same bilingual fallback as
  `services/catalogue`, §12); `list_stoles`/`list_vinyl_colors` (active rows only via
  `is_active.is_(True)`, ordered by `id`, currency via the reused **`services.pricing.resolve_currency`**
  — Rule 4, not recomputed) and `list_fonts(*, supports_arabic: bool | None)` (active `DesignFont`s
  ordered by `family_name`, optional `supports_arabic` filter — the §5.7 gate). **`api/configurator.py`**
  (new): a **public unauthenticated** `APIRouter(prefix="/configurator")` (side-effect-free browse
  data, no session/CSRF, like `api/catalogue`) — `GET /stoles` + `GET /vinyl-colors` (`locale` Query,
  `ar` default) and `GET /fonts` (`supports_arabic: bool | None` Query); wired in `main.py`.
  **`scripts/seed.py`** (extended): **≥3 stoles incl. the dark `Black` whose `allowed_methods` is
  `["vinyl"]`** (excludes sublimation — the §15/§5.1 acceptance scenario) + White/Royal Blue/Maroon
  (`["sublimation","vinyl"]`), print area 250×1600 mm; five vinyl colours **incl. `Silver`
  out-of-stock** (`stock_length_mm=0` → greyed swatch); four fonts — Cairo/Amiri/Tajawal
  (`supports_arabic=True`) + Roboto (Latin), `file_sha256=None` until T7 ships the binaries; and the
  Rule-4 `Setting` rows — **`configurator.max_vinyl_colors` (Q8)**, the **bilingual per-method
  `configurator.method_disabled_reason.{sublimation,vinyl}.{ar,en}` (Q9)**, and the **Phase-3 pricing
  rates `pricing.method_surcharge.{sublimation,vinyl}` + `pricing.setup_fee` (Q4)** [dirham via
  `_dirham`, consumed later by T5]. New idempotent upserts (`_upsert_stole`/`_upsert_vinyl` by
  `name_en`, `_upsert_font` by the DB-unique `family_name`) + `_seed_configurator`; `SeedSummary`
  gains `stoles`/`vinyl_colors`/`fonts` (reported in the completion log). **Tests:**
  `tests/test_configurator_api.py` (new, 6 cases — dark stole `allowed_methods` excludes sublimation
  + inactive excluded; vinyl `stock_length_m` distinguishes 0.0 from >0; fonts filter by
  `?supports_arabic=`; `ar`→`en` name fallback; `ar` default locale; a directly-inserted stole row
  appears with no code change — the §15 proof; vinyl `stock_length_mm` is integer 0 vs 12000) and
  `tests/test_seed.py` (+1 case: the dark stole,
  ≥1 out-of-stock vinyl, an Arabic + a Latin font, the eight new `Setting` keys; configurator models
  added to the idempotency guard). **Design decisions:** `stock_length_mm` transmitted as the raw
  integer minor unit (the money/dirham precedent — client derives metres for display), keeping the
  stack float-free rather than exposing a `float` metres field; only active rows exposed (soft-delete
  via `is_active`, like the catalogue); money passes straight through (Rule 2 — no configured-stole
  pricing here, that's T5); every rule value is a DB/`Setting` row (Rule 4). **Deferred:** admin
  CRUD for the inventory (T4); the design validator + configured-stole pricing consuming these
  `Setting` rates (T5); design save/resume/share + add-configured-to-cart (T6); font binaries +
  `file_sha256` (T7); `ClipArt` (Phase 5). Verified: `make lint` green (ruff + `ruff format --check`
  [100 files] + eslint); `make test` **215 green** (+7); **live scratch walkthrough** on a freshly
  `scratch-reset` `nibras_scratch` (seed reports 4 stoles / 5 vinyl / 4 fonts / 20 settings) driving
  the real endpoints against **`dev-api-scratch`** — `GET /configurator/stoles?locale=en` → the dark
  `Black` has `allowed_methods:["vinyl"]` (no sublimation), `base_price 120000`, `currency LYD/1000`;
  `?locale=ar` → `['أسود','أبيض','أزرق ملكي','عنابي']`; `GET /vinyl-colors` → `Silver` at
  `stock_length_mm 0`, others >0 (25000/30000/12000/8000); `GET /fonts?supports_arabic=true` → `[Amiri,Cairo,Tajawal]`,
  `=false` → `[Roboto]`; and the **§15 data-driven proof** — a raw `INSERT` of an `Emerald` stole row
  appears in the API response with **no code change or redeploy**. No admin CRUD, no pricing.
- **T2 (Phase 3) — Design model + migration + cart-item FK** (2026-08-20). The customer-facing
  configurator record over T1's inventory: `Design` is a **first-class row, not a blob in a cart
  item** (SPEC §3), which is what enables save/resume, shareable links and reorder; this task also
  wires the `cart_item.design_id → design.id` FK that Phase-2 T1 deliberately left as a bare nullable
  column. **Models + migration + DB-free metadata tests only — no API, no seed, no service/schema
  code (those are T3/T5/T6); the suite grows 205 → 208.** deps: T1 (verified complete). One new model
  module + one migration + three edits. **`backend/app/models/design.py`** (new): `Design`
  (`UUIDPKMixin` + `TimestampMixin` — **customer-facing UUID PK**, like `Cart`/`Order`, unlike T1's
  integer inventory PKs) — `user_id` (nullable FK `user.id` **SET NULL**, indexed — a deleted account
  doesn't erase the design, matching `Order.user_id`), **`session_id`** (`String(255)`, indexed —
  guest ownership **exactly like `Cart.session_id`**, Q6), `stole_base_id` (FK `stole_base.id`
  **RESTRICT**, not null, indexed — stoles are soft-deleted via `is_active` [T4 never hard-deletes],
  so a design always resolves its stole), **`method`** (the `PrintMethod` enum reused from
  `models/configurator.py`, rendered **non-native** `Enum(native_enum=False, create_constraint=True,
  name="print_method", length=32)` — VARCHAR + CHECK like `order_status`/`vinyl_finish`, clean
  downgrade, no orphan PG type; the data-driven gate stays the stole's `allowed_methods`, Rule 4/Q10),
  **`canvas_json`** (`JSONB`, not null — the `canvas.toJSON()` **re-editing record, never a print
  file**, Rule 1; nothing in Phase 3 renders an artefact from it — Phase 4, §6), `thumbnail_url`
  (`String(1024)`, nullable — a **stored URL, never base64**, §13.3, like `DesignFont.file_path`),
  `share_token` (`String(64)`, **unique**, indexed, not null — the resume/share credential generated
  app-side in T6), plus `stole_base`/`user` read-side relationships. **`Design` is imported by
  `cart.py`** (no cycle: `design.py` imports only `configurator`/`user`, never `cart`). **Migration
  `c9e2d3f4a5b6`** (down_revision `b8d1f2a3c4e5`), hand-written additive in the house style: creates
  `design` (inline `ForeignKeyConstraint`s `user_id→user.id` SET NULL + `stole_base_id→stole_base.id`
  RESTRICT, the `print_method` CHECK enum inline, `canvas_json` as `postgresql.JSONB`), four indexes
  (`user_id`/`session_id`/`stole_base_id`, unique `share_token`), then **adds the FK + index on the
  pre-existing `cart_item.design_id`** (`fk_cart_item_design_id_design`, **CASCADE** — a hard-deleted
  design removes the line, never leaving both XOR sides null, mirroring `product_variant_id`);
  `downgrade` drops the cart_item FK/index then the `design` indexes + table in reverse (the
  non-native enum drops with its column). **Edits:** `models/cart.py` gives `design_id` its
  `ForeignKey("design.id", ondelete="CASCADE")` + index + a `design` relationship (docstring updated —
  the design FK is now live; `personalization_set_id` stays dormant → Phase 6); `models/__init__.py`
  registers `Design` (alphabetical `__all__`); `tests/test_models.py` adds `PHASE_3_T2_TABLES`
  (`{"design"}`, OR'd into the exact-table-set guard), `Design` into the UUID-PK assertion, and three
  new assertions (`cart_item.design_id` now carries an FK to `design`; `Design.method` constrained
  non-native over `PrintMethod`; `Design.stole_base_id` FK to `stole_base` + `share_token` unique +
  `session_id` present). **Design decisions:** UUID PK (customer-facing, save/resume/share/reorder);
  guest ownership via `session_id` like the guest cart (Q6); `stole_base_id` **RESTRICT** (stoles are
  never hard-deleted) vs `cart_item.design_id` **CASCADE** (designs can be); `method` a structural
  enum (Q10) while `allowed_methods` is the Rule-4 gate; `canvas_json` stored but **never rendered**
  (Rule 1). **Deferred:** the public inventory read API + seed incl. the dark stole (T3); admin CRUD
  (T4); the design validator + configured-stole pricing (T5); design save/resume/share API +
  add-configured-item-to-cart (T6) — this task creates no `POST /designs`, no `share_token`
  generation, no thumbnail; the `PersonalizationSet` FK on `cart_item` stays dormant (Phase 6, §7).
  Verified: `make lint` green (ruff + `ruff format --check` [96 files] + eslint); `make test` **208
  green** (+3 model assertions; existing 205 unchanged); **migration round-trip on `nibras_dev`** (DDL
  only, no HTTP mutation) — `alembic upgrade head` creates `design` (`to_regclass` non-null) + the
  `cart_item` FK while the `ck_cart_item_variant_xor_design` CHECK survives; `downgrade -1` drops
  **exactly** the design table + its FK (`to_regclass('design')` → null, FK → null) leaving
  `stole_base` and the XOR check intact; `upgrade head` re-adds them (head `c9e2d3f4a5b6`): additive +
  clean-downgrade confirmed. No API, no seed.
- **T1 (Phase 3) — Configurator inventory models + migration** (2026-08-20). The first Phase-3 task:
  the SPEC §3 configurator-inventory rows that drive the §5.1 rule engine, before any API/seed/
  validator/UI. **Models + migration only — no API, no seed, no `Design` table (T2), no `ClipArt`
  (Q11 → Phase 5); the 200-test suite grows by 5 model-metadata assertions to 205.** deps: only the
  Phase-2 head migration `a7b8c9d0e1f2` (verified complete). One new model module + one migration +
  two edits. **`backend/app/models/configurator.py`** (new): three integer-PK lookup tables
  (`IntPKMixin`, like catalogue/commerce — the customer-facing UUID `Design` row is T2) —
  **`StoleBase`** (`name_ar`/`name_en`, `hex` [`String(9)`], `fabric_type`, **`allowed_methods`**
  [`JSONB` list, default=list — the §5.1 rule-engine input `availableMethods = stoleBase.allowed_
  methods`, following the `ShippingZone.regions` precedent], `print_area_width_mm`/`print_area_
  height_mm` [`Integer` — physical mm, §5.4], `base_price` [`BigInteger` dirham, §2], `stock_qty`,
  `is_active`), **`VinylColor`** (`name_ar`/`name_en`, `hex`, `finish` [non-native enum
  `vinyl_finish`: standard/metallic/glitter/flock], `price_per_press` [dirham], **`stock_length_mm`**
  [`Integer` — see Deviations], `is_active`), **`DesignFont`** (`family_name` [unique — a font family
  is an identifier, **no** bilingual pair], `supports_arabic` [the §5.7 filter], `file_path`,
  `google_font_name` [nullable], **`file_sha256`** [nullable — the §5.8-item-6 / ADR-001 two-tier
  binary-identity hash; populated when T4/T7 ship the binaries], `is_active`). Two structural enums:
  **`PrintMethod`** (`sublimation`/`vinyl` — Q10: the two spec'd methods behave differently in code,
  so an enum; the data-driven gate is a stole's `allowed_methods`, so a new *colour* is a row and a
  new *method* is a future structural addition) — documents the valid `allowed_methods` values but the
  JSONB column stores plain strings validated by the T5 service (Rule 4), **not** a DB enum — and
  **`VinylFinish`**. All enums non-native (VARCHAR + CHECK, `native_enum=False`/`create_constraint`),
  matching `ProductType`/`DiscountType` so downgrade leaves no orphan PG type. **The module only
  *stores* values — every rule (method ∈ allowed_methods, colour in stock, distinct-colour cap) and
  all pricing is the T5 validator/PricingService's job (Rule 3/Rule 2/§4).** **Migration
  `b8d1f2a3c4e5`** (down_revision `a7b8c9d0e1f2`), hand-written additive in the house style
  (matching `c4d1e2f3a5b6`): creates `stole_base`/`vinyl_color`/`design_font` (no FKs among them —
  order-free), the `vinyl_finish` CHECK enum inline, `allowed_methods` as `postgresql.JSONB`, a
  unique index on `design_font.family_name`; `downgrade` drops the three in reverse. **Edits:**
  `models/__init__.py` registers the five new names (alphabetical `__all__`); `tests/test_models.py`
  adds `PHASE_3_T1_TABLES` (OR'd into the exact-table-set guard so no placeholder tables slip in) +
  the two money columns (`StoleBase.base_price`, `VinylColor.price_per_press`) + five new assertions
  (int PKs; `VinylFinish` constrained non-native; bilingual pairs on stole/vinyl and **absent** on
  font; font hash + arabic flag + unique family; print-area columns `Integer` + `allowed_methods`
  JSONB). **Design decisions:** integer PKs (inventory lookup tables, not customer-facing);
  `allowed_methods` as JSONB (data-driven gate, not a DB enum — Rule 4); `file_sha256` nullable now
  (binaries arrive T4/T7); no bilingual pair on `DesignFont` (family name is not translated content).
  **Deferred:** the `Design` table + `cart_item.design_id` FK (T2); public inventory read API + seed
  data incl. the dark stole (T3); admin CRUD (T4); `ClipArt` model/CRUD (Q11 → Phase 5). Verified:
  `make lint` green (ruff + `ruff format --check` [95 files] + eslint); `make test` **205 green**
  (+5 model assertions; existing 200 unchanged); **migration round-trip on `nibras_dev`** (DDL only,
  no HTTP mutation) — `alembic upgrade head` creates all three (`to_regclass` non-null), `downgrade
  -1` drops **exactly** those three (`to_regclass` → null), `upgrade head` re-adds them: additive +
  clean-downgrade confirmed. No API, no seed, no `Design`/`ClipArt` tables.
- **T15 (Phase 2) — Phase-2 verification + docs + BUILD_STATE** (2026-08-20). The Phase-2 closing
  task (deps: all of T1–T14; SPEC §15 Phase-2 acceptance + §16). **No feature code — no new
  endpoints, models, migrations, or messages.** Two doc edits + this BUILD_STATE update, gated on a
  full green suite and a live end-to-end acceptance walkthrough. **Config audit (nothing to
  finalise):** `backend/.env.example` is already in lock-step with `core/config.py` — every Phase-2
  key is present and documented (`PRICING_CACHE_TTL_SECONDS`, `QUOTE_RATE_LIMIT_*`,
  `ORDER_LOOKUP_RATE_LIMIT_*`, `CURRENCY_MINOR_UNIT_SCALE`); the notification/payment **stubs added
  no config keys** (they log only, no network), so there was no drift to close. `Makefile` already
  carries every target the acceptance needs (`dev-api-scratch`, `scratch-reset`, `test`, `lint`,
  `build`). **`docs/CONVENTIONS.md` — the two conventions that genuinely emerged in Phase 2:**
  (1) **§2 Money** — the pricing engine rounds each *fractional* step (percent-coupon discount + tax
  on the discounted subtotal) to a whole minor unit with banker's rounding via `_round_half_even`
  (`backend/app/services/pricing.py`); reuse that helper, never `round()`/float; per-step rounding
  keeps the itemised `subtotal`/`discount`/`tax`/`shipping` each a standalone displayable integer
  that still sums to `grand_total` (the documented, reasoned nuance of §4's "round once" — cross-ref
  "Deviations from spec", ≤ 1 dirham divergence). (2) **§3 Backend** — backend-owned bilingual
  **notification templates** live in `backend/app/services/notifications/templates/` (`ar.json`/
  `en.json`, keyed by template name, Arabic-primary + fallback to `DEFAULT_LOCALE`), the server-side
  mirror of the "strings in message files, no literals" rule, **separate from next-intl** (different
  runtime); a new lifecycle notification adds a template key, never a Python literal (Q4). **Verified
  — full green suite:** `make lint` green (ruff + `ruff format --check` [94 files] + eslint);
  `make test` **200 passed** (incl. `tests/test_pricing.py` **32 cases** covering the §14
  non-negotiable pricing engine + tier boundaries); `make build` compiles every Phase-2 route
  (`/[locale]/cart`, `/checkout`, `/orders/track`, `/admin/orders`, `/admin/orders/[orderNumber]`).
  **Live §15 Phase-2 acceptance** on a freshly `scratch-reset` `nibras_scratch` (the 6-migration
  chain applies; seed reports 5 cat / 4 prod / 4 variants / 12 settings / 2 zones / 5 rates / 1
  coupon), driving the exact HTTP the storefront issues against **`dev-api-scratch`** (mutations
  never touch `nibras_dev`, CONVENTIONS §3): guest `POST /auth/guest` → session + csrf; add the
  **standard** `classic-graduation-stole` variant 1 (Navy) **×10** → the **tier boundary fires**
  (1–9 → 75 000, **10–49 → 68 000**), unit **68 000** / line + subtotal **680 000**, component
  `pricing.component.base`, currency LYD/1000; `POST /shipping/options {Tripoli}` → zone `tripoli`,
  pickup 0 / flat 15 000 (rate 2) / free-above-500 000, COD surcharge 3 000 / cap 2 000 000;
  **tamper (Rule 2):** `POST /checkout {expected_grand_total: 1}` → **409**
  `{"detail":{"code":"checkout.price_changed","grand_total":695000,"breakdown":{680000/0/0/…}}}` —
  the server's recomputed figures, **and no order is written** (the subsequent real order is the
  *first* number, `NB-2026-0001`); the correct `expected_grand_total: 695000` (680 000 + 15 000) →
  **201 `NB-2026-0001`**, `awaiting_payment` / `awaiting_verification`, grand + amount_due 695 000;
  **track by number + phone (§13.8):** `POST /orders/lookup {NB-2026-0001, 0910000000}` → **200**
  with the frozen totals (680 000 / 0 / 0 / 15 000 / 695 000), the itemised `Classic Graduation
  Stole ×10` line (line 680 000), and the `draft→awaiting_payment` timeline — the response **omits
  top-level `customer_phone`/`customer_email`** (§13.7) and carries **no `design_json`/base64**
  (§13.3); a **wrong phone** → **404** `{"detail":{"code":"orders.not_found"}}` (anti-enumeration).
  **Every §15 acceptance clause proven live:** a guest completes a standard-product purchase and
  receives an order number; tracks it by number + phone; a tampered client price is rejected
  server-side (409); the pricing unit tests pass including tier boundaries; `make test`/`make lint`/
  `make build` green. **Deferred (unchanged, per phase-2.md §3):** configurator/canvas/Fabric/Zustand
  (Phase 3); admin shipping-zone/coupon CRUD UI + admin reports (Phase 7); Bruno/Postman collection +
  `ARCHITECTURE.md` (until those systems exist, Phase 3/4); systemd/Caddy/backup (Phase 7); live
  payment/notification integrations (stubs only). **Phase 2 is complete; Phase 3 is next and not
  started.**
- **T14 (Phase 2) — Admin order UI (frontend)** (2026-08-20). The staff surface over the T10 admin
  order API: the order queue the shop runs the business through, order detail, verifying a
  bank-transfer payment (§10) and driving the §8 status machine (SPEC §11 queue/detail/transitions/
  RBAC, §8 transitions + events, §10 payment verify, §12 i18n/RTL; deps: T10). **Frontend-only — the
  T10 backend is untouched; the 200-test suite is unchanged** (frontend has no unit harness, so
  correctness is proven by `make lint` + `tsc`/`next build` + a live API walkthrough). Four new files
  + three edits. **`lib/api/admin-orders.ts`** (new): Zod mirrors of the T10 contract
  (`adminOrderListItemSchema`/`adminOrderQueueSchema`/`adminPaymentSchema`/`adminOrderDetailSchema`,
  reusing `orderItemSchema`/`orderEventSchema` from `orders.ts` + `currencySchema` from `cart.ts` — all
  money integer dirham passed straight through, Rule 2; `receipt_url` a URL only, §13.3) + structural
  enum mirrors **`ORDER_STATUSES`** (all 12 §8 values) and **`PAYMENT_METHOD_FILTERS`** (all 4 §10
  methods) used only to populate the queue filters + the transition dropdown (a fixed domain the API
  validates — Rule 4 governs colours/methods/prices, not lifecycle enums, mirroring `admin.ts`
  `productTypeSchema`). Fetchers: `listAdminOrders({status?, paymentMethod?})` (GET),
  `getAdminOrder(orderNumber, locale)` (GET), `verifyPayment(orderNumber, reference, locale, csrf)`
  (POST, CSRF), `transitionOrder(orderNumber, toStatus, note, locale, csrf)` (POST, CSRF) — CSRF via a
  local `jsonInit` mirroring `admin.ts`; the order number is `encodeURIComponent`'d in the path.
  **`lib/api/queries.ts`** gains `adminOrdersQuery(filters)` (key `["admin-orders", status, method]`)
  and `adminOrderQuery(orderNumber, locale)` (key `["admin-order", orderNumber, locale]`).
  **`components/admin/orders/`** (new): `AdminOrderQueue` (client — status + payment-method filter
  `<select>`s driving `useQuery(adminOrdersQuery)`, the `counts_by_status` summary, a table of rows
  each linking to `/admin/orders/{order_number}`; status labels reused from `Orders.status.*`, method
  labels from `AdminOrders.paymentMethod.*`, money via `formatMoney`), `AdminOrderDetail` (client —
  `useQuery(adminOrderQuery)`; renders customer contact [email/phone/language — **admin authorized**,
  unlike the §13.7-redacted tracking view], shipping method/waybill, itemised lines + frozen totals
  [line/unit **straight from the API** — no client math, Rule 2], the T6 `Payment` sidecar [amount/
  surcharge/reference/**receipt as an `<a>` link, never bytes**, verifier], and the §8 event timeline;
  **two staff actions** — a **Verify payment** control shown only when `payment_method ===
  "bank_transfer"` && `payment_status === "awaiting_verification"` [optional reference], and a
  **Transition** control [status `<select>` over `ORDER_STATUSES` minus current + note; note **required
  client-side when target is `cancelled`** for UX, server the authority]; both `useMutation` replay
  `csrfToken` from `useAuth`, `onSuccess` `setQueryData` the fresh detail + invalidate `["admin-orders"]`
  and `["admin-order", orderNumber]`; errors localized via `useApiErrorMessage("AdminOrders.errors")`).
  **`app/[locale]/admin/orders/page.tsx`** + **`app/[locale]/admin/orders/[orderNumber]/page.tsx`**
  (new): server components validating the locale (`isValidLocale` → `notFound()`) + `setRequestLocale`,
  framing `<RequireAdmin><AdminNav/>…</RequireAdmin>` (client role-guard like the existing admin pages;
  the API is role-guarded server-side too). **Edits:** `AdminNav` gains Products + Orders nav links
  (`Admin.productsNav`/`Admin.ordersNav`, logical `gap`); **messages (both `ar.json`/`en.json`):** a
  full **`AdminOrders`** namespace — `queueTitle`/`loading`/`noOrders`, `filters.*`, `columns.*`,
  `detail.*`, `payment.*` (title/amount/surcharge/reference/viewReceipt/verifiedBy), `actions.*`
  (verifyPayment/verifyReference/confirmVerify/transition/newStatus/chooseStatus/transitionNote[+
  Required]/apply), **`paymentMethod.*` (all 4 §10 methods)**, `errors.{generic, admin_orders_*,
  auth_forbidden, auth_not_authenticated, auth_csrf_invalid}` + the two `Admin.*Nav` labels — every
  user-facing string in message files (§12); status/payment-status labels **reused from the existing
  `Orders.status.*`/`Orders.paymentStatus.*` bags** (no duplication, keyed off the raw enum value,
  Rule 4); logical Tailwind only (Rule 5, incl. `border-s-2 ps-4` on the timeline). **Design
  decisions:** the transition dropdown offers every lifecycle status except the current one and
  **legality stays server-authoritative** (an illegal edge → localized 409
  `admin_orders.illegal_transition`) rather than duplicating T10's `_STANDARD_TRANSITIONS` graph on
  the client — one home for the policy (Rule 4 spirit); the cancellation-note requirement is gated
  client-side for UX **and** enforced server-side (422); the admin detail surfaces the customer
  contact the §13.7 tracking view redacts; each mutation seeds the fresh detail into the cache (instant
  UI) **and** invalidates so the queue re-reads the new status. **Deferred:** shipping-zone / coupon
  admin CRUD UI (Q13 — seed + API suffice); admin reports (§11 — Phase 7); finer per-role scoping
  (verify = admin-only — Phase-7 hardening); signed/expiring receipt URLs (Phase 7). Verified: `make
  lint` green (ruff + eslint); `make test` **200 green** (unchanged — frontend-only); `tsc --noEmit`
  clean; `next build` compiles the new static `/[locale]/admin/orders` route + the dynamic
  `/[locale]/admin/orders/[orderNumber]` route. **Live API walkthrough** on a freshly `scratch-reset`
  `nibras_scratch` (mutations via `dev-api-scratch`, driving the exact requests the UI issues): two
  guest checkouts → **`NB-2026-0001`** (bank_transfer, `awaiting_verification`) + **`NB-2026-0002`**
  (cash_on_delivery, `pending`); admin login → `GET /admin/orders` → both rows +
  `counts {awaiting_payment: 2}` + currency LYD; `?status=awaiting_payment` lists both,
  `?status=completed` empty, `?payment_method=cash_on_delivery` → only `NB-2026-0002` with
  `counts {awaiting_payment: 1}` (method-scoped, status-filter-independent); `GET …/NB-2026-0001?locale=en`
  → customer contact + `Classic Graduation Stole ×10` line (`pricing.component.base`, line 680 000) +
  frozen totals (680 000 / 0 / 0 / 15 000 / 695 000) + the payment sidecar + `draft→awaiting_payment`
  timeline; an illegal `awaiting_payment→shipped` → **409** `admin_orders.illegal_transition`;
  `verify-payment {TXN-42}` → `payment_confirmed`/`paid` + `provider_reference`/`verified_by` + a 2nd
  event, re-verify → **409** `admin_orders.payment_not_verifiable`; legal `payment_confirmed→shipped`
  → **200**; cancel `NB-2026-0002` **without** a note → **422** `admin_orders.cancellation_note_required`,
  **with** a note → **200** (note recorded on the event); unknown order → **404**
  `admin_orders.not_found`; verify **without** `X-CSRF-Token` → **403** `auth.csrf_invalid`; a guest
  hitting the queue → **403** `auth.forbidden` — every machine code maps to an `AdminOrders.errors.*`
  key. **Cross-surface acceptance:** the guest storefront lookup of `NB-2026-0001` then reads back
  `status: shipped`, `payment: paid` and the `awaiting_payment→payment_confirmed→shipped` timeline —
  the admin advance is reflected on the customer tracking view (T14 Verify clause). No shipping/coupon
  admin CRUD, no admin reports.
- **T13 (Phase 2) — Order confirmation + tracking UI (frontend)** (2026-08-20). The storefront read
  surface over the T9 tracking API: a guest looks up their order by **order number + phone** (§13.8)
  and reads back the frozen totals, itemised lines and the §8 `OrderEvent` status timeline (SPEC
  §13.8 guest lookup, §8 status timeline, §12 i18n/RTL, §15 tracking clause; deps: T9).
  **Frontend-only — the T9 backend is untouched; the 200-test suite is unchanged** (frontend has no
  unit harness, so correctness is proven by `make lint` + `tsc`/`next build` + a live API
  walkthrough). Four new files + four edits. **`lib/api/orders.ts`** (new): Zod mirrors of the T9
  contract (`orderItemSchema`/`orderEventSchema`/`orderDetailSchema`, reusing `currencySchema` +
  `priceComponentSchema` from `cart.ts` as `checkout.ts` does — all money integer dirham passed
  straight through, Rule 2) + a single fetcher **`lookupOrder(orderNumber, phone, locale)`** →
  `POST /orders/lookup?locale=` via `apiFetch` (session cookie carried by `credentials: include`;
  **no CSRF** — the orders router is capability-gated by order#+phone, not cookie-authorised, like
  `payments.ts` `uploadReceipt`). **No GET fetcher** — the looked-up detail lives in component state
  and a guest holds no grant to re-GET. **`components/orders/`** (new): `OrderTrackView` (client —
  `sessionQuery()` bootstraps the guest-session cookie; controlled order-number [prefillable] +
  **phone [never prefilled — it is the §13.8 credential]** inputs; a `useMutation(lookupOrder)`
  whose success renders `<OrderDetail/>` with a "track another" reset; submit gated on session-ready
  + both fields non-empty; errors localized via `useApiErrorMessage("Orders.errors")`), `OrderDetail`
  (leaf display, computes its own `money`/date formatters from `useLocale` + `numeralSystemForLocale`:
  order number, localized status + payment-status badges, shipping method/waybill when present, line
  items [name/qty/`line_total` **straight from the API** — no client math, Rule 2], frozen totals,
  and the timeline [localized `to_status` label + `formatDateTime` + note; **actor deliberately
  omitted** — it may be an admin uuid, §13.7]; status/payment labels guarded with `t.has()` →
  raw-value fallback so a dormant Phase-3/4 status never throws a missing-key). **`app/[locale]/
  orders/track/page.tsx`** (new): server component validating the locale (`isValidLocale` →
  `notFound()`) + `setRequestLocale`, reading optional `?order=` from `searchParams` (Next-15
  Promise) and framing `<OrderTrackView defaultOrderNumber=…/>` — **no `HydrationBoundary`**
  (credential/session-scoped, client-fetched like cart/checkout). **Edits:** `lib/format/numerals.ts`
  gains **`formatDateTime(iso, {locale, numeralSystem})`** (Intl.DateTimeFormat routing the digit set
  through the same explicit numeral-system choice as `formatNumber`/`formatMoney`, §12);
  `CheckoutSuccess` adds a "Track your order" `Link` to `/orders/track?order={order_number}` (number
  prefilled; phone entered on the page); `SiteHeader` adds a `/orders/track` link (`Common.trackOrder`,
  logical `gap`) so a returning guest reaches tracking without checking out. **Messages (both
  `ar.json`/`en.json`):** `Common.trackOrder`; a full **`Orders`** namespace — `track.*` (title/intro/
  orderNumber/phone/submit/another), `detail.*` (status/paymentStatus/shippingMethod/waybill/items/
  subtotal/discount/tax/shipping/total/timeline), **`status.*` (all 12 §8 lifecycle values)**,
  **`paymentStatus.*` (all 5 values)**, `errors.{generic, orders_not_found, orders_rate_limited,
  auth_csrf_invalid}` — every user-facing string in message files (§12); logical Tailwind only
  (Rule 5, incl. `border-s-2 ps-4` on the timeline). **Design decisions:** no GET fetcher (lookup
  result held in state); the customer-facing timeline omits the raw `actor` uuid (§13.7-consistent —
  still shows the §8 transition + timestamp + note); the phone is never prefilled from the URL
  (§13.8 — it is the credential); status/payment labels come from message files keyed by the raw enum
  value (Rule 4, no hardcoded status names) and degrade to the raw value for unknown/dormant statuses.
  **Deferred:** admin order queue/detail/verify UI (T14). Verified: `make lint` green (ruff +
  eslint); `make test` **200 green** (unchanged — frontend-only); `tsc --noEmit` clean; `next build`
  compiles the new static `/[locale]/orders/track` route (`/ar/orders/track`, `/en/orders/track`).
  **Live API walkthrough** on a freshly `scratch-reset` `nibras_scratch` (mutations via
  `dev-api-scratch`, driving the exact requests the UI issues): guest → `POST /auth/guest` → add navy
  stole variant 1 ×10 (subtotal 680 000) → `POST /shipping/options {Tripoli}` → flat rate id 2 cost
  15 000 → `POST /checkout {bank_transfer, 695 000}` → **`NB-2026-0001`** `awaiting_payment`/
  `awaiting_verification`; `POST /orders/lookup {NB-2026-0001, 0910000000}` → **200** with the frozen
  totals (680 000 / 15 000 / 695 000), the itemised line (`وشاح تخرج كلاسيكي` ×10, line 680 000,
  `pricing.component.base`) and the `draft→awaiting_payment` timeline; the response **omits
  `customer_phone` and any base64** (§13.7/§13.3); a **wrong phone** → **404** `orders.not_found`
  (the UI localizes to `Orders.errors.orders_not_found`); `?locale=en` resolves `Classic Graduation
  Stole` (status/payment labels resolve client-side from the `Orders.status.*`/`paymentStatus.*`
  message keys). No admin order UI (T14).
- **T12 (Phase 2) — Checkout UI (frontend) + receipt-upload route** (2026-08-20). The storefront
  checkout surface over T8 checkout / T5 shipping / T6 payments: address form → shipping-method
  selection → payment-method selection → place order → **§4 409 re-confirm** → order confirmation
  with the bank-transfer **receipt-upload widget** (SPEC §4 409 re-confirm, §10 payment/shipping UI
  + polished bank-transfer flow, §12 i18n/RTL; deps T8/T5/T6). **Scope note:** T12's Verify demands a
  *working* receipt upload but no receipt-upload HTTP route existed (`save_receipt` was service-only,
  called only by tests); T6 parked that route at "T8/T10/T12" and neither built it, so — per the
  resolved ambiguity (user chose "build route + widget") — this task adds a **minimal backend route**
  beyond T12's frontend-only file list. **Backend (route + test):** `schemas/order.py`
  **`ReceiptUploadResponse`** (`receipt_url` + `payment_status` — **URL only**, §13.3);
  `services/orders.py` **`load_order_with_payment`** (`selectinload(Order.payment)` so the sidecar is
  eager, no async lazy-load); `api/orders.py` **`POST /orders/{order_number}/receipt`** (multipart
  `file` + `phone`) — **gated by order number + phone exactly like the §13.8 guest lookup** (a guest
  can upload immediately post-checkout with no prior session grant; wrong phone / unknown order → the
  **same generic 404** `orders.not_found`, no enumeration), **IP rate-limited** (the shared
  `_enforce_lookup_rate_limit` was generalised to `_enforce_rate_limit(*, bucket)` reusing the
  `order_lookup_rate_limit_*` budget under a distinct `receipt_upload` key — the phone is a
  credential, §13.4), **no router CSRF** (matches the read-only orders router precedent — the
  capability is order#+phone, not the ambient cookie), guards `payment_method == bank_transfer` **and**
  `payment_status == awaiting_verification` else **409** `orders.receipt_not_accepted`, reads a capped
  body then delegates to `BankTransferProvider.save_receipt` (magic-byte + size guards → **415**
  `orders.receipt_unsupported_type` / **413** `orders.receipt_too_large`, §13.6), commits once, returns
  the persisted URL (never bytes/base64, §13.3). **Frontend:** `lib/api/shipping.ts` (Zod mirror of
  the T5 `ShippingOptionsResponse` + `getShippingOptions` POST, CSRF); `lib/api/checkout.ts` (Zod
  mirror of `CheckoutResponse` + `PriceBreakdown`; `placeOrder` uses a **bespoke fetch** — the generic
  `apiFetch` would drop the 409 body, so on **`checkout.price_changed`** it parses the fresh breakdown
  into a typed **`PriceChangedError`**, every other non-2xx throws `ApiError`); `lib/api/payments.ts`
  (`PAYMENT_METHODS` = bank_transfer/cash_on_delivery/cash_on_pickup — **`card` excluded from the UI**,
  §10 stub; `uploadReceipt` multipart, no base64). **`components/checkout/`:** `CheckoutView`
  (orchestrator — `sessionQuery` csrf, `cartQuery` gated + empty-cart guard, lifted address-form
  state, shipping-options mutation [resets on city/region change], payment-method + summary, place
  mutation; a §4 409 lands as `PriceChangedError` on the mutation → renders the re-confirm notice,
  other errors localize), `AddressForm` (controlled contact + delivery fields frozen on the order),
  `ShippingOptions` (radio; server-computed costs, locale-resolved method names, `rate_type` labels),
  `PaymentMethods` (radio; COD surcharge/cap surfaced from the resolved zone, Rule 4), `OrderSummary`
  (cart subtotal/discount/tax + selected shipping cost; the displayed total is a **hint**, Rule 2),
  `PriceChangedNotice` (renders the **server's** fresh breakdown + a re-confirm button that resubmits
  with the new `grand_total`), `CheckoutSuccess` (order number + amount due + data-driven bank details
  + the receipt widget for bank transfer), `ReceiptUpload` (bank-transfer proof, multipart, own error
  bag). `app/[locale]/checkout/page.tsx` (server component: locale validate → frame `<CheckoutView/>`,
  no `HydrationBoundary` — session/cookie-scoped, client-fetched like cart). **Wires:** a
  "Proceed to checkout" `Link` on `CartView` (the T11-deferred button); `client.ts` now exports
  `API_BASE_URL` + `extractCode` (reused by the bespoke checkout fetch). **`expected_grand_total`** =
  `cart.subtotal − discount + tax + selectedShippingCost` (all server numbers summed for the §4 hint
  the server re-verifies — no client pricing formula, Rule 2). **Messages (both `ar.json`/`en.json`):**
  `Cart.checkout`; a full `Checkout` namespace (sections/fields/shipping.rateType/payment[+cod]/summary/
  priceChanged/success/bankDetails/receipt/`errors.{checkout_*, shipping_no_zone, pricing_coupon_*,
  orders_receipt_*, orders_not_found, orders_rate_limited, auth_csrf_invalid, generic}`) — every
  user-facing string in message files (§12); logical Tailwind only (Rule 5). **Design decisions:**
  receipt gating mirrors §13.8 (order#+phone) so it works for a guest the instant checkout returns,
  with no session-grant round-trip and anti-enumeration consistency; the 409 re-confirm always shows
  the server's recomputed breakdown, never the client's stale figures; `card` is a backend stub, not
  offered. **Deferred:** order confirmation/tracking UI + guest lookup form (T13); admin order queue/
  detail/verify UI (T14); a header cart-count badge; login-time guest→user cart merge (still T4's
  half); signed/expiring receipt URLs + a media-serving route (Phase-7 hardening, §13.5 — the URL is
  persisted now, serving is later). Verified: `make lint` green (ruff + eslint); `make test` **200
  green** (+4: receipt persists a URL + stays `awaiting_verification`, wrong phone → generic 404,
  non-image → 415, non-bank order → 409); `tsc --noEmit` clean; `next build` compiles the new static
  `/[locale]/checkout` route (`/ar/checkout`, `/en/checkout`). **Live walkthrough** on a freshly
  `scratch-reset` `nibras_scratch` (mutations via `dev-api-scratch`, driving the exact request flow
  the UI issues): guest → add navy ×10 (subtotal 680 000) → `POST /shipping/options {Tripoli}` →
  zone `tripoli`, pickup 0 / flat 15 000 / free-above 0, COD surcharge 3 000 / cap 2 000 000, every
  shape matching the Zod mirrors; a **tampered** `expected_grand_total: 1` → **409**
  `checkout.price_changed` with `grand_total 695 000` + the fresh breakdown; the correct 695 000 →
  **201 `NB-2026-0001`** `awaiting_verification` with the four data-driven bank-detail instruction
  keys; **receipt upload** (multipart PNG, correct phone, no CSRF) → **200** a
  `http://…/media/receipts/…png` URL (not base64) + `awaiting_verification`; **wrong phone** → **404**
  `orders.not_found`; **non-image bytes** → **415** `orders.receipt_unsupported_type`; a **COD** order
  `NB-2026-0002` (`cod_surcharge 3 000` / `amount_due 698 000`) → receipt → **409**
  `orders.receipt_not_accepted`. No tracking UI (T13), no admin order UI (T14).
- **T11 (Phase 2) — Cart UI (frontend)** (2026-08-20). The first storefront surface over the T4
  cart API: an add-to-cart control on the product page + a `/cart` page showing line items, the
  **server-computed itemised breakdown** (§4 — display only, Rule 2) and coupon entry (SPEC §4
  breakdown display, §12 i18n/RTL, §15 cart step; deps: T4). **Frontend-only — backend untouched;
  the 196-test suite is unchanged** (the frontend has no unit-test harness, so correctness is proven
  by `make lint` + `tsc`/`next build` + a live API walkthrough). Six new files + five edits. **The
  guest-session bootstrap the storefront needed (§13 guest carts):** the T4 cart router requires a
  session on **every** method (GET included) and CSRF on the unsafe ones, so a first-time guest 401s.
  `lib/api/auth.ts` gains `createGuestSession()` (POST `/auth/guest` → `{csrf_token}`, no CSRF
  needed) and **`ensureSession()`** — `getMe()`, and only on `ApiError` 401 create a guest session
  then re-`getMe()`; this is the single place a storefront session comes into being. It is exposed as
  **`sessionQuery()`** in `lib/api/queries.ts` on a **distinct `["session"]` key** from admin's
  `["me"]` (kept separate so browsing admin never spawns a guest session), `retry: false`; every cart
  mutation reads its `csrf_token`. **`lib/api/cart.ts`** (new): Zod mirrors of the T4 contract
  (`priceComponentSchema`/`currencySchema`/`cartItemSchema`/`cartSchema` — all money integer dirham,
  passed straight through, Rule 2) + locale-parameterised fetchers `getCart` (safe GET, no CSRF) and
  `addCartItem`/`updateCartItem`/`removeCartItem`/`applyCoupon`/`removeCoupon` (CSRF via a local
  `jsonInit(method, csrf, body)` mirroring `admin.ts`; DELETE sends only the CSRF header).
  `cartQuery(locale)` on `["cart", locale]`. **`useApiErrorMessage(namespace = "Admin.errors")`**
  generalised with an optional namespace (backward-compatible — existing no-arg admin callers
  unchanged) so the cart resolves machine codes against `Cart.errors` (code dots→underscores →
  message key, `.has` guard → `generic` fallback, Rule 5/§12). **`components/cart/`** (new):
  `CartView` (client — the page body: `sessionQuery` for csrf, then `cartQuery` gated
  `enabled: session.isSuccess`; owns the update/remove/apply-coupon/remove-coupon `useMutation`s, each
  `onSuccess` seeds the cart cache via `setQueryData(cartQuery(locale).queryKey, fresh)` **then**
  `invalidateQueries(["cart"])`; disables controls while any mutation is pending or the csrf isn't
  ready; surfaces the first mutation error localized), `CartLineItem` (name/sku, the per-unit
  `components` list with labels resolved from `Cart.components.*` keyed off the component-code suffix
  [`pricing.component.base`→`base`], a local-state quantity number input gated so Update only fires on
  a changed valid qty, unit/line totals **straight from `CartOut` — no client arithmetic**),
  `CartSummary` (subtotal/discount[+coupon]/tax/shipping[+"calculated at checkout" note, shipping is 0
  pre-address]/grand_total via `formatMoney`), `CouponForm` (code input + apply; when a coupon is on
  the cart shows the code + a remove button), and **`AddToCartControl`** (product page — rendered only
  for `type === "standard"` products with variants [Q7]: a variant `<select>` [out-of-stock options
  disabled], a quantity input, Add via `sessionQuery` csrf + `addCartItem`; `onSuccess` seeds/invalidates
  the cart cache and offers a `Link` to `/cart`; the backend re-validates stock regardless, Rule 3).
  **`app/[locale]/cart/page.tsx`** (new): server component validating the locale (`isValidLocale` →
  `notFound()`) + `setRequestLocale`, framing `<CartView/>` — **no `HydrationBoundary`** since the
  cart is session/cookie-scoped and can't be server-prefetched (fetched client-side like the admin
  surfaces). **Wires:** `AddToCartControl` into `ProductDetailView` (below the price hint, gated on
  standard+variants), a `/cart` `Link` in `SiteHeader` (label `Common.cart`, logical `gap` spacing).
  **Messages (both `ar.json`/`en.json`):** `Common.cart`; a full `Cart` namespace (title/empty/qty/
  unitPrice/update/remove/subtotal/discount/tax/shipping/shippingNote/grandTotal/coupon label+apply+
  remove+applied/`components.{base,variant}`/`errors.{generic, cart_*, pricing_coupon_*,
  auth_csrf_invalid}`); `Product` additions (addToCart/chooseOption/quantity/added/viewCart/
  outOfStock) — **every user-facing string in message files, no literals (§12)**; logical Tailwind
  only (Rule 5). **Design decisions:** money is only ever divided for presentation (`formatMoney`) —
  the cart holds no pricing formula (Rule 2); the storefront session lives on its own query key so it
  never entangles the admin `["me"]` session; each mutation seeds the fresh `CartOut` into the cache
  (instant UI) **and** invalidates so a future header cart-badge re-reads. **Deferred:** the "proceed
  to checkout" button + checkout/shipping/payment UI (T12 — a link would 404 today); a header cart
  count badge; login-time guest→user cart merge (still T4's deferred half). Verified: `make lint`
  green (ruff + eslint); `make test` **196 green** (unchanged — frontend-only); `tsc --noEmit` clean;
  `next build` compiles the new static `/[locale]/cart` route (`/ar/cart`, `/en/cart`). **Live API
  walkthrough** on a freshly `scratch-reset` `nibras_scratch` (mutations via `dev-api-scratch`,
  driving the exact request flow the UI issues): `GET /cart` with no session → **401** → `POST
  /auth/guest` → csrf → `GET /cart` → **200** empty (currency LYD/1000); add navy (variant 1) ×10 →
  unit **68 000** / line **680 000** / component `pricing.component.base`, grand 680 000; PATCH qty→1
  re-quotes to the tier **75 000**; apply `WELCOME10` → `coupon_code` echoed, discount **7 500**, grand
  **67 500**; a bogus code → **422** `pricing.coupon_not_found`; remove coupon → null/0; out-of-stock
  variant 3 → **409** `cart.insufficient_stock`; remove item → empty; add without `X-CSRF-Token` →
  **403**; `?locale=ar` → product name `وشاح تخرج كلاسيكي` — every response shape matched the Zod
  mirrors and every machine code maps to a `Cart.errors.*` key. No checkout/shipping/order writes,
  no checkout UI (T12).
- **T10 (Phase 2) — Admin order management API** (2026-08-20). The staff write surface over the
  orders T8 creates and T9 reads: the queue/detail the shop actually runs the business through, plus
  verifying a bank-transfer payment (§10) and driving the §8 status machine (SPEC §8 transitions +
  events + notify, §10 payment verify, §11 queue/detail/RBAC; deps T2/T6). **Backend-only** (admin
  order UI is T14). **Orchestration over existing services — no new pricing/order/payment logic:**
  reuses the T6 `PaymentProvider.verify()` interface, the T7 notification channel/templates, and
  the T2 order models + `OrderEvent`. **Nothing recomputes money** — the queue/detail read the
  frozen totals + itemised breakdown already on the order (Rule 2). Three new files + one wire + one
  test file. **`schemas/admin_order.py`**: `AdminOrderListItem` (lean queue row — number/status/
  payment_status/method/customer_name/grand_total/created_at), `AdminOrderQueue` (`orders` +
  `counts_by_status` + `currency`), `AdminPaymentOut` (the T6 sidecar the admin **is** authorized to
  see — method/status/amount/surcharge/receipt_url/provider_reference/verified_by/at),
  `AdminOrderDetailOut` (**includes the customer contact** `customer_email`/`customer_phone` that the
  §13.7 T9 view redacts — admin is authorized — plus the frozen totals, `payment` sidecar, itemised
  `items` reusing `schemas.order.OrderItemOut`, and the `events` timeline reusing `OrderEventOut`),
  `PaymentVerifyRequest` (optional `reference`), `StatusTransitionRequest` (`to_status: OrderStatus`
  [enum-typed → Pydantic 422s an unknown status] + optional `note`). **`services/admin_orders.py`**
  (web-agnostic; router owns HTTP): two data-driven policy tables (Rule 4) — **`_STANDARD_TRANSITIONS`**
  the legal §8 edges for a **standard** order (Q3: `awaiting_payment→cancelled`;
  `payment_confirmed→{ready_for_pickup,shipped,cancelled,refunded}`;
  `ready_for_pickup→{completed,cancelled,refunded}`; `shipped→{completed,refunded}`;
  `completed→{refunded}`; cancelled/refunded terminal) exposed via `_allowed_targets(order)` so
  composition-awareness has a home (configured/upload orders add the dormant proof/production edges in
  Phase 3/4), and **`_STATUS_TEMPLATES`** mapping each customer-visible status → its T7 template.
  **`payment_confirmed` is deliberately NOT a generic-transition target** — it is reached only via
  `verify_payment`, so an order's status can't claim "payment confirmed" without the payment actually
  being verified (payment integrity; makes `awaiting_payment→payment_confirmed` via the generic
  endpoint illegal). `load_order` (`selectinload` items+events+**payment**); `list_orders(*, status,
  payment_method)` → `(orders, counts_by_status)` — a grouped-count query (`func.count()` GROUP BY
  status) narrowed by the **method** filter only + a list query narrowed by both, ordered
  `created_at` desc (so the sidebar shows the full status breakdown within a method while a status
  filter narrows the list); `build_detail` assembles the staff view (names via catalogue `_pick`,
  items via the reused T9 `_item_detail`); `_apply_transition(order, to, *, actor, note)` appends the
  `OrderEvent(from=current status, to, actor, note)` **before** mutating `order.status` (frozen
  `from_status`, events eager-loaded so no lazy load); `_notify(order, status)` fires the mapped T7
  template over **WhatsApp** (§10 primary, consistent with T8) with `{order_number, customer_name,
  waybill_number}` (absent waybill degrades to empty via the T7 formatter); **`verify_payment(*, actor,
  reference)`** guards `order.payment` present **and** `payment_status == awaiting_verification` (the
  bank-transfer pending-admin state — scopes it to bank transfer per §10) else `PaymentNotVerifiable`,
  calls `get_payment_provider(order.payment_method).verify(...)` (→ `payment_status=paid`, stamps the
  verifier on the sidecar), then transitions `→payment_confirmed` (writes the event) and notifies;
  **`transition_order(*, to_status, actor, note)`** → `IllegalTransition` when the edge isn't in the
  order's graph, `CancellationNoteRequired` when cancelling without a note (§11), else applies +
  notifies. Domain errors `AdminOrderError`/`OrderNotFound`/`IllegalTransition`/
  `CancellationNoteRequired`/`PaymentNotVerifiable`. **`api/admin/orders.py`**:
  `APIRouter(prefix="/admin/orders", dependencies=[require_role(admin, production_staff), require_csrf])`
  (§11 RBAC — viewer/guests excluded; CSRF a no-op on the GETs), mirroring `api/admin/products.py`.
  Routes: `GET ""` (queue; query `status` [aliased off the shadowed fastapi `status`] + `payment_method`),
  `GET /{order_number}` (detail; 404), `POST /{order_number}/verify-payment` (body
  `PaymentVerifyRequest`), `POST /{order_number}/transition` (body `StatusTransitionRequest`); the two
  POSTs load-or-404, call the service with `actor=session.user_id or "system"`, **commit once**, and
  return the fresh detail. Error map → `admin_orders.not_found` 404 / `admin_orders.illegal_transition`
  409 / `admin_orders.cancellation_note_required` 422 / `admin_orders.payment_not_verifiable` 409
  (machine `{"code": …}`, Rule 5). Wired in `main.py`. **Design decisions:** payment integrity via the
  verify-only `payment_confirmed` edge; admin detail surfaces the customer contact (authorized, unlike
  §13.7 tracking); `counts_by_status` ignores the status filter so the grouped view stays complete;
  actor = the admin's session `user_id`. **Deferred:** inventory auto-decrement on `in_production` /
  restock on cancel (§11 — standard orders skip `in_production`; not in T10's endpoint list) + admin
  reports (§11) → Phase 7; proof/production transitions (dormant, Phase 3/4); the admin order **UI**
  (T14); finer per-role scoping (verify = admin-only) → Phase-7 hardening. Verified: `make lint` green
  (ruff + eslint); `make test` **196 green** (+12: RBAC — unauth 401 / customer 403 / missing-CSRF 403;
  queue lists + filters by status **and** payment method with `counts_by_status`; detail exposes the
  customer PII + itemised `components` + timeline + payment sidecar; verify moves
  `awaiting_verification→paid` + status `→payment_confirmed` + writes the event, re-verify → 409;
  legal `payment_confirmed→shipped` writes an event; illegal `awaiting_payment→shipped` → 409;
  cancel without a note → 422, with a note → 200 + note on the event; unknown status → 422; each
  transition fires the mapped notification with the order's phone + locale via a spy). **Live
  walkthrough** on a freshly `scratch-reset` `nibras_scratch` (mutations via `dev-api-scratch`; seeded
  admin `admin@nibras.ly`): guest → navy stole ×10 → `/checkout {bank_transfer}` → **`NB-2026-0001`**
  `awaiting_verification`; admin `GET /admin/orders` → the order + `counts {awaiting_payment:1}`,
  `?status=awaiting_payment` narrows, `?status=completed` empty, `?payment_method=cash_on_delivery`
  empty; `GET …/NB-2026-0001` → customer phone/email + `pricing.component.base` + payment sidecar;
  an illegal `awaiting_payment→shipped` → **409** `illegal_transition`; `verify-payment {TXN-42}` →
  `payment_confirmed`/`paid` + `provider_reference`/`verified_by` + a 2nd event, re-verify → **409**
  `payment_not_verifiable`; `payment_confirmed→shipped` → **200**; a 2nd **COD** order
  `NB-2026-0002` shows under the COD filter, cancel **without** a note → **422**
  `cancellation_note_required`, **with** a note → **200** (note recorded); unknown status → **422**,
  unknown order → **404**; missing `X-CSRF-Token` → **403**, no session → **401**. Notification stub
  fired `payment_confirmed`/`order_shipped`/`order_cancelled` with the recipient **`***redacted***`**
  (§13.7). No inventory decrement, no admin UI (T14).
- **T9 (Phase 2) — Order tracking + guest lookup API** (2026-08-20). The read counterpart to the
  T8 checkout write: lets a customer read their order back (SPEC §13.8 guest lookup = order number
  **plus** phone, §8 status timeline, §11 tracking/detail, §13.7 no-PII / §13.3 no-base64;
  deps: T2). **Backend-only** (tracking UI is T13). **Pure read over T2's models — no new
  pricing/order/state logic (Rule 2: totals are the frozen PricingService results already on the
  order, never recomputed).** Three new files + one wire + two config keys (+ `.env.example`) + one
  test file. **`schemas/order.py`**: `OrderLookupRequest` (`order_number` + `phone`, both
  min_length 1 — §13.8), `OrderItemOut` (locale-resolved `product_name`, slug, `variant_sku`/
  `variant_attributes`, frozen qty/unit/line, itemised `components` reusing `schemas.pricing`
  `PriceComponent`), `OrderEventOut` (`from_status`/`to_status`/`actor`/`note`/`created_at` — the §8
  timeline entry with actor + timestamp), `OrderDetailOut` (identity + `payment_status` +
  `customer_name`/`language`/`shipping_method`/`shipping_address`/`waybill_number` + the frozen
  totals + `currency` + `created_at` + `items` + `events`). **Deliberately omits the top-level
  stored `customer_phone`/`customer_email`** (§13.7 — the lookup credential is never echoed as a
  field); `design_json` is null in Phase 2 so no base64 is ever present (§13.3). **`services/orders.py`**
  (web-agnostic; router owns HTTP): a single `OrderNotFound` domain error driving the anti-enumeration
  404; `load_order(db, order_number)` (`selectinload` items + events — events already `order_by` id
  in the model → ordered timeline); `lookup_order(db, *, order_number, phone)` → `load_order` then
  **raises `OrderNotFound` when the order is absent OR the stripped phone mismatches** (identical for
  both, §13.8); `grant_lookup_access`/`has_lookup_access` (SET-with-TTL / EXISTS over
  `order:lookup:{session_id}:{order_number}`, TTL = `session_ttl_seconds`); `build_detail(order, *,
  locale, currency)` assembles the response (product names via the catalogue `_pick(name_ar, name_en,
  locale)`, components read out of the frozen `price_breakdown["components"]`). **`api/orders.py`**:
  `APIRouter(prefix="/orders")` — **no router-level CSRF** (read-only; the Redis grant it writes is
  scoped to the caller's own session, so CSRF adds no protection), both routes require a session
  (`get_current_session_required`, like cart/checkout). `POST /orders/lookup` — rate-limited by
  client IP via the reused `core.ratelimit.RateLimiter` (fixed window; → 429 `orders.rate_limited`),
  then `lookup_order` (→ 404 `orders.not_found` on `OrderNotFound`), `grant_lookup_access`,
  `resolve_currency`, return `build_detail`. `GET /orders/{order_number}` — **gated**: authorized if
  the authenticated non-guest session **owns** the order (`uuid(session.user_id) == order.user_id`)
  **or** a lookup grant exists; a missing order **or** an unauthorized caller returns the **same**
  generic 404 `orders.not_found` (never reveals existence). **Config:** `order_lookup_rate_limit_max`
  (default 10) / `order_lookup_rate_limit_window_seconds` (default 60) next to the quote limiter (+
  `.env.example`). **Currency** is resolved at read time via `pricing.resolve_currency` (the
  `currency.*` Setting rows, Rule 4 — display metadata, not recomputed money). **Design decisions:**
  gating reuses the existing server-side session + Redis (a per-session lookup grant) rather than a
  new signed token; the anti-enumeration guarantee is a single `OrderNotFound` → one 404 code for
  wrong-phone / unknown-number / unauthorized-GET alike; the response returns the customer's own
  delivery snapshot (incl. the frozen recipient phone inside `shipping_address` — their own data,
  authorized access only) but never the top-level account phone/email. **Deferred:** the
  confirmation/tracking UI (T13); admin order queue/detail/transitions (T10). Verified: `make lint`
  green (ruff + eslint); `make test` **184 green** (+9: correct number+phone returns the order with
  itemised `components` + the `draft→awaiting_payment` timeline; **wrong phone AND unknown number →
  the same generic `orders.not_found` 404** — no enumeration leak; a lookup grants the session GET
  access while a **fresh** session is denied 404; GET without a session → 401; a **registered**
  customer reads their own order without a prior lookup; the response omits `customer_phone`/
  `customer_email` and any base64; the lookup trips **429 `orders.rate_limited`** past the window).
  **Live walkthrough** on a freshly `scratch-reset` `nibras_scratch` (mutations via
  `dev-api-scratch`): guest → add navy stole ×10 → `POST /shipping/options {Tripoli}` → `POST
  /checkout {bank_transfer, 695 000}` → **`NB-2026-0001`**; `POST /orders/lookup {NB-2026-0001,
  0910000000}` → **200** with the frozen totals (680 000 / 15 000 / 695 000), the itemised line
  (`وشاح تخرج كلاسيكي`, unit 68 000, `pricing.component.base`), and the `draft→awaiting_payment`
  event; `GET /orders/NB-2026-0001` in the same session → **200**; a **wrong phone** and an
  **unknown number** both → **404** `orders.not_found` (identical); a **fresh** guest session's GET →
  **404**; no session → **401** `auth.not_authenticated`; hammering the lookup trips **429**
  `orders.rate_limited`. No tracking UI (T13), no admin order API (T10).
- **T8 (Phase 2) — Checkout & order creation** (2026-08-19). Phase 2's keystone: turns a session
  cart into a persisted `Order`, closing the §15 acceptance loop (a guest completes a purchase of a
  standard product and receives an order number) (SPEC §4 re-price + 409, §3 frozen snapshots, §8
  initial transition + OrderEvent, §10 payment initiation + confirmation, §13.2 never trust price,
  §13.8 store phone; deps T2/T3/T5/T6/T7). **Backend-only** (checkout UI is T12). One model edit +
  one migration + three new files + one wire + one test file. **Orchestration only — no new
  pricing/shipping/payment logic;** it reuses every prior service. **`models/order.py`
  `OrderNumberCounter`** (Q8): a per-year counter table (`year` PK, `next_value`) — allocated
  race-free by `services/checkout._next_order_number` via a single atomic Postgres upsert-increment
  (`pg_insert(...).on_conflict_do_update(set_={next_value: next_value + 1}).returning(next_value)`),
  formatted `NB-{year}-{seq:04d}`; concurrent checkouts serialise on the year row-lock rather than
  racing a `COUNT(*)+1`. Registered in `models/__init__.py`; **modelling addition beyond §3** (see
  Deviations). **Migration `a7b8c9d0e1f2`** (down_revision `e6f3a4b5c7d8`), hand-written additive.
  **`schemas/checkout.py`**: `CheckoutAddress` (recipient/phone/line1/line2/city/region/notes —
  city/region drive zone resolution + the frozen snapshot), `CheckoutRequest` (customer name/email
  [plain `str`, lightly validated — no `EmailStr`/email-validator dep, mirroring `schemas.auth`]/
  **phone [§13.8 lookup]**/`language`, `shipping_address`, `shipping_rate_id`, `payment_method`,
  `expected_grand_total` [client display hint for the 409 check, never stored money]; the coupon
  comes from the **cart**, not the request), `CheckoutResponse` (order_number, status,
  payment_status, payment_method, subtotal/discount/tax/shipping_total/grand_total, `cod_surcharge`,
  `amount_due` = grand_total + surcharge = `Payment.amount`, currency, `payment_instructions`), and
  `PriceChangedResponse` (the 409 body: fresh `PriceBreakdown` + grand_total). **`services/checkout.py`**
  (web-agnostic; router owns HTTP): `place_order(db, redis, owner, request)` — (1) load the cart
  (`cart_service.get_or_create_cart`), empty → `EmptyCart`; (2) **re-validate every line** against
  fresh DB state via the reused `cart_service._validate_variant` (active/`standard`/stock — pricing
  doesn't check stock, §13.1); (3) resolve the zone (`shipping.resolve_zone`) + select the active
  chosen rate (`InvalidShippingRate` if absent); (4) **re-price from scratch** (Rule 2, §4) —
  `pricing.quote(use_cache=False)` for the cart's lines + the cart's coupon, then
  `shipping._rate_cost(rate, subtotal)` and `grand_total = breakdown.grand_total + shipping_cost`
  (the only checkout arithmetic — integer add); (5) **§4 409:** `expected_grand_total != grand_total`
  → `PriceChanged` carrying the recomputed breakdown; (6) resolve COD terms (`shipping._resolve_cod`);
  (7) allocate the order number; (8) build the `Order` (status `awaiting_payment`; frozen customer
  snapshot incl. phone; `shipping_address` snapshot dict — **None for pickup**, §3;
  `shipping_method` = `_pick(name_ar, name_en, language)` label; totals from the re-price), each
  `OrderItem` a **frozen snapshot** (`product_variant_id` ref, bilingual `product_snapshot`,
  `design_json=None`, `price_breakdown` = the line's itemised dict, frozen qty/unit/line); the
  initial `OrderEvent(draft→awaiting_payment, actor="customer")` **appended before** the payment
  step (so the collection isn't lazy-loaded post-flush → `MissingGreenlet`); (9) `Payment(method,
  amount=grand_total, surcharge=0)` + `get_payment_provider(method).initiate(...)` (sets
  `payment_status`: bank→awaiting_verification, COD→pending + surcharge, pickup→pending; card stub →
  `CardGatewayNotConfigured`; COD over cap → `OrderCapExceeded`), then `payment.amount = grand_total
  + surcharge`; (10) increment the coupon's `used_count` (the increment T4 deferred to checkout);
  (11) **consume the cart** (delete items + clear coupon); (12) `db.flush()`; (13) send the T7
  confirmation over WhatsApp (`get_notification_channel(...).send("order_confirmation", phone,
  {order_number, customer_name}, locale=language)` — post-flush/pre-commit so no post-commit ORM
  refresh; real delivery via a post-commit outbox is a Phase-7 concern). **`api/checkout.py`**:
  `APIRouter(prefix="/checkout", dependencies=[Depends(require_csrf)])` reusing `get_cart_owner`;
  `POST ""` (201) → `place_order` then **commit-once**; error map — `EmptyCart`→422 `checkout.empty`,
  variant/purchasable/stock→404/422/409, `NoShippingZone`→404, `InvalidShippingRate`→422,
  `CouponError`→422 `{code}`, `OrderCapExceeded`→422 `checkout.cod_over_cap`,
  `CardGatewayNotConfigured`→422 `checkout.card_unavailable`, **`PriceChanged`→409**
  `{"code":"checkout.price_changed","breakdown":{…},"grand_total":…}`. Wired in `main.py`.
  **Design decisions:** `Order.grand_total` = goods − discount + tax + shipping (the PricingService
  output); the COD surcharge lives on the `Payment` sidecar and is added only to `amount_due`
  (consistent with T6 — grand_total unchanged, the cap is checked against grand_total); the 409
  tamper-check compares `expected_grand_total` to the recomputed goods+shipping total (COD surcharge
  is deterministic, not part of the check); a full address is always required (city/region resolve
  the zone) and simply not frozen for pickup. **Deferred:** login-time guest-cart merge (still T4's
  half); stock decrement (§11 — at `in_production`, T10+); waybill entry + status transitions +
  admin verify (T10); tracking/guest-lookup read API (T9); checkout UI (T12); post-commit
  notification outbox (Phase 7). Verified: `make lint` green (ruff + eslint); `make test` **175
  green** (+11: happy path freezes Order + OrderItem snapshots + OrderEvent(draft→awaiting_payment)
  with an `NB-YYYY-NNNN` number and **totals == PricingService output**, phone stored §13.8, cart
  emptied; **tampered price → 409** with the fresh breakdown + no order written; out-of-stock at
  checkout → 409; COD over cap → 422; COD surcharge folded into amount_due only; pickup → null
  address + zero shipping; order numbers increment uniquely; card stub → 422; missing-CSRF → 403;
  confirmation notification fired via a spy). **Migration round-trip** on `nibras_scratch`: the
  6-migration chain applies (`… → a7b8c9d0e1f2`, seed reports 12 settings / 2 zones / 5 rates), and
  `downgrade -1` drops `order_number_counter` (→ `to_regclass` null) then `upgrade head` re-adds it.
  **Live §15 walkthrough** on a freshly `scratch-reset` `nibras_scratch` (mutations via
  `dev-api-scratch`): guest → add navy stole (variant 1) ×10 (subtotal 680 000) → `POST
  /shipping/options {Tripoli}` → zone tripoli, flat rate id 2 cost 15 000, COD surcharge 3 000 →
  `POST /checkout {bank_transfer, expected 695 000}` → **201** `NB-2026-0001`,
  `awaiting_verification`, grand 695 000, bank `payment_instructions` from Setting rows (Arabic/
  English, Rule 4); a **wrong** `expected_grand_total: 1` → **409** `checkout.price_changed` with the
  recomputed breakdown; a **COD** order → `NB-2026-0002` (increment), `pending`, `cod_surcharge`
  3 000 / `amount_due` 698 000; a checkout **without** `X-CSRF-Token` → **403** `auth.csrf_invalid`;
  `GET /cart` after a successful order → empty. No stock decrement, no tracking read API (T9), no UI.
- **T7 (Phase 2) — Notification channel interface + WhatsApp/SMS/Email stubs + bilingual
  templates** (2026-08-19). The outbound-notification seam T8 checkout and T10 admin transitions
  call to tell a customer their order was placed/paid/shipped (SPEC §10 `NotificationChannel` +
  three channels + bilingual-by-preference, §12 Arabic-default graceful fallback, §13.7 PII
  redaction; deps: Phase-1 config/logging). **Backend-only, web-agnostic — no HTTP router, no DB,
  no model, no migration; pure service + template data** (channel selection/policy + wiring into
  checkout is T8/T10). New `services/notifications/` package + one one-word logging edit + one test
  file. **`base.py`**: `NotificationChannelKind` (`StrEnum` whatsapp/sms/email — structural like
  `PaymentMethod`, the registry keys on it), `NotificationMessage` (slots dataclass — the rendered,
  enqueue-ready record: channel/recipient/locale/template/subject/body, returned by `send` for the
  caller + tests to inspect), `NotificationError`, and the `NotificationChannel` ABC. **The ABC's
  `send(template, recipient, context, *, locale=settings.default_locale)` is concrete
  (template-method): it renders once via the template registry (bilingual selection in one place,
  never duplicated per channel), builds the `NotificationMessage`, calls the abstract
  `_deliver(message)`, returns it** — honours §10's `send(template, recipient, context)` shape with
  `locale` a keyword refinement selecting the bilingual template (§10/§12/Q4). **`templates/`
  package (Q4 — backend-owned, not next-intl):** `render(template, locale, context) →
  (subject, body)` reads Arabic-primary `ar.json` + English `en.json` (loaded once at import,
  `json.loads` like `pricing.py`), keyed by template name; **resolves the requested locale then
  falls back to `settings.default_locale` (ar) when the template is absent there (§12), raising
  `UnknownTemplate` only when absent in every locale**; interpolates with a `_SafeFormatDict`
  (`dict.__missing__ → ""`) so an absent optional placeholder (e.g. `{waybill_number}`) degrades to
  empty instead of `KeyError`. **Template set = the Phase-2 standard-order lifecycle (§8 per Q3) +
  checkout:** `order_confirmation`, `payment_confirmed`, `order_ready_for_pickup`, `order_shipped`,
  `order_completed`, `order_cancelled`, `order_refunded` — every user-facing string is data, no
  literal in code (Rule 4/5). **`whatsapp.py`/`sms.py`/`email.py`:** three `NotificationChannel`
  subclasses whose `_deliver` is a **Phase-2 stub** — a structured `get_logger().info("notification
  enqueued", channel=…, template=…, locale=…, recipient=…)` with **no network call** and **no body
  logged** (keeps customer content out of the sink); email additionally logs the rendered `subject`.
  A real integration later touches only `_deliver` (§10 — order logic untouched). **`__init__.py`:**
  the `get_notification_channel(kind)` registry (one stateless singleton per kind) + public
  re-exports, mirroring `services/payments`. **Logging edit (`core/logging.py`):** added
  `"recipient"` to `_SENSITIVE_KEY_PARTS` so the logged recipient (a phone **or** email, PII) is
  redacted whatever the channel (§13.7) — additive, existing redaction tests unaffected. **Design
  decisions:** channels web-agnostic (no `Request`/`HTTPException`); bilingual template source is
  backend-owned + separate from the frontend next-intl files (different runtime, Q4); rendering
  centralised in the ABC so channels never duplicate locale logic; recipient redaction via a shared
  key convention rather than per-channel masking. **Deferred:** channel-selection policy per order
  and the checkout/admin wiring (T8/T10); live WhatsApp/SMS/email integrations. Verified: `make
  lint` green (ruff + eslint); `make test` **164 green** (+12, all non-db so `make test-fast`
  includes them, 61 green: registry returns the right channel per kind + unknown kind → `KeyError`;
  `send` dispatches to `_deliver` and returns the rendered `NotificationMessage`; ar/en render
  distinctly with `{order_number}` interpolated; missing locale (`fr`) falls back to ar; unknown
  template → `UnknownTemplate`; missing `{waybill_number}` renders empty not `KeyError`; email
  carries the subject; all three stubs deliver with no network; `recipient` phone **and** email →
  `REDACTED`). **Manual verification** (pure service, no server): `whatsapp.send('order_confirmation',
  …, locale='ar')` renders the Arabic body with `NB-2026-0001`, `locale='en'` the English body;
  `email.send('order_shipped', …)` carries `subject='Your order NB-2026-0009 has shipped'`; with
  `configure_logging()` installed (as `main.py` does at startup) the emitted `notification enqueued`
  line shows `"recipient": "***redacted***"` (§13.7). No HTTP surface, no DB writes, no live send.
- **T6 (Phase 2) — Payment providers + `Payment` table** (2026-08-19). The last backend building
  block before checkout (T8): the four §10 payment methods behind a common interface, plus the
  Q5 `Payment` persistence row (SPEC §10 all methods + card stub, §3 Q5 Payment addition, §13.3
  no base64, §13.6 magic bytes, §2 integer money; deps: T2). **Backend-only, web-agnostic — no
  HTTP router** (receipt-upload / admin-verify routes are T8/T10/T12). One new model + one wire +
  one migration + a new `services/payments/` package + a seed extension + two test files touched.
  **`models/payment.py`**: `Payment` (UUID PK, customer-facing money row) — `order_id` FK→order
  CASCADE **unique** (one row per order); `method` (`PaymentMethod` non-native enum, distinct
  CHECK name `payment_record_method` so it never collides with `order`'s `payment_method`);
  integer-dirham `amount` + `surcharge` (COD); nullable `provider_reference` (gateway/bank ref —
  the card stub's home), `receipt_url` (bank-transfer proof — **URL only**, §13.3), `verified_by`,
  `verified_at`. **It is a metadata sidecar (Q5): `Order.payment_status` stays the authoritative
  status column (§3)** — providers transition it, the sidecar carries the rest. Logged as a
  **modelling addition beyond §3's explicit column list** (see Deviations). `Order` gained a
  `payment` relationship (uselist=False, delete-orphan); registered in `models/__init__.py`.
  **Migration `e6f3a4b5c7d8`** (down_revision `d5e2f3a4b6c7`), hand-written additive: creates
  `payment` with a unique `order_id` index; drops in reverse. **`services/payments/` package**
  (every provider web-agnostic — mutates domain objects, raises domain errors; **the eventual
  HTTP surface maps them to 413/415**): `base.py` — `PaymentProvider` ABC (`method` attr; async
  `initiate(db, ctx)` / `verify(db, ctx, *, actor, reference=None)` / `refund(db, ctx, *, actor)`),
  dataclasses `PaymentContext` (bundles the already-loaded `order`+`payment` + resolved COD
  `cod_surcharge`/`cod_max_total` so no async relationship lazy-loads → `MissingGreenlet`) and
  `PaymentInitiation` (`status` + data-driven `instructions`), errors `PaymentError`/
  `OrderCapExceeded`/`UnsupportedReceiptType`/`ReceiptTooLarge`/`CardGatewayNotConfigured`/
  `InvalidPaymentState`, and a shared `stamp_status(ctx, status, *, actor)` (the paid/refunded
  bookkeeping in one place). `bank_transfer.py` — `initiate` reads the `payment.bank_transfer.*`
  **Setting** rows into `instructions` (Rule 4 — account details are data, never hardcoded) and
  sets `awaiting_verification`; **`save_receipt(storage, payment, *, data)`** size-guards
  (`_MAX_RECEIPT_BYTES` 10 MiB → `ReceiptTooLarge`), **sniffs magic bytes via the T6
  `core.imagetype.sniff_image`** (§13.6 → `UnsupportedReceiptType`), saves through the
  `StorageBackend` under `receipts/{order_id}/{uuid}.{ext}` and persists **only the URL** (§13.3);
  `verify` → `paid` + verifier/`provider_reference`, `refund` → `refunded`. `cod.py` — `initiate`
  rejects `grand_total > cod_max_total` (`OrderCapExceeded`, cap `None` = no cap) and applies the
  per-zone `cod_surcharge` handed in via the context (Q10 — resolved by the T5 shipping service,
  not read here). `pickup.py` — cash on pickup, surcharge-free, pending until collection.
  `card_stub.py` — inert seam: every op raises `CardGatewayNotConfigured`, but it is registered
  and selectable (§10 — a real gateway later touches only this file). `__init__.py` — the
  `get_payment_provider(method)` registry (one stateless singleton per method) + public re-exports.
  **Seed extension (`scripts/seed.py`):** four `payment.bank_transfer.*` Setting rows (bank name /
  account name / account number / IBAN — demo values; settings count 8→12; `SeedSummary.settings`
  derives from `len(_SETTINGS)`, no counter edit). **Design decisions:** providers web-agnostic
  (415/413 is the HTTP surface's job, asserted here as the raised domain error); Payment sidecar
  vs status-on-Order per Q5; COD terms passed in via context (decoupled from shipping internals).
  **Deferred:** receipt-upload + admin-verify HTTP routes and checkout wiring (T8/T10/T12);
  `Order.payment_status` ↔ `Payment` sync at those integration points; live card gateway; notifications
  (T7). Verified: `make lint` green (ruff + eslint); `make test` **152 green** (+13: registry
  returns the right impl per method; bank `initiate` surfaces Setting details + omits missing ones +
  sets awaiting_verification; `save_receipt` persists a **URL asserted not base64** + writes to a
  temp storage root, non-image → `UnsupportedReceiptType` with nothing written, oversize →
  `ReceiptTooLarge`; verify/refund transition `order.payment_status` + stamp verifier/ref; COD
  surcharge under cap / `OrderCapExceeded` over cap / no-cap allowed; pickup pending + zero
  surcharge; card stub present but `CardGatewayNotConfigured`; plus a model test — `payment` in the
  table set, UUID PK + unique `order_id`, integer money columns). **Migration round-trip:** the full
  5-migration chain applies to `nibras_scratch` (seed reports `settings: 12`), and `downgrade -1`
  drops `payment` then `upgrade head` re-adds it clean. **Live walkthrough** on the seeded scratch
  DB (read-only, rolled back): bank `initiate` returns the four Arabic/English account details from
  the Settings and sets `awaiting_verification`; `save_receipt` yields an `http://…/media/receipts/…`
  URL (not base64); `verify` → `paid` with `verified_by`/`TXN-42`; COD 1 000 000 under the 2 000 000
  cap applies a 5 000 surcharge / 3 000 000 over the cap raises `OrderCapExceeded`; pickup → pending
  surcharge 0; card → `CardGatewayNotConfigured`. No HTTP routes, no checkout writes (T8).

- **T5 (Phase 2) — Shipping service + options API + seed data** (2026-08-19). Activates the
  dormant T1 shipping rows: turns an address + the session cart into concrete shipping choices and
  their costs, so checkout (T8) can add shipping and offer COD (SPEC §10 zones × rates + pickup +
  COD, §11 admin-configured shipping data, §16 seed; deps: T1). Backend-only (checkout/shipping UI
  is T12). Three new files + one wire + a seed extension + one test file (+ seed-test updates).
  **`schemas/shipping.py`**: `ShippingOptionsRequest` (`city`/`region`, min_length 1),
  `ShippingOptionOut` (`rate_id`, locale-resolved `method`, `rate_type` string, `cost`,
  `free_above_threshold`), `CodInfoOut` (`surcharge`, `max_total`), `ZoneRefOut`
  (`id`/`code`/locale-resolved `name`), `ShippingOptionsResponse` (`zone`, `options`, `cod`,
  `subtotal`, `currency`) — reuses `CurrencyOut` from `schemas.pricing`. **`services/shipping.py`**
  (web-agnostic; router owns HTTP): `resolve_zone(db, *, city, region)` normalises (strip +
  casefold) the address and returns the first active zone whose `regions` JSONB list contains the
  city or region; **with no match it falls back to the active `is_default` zone (Q9)**, and with
  neither raises `NoShippingZone` (§13.1 — never silently returns nothing). `_rate_cost` computes
  the effective per-rate cost against the caller-supplied `subtotal`: **pickup → 0** (§10),
  **free_above_threshold → 0 once `subtotal >= free_above_threshold` else `price`**, **flat →
  `price`**. `_resolve_cod` resolves COD surcharge/cap with **per-zone column value winning, else
  the global `shipping.cod_surcharge`/`shipping.cod_max_total` Setting, else 0/None (Rule 4, Q10)**.
  `shipping_options(...)` assembles the response — active rates only, ordered by `(sort_order, id)`,
  names via the catalogue `_pick(ar, en, locale)`, currency via `pricing.resolve_currency`. **Every
  value comes from DB rows (Rule 4)** — no method name, price or threshold is hardcoded in the
  service. **`api/shipping.py`**: `APIRouter(prefix="/shipping", dependencies=[Depends(require_csrf)])`
  — `POST /options` (session-scoped, CSRF-guarded like the cart router; reuses `get_cart_owner` from
  `api/cart.py` + `get_redis_client`). **The goods `subtotal` is recomputed server-side from the
  session cart via `cart_service.price_cart` (Rule 2 — the free-above-threshold decision never
  trusts a client price);** an empty cart prices to 0. Read-only (no `db.commit()`; price_cart's
  flush is discarded at session close). Maps `NoShippingZone` → 404 `{"code": "shipping.no_zone"}`.
  Router wired in `main.py`. **Seed extension (`scripts/seed.py`):** two global COD Settings
  (`shipping.cod_surcharge` = 5 LYD, `shipping.cod_max_total` = 2000 LYD; settings count 6→8), an
  idempotent `_replace_shipping` (delete-by-`code` then insert) seeding **2 zones / 5 rates** — a
  regional **`tripoli`** zone (regions Tripoli/طرابلس, per-zone `cod_surcharge` 3 LYD overriding the
  global default) with **pickup (0) + flat (15 LYD) + free_above_threshold (15 LYD, free above 500
  LYD)**, and a **`national` default** zone (empty regions, `is_default=True`) with flat (25 LYD) +
  free_above_threshold (25 LYD, free above 800 LYD) — plus an idempotent `_upsert_coupon` (demo
  `WELCOME10`, percent 10, active). `SeedSummary` + the completion log gained
  `shipping_zones`/`shipping_rates`/`coupons`. **Design decisions** (following T1's resolved
  Q9/Q10): free-above-threshold basis = goods `subtotal` (pre-discount, matching the model comment
  and `PriceBreakdown.subtotal`); COD cap-vs-total *rejection* stays with T6/T8 — T5 only surfaces
  the surcharge/cap. **Deferred:** checkout re-price with the chosen shipping + COD cap enforcement
  (T6/T8); shipping/coupon admin CRUD UI (Q13); weight-based rates (Q9). Verified: `make lint` green
  (ruff + eslint); `make test` **139 green** (+14: service — zone match by region incl.
  case-insensitivity, national fallback, `NoShippingZone` when no default, pickup 0 + flat charge,
  free-above **boundary** at threshold−1/threshold/threshold+1, active-only + sort order, COD
  per-zone-over-global precedence, ar/en name resolution; API — options price the session cart with
  server-computed subtotal + currency, missing-CSRF 403; seed — 2 zones/5 rates/1 coupon incl. a
  pickup + a free_above rate + the coupon, idempotency set extended with the 3 tables). **Live
  walkthrough** on a freshly `scratch-reset` `nibras_scratch` (mutations via `dev-api-scratch`):
  guest session → add navy stole ×10 (subtotal 680.000 server-computed) → `POST /shipping/options
  {Tripoli}` → zone `tripoli`, **pickup cost 0**, **flat 15.000**, **free_above_threshold cost 0**
  (680.000 ≥ 500.000), `cod.surcharge 3.000` (per-zone) / `max_total 2000.000`, `currency LYD/1000`;
  `{Sabha}` (unmatched) → `national` default zone, `cod.surcharge 5.000` (global Setting fallback);
  a POST without `X-CSRF-Token` → 403. No checkout/order writes (T8), no shipping/checkout UI (T12).

- **T4 (Phase 2) — Cart API** (2026-08-18). The session-scoped cart HTTP surface a shopper uses
  before checkout (T8), turning the dormant T1 cart models + the T3 pricing formula into working
  add/read/mutate endpoints (SPEC §3 Cart/CartItem, §4 re-price, §13.1 re-validate, §13.2 never
  trust price, §12 locale; deps: T3). Backend-only (cart UI is T11). Three new files + one wire +
  one test file. **`schemas/cart.py`**: `AddItemRequest` (`variant_id`≥1, `quantity`≥1 default 1),
  `UpdateItemRequest` (`quantity`≥1 — removal is `DELETE`), `ApplyCouponRequest` (`code`), and the
  read model `CartItemOut` (id, variant/product ids, `product_slug`, locale-resolved
  `product_name`, `variant_sku`/`variant_attributes`, `quantity`, `unit_price`/`line_total`,
  itemised `components`) + `CartOut` (id, items, and the `PriceBreakdown` fields flattened:
  subtotal/discount/coupon_code/tax/shipping/grand_total/currency). Reuses `PriceComponent`/
  `CurrencyOut` from `schemas.pricing`. **`services/cart.py`** (web-agnostic; router owns HTTP):
  a `CartOwner` dataclass (`user_id` **or** `session_id`); domain errors `CartItemNotFound`/
  `VariantUnavailable`/`ItemNotPurchasable`/`InsufficientStock`/`EmptyCart` (coupon errors reuse
  `pricing.CouponError`). `get_or_create_cart` selects the owner's cart (keyed by `user_id`, else
  guest `session_id` with `user_id IS NULL`) with `items→variant→product` + `coupon`
  eager-loaded **and `populate_existing=True`** so a post-mutation reload refreshes the
  identity-mapped instance's collections (a default query does not overwrite already-loaded
  attrs — the bug that first returned stale/empty items); creates + re-selects when absent (a
  freshly-constructed object's relationships would lazy-load under async → `MissingGreenlet`).
  **Every mutation re-validates server-side (Rule 3 precursor, §13.1):** `_validate_variant`
  rejects a missing/inactive-product variant (`VariantUnavailable`), a non-`standard` product
  (`ItemNotPurchasable`, Q7), and `stock_qty < requested_qty` (`InsufficientStock`) — never
  silently corrected. `add_item` **merges** a repeat variant into one line and validates the
  *merged* quantity against stock (can't step past stock by re-adding). **Money is never taken
  from the client (Rule 2, §13.2):** `price_cart` rebuilds a `QuoteRequest` from the cart's
  variant lines (+ the stored coupon code) and re-prices through the sole `PricingService`
  (`pricing.quote`, `use_cache=False` so validation stock + priced money see the same fresh DB
  state), maps priced lines back to `CartItem`s by `variant_id`, and persists `unit_price`/
  `line_total` as **display caches only** (checkout re-prices). An empty cart short-circuits to
  zeroed totals + currency from the `currency.*` Settings (the quote endpoint needs ≥1 line).
  Coupon apply validates entirely through a full re-price (Rule 4) — an inapplicable code raises
  the specific `CouponError` and is **not** stored; on success the resolved `Coupon.id` is saved.
  Product names are locale-resolved via the catalogue `_pick(ar, en, locale)`. **`api/cart.py`**:
  `APIRouter(prefix="/cart", dependencies=[Depends(require_csrf)])` — `require_csrf` requires a
  session on every method and enforces the CSRF token on the unsafe ones (safe `GET` passes
  through), mirroring `api/admin/products.py`; a `get_cart_owner` dep derives `CartOwner` from
  `get_current_session_required` + the raw session cookie (authenticated → `user_id`, guest →
  `session_id`, Q12). Routes: `GET ""`, `POST /items` (201), `PATCH /items/{id}`,
  `DELETE /items/{id}`, `POST /coupon`, `DELETE /coupon` (each takes a `locale` query, default
  `ar`, returns `CartOut`). `_respond` maps domain errors to machine `{"code": …}`
  (`cart.variant_unavailable` 404 / `cart.item_not_purchasable` 422 / `cart.insufficient_stock`
  409 / `cart.item_not_found` 404 / `cart.empty` 422 / `pricing.CouponError`→`{code}` 422) **and
  commits once per request** — a single transaction covering the mutation + the persisted price
  caches; a mapped error commits nothing (the request-scoped `get_session` never commits on its
  own, so a rejected add leaves no partial cart). Router wired in `main.py`. **Deferred:**
  login-time guest→user cart **merge** (Q12's merge half — touches `api/auth.py`, outside T4's
  file list); coupon `used_count` increment (checkout commit, T8); `design_id` lines / configured
  pricing (Phase 3); shipping resolution (T5). Verified: `make lint` green (ruff + eslint);
  `make test` **125 green** (+15: totals-from-PricingService-not-request incl. `currency` echo,
  qty-merge, PATCH re-quotes across a tier boundary, remove, out-of-stock + merge-past-stock 409,
  non-standard 422, unknown 404, missing-item 404, coupon apply/remove reflected in
  discount/grand_total, invalid coupon 422 + not-stored, guest-cart persistence across requests,
  ar/en name resolution, missing-CSRF 403, no-session 401); `make test-fast` 50 green (cart tests
  are `@pytest.mark.db`). **Live walkthrough** on a freshly `scratch-reset` `nibras_scratch`
  (mutations via `dev-api-scratch`): guest session → `POST /cart/items {variant 1, qty 10}` →
  `unit 68000`/`line 680000`/`grand 680000`/`LYD` (server-computed tier); `GET /cart` returns the
  persisted line (commit works across requests — the bug the ASGI savepoint suite hid); PATCH
  qty→1 re-quotes to `75000`; variant 3 (stock 0) → 409 `cart.insufficient_stock`; variant
  999999 → 404 `cart.variant_unavailable`; a bogus coupon → 422 `pricing.coupon_not_found`; a
  POST without `X-CSRF-Token` → 403 `auth.csrf_invalid`; `GET /cart` with no cookie → 401
  `auth.not_authenticated`; `?locale=en` → "Classic Graduation Stole", `?locale=ar` →
  "وشاح تخرج كلاسيكي". No shipping (T5), checkout/order writes (T8), or cart UI (T11).

- **T3 (Phase 2) — PricingService + `POST /pricing/quote`** (2026-08-18). The sole server-side
  pricing formula (Rule 2 — the defining rule of Phase 2), which T4 (cart) and T8 (checkout) both
  call (SPEC §4 whole section, §2 integer money, §13.4 rate-limit, §14 pricing tests
  non-negotiable; deps: T1). Four new files + three wires + one test file. **`services/pricing.py`**:
  `quote(db, redis, request, *, use_cache=True, shipping_total=0) → PriceBreakdown` — per line
  loads a `VariantPricing` snapshot, rejects unknown/inactive product (`VariantNotFound`) and
  non-`standard` product (`ItemNotPurchasable`, Q7), computes `unit_price = tiered_unit_base +
  variant.price_delta` and `line_total = unit_price × quantity`; `subtotal = Σ line_total`; coupon
  discount; `tax = round_half_even(rate% × (subtotal − discount) / 100)` (shipping **not** taxed,
  Q2); `grand_total = subtotal − discount + tax + shipping_total`. **Tier semantics:**
  `_resolve_unit_base` returns the matching `PriceTier.unit_price` for the quantity band (Rule 4),
  falling back to `product.base_price` when a product has no tiers or the quantity lands in a gap
  (the seed's tier-less cap uses base; the classic stole's 75/68/60 ladder resolves by band). All
  arithmetic integer dirham; `_round_half_even(Decimal)` is the single rounding point (banker's,
  `ROUND_HALF_EVEN`), applied only at the fractional steps (percent discount, tax). **Coupon
  validation is entirely server-side (Rule 4, Q6)** in `_apply_coupon`: upper-cased code lookup,
  then existence / `is_active` / window (`starts_at`/`expires_at`) / usage cap
  (`used_count`≥`max_uses`) / `min_order_total` gate, each rejected with a distinct machine code
  (`pricing.coupon_not_found`/`_inactive`/`_not_yet_valid`/`_expired`/`_usage_exceeded`/
  `_min_order_not_met`/`_invalid_value`) — never silently dropped (§13.1); percent =
  `round_half_even(value × subtotal / 100)` with the 0–100 range validated here (a `value > 100`
  percent is rejected as `pricing.coupon_invalid_value`, not silently capped — the DB only guards
  the sign, per the `Coupon` model note; range is the PricingService's job, Rule 4), fixed =
  `value` dirham, both capped at subtotal (no negative goods). **Itemised
  breakdown (§4):** each `QuoteLineOut` carries per-unit `components` (message keys
  `pricing.component.base` + `pricing.component.variant` when the delta ≠ 0) summing to
  `unit_price`, architected so the §4 configured-stole surcharges join as extra components in
  Phase 3 without a rewrite; the order-level `subtotal/discount/tax/shipping/grand_total` are the
  second itemisation tier. **Resolves the Phase-1 "two backend currency sources" gap (Q2):**
  `_minor_unit_scale`/`_currency_code`/`_tax_rate_percent` read the `currency.minor_unit_scale`/
  `currency.code`/`tax.rate_percent` **Setting** rows (Rule 4), falling back to `core.config` only
  when a row is absent — the Setting is now the authoritative backend money source, `core.config`
  the build-time frontend mirror; the response echoes `currency {code, minor_unit_scale}`.
  **Redis read-through cache (§4 "cache inventory lookups"):** `load_variant_pricing` caches the
  per-variant snapshot at `pricing:variant:{id}` (TTL `pricing_cache_ttl_seconds`, default 60s);
  misses aren't cached; **checkout (T8) passes `use_cache=False`** so the money-committing step
  always re-prices from the authoritative DB (the cache serves only the cheap, idempotent display
  quote). **`schemas/pricing.py`**: `QuoteLineRequest` (`variant_id`≥1, `quantity`≥1, `item_type`
  Literal `"standard"` mirroring §4 — Phase 3 adds `"design"`; the product's DB `type` is the
  authoritative check), `QuoteRequest` (`lines` min_length 1 + optional `coupon_code`),
  `PriceComponent`/`QuoteLineOut`/`CurrencyOut`/`PriceBreakdown`. **`core/ratelimit.py`**: minimal
  reusable `RateLimiter.hit(key, *, limit, window_seconds)` — a **fixed-window** counter (`INCR` +
  first-hit `EXPIRE`, atomic, no Lua so it runs under `fakeredis`); a smoother token-bucket is
  deferred to Phase-7 hardening. **`api/pricing.py`**: `POST /pricing/quote` (public,
  unauthenticated, idempotent, **no CSRF** — writes no DB state), rate-limited by client IP first
  (429 `pricing.rate_limited`), then maps `VariantNotFound`→404, `ItemNotPurchasable`→422,
  `CouponError`→422 `{code}`. **Wires:** `deps.get_redis_client` (per-request Redis client, single
  test-override point for both cache + limiter), router included in `main.py`, config keys
  `pricing_cache_ttl_seconds`/`quote_rate_limit_max`/`quote_rate_limit_window_seconds` (+ `.env.example`).
  No cart persistence (T4), shipping resolution (T5), checkout/order writes (T8) or configured-stole
  surcharges (Phase 3). Verified: `make lint` green; `make test` **110 green** (+30: `_round_half_even`
  half-even cases incl. 0.5→0/1.5→2/2.5→2, fixed-window `RateLimiter`, tier boundaries at each
  `min_qty`/`max_qty` edge + open-ended top + tier-less base fallback, variant-delta folding +
  component sum, all six coupon rejections + percent/fixed/min-order apply, tax half-even + tax on
  discounted-base-not-shipping invariant, currency from Settings, cache-hit-serves-stale-until-
  `use_cache=False`, and the endpoint 200/404/422/429 paths); `make test-fast` runs the two pure
  units DB-free. **Live walkthrough** on a freshly `scratch-reset` `nibras_scratch` (read-only
  quotes, `dev-api-scratch`): the classic stole (variant ids 1/2/3) prices at qty 1/10/50 →
  unit 75000/68000/60000 following the ladder, gold (delta 5000) qty 1 → 80000 with `base`+`variant`
  components, tax 0 (seeded rate 0), breakdown sums to grand_total; a bogus `coupon_code` → 422
  `pricing.coupon_not_found`, unknown `variant_id` → 404 `pricing.variant_not_found`, and 62 rapid
  quotes trip 429 `pricing.rate_limited` (fixed window shared across the IP's requests).

- **T2 (Phase 2) — Order models + migration** (2026-08-18). The order-domain models T8 checkout
  freezes into, T9 tracking reads (guest lookup order_number + phone), and T10 admin
  filters/transitions (SPEC §3 Order/OrderItem/OrderEvent, §8 status machine, §2 integer money,
  §13.8 phone, §10 waybill; deps: T1). **Models + additive migration + metadata tests only** — no
  checkout service, number generation or transition validator (T8/T10). One new file + one wire +
  one migration + tests. **`models/order.py`**: `Order` (UUID PK; nullable `user_id` FK→user
  `SET NULL` for guests; unique `order_number` [NB-YYYY-NNNN generated in T8, model only uniques
  it]; frozen customer snapshot `customer_name`/`customer_email`/`customer_phone` [§13.8 lookup];
  `language` for template/numeral selection [§12/Q4]; `shipping_address` **JSONB frozen snapshot**
  [null for pickup — never dereferences the live `address` table]; frozen `shipping_method` string
  [data-driven rate label, not an enum — Rule 4]; `waybill_number` [§10]; totals `subtotal`/
  `shipping_total`/`tax`/`discount`/`grand_total` integer dirham [`shipping_total` names §3's
  "shipping" money col distinct from `shipping_method`]; `status`/`payment_method`/`payment_status`
  non-native enums), `OrderItem` (UUID PK; `order_id` FK CASCADE; `product_variant_id`/`design_id`
  **no-FK reporting refs** so order history survives a variant hard-delete [T6]; **frozen JSONB
  snapshots** `product_snapshot` + `design_json` [null in Phase 2, §6] + `price_breakdown` [§4] so
  orders never dereference live catalogue [§3]; `quantity` CHECK >0, frozen `unit_price`/
  `line_total`), `OrderEvent` (**integer PK** — append-only audit log reached via its parent;
  `order_id` FK CASCADE; nullable `from_status` + `to_status` OrderStatus enums with **distinct
  enum names** [`order_event_from_status`/`_to_status`] so the two CHECKs don't collide in one
  table; `actor`, nullable `note` [mandatory-on-cancel enforced by the T10 service, not the DB]).
  Enums (`OrderStatus` = **the whole §8 machine**, Q3 — standard orders skip proof/production but
  the states stay dormant in the enum; `PaymentMethod` bank_transfer/cash_on_delivery/
  cash_on_pickup/card [T6 stub]; `PaymentStatus` awaiting_verification/pending/paid/failed/refunded)
  are structural VARCHAR+CHECK like `ProductType`/`UserRole`. **Payment stays the two §3 columns on
  Order — the dedicated `Payment` table (Q5) is T6, not here.** Migration `d5e2f3a4b6c7`
  (down_revision `c4d1e2f3a5b6`), hand-written additive: creates order → order_item → order_event,
  drops in reverse; `status`/`payment_status` carry `server_default` `'draft'`/`'pending'` matching
  the models (the reserved word `order` is auto-quoted, like the existing `user` table). Verified:
  `make lint` green; `make test` **80 green** (+6: table set incl. the 3 new tables, money columns
  integer incl. order totals, UUID PKs on Order/OrderItem + integer PK on OrderEvent, OrderItem
  snapshot columns are JSONB, order_number unique, quantity CHECK, status/payment enums constrained
  non-native with full value sets incl. the §8 list); the session `alembic upgrade head` fixture
  applies the migration to `nibras_test` with **no order_event CHECK collision**. **Live migration
  round-trip:** on `nibras_dev`, `downgrade -1` drops exactly order/order_item/order_event with T1
  + Phase-1 data intact (4 products) then `upgrade head` re-applies; the full `downgrade base` →
  `upgrade head` 4-migration chain round-trips clean on the scratch DB. **CHECK spot-check**
  (per-savepoint raw inserts on scratch): omitting status/payment_status fills the `draft`/`pending`
  server defaults; a bogus `status`/`payment_status`/`to_status` or `order_item.quantity=0` →
  `CheckViolationError`; a valid order_item and an `order_event` (draft→awaiting_payment, exercising
  both status CHECKs) are accepted. No checkout/pricing/API (T3+), no Payment table (T6).

- **T1 (Phase 2) — Cart, Coupon and Shipping models + migration** (2026-08-18). First Phase-2
  task: the ORM subset every later Phase-2 task builds on (SPEC §3 Cart/CartItem/Coupon/
  ShippingZone/ShippingRate, §2 integer money, §10 shipping/COD, §13 guest carts; deps: Phase-1
  T3 models). **Models only — no pricing math, API or seed** (Rule 2 dormant; columns store
  values). Two new files + one wire + one migration + tests. **`models/cart.py`** (customer-facing
  → UUID PKs): `Cart` (nullable `user_id` FK→user, nullable `session_id` = Redis session id for
  guests, nullable `coupon_id` FK→coupon `SET NULL`; CHECK `ck_cart_owner_present` = a cart always
  has a user **or** a session — Q12) and `CartItem` (`cart_id` FK CASCADE; nullable
  `product_variant_id` FK→product_variant CASCADE so a hard-deleted variant (T6) removes the line
  and never leaves both XOR sides null; `design_id` + `personalization_set_id` **dormant nullable
  UUIDs, no FK** — Design is Phase 3, PersonalizationSet is Phase 6; `quantity` default 1;
  nullable `unit_price`/`line_total` integer-dirham **server-computed display caches**, never
  trusted — Rule 2). CartItem CHECKs: `ck_cart_item_variant_xor_design`
  (variant XOR design, written whole so it stays correct when design lines arrive) +
  `ck_cart_item_quantity_positive`. **`models/commerce.py`** (admin-configured rule tables →
  integer PKs like the catalogue): `Coupon` (Q6 fields — `code` unique, `discount_type`
  non-native enum `percent|fixed_amount`, `value` BigInteger canonical-by-type [percent = whole
  int 0–100; fixed = dirham], `min_order_total`/`max_uses`/`used_count`/`starts_at`/`expires_at`/
  `is_active`; CHECK `value >= 0` — window/uses/percent-range validation is the T3 PricingService's
  job, Rule 4), `ShippingZone` (`code` unique natural key for idempotent T5 seed; bilingual
  `name_ar/en`; `regions` JSONB list the T5 service matches an address against — Rule 4;
  `is_default` fallback/national zone — Q9; per-zone `cod_surcharge`+`cod_max_total` dirham,
  nullable → global-Setting fallback — Q10; `is_active`), `ShippingRate` (`shipping_zone_id` FK
  CASCADE; bilingual method name; `rate_type` non-native enum `flat|free_above_threshold|pickup`
  — Q9, weight-based deferred; `price` dirham default 0 [pickup=0]; nullable `free_above_threshold`;
  `sort_order`; `is_active`). Both new enums are structural (VARCHAR+CHECK, like `ProductType`/
  `UserRole`), not the colour/method/price business data Rule 4 governs. **`models/__init__.py`**
  registers all five models + the two enums. **Migration** `c4d1e2f3a5b6` (down_revision
  `f3a9c2e17b04`), hand-written additive: creates coupon → shipping_zone → shipping_rate → cart →
  cart_item (parents first), drops in reverse; CHECK constraints mirror the model `__table_args__`.
  **Resolved Phase-2 ambiguities this session:** Q9 (rate types = flat/free_above_threshold/pickup;
  defer weight_based), Q10 (COD surcharge/cap columns on ShippingZone), Q12 (add `Cart.session_id`).
  Additions beyond §3's bare column lists (`Cart.coupon_id`/`session_id`, `ShippingZone.regions`/
  `is_default`/COD cols) **realise §10/§13** — not spec deviations. Verified: `make lint` green
  (ruff + eslint); `make test` **74 green** (+5 model tests: table set exact incl. the 5 new
  tables, money columns integer, UUID PKs on Cart/CartItem, integer PKs on the rule tables, the
  XOR/quantity/owner CHECKs present by name, discount/rate types are constrained non-native enums,
  shipping bilingual pairs); the session-scoped `alembic upgrade head` fixture applies the migration
  to `nibras_test`. **Live migration round-trip:** on `nibras_dev`, `alembic downgrade -1` drops
  exactly the 5 tables with Phase-1 data intact (4 products preserved) then `upgrade head`
  re-applies; on the disposable scratch DB the full `downgrade base` → `upgrade head` 3-migration
  chain round-trips clean (0 tables at base, rebuilt to head). **CHECK spot-check** (per-savepoint
  raw inserts on scratch): a cart_item with neither/both of variant+design → `CheckViolationError`,
  `quantity=0` → rejected, a cart with no owner → rejected, `coupon.value < 0` → rejected, and a
  valid design-branch line (quantity=2) is accepted. No API/service/seed (T3/T4/T5), no order models
  (T2).

- **T11 — Clean-checkout verification + docs + BUILD_STATE** (2026-08-15). The Phase-1
  closing task (SPEC §15 Phase-1 acceptance + §16 deliverables; deps: all of T1–T10). **No
  application/model/migration code** — docs + one Makefile target + full end-to-end
  verification. **Makefile:** added a `build` target (`build → build-web → cd frontend &&
  npm run build`) closing §16's "build" deliverable (`next build` compiles without the API up
  — Phase-1 pages are dynamic/SSG); added to `.PHONY` + `make help`. Backend has no compile
  step. **Docs finalised:** `README.md` quickstart fixed (`cp .env.example .env` →
  `cp backend/.env.example backend/.env` — the template moved to `backend/` in T2/T4; a root
  `.env.example` never existed — plus the optional `frontend/.env.example` → `.env.local`
  line). `SETUP.md` gained a frontend-env step (optional: `NEXT_PUBLIC_*` fall back to
  localhost:8000/LYD/1000 via `lib/config.ts` + `lib/api/client.ts`, required only when the
  API host/currency differ), an OpenAPI note (`/openapi.json` + `/docs`), a scratch-walkthrough
  pointer (`scratch-reset` + `dev-api-scratch`, CONVENTIONS §3), `build` in the targets list,
  and a rewritten "Phase note" (Phase 1 complete — every target functional, acceptance passes).
  `.env.example` (backend + frontend) reviewed — every key already documented, no change.
  **Verified — static:** `make lint` green (ruff + eslint incl. the Rule-5 physical-class
  ban), `make test` **69 green** (unchanged — no backend code), `make build` compiles (11
  routes; `/ar`+`/en` SSG, category/product/admin-edit dynamic ƒ). OpenAPI exposed:
  `/openapi.json` → 200 (openapi 3.1.0, 17 paths), `/docs` → 200. **Verified — live §15
  acceptance walkthrough** on a freshly `scratch-reset` `nibras_scratch` (5 cat / 4 prod),
  **all mutations against the scratch API** (`dev-api-scratch`; a pre-existing dev-api held
  :8000, so scratch ran on :8001 and `dev-web` was pointed at it — dev-api left untouched,
  CONVENTIONS §3): `/ar` renders `<html dir="rtl">` + the Arabic category tree; admin logs in
  (`role=admin`, csrf minted); `POST /admin/products` **without** `X-CSRF-Token` → **403**,
  **with** it → **201**; the new product appears in the public active category list (1→2) and
  on `/ar/category/…`; its page switches to `/en/product/…` as `<html dir="ltr">` with the
  English name and `LYD 90.000` (Western numerals, display-only — Rule 2). Closes the
  admin→storefront §15 loop through the real SSR render. No new deferrals introduced; the
  Bruno/Postman collection and `ARCHITECTURE.md` (§16) stay deferred (see Known gaps).

- **T10 — Admin frontend: login + product CRUD UI** (2026-08-15). Closes the core Phase-1
  §15 acceptance loop — an admin logs in, creates a product, and it appears on the T9
  storefront (SPEC §11, §12; deps T4 + T6 + T8). Frontend-only; no backend change (T4 auth +
  T6 admin CRUD already shipped). **Data layer** (`lib/api/`): `auth.ts` (Zod
  `meResponse`/`authResponse` mirroring `schemas/auth`, `getMe`/`login`/`logout`; exports
  `CSRF_HEADER="X-CSRF-Token"` — a wire constant matching `settings.csrf_header_name`);
  `admin.ts` (Zod mirror of `schemas/admin_catalogue` incl. `productTypeSchema` enum, bilingual
  passthrough with `is_active`+stock; `listAdminProducts`/`getAdminProduct`/`createProduct`/
  `updateProduct`/`deactivateProduct`/`replacePriceTiers`/`uploadImage`/`deleteImage` — every
  mutation replays the CSRF token via `jsonInit`; upload sends `FormData` with **no**
  Content-Type so the browser sets the multipart boundary); `queries.ts` gained `meQuery`
  (`retry:false`), `adminProductsQuery`, `adminProductQuery(id)`. All mutations reuse the T8
  `apiFetch` (`credentials:"include"` → httpOnly cookie); 204 routes parse with `z.unknown()`.
  **Auth is client-side, not SSR prefetch** (admin is interactive + gated): `lib/hooks/useAuth`
  wraps `meQuery` → `{me,isAdmin,isPending,csrfToken}` (`isAdmin = role==="admin" && !is_guest`);
  `csrf_token` from the single `["me"]` query is the one source every mutation reads.
  `lib/hooks/useApiErrorMessage` maps a backend `ApiError.code` → `Admin.errors.<code
  dots→underscores>` with a `generic` fallback (no user-facing literals). **Money**: added
  `minorUnitsToMajor`/`majorToMinorUnits` to `lib/format/numerals` — form fields show LYD
  (major), the wire stays integer dirham; commented as view-layer parsing, **not** pricing math
  (Rule 2 — no formulas/tiers/totals client-side). **Components** (`components/admin/`, logical
  Tailwind only — T8 lint ban holds): `RequireAdmin` (client guard → redirects non-admins to
  `/admin/login`; UX only, API is the real authority), `AdminNav` (logout mutation →
  invalidate `["me"]` → login), `LoginForm` (login → invalidate `["me"]` → `/admin`; already-admin
  skips), `ProductTable` (`adminProductsQuery`; all products incl. inactive, name by active
  locale, price via `formatMoney`, active/inactive badge), `ProductForm` (create/edit; inner
  `ProductFields` initializes state from the loaded row; bilingual pairs with per-field `dir`,
  category `<select>` from the **public** `getCategories` tree flattened — no new admin category
  endpoint, type `<select>` from `productTypeSchema.options`, base_price in LYD; create → POST →
  redirect to edit route so tiers+images have an id), `PriceTierEditor` (editable ladder →
  `replacePriceTiers` PUT-whole-set; ladder validity is the server's job → 422
  `admin.price_tier_invalid` localized), `ProductImageManager` (multipart upload + delete,
  URL-only never base64). **Pages** (`app/[locale]/admin/`): `login/page`, `page` (list),
  `products/new/page`, `products/[id]/page` — thin server components (`setRequestLocale` +
  locale guard) wrapping the client components; guarded ones wrap `RequireAdmin`+`AdminNav`.
  Messages `ar.json`/`en.json` gained an `Admin` namespace (Arabic authored primary): login,
  nav, list, form labels, `type.*`, tiers/images sections, and `errors.*` mapping every relevant
  code. **Variant CRUD UI deferred — backend-complete / UI-deferred** (the T10 file list names
  bilingual fields + price tiers + image upload, not variants; T6 API stays ready). *Still unbuilt
  as of 2026-09-02 — see "Known gaps / deferred"; the original "a later task (or Phase 2) can add
  the editor" named no owner and Phases 2-6 passed without one.* Verified: `make lint` green (ruff + eslint
  incl. Rule-5 ban), `npm run typecheck` clean, `next build` compiles (admin list/login/new SSG
  per-locale, `products/[id]` dynamic ƒ), `make test` **69 green** (unchanged — no backend
  code); **live** (seeded `nibras_dev`, running API): `POST /auth/login` as the seeded admin →
  session cookie + csrf; `POST /admin/products` with `X-CSRF-Token` → 201 and the product
  appears in the public active-only category list; the same POST **without** the header → 403
  `auth.csrf_invalid` (the §15 loop + the CSRF guard the UI depends on). No variant UI, no
  category CRUD, no orders/cart (Phase 2), no configurator (Phase 3).

- **T9 — Storefront pages: category, product list, product detail, language switch**
  (2026-08-15). The first user-visible slice and the core Phase-1 acceptance loop (SPEC §15;
  deps T5 + T8). **Backend (small, for the currency guard):** new public `GET /meta`
  (`api/meta.py`, wired in `main.py`) exposing `{currency:{code,minor_unit_scale},
  default_locale, locales}` from **config** (build-time, not DB Setting rows — currency is
  build-time config for now); `tests/test_meta.py` (2, non-db). **[Audit follow-up, 2026-08-19:**
  `/meta` now resolves currency through `pricing.resolve_currency` — the `currency.*` **Setting**
  rows with a `core.config` fallback, the same precedence `PricingService` uses — so `/meta` and
  every priced quote can never disagree on the scale. `test_meta.py` is now db-backed (3 tests:
  config fallback, Setting precedence, unauthenticated).**] No config/env change needed —
  `currency_code`/`currency_minor_unit_scale` + `CURRENCY_CODE`/`CURRENCY_MINOR_UNIT_SCALE`
  already existed. **Frontend data layer:** `lib/api/query-client.ts`
  (`makeQueryClient`/`getQueryClient` — browser singleton) + `lib/api/server-query.ts`
  (`getServerQueryClient = cache(makeQueryClient)`, per-request so a page and its
  `generateMetadata` share one fetch); `providers.tsx` refactored onto it; `lib/api/queries.ts`
  (`queryOptions` factories reusing the T8 fetchers, locale-scoped keys); `lib/api/meta.ts`
  (Zod + `getMeta`); `lib/api/guard.ts` (`fetchOrNotFound` → Next `notFound()` on `ApiError`
  404). **SSR pattern:** each page `getServerQueryClient()` → `fetchQuery`
  (throws → not-found) / `prefetchQuery` → `<HydrationBoundary state={dehydrate}>` → a client
  view in `<Suspense>` using `useSuspenseQuery` (all server data via TanStack Query,
  CONVENTIONS §4). **Formatting:** `lib/config.ts` (single reader of `NEXT_PUBLIC_CURRENCY_*`)
  + `lib/format/numerals.ts` — `formatMoney(minorUnits, {locale, numeralSystem})` /
  `formatNumber` via `Intl.NumberFormat('ar-LY'|'en-LY', {numberingSystem})`; **no component
  reads the scale or calls Intl directly**; the core takes an **explicit `numeralSystem`** so a
  future preference toggle is an addition, not a refactor (Phase-1 caller derives it from
  locale). **Pages** (`app/[locale]/`): `page.tsx` (**replaces the T8 probe** → home category
  tree; `dynamic="force-dynamic"` so the build doesn't need the API — static/CDN caching is
  Phase 7, matching T5), `category/[slug]/page.tsx`, `product/[slug]/page.tsx`
  (+`generateMetadata` from `meta_title`/`name`), `not-found.tsx` (localized). **Components**
  (`components/`, logical props only — T8's ESLint ban enforces it): `SiteHeader` (site name →
  home + `LanguageSwitch`), `LanguageSwitch` (next-intl `usePathname` locale-stripped + `Link`
  with the other locale → preserves route), `CategoryBrowser`/`ProductList`/`ProductCard`/
  `ProductDetailView` (`useSuspenseQuery`; price as **display-only** hint via `formatMoney`,
  Rule 2; variants show the derived `availability` band label, never stock; price-tier table),
  `CurrencyEnvCheck` (**dev-only**, mounted only when `NODE_ENV!=='production'`: fetches `/meta`
  once, `console.error` on code/scale drift). Messages `ar.json`/`en.json` gained
  `Common`/`Home`/`Category`/`Product`(incl. `availability.*`)/`NotFound` (Arabic primary; T8
  probe keys dropped); `frontend/.env.example` gained the two `NEXT_PUBLIC_CURRENCY_*` keys.
  Verified: `make lint` green (ruff + eslint incl. the physical-class ban), `npm run typecheck`
  clean, `next build` compiles (home dynamic, category/product `ƒ`), `make test` **69 green**
  (+2 meta); **live** (`make seed` on `nibras_dev`, uvicorn + `next start`): `/ar` home renders
  `dir="rtl"` + the Arabic category tree; a category lists a product card with an Arabic-Indic
  LYD price; the product page shows metadata title + availability bands; switching to `/en/
  product/<slug>` keeps the same product with `dir="ltr"`, English content, Western numerals
  (`LYD 75.000`) and price tiers; unknown slug → 404 + localized "الصفحة غير موجودة"; the
  `/ar` product page's switch link targets `/en/product/<slug>`. No pricing math (Phase 2), no
  cart (Phase 2), no admin UI (T10).

- **T8 — Frontend foundation: i18n, RTL, Tailwind, providers, API client** (2026-08-14).
  Stood up the Next.js frontend the storefront (T9) and admin UI (T10) build on (SPEC §1,
  §12, §14; deps T1). Verified stack: next 15.5.23, next-intl 3.26.5, @tanstack/react-query
  5.101.4, tailwindcss 3.4.19, zod 3.25.76 — **no new npm deps** (T1's pins intact).
  **i18n/routing** (`frontend/i18n/`): `routing.ts` is the single source of truth —
  `defineRouting({locales:['ar','en'], defaultLocale:'ar', localePrefix:'always'})` +
  `isValidLocale` type guard (next-intl 3.x has **no** `hasLocale` — that's v4; validate
  against the routing list) + `localeDirection` (ar→rtl else ltr — one map, not scattered
  conditionals); `request.ts` (`getRequestConfig` loads `messages/${locale}.json`, unknown
  locale falls back to Arabic — SPEC §12); `navigation.ts` (`createNavigation` Link/redirect/
  usePathname/useRouter for T9's route-preserving language switch); `middleware.ts`
  (`createMiddleware(routing)` — `/` **307-redirects by `Accept-Language`**, matcher excludes
  api/_next/static). **Config**: `next.config.mjs` wraps `createNextIntlPlugin('./i18n/
  request.ts')`; `tailwind.config.ts` (content globs + font-variable stacks — logical
  utilities `ms-/me-/ps-/pe-/start-/end-` are Tailwind core, no plugin); `postcss.config.mjs`;
  `app/globals.css` (@tailwind layers). **Fonts** (`app/fonts.ts`): **Cairo** (Arabic) +
  **Inter** (Latin) via `next/font/google` — self-hosted at build, never CDN at runtime
  (§5.8-6); these are UI chrome only, distinct from the Phase-3 `DesignFont` canvas binaries.
  **Layout** (`app/[locale]/layout.tsx`): `generateStaticParams` (both locales SSG), awaits
  Next-15 async `params`, `notFound()` on bad locale, `setRequestLocale`, `<html lang dir>`
  per locale with font vars, wraps `NextIntlClientProvider` + `Providers`; `generateMetadata`
  pulls title/description from messages (minimal SEO — Q8). **Providers** (`app/providers.tsx`,
  `'use client'`): one lazily-created `QueryClient` — all server data via TanStack Query, never
  duplicated elsewhere (CONVENTIONS §4). **Typed API client** (`lib/api/`): `client.ts`
  `apiFetch<S extends ZodTypeAny>(path, schema) → z.output<S>` sends `credentials:'include'`
  (httpOnly session, §13.7), validates against Zod, throws `ApiError(status, code)` surfacing
  the backend's machine `{detail:{code}}` (client localizes — no literals); `catalogue.ts` Zod
  schemas mirror the T5 Pydantic contract (recursive `CategoryNode` via `z.lazy`;
  `publicVariant` carries `availability`, **no** stock — §13; prices plain integer dirham,
  display-only, Rule 2) + fetchers `getCategories`/`getCategoryProducts`/`getProduct`
  (locale-parameterised; API mounts routes with **no** `/api` prefix). **Rule 5 enforced by
  lint, not convention**: `eslint.config.mjs` adds `no-restricted-syntax` banning physical
  Tailwind classes (`ml-/mr-/pl-/pr-/left-/right-/text-left/text-right`) in `className` —
  **string and template literals** (variant/`!`/negative prefixes handled; `text-red-*` etc.
  not tripped) with a Rule-5 message. **Foundation probe** `app/[locale]/page.tsx` (commented
  "replaced by T9"): renders only site name + active locale + resolved `dir` + one Arabic/one
  Latin sample line — no nav/layout/data. Messages `ar.json`/`en.json` (Metadata/Common/Home,
  Arabic authored primary, no orphan keys). `frontend/.env.example` documents
  `NEXT_PUBLIC_API_BASE_URL` (Next reads env from `frontend/`, per the T2 decision; copy to
  `.env.local`); `.gitignore` gains `*.tsbuildinfo`. Verified: `make lint` green (ruff + new
  eslint), `npm run typecheck` clean, the Rule-5 ban **fires** on a deliberate `ml-4`/
  `text-right` then clean after revert, `make test` 67 green (unchanged — no backend code),
  `next build` compiles + prerenders `/ar`+`/en` static, and live (`next start` + curl): `/`
  **307→/en** for `Accept-Language: en` / **→/ar** for `ar`, `/ar`→`dir="rtl"`, `/en`→
  `dir="ltr"`, Arabic site name renders from the message file. Storefront/admin pages (T9/T10),
  Zustand (Phase 3), sitemap/robots/JSON-LD (Phase 7) out of scope. **Known nit:** `next build`
  warns the Next ESLint plugin isn't in the flat config (we ship our own rules and don't pull
  `eslint-config-next`, to keep T1's dep set) — benign.


- **T7 — Seed script** (2026-08-14). A browsable Arabic-first demo shop (SPEC §16; deps
  T3 + T4 for the admin user). One new file `backend/scripts/seed.py` (the `make seed`
  target already pointed here) + `tests/test_seed.py` (4 db-marked). Structured as a
  testable core + CLI wrapper: **`seed_all(db)` runs in the caller's transaction and is
  idempotent** — parents get-or-created by natural key (`Category`/`Product` by `slug`,
  `User` by `email`, `Setting` by `key`, fields refreshed on re-run), each product's
  children (images/tiers/variants) **replaced wholesale** (delete-by-`product_id` then
  insert), so `make seed` re-runs without duplicating rows or tripping a unique constraint;
  `main()` wraps it with `SessionLocal` + commit + `engine.dispose()`. **Money never floats
  (§2):** prices declared in whole LYD and converted by `_dirham()` using
  `settings.currency_minor_unit_scale` (single source of truth — no literal `1000`, Decimal
  arithmetic). **Business values are data, not code (Rule 4):** seeds six `Setting` rows
  (`currency.code`, `currency.minor_unit_scale`, `tax.rate_percent`, `tax.vat_number`,
  `shop.hours`, and **`inventory.low_stock_threshold`** — the exact key T5's
  `services/catalogue.py` reads to band availability). Content is Arabic-primary (Rule 5):
  5 categories (nested `أوشحة التخرج` root → configurable/ready-made, plus printing +
  accessories) and 4 products spanning **every `ProductType`** — `configurable`
  (وشاح قابل للتصميم), `upload` (طباعة تصميم جاهز), and two `standard` (كلاسيكي stole +
  cap). The classic stole carries 2 images, a 3-tier ladder, and 3 colour variants whose
  `stock_qty` spans 40/3/0 so T5 resolves in/low/out banding. **Image URLs are plain
  strings under `storage_local_base_url`, never base64 (§13.3)**; no pricing math (Rule 2 —
  tiers are stored data only). Admin user is `hash_password`d argon2, `role=admin`, email/
  password from env (`SEED_ADMIN_EMAIL`/`SEED_ADMIN_PASSWORD`, dev defaults echoed via
  `print`, not the redacting logger). Tests assert the nested tree, one product per type,
  images/tiers/variants + a coherent ladder, admin with a `verify_password`-checkable hash,
  the settings incl. the threshold, integer money, and **idempotency** (run twice → stable
  counts, single admin row). Verified: `make lint` clean, `make test` 67 green (4 new);
  live `make seed` on `nibras_dev` ran twice with identical counts (5/4/4/5/8/6) and the T5
  read service resolves the Arabic tree + banded variants (كحلي→in, ذهبي→low, عنابي→out).
  No frontend (T8+), no configurator-inventory seed, no orders.

- **T6 — Admin product CRUD API** (2026-08-14). The admin write surface the storefront and
  admin UI (T10) build on (SPEC §11 catalogue CRUD incl. price tiers; deps T3+T4). Four new
  files + one wire: `schemas/admin_catalogue.py`, `services/admin_catalogue.py`,
  `api/admin/products.py` (router under `api/admin/`), `core/imagetype.py`; router included in
  `main.py`. **Every route is admin-guarded at the router level** —
  `dependencies=[Depends(require_role(UserRole.admin)), Depends(require_csrf)]` (reuses T4's
  `deps.py`; `require_csrf` early-returns on the safe GETs). Endpoints (`prefix="/admin/products"`):
  products `GET ""` (list all, **active + inactive**), `POST ""` (201), `GET /{id}`,
  `PATCH /{id}` (partial, `model_dump(exclude_unset=True)` so untouched columns survive),
  `DELETE /{id}` (**deactivate** — soft `is_active=False`, returns the product; never a hard
  delete, since Phase-2 orders snapshot catalogue rows); images `POST /{id}/images` (multipart)
  + `DELETE /{id}/images/{image_id}` (204); `PUT /{id}/price-tiers` (replace whole ladder);
  variants `POST /{id}/variants` + `PATCH`/`DELETE /{id}/variants/{variant_id}`.
  **Admin representation is a separate schema from the public one** (`schemas/catalogue`):
  bilingual passthrough (both `*_ar`/`*_en`, not locale-resolved), exposes `is_active` and
  variant `stock_qty`, includes inactive rows — the storefront view is unfit for an edit form.
  **Image upload never stores base64 (§13.3) and validates by magic bytes, not extension
  (§13.6):** `core/imagetype.sniff_image` inspects leading bytes (PNG/JPEG/WebP/GIF) → unknown
  content = 415 `admin.unsupported_image_type`; bytes are saved via the T2 `StorageBackend`
  (`get_storage()`) under `products/{id}/{uuid}.{ext}` and only the returned URL is persisted;
  >10 MiB = 413. Money passed straight through as integer dirham — **no pricing math (Rule 2)**;
  `base_price`/`unit_price` validated `>= 0`, `price_delta` signed. Price-tier `PUT` validates a
  coherent, non-overlapping ladder (only the top tier open-ended; gaps allowed) — data integrity,
  not pricing → 422 `admin.price_tier_invalid`. All errors are machine `{"code": "admin.…"}`
  (slug/sku uniqueness double-guarded: explicit pre-check + `IntegrityError` fallback). Services
  stay web-agnostic (storage/multipart live in the router; the service handles DB rows and
  returns the image URL for the router to drop from storage on delete). Tests
  (`tests/test_admin_products.py`, 12, all db-marked): guard trio (401 unauth / 403 wrong-role /
  403 missing-CSRF); **create→appears in the T5 public list** (the §15 loop) + duplicate-slug 409
  + unknown-category 400; PATCH preserves untouched fields, DELETE drops from the public
  active-only list but stays in the admin list; image upload persists a URL (asserted not base64)
  to a temp storage root + non-image → 415 with nothing written; tier ladder replaced/ordered +
  overlap → 422; variant create/duplicate-sku-409/patch/delete/404. Verified: `make lint` clean,
  `make test` 63 green (12 new), `make test-fast` 35 green with the db tests deselected. No seed
  (T7), no configurator-inventory CRUD, no category CRUD, no frontend (T8+).

- **T5 — Catalogue read API** (2026-08-14). Public, unauthenticated read surface the
  storefront (T9) consumes (SPEC §3, §12, §14; deps T3+T2). Three files + one wire:
  `schemas/catalogue.py` (Pydantic v2 response contract), `services/catalogue.py`
  (web-agnostic queries + locale resolution), `api/catalogue.py` (thin router), router
  included in `main.py`. Endpoints (`prefix="/catalogue"`): `GET /categories` → nested
  `CategoryNode` tree (one flat query ordered by `sort_order,id`, assembled in Python — no
  recursive CTE); `GET /categories/{slug}/products` → `ProductListResponse` (category ref +
  **active-only** `ProductSummary` cards with ordered images); `GET /products/{slug}` →
  `ProductDetail` (active-only; ordered images + price tiers + variants + category ref).
  **Responses are locale-resolved, not bilingual passthrough** — a `locale` query param
  (`ar`|`en`, default `ar`) and `_pick(ar,en,locale)` resolve each `*_ar`/`*_en` pair with
  fallback to the other locale (SPEC §12; fallback lives in the read layer per the T3 model
  docstring). Money (`base_price`/`price_delta`/`unit_price`) passed straight through as
  integer dirham — no pricing math (Rule 2). **Inventory is never exposed raw:**
  `PublicVariantOut` (a *separate* schema, not a field-exclusion) carries a derived
  `availability` ∈ {`in_stock`,`low_stock`,`out_of_stock`} and has no `stock_qty`; the band is
  computed against `Setting["inventory.low_stock_threshold"]` (a DB row, Rule 4 — not a code
  constant), which defaults to 0 (low band collapses to in/out) when unset/unparseable.
  Not-found → machine `{"code": "catalogue.category_not_found"|"catalogue.product_not_found"}`
  (no user-facing literals). No explicit `Cache-Control` (these are pure cookie-free GETs,
  inherently cacheable; header + invalidation deferred to Phase 7). Eager-loaded via
  `selectinload` (no N+1). Tests (`tests/test_catalogue_api.py`, 7, all db-marked): tree
  nesting + `sort_order`; active-only list + 404 code; detail images/tiers/variants ordering +
  404 for unknown/inactive; missing-translation fallback (name resolves, description falls
  back, no 500); default-locale-is-Arabic; availability banding **and** `stock_qty` absent from
  every payload; low-band collapse without the Setting. No admin/write routes (T6), no seed
  (T7), no frontend (T8+). Verified: `make lint` clean, `make test` 51 green (7 new),
  `make test-fast` 35 green with the 16 db tests deselected.

- **T4 — Auth: register / login / guest, roles, hashing** (2026-08-14).
  Added the auth layer (SPEC §13.7 "standard set", §11 RBAC, decisions Q1/Q4). Model:
  `UserRole` StrEnum (`admin`/`production_staff`/`viewer`/`customer`) + `password_hash`
  (argon2, NOT NULL) and `role` (non-native enum → VARCHAR + `user_role` CHECK,
  `server_default='customer'`) on `User`; additive migration
  `f3a9c2e17b04_add_user_auth_columns` (down_revision ee57565c622b), hand-written,
  up/down round-trips clean on `nibras_dev`. `core/security.py` (argon2 `PasswordHasher`,
  `hash_password`/`verify_password` — never raises, `generate_session_id`/`_csrf_token`).
  `core/session.py` (`SessionData` pydantic + `SessionStore`: Redis JSON at
  `session:{id}`, TTL from settings, CSRF token per session). `api/deps.py`
  (`get_session_store`, `get_current_session[_required]`, `require_role(*roles)` factory —
  guests never pass, `require_csrf` on unsafe methods). `schemas/auth.py`, `services/auth.py`
  (web-agnostic; `register`/`authenticate`, domain errors `EmailAlreadyExists`/
  `InvalidCredentials`/`InactiveAccount`). `api/auth.py` — `POST /auth/register` (201),
  `/login`, `/guest`, `/logout` (CSRF-protected, 204), `GET /auth/me`; httpOnly+SameSite
  cookie holds only the opaque id. All error responses are machine `{"code": …}` (no
  literals; client localizes). Wired into `main.py`. **Testing revised** (per user
  directive, supersedes T3's DB-free assumption): real `nibras_test` DB, session-scoped
  `alembic upgrade head` fixture, rollback-per-test session
  (`join_transaction_mode="create_savepoint"`), `fakeredis` for the store, `@pytest.mark.db`
  marker + `make test-fast` (`-m "not db"`); unset/unreachable `TEST_DATABASE_URL` fails
  loudly, never skips. Tests (44 total, 9 db-marked): security primitives, session store,
  guards (role/CSRF), and the full HTTP round-trip (register→login→me→admin-guard-as-
  customer→guest→logout→dead-session, cookie flags incl. Secure-when-configured, CSRF
  rejection). Verified: `make lint` clean, `make test` 44 green, `make test-fast` 35 green
  with no Postgres, migration up/-1/up round-trips on `nibras_dev`. No admin routes (T6),
  no catalogue read (T5), no frontend (T8+).
  **[Audit follow-up, 2026-08-19 — scope of "auth" UI:** the register/login/guest **API** is
  complete and tested here; the only auth **UI** built so far is the admin `/admin/login` page
  (T10). A customer-facing register/login UI is intentionally deferred to the phase that first
  needs an account-bound session — i.e. the guest→user cart **merge** (Q12's merge half, still
  outstanding). Phase-1 acceptance (§15) does not require customer auth pages, so this is a
  deferral, not a gap; guests transact via the anonymous session cookie until then.**]

- **T3 — Catalogue + commerce-support models and initial migration** (2026-08-14).
  Added the Phase-1 ORM subset under `backend/app/models/` (SQLAlchemy 2.0 typed
  `Mapped`/`mapped_column`): `base.py` (`TimestampMixin`, `UUIDPKMixin`, `IntPKMixin` —
  the two PK conventions in one place); `catalogue.py` (`Category` self-referential tree,
  `Product`, `ProductVariant`, `ProductImage`, `PriceTier` + `ProductType` StrEnum);
  `user.py` (`User`, `Address`); `setting.py` (`Setting` key/value). `models/__init__.py`
  imports all models — the single registration point `migrations/env.py` now imports
  (`import app.models`). PK convention per CONVENTIONS §3: UUID PKs on the customer-facing
  `User`/`Address`; BigInteger identity PKs on the catalogue lookup tables; `Setting`
  keyed by its string `key`. Money columns (`Product.base_price`,
  `ProductVariant.price_delta` signed, `PriceTier.unit_price`) are `BigInteger` dirham —
  no float/Decimal, no pricing math (Rule 2 stays Phase 2). Bilingual `*_ar`/`*_en` pairs
  on Category/Product/ProductImage; fallback lives in the read layer (T5), not the DB.
  `Product.type` is a non-native enum (`native_enum=False, create_constraint=True`) →
  VARCHAR + CHECK, enforced at the DB and clean on downgrade (no PG type to drop). FKs:
  CASCADE for product-owned children and `Address→User`; RESTRICT on `Category.parent_id`
  and `Product.category_id`. First Alembic migration
  (`ee57565c622b_initial_catalogue_and_commerce_support_.py`) autogenerated then
  hand-reviewed: correct parent-before-child create order, reverse-order downgrade. Tests
  (`tests/test_models.py`, 6, all green): exact Phase-1 table set, money columns integer,
  UUID PKs on customer-facing rows, integer PKs on catalogue, bilingual pairs present,
  `type` constrained non-native enum. No auth (password/role are T4), no API, no seed.
  Verified: `make lint` + `make test` (19) green; against live `nibras_dev`,
  `alembic upgrade head` → `downgrade base` → `upgrade head` round-trips clean with no
  leftover tables/constraints, the CHECK rejects a bogus `type`, and `upgrade head --sql`
  renders offline.

- **T2 — Backend app skeleton, settings, logging, health** (2026-08-14).
  Stood up the FastAPI backend under `backend/app/`: `main.py` (app + lifespan that
  configures logging, CORS from settings, health router included), `core/config.py`
  (Pydantic-settings `Settings` mapping every `.env.example` key — the sole `os.environ`
  boundary; dev defaults so `Settings()` loads without a `.env`; `cors_origins` property
  splits the comma list), `core/logging.py` (structlog JSON renderer + `redact_pii`
  processor masking password/secret/token/csrf/auth/cookie/session/email/phone keys,
  recursively — SPEC §13.7), `core/storage.py` (`StorageBackend` ABC +
  `LocalStorageBackend`; synchronous FS IO, URL-only returns never base64 §13.3, key
  traversal rejected, `get_storage()` factory errors on unknown backend), `db/base.py`
  (`Base` declarative + `target_metadata` anchor — no tables yet), `db/session.py` (async
  engine + `async_sessionmaker` + `get_session` dependency), `db/redis.py` (`get_redis`
  async client factory), `api/health.py` (`GET /health` probing DB/Redis/storage in
  isolation; each failure reported as `{status: down, detail}` rather than raised; 200/ok
  when all up, 503/degraded otherwise — SPEC §14). Alembic infra: `alembic.ini` (url blank,
  injected from settings), async `migrations/env.py` (offline + online via `run_sync`,
  `target_metadata` from `db/base`), `script.py.mako`, empty `versions/`. Tests (9, all
  green): config defaults/cors split, storage roundtrip + traversal guard + URL-not-base64,
  logging redaction incl. nested, and `/health` structure + status/summary agreement.
  `pyproject.toml` now discovers the `app` package via `packages.find`. No models, no auth,
  no upload endpoint, no pricing — those are T3/T4/T6. Verified: `make lint` and `make test`
  green; `alembic upgrade head --sql` runs; live `/health` returns 503 degraded when local
  Postgres is absent (Redis + storage up), demonstrating clean per-dependency failure.

- **T1 — Repo scaffolding, tooling, Makefile, env, SETUP skeleton** (2026-08-13).
  Added the dev-environment harness: `Makefile` (install/dev-api/dev-web/migrate/seed/
  test/lint/format/clean + best-effort `lint-changed` for the editor hook), `.env.example`
  (every key documented, incl. `CURRENCY_MINOR_UNIT_SCALE=1000`), `SETUP.md` (clean-machine,
  no-Docker), `README.md`, `.editorconfig`, `.nvmrc`, extended `.gitignore`.
  `backend/pyproject.toml` (runtime + `[dev]` deps, ruff + pytest config, empty package set
  so `pip install -e ".[dev]"` works before any app code) and `backend/.python-version`.
  `frontend/package.json` (Next 15 / React 19 / next-intl / TanStack Query / Zod / Tailwind
  3.4; Fabric v6 pinned exact `6.5.4`, unused until Phase 3), `tsconfig.json` (strict),
  minimal flat `eslint.config.mjs`, `.prettierrc.json`. Deleted the four tracked
  `:Zone.Identifier` cruft files. No application, model, component, or migration code — those
  belong to T2/T3/T8. Verified: `make install`, `make lint`, `make test` all green.

## Decisions made

### Phase 7 decisions (2026-09-09, during T17)
Four decisions. One answers the plan's open **Q8**; three were raised by writing the aggregation.
Full text in `docs/decisions/phase-7-decisions.md` D27–D30.

- **D27 (Q8) — an abandoned configurator session is a saved design that was never carted, never
  ordered and then left alone.** No cart line, no order item, **no roster entry**, and `updated_at`
  older than `reports.abandoned_after_days` (default 7). Session-level telemetry does not exist and
  inventing it is a separate feature. The period is measured on `updated_at`, because the date being
  reported is the date they gave up. **The roster exclusion is the load-bearing one:**
  `materialise_units` writes one real `Design` per graduate, referenced only by
  `PersonalizationEntry.design_id` — without it a successful sixty-name class order reports as sixty
  abandoned sessions.
- **D28 — revenue is `payment_status = paid`, on the frozen `grand_total`.** Money actually taken,
  on the figure that reconciles against a bank statement, and it needs **no §8 status list**: a
  refund stamps `refunded` and leaves the report on its own. The line metrics sum frozen
  `line_total` instead, which excludes shipping — so top products and method mix deliberately do not
  add up to the revenue beside them.
- **D29 — figures are frozen; the labels beside them are read live.** Grouping is on the frozen id
  (Rule 2 untouched — no number changes), but the *name* comes from the current catalogue with the
  snapshot as fallback: a rename mid-period would otherwise split one product into two rows, and the
  frozen design-line snapshot carries a stole's colour and not its cut, so three pairs of the same
  colour would all read "Navy". Order detail stays frozen end to end; it answers a different
  question.
- **D30 — reports measure calendar days in a `reports.timezone` row, and the *resolved* name is what
  reaches Postgres.** The one non-UTC date in the codebase, because UTC buckets file every Libyan
  sale before 02:00 under the previous day. The fallback resolving only the Python side was a real
  bug — Postgres' `timezone()` raises on a name it does not know, so a typo in a `Setting` became a
  500 — caught by `test_an_unresolvable_timezone_falls_back_to_utc`.


### Phase 7 decisions (2026-09-07, during T14b)
Three decisions, all about how D24's geometry freeze is carried into a form. None needed a new
answer from the spec: D24 settled *what* freezes, and these settle what a screen does about it.

- **A style is edited through two forms with two saves, not one.** `PATCH /stole-styles/{id}`
  carries no geometry and is allowed at any time; `PUT /stole-styles/{id}/panels` replaces the whole
  geometry and is refused once a design references the cut. A single form that sent both would make
  a **rename** fail on a cut customers have designed on — the one edit D24 explicitly keeps open.
  So `StoleStyleForm` (labels, code, product edge, active) and `StoleStylePanelsForm` (print areas,
  gap, cross-alignment) are separate, with their own buttons and their own error lines. **At create
  there is no split**: a style with no print area is refused by `stole_layout.specs_of_style` rather
  than defaulted, so the panel editor is embedded in the create form and posted in one request.
- **Whether a style is in use is not predicted in the browser.** No admin endpoint answers it, and
  adding one would mean the admin surface reporting on customers' saved designs — which is not
  inventory. So the geometry form is always offered and the 409 `admin.style_in_use` is the answer,
  worded to name the operation that *does* work (retire this cut, add the new one, which leaves
  saved designs where they are). A disabled button with a guessed reason would be wrong both ways:
  it would block a shop whose designs were all deleted, and it would still not stop a race.
- **A new print area's behaviours default to the first option, never to something derived from its
  role.** That a side panel's text runs along its length and must not wrap is a fact about *this
  shop's cut*, not about the platform — `core/panels` types the vocabulary and the rows carry the
  choice (Rule 4). Deriving it in the form would put a manufacturing rule where the admin cannot see
  it disagreeing with the garment in front of them. The one thing the form does derive is the
  **role** of an added panel — the first not already used — because that is the only value that
  cannot be an immediate duplicate, and a duplicate role is refused at both ends anyway.

### Phase 7 decisions (2026-09-05, during T7)
Two decisions, both about what §9's scan gate is a gate on. Full text in
`docs/decisions/phase-7-decisions.md` D18–D19.

- **D18 — the scan gates the customer's *file*, not the preview rendered from it.** §9 says both
  "run a virus scan before the file is accessible to staff" and "generate a raster preview thumbnail
  for the admin view", and during the `pending` window they pull against each other. The download is
  refused until `clean`; the preview is served at every status, behind the same
  `admin | production_staff` guard. The preview is a PNG **this server** rendered from bytes it had
  already parsed — gating it would leave the admin view blank in exactly the window §9 asked for a
  preview to fill, and permanently blank on a quarantined file, whose customer is the one most in
  need of being told what arrived. Consequence worth naming: the preview reads the **frozen**
  snapshot and needs no live row, while the download needs the live row because the live row is the
  only thing that can say the file has cleared — so an absent row fails closed with a 404 rather
  than passing `assert_clean([])` vacuously.
- **D19 — an infected file flags its orders; it does not move them.** §9 asks for "a status event"
  on a positive scan. The event written changes **no status** (`status → the same status`, actor
  `system`, machine note `virusscan.infected`): §8 has twelve states and two transition tables, and
  a "flagged" thirteenth would be one that neither table can leave, so an order carrying an infected
  file would be stuck rather than handled. The hard stop already exists at both staff doors (T4);
  this is the proactive half, on the screen where the order is actually worked. Settled orders are
  left alone, the flag is written once per order, and it reaches an order both ways an asset can be
  named — the upload column and the frozen canvas. **Recorded for the product owner to confirm or
  redirect**: §9's words are implemented, but the *shape* is T7's reading.

### Phase 7 decisions (2026-09-05, during T6)
Two decisions, both about what a tick means. Neither was in the plan; both were forced by the
widget.

- **A tick is consent to a statement, so the acknowledgement clears when the report changes.**
  Switching the print size re-measures every finding, and the same file that reads *"96 DPI at
  210×297 mm"* at A4 reads *"48 DPI at 420×594 mm"* at A2. Carrying a tick across that would record
  the customer accepting a claim they were never shown — §9 asks for a record of what they accepted,
  and a stale tick is the wrong record rather than a convenient one. Ticks therefore reset on a size
  change **and** on a new file. Rejected: keeping per-code ticks where the code still warns, which
  saves a click on the size-independent findings and silently re-consents nothing when the DPI
  number gets worse. The cost is a re-tick after a size change the customer may have made idly; the
  server is unaffected either way, since it recomputes and records its own set (Rule 3).
- **The customer's own order page renders the frozen artwork block, and T6 owns it.** T5 shipped
  `OrderItemOut.artwork` and its BUILD_STATE entry said the tracking page showed it; no Zod mirror
  and no component existed, and T7 by the plan's own breakdown covers the **admin** order. The
  working agreement calls a backend surface with no UI partial delivery, and this is a storefront
  surface in the storefront task. ~40 lines rather than a fifth entry in "Known gaps".

### Phase 7 decisions (2026-09-05, during T5)
Three decisions the plan did not ask for, all taken with the product owner. The third came out of
reviewing the finished task rather than planning it.

- **The §9 artwork freeze gets its own `OrderItem.artwork_snapshot` column**, rather than a key
  inside `product_snapshot`. The personalisation precedent (a `product_snapshot["personalization"]`
  summary) argued for the second, and it was rejected: `product_snapshot` is documented as *frozen
  product+variant catalogue data*, and the artwork record is neither catalogue nor design — it is
  the file, the preflight the server computed, the findings at the ordered size, and what the
  customer accepted. Three JSONB columns that each mean one thing beat two where one means two
  things, and T7's admin panel and any order dispute then read one column. §3 names no such column;
  logged under "Deviations from spec".
- **The Rule-3 upload gate runs at cart-add and at checkout, and deliberately *not* on a cart
  read.** §13.1 names exactly those two moments, and a `GET /cart` that recomputed and refused would
  hand a customer an unusable cart the moment the shop recalibrated `upload.warn_dpi` — they could
  not price it, empty it or fix it. The read path resolves the artwork for **display only**
  (filename and the acknowledgement recorded on the asset); nothing about the money or the order
  depends on it. The cost is stated plainly: a warning raised after a line was added surfaces at
  **checkout**, as `checkout.artwork_warnings_unacknowledged`, rather than in the cart — which is
  the right place for it to be refused, but a later moment than the customer might expect. T6's
  widget can call `GET /uploads/artwork/{id}` to surface it earlier without a second enforcement
  point.
- **An upload line is not gated by its variant's `stock_qty`** (`cart.STOCK_EXEMPT_TYPES`). Found
  while reviewing the finished task: `_validate_variant` was applying the stock check to upload
  lines, so an order for 500 A4 prints was refused with `cart.insufficient_stock` against the seeded
  nominal 999 — a countable-item rule applied to a made-to-order service, and the wrong reason for a
  limit the shop never set. The variant names a **size**, not a shelf: nothing decrements it
  (`services/inventory` moves stock only for design lines) and the tier ladder is open-ended above
  20, so there was never an inventory to run out of. Written as an **exemption set** rather than an
  allow-list deliberately — a product type added later is stock-checked until someone says
  otherwise, which is the safe direction to fail. The alternative reading, that `stock_qty` is a
  deliberate cap on a single run, was put to the product owner and rejected; had it been chosen the
  fix would have been the message, not the check. Guarded both ways:
  `test_a_run_larger_than_nominal_stock_is_not_refused` and
  `test_an_ordinary_product_is_still_held_to_its_stock`.

### Phase 7 decisions (2026-09-05, during T4)
Full record with the reasoning: `docs/decisions/phase-7-decisions.md` D14-D17.
- **D14 (Q6) — a pending virus scan gates staff access, never checkout.** §9's line is drawn at
  staff, and the scan is asynchronous by design; blocking checkout on it would turn a briefly-down
  worker into a lost sale for no gain, since nothing has been handed to anyone at that moment. The
  **customer's proof is deliberately outside the gate** — it renders through the same
  `production._item_artefacts`, so gating there would block `proof_sent`, which is Q6's rejected
  answer arriving through the side door.
- **D15 (Q7) — ClamAV required in production, optional in development, and absent means fail
  closed.** `NullScanner` does **not** mark files clean; the asset stays `pending` and the gate
  refuses it. The whole value of a default is which way it fails, and a scanner that passed files
  when unconfigured would be invisible exactly when it mattered. No new pip dependency: clamd's
  INSTREAM protocol is spoken on the standard library (consistent with D11). The cost is accepted
  rather than softened — with no scanner, no order carrying a customer image reaches production.
- **D16 (new) — an infected object is moved to a non-public `quarantine/` prefix, not deleted.**
  Not a preference, a hole: uploads land under `assets/`, which is public and unauthenticated, so
  marking a row `infected` and leaving the object there would record an infection while the file
  stayed one anonymous GET away. The bytes move **before** the row is marked. Kept rather than
  deleted so an operator can see what was uploaded.
- **D17 (new) — every `UploadedAsset` is scanned, not only §9 upload-order artwork.** §5.7
  configurator images live in the same table, are served from a public prefix, and are embedded into
  the artefacts staff open; both halves of "accessible to staff" apply to them identically.


### Phase 7 decisions (2026-09-05, during T3)

Three with the product owner, at the start of the task. Q5 — the plan's own open question, which
gated T3 — was answered by auditing the installed venv rather than by estimate; D11 is the part of
that answer that cost something and therefore needed a decision rather than a finding.

- **D11 (Q5) — no PDF/EPS preview, and no new rasterizer.** Confirmed on the box: no Ghostscript,
  no poppler, no pdfium, nothing in the venv. Previews ship for PNG/JPG/TIFF (Pillow) and SVG
  (cairosvg); PDF and EPS record `{"status": "unavailable", "reason": "no_rasterizer_for_format"}`,
  and T7's admin view shows format · pages · page size · colour mode instead of a picture.
  **Why:** §9's other five checks all work on a PDF, so the preview is the only thing a dependency
  would buy, and each system package is an install-and-maintain obligation on a no-container Libyan
  VPS — the cost Q5 names. **The cost of the decision, stated plainly:** PDF is the format most
  upload customers bring, so the admin view is text-only for the common case. Rejected: `pypdfium2`
  (a self-contained pip wheel, so genuinely lighter than what Q5 forbids — the product owner still
  declined a new dependency before launch) and Ghostscript (covers EPS too, but is the heaviest
  option and carries a real CVE history). **Trigger that reopens it:** the shop asking for PDF
  previews, at which point `pypdfium2` is the cheapest route and `render_thumbnail` is the one
  function that changes.
- **D12 (new) — the ordered size lives on the variant.** `width_mm`/`height_mm` on the three seeded
  `PRINT-UPLOAD-*` variants' existing `attributes` JSONB. **Why:** §9's DPI check is stated *"at the
  ordered size"*, and the ordered size is a property of the variant that names it. `attributes` is
  already free-form JSONB serialised straight to the storefront, so there was no migration, no
  schema change, and T6's widget reads the same numbers the check uses with nothing to drift. The
  alternative — the preflight service knowing that A4 is 210×297 — is a hardcoded rule, which is
  what Rule 4 exists to prevent. Rejected: a `upload.print_sizes` Setting mapping SKU → mm (splits
  one fact across two rows and breaks silently when T16's admin UI renames or adds a variant), and
  real columns on `ProductVariant` (meaningless NULLs on every stole and colour variant in the
  catalogue — the schema paying for one product type).
- **D13 (new) — the §9 warnings' wording ships with the backend that emits it.** The `Preflight` bag
  landed in both `frontend/messages/{ar,en}.json` in this task, and `test_message_parity` grew a
  third invariant over it: every check × every severity, plus the one hard block, answerable in both
  locales. **Why:** §9 records *the customer's acknowledgement of each warning*, so a finding whose
  code has no wording reaches them as a bare machine key beside a checkbox asking them to accept it
  — worse than no warning at all. Rule 5 also asks these to read naturally in Arabic rather than as
  translated engineering strings, which is easier to get right beside the code that computes the
  numbers than a task later. T6 is now pure rendering.

### Phase 7 decisions (2026-09-05, during T2)

Three, all with the product owner, all recorded in full in `docs/decisions/phase-7-decisions.md`
(D8, D9, D10). Two were the plan's own open questions, which gated the task; the third the task
surfaced by holding the plan's wording against what the code it pointed at actually does.

- **D8 (Q2) — AI is accepted *as* PDF, under its own display label; EPS gets its own predicate.**
  A modern `.ai` file is a PDF with a private Illustrator block, so there is no AI predicate and no
  check-ordering to get wrong. **Why:** every T3 preflight check then works on it unchanged, and the
  operator still sees what they are opening. **The consequence to remember:** `upload.accepted_types`
  carries **six** codes for §9's seven names — AI is not independently switchable. Rejected: an
  AI-specific predicate (the "Adobe Illustrator" marker is neither guaranteed present nor guaranteed
  early, so it fails open to PDF anyway while adding a second code path), and folding AI in with no
  label (the operator loses information for nothing).
- **D9 (new) — an uploaded SVG is gated for active content only, not sanitised like clip art.**
  The plan said to sanitise §9 uploads "the way `core/svgclipart.py` already sanitises clip art";
  `sanitise_clip_art` rejects live `<text>`, gradients and `<image>` outright. **Why not:** that is
  right for a mark a cutter must cut and wrong for a customer's poster, and §9's stated posture is
  that unconventional files still print — the sanitiser would have refused most real artwork at the
  door. So the gate refuses what can **execute, animate or fetch** and keeps everything else, and
  the *threat* predicates are shared with `svgclipart` (made public there) while its manufacturing
  ones stay private. Rejected: full clip-art sanitisation, and deferring safety to T10's
  `Content-Disposition` header (which would leave the admin preview undefended in the meantime).
- **D10 (Q4) — the artwork hangs off the cart/order line; the acknowledgement freezes at checkout.**
  A nullable `uploaded_asset_id` FK on `CartItem` and `OrderItem`, the shape the model already uses
  three times; the acknowledgement lives on `UploadedAsset` and is frozen into the `OrderItem`
  snapshot. **Why:** §9 asks what the customer accepted *at the time they ordered*, and a live FK
  read answers "what do the warnings say now" — a different question, and the same freezing
  discipline `price_breakdown` and the frozen design snapshot already follow. **Answered at T2,
  built at T5** — T2 adds no model. Not a licence to trust the flag: every result is recomputed
  server-side, and the acknowledgement only decides whether a *warning* stops the order (Rule 3).

### Phase 6 decisions (2026-09-04, during T16)

Two taken with the product owner before the code, plus one disposition taken after the acceptance
run found something the phase plan did not anticipate.

- **A derived box hugs the graduate's name in both directions.** The T13 gap entry noted that
  fixing `derive_canvas` needed "a decision on whether a shrink may also widen". It may, and it may
  also narrow. **Why:** the editor's `autoFitWidth` sizes a box to the text as the customer types,
  and the derived canvas is meant to be what the editor would have drawn had that graduate typed
  their own name — so the box tracks the name in both directions, and the rule is *ported* from
  `lib/canvas/text-fit.fitBoxWidth` rather than reinvented (`core/textfit.fit_box_width`, with
  `MIN_TEXT_BOX_MM` and `CARET_SLACK_MM` moved out of `StoleCanvas.tsx` so the numbers have one
  definition per tier). Rejected: **widen only** — it fixes the wrapping but leaves a centred or
  right-aligned field sitting differently for a short name than a long one, because the box stops
  tracking the text; and **widen only flagged rows** — which does not fix the acceptance's own first
  row, «سارة المبروك», whose verdict is `ok` and which is exactly the name that came off the press
  on three lines. **Cheap to revisit:** it is one function, and the four cases where it is skipped
  are one predicate (`_refits_box`).
- **The box re-fit is skipped on a curved field, and that is deliberate.** An arc's length *is* the
  box width (`render/curve.arc_for`), so re-sizing the box moves every glyph onto a different
  circle, and `personalization_rows`' run-length model describes a straight line rather than an arc.
  A curved field therefore keeps exactly the behaviour it had before T16. **Why not solve it:**
  curve is Latin-only (§5.8-4) and a curved *personalised* field is a combination nobody has asked
  for; guessing at its geometry would be inventing a rule to cover a case that may never exist.
  **Cheap to revisit:** one clause of one predicate, once there is an arc-aware run model to point
  it at.
- **The six-unit silent loss the acceptance found is recorded, not fixed** (product owner,
  2026-09-04). It is the pre-existing alef overshoot, and closing it properly means fixing the
  editor's placement *and* making `materialise_units` refuse rather than drop — one Phase-7 task,
  because either half alone is worse than both together. See "Known gaps / deferred".

### Phase 6 decisions (2026-09-03, during T14)

Two the phase plan's T14 verify clause left open, taken before the code.

- **A classmate's "own preview" is the master's thumbnail, their stored values and the server's
  fitted-size verdict — not a drawn canvas.** T14's verify clause asks that submitting a name return
  "a confirmation and that person's own preview". T13's `RowPreview` draws a row by substituting
  into the master's `canvas_json`, which it reads through the **owner-scoped** `/designs/{id}`.
  **Why:** giving that canvas to the class link would hand the whole design to whoever holds a
  forwarded message, which is exactly the capability Q11 kept the two tokens apart to prevent (a
  design token opens the editor; a class token opens a form), and Q12 already fixes what the public
  endpoints may return. What the person actually needs from a preview at that moment — *"this will
  be pressed smaller than the design drew it, and here is the size"* — is the **verdict**, and it is
  rendered by the same `RowVerdicts` component the representative's table uses, so the two audiences
  read the same finding in the same words. Rejected: a public read of the master canvas behind the
  class token (a second, wider capability on the same credential), and a server-rendered per-row
  thumbnail (a render job per submission, for a picture nobody approves anything from — §8's proof
  is the picture that gates production).
- **The storefront's chrome moves into an `app/[locale]/(shop)/` route group.** T14's verify clause
  requires the class link to load with "no shop navigation", `SiteHeader` was rendered in the locale
  layout, and a nested layout cannot remove a parent's chrome in the App Router. **Why a route
  group:** it is the framework's own answer, it costs nothing at runtime, and URLs are unchanged
  because a route group is not a path segment. Rejected: making `SiteHeader` a client component that
  hides itself on a pathname prefix — it puts the header and the language switch into every route's
  JavaScript for a layout decision, and leaves the header carrying a list of the routes that hide
  it. Cost: a one-level bump to the relative imports in sixteen route files, and a second
  `not-found.tsx` (the two groups have different layouts above them), both mechanical and covered by
  `tsc --noEmit` plus the build. `proof/[token]` stays inside `(shop)` — it is a tokenised public
  page too, but changing its chrome is not this task's, and it shipped that way in Phase 5.

### Phase 6 decisions (2026-08-31, during T8)

Two the phase plan left open, taken with the product owner before any T8 code.

- **`pypdf` becomes a runtime dependency.** `cairosvg.svg2pdf` emits exactly one page per SVG, and
  neither the §7 master index (60–200 rows) nor a class order's proof fits on A4. **Why:** the merge
  is ten lines, the library is pure Python and was already installed for the render tests, and it
  keeps one renderer for every artefact. Rejected: **one tall page** — 210 × 1 960 mm at the 200-row
  cap, which the shop cannot print; and **replaying the `Scene` paths onto a `reportlab` canvas** —
  no new dependency, but a second rendering backend for the same geometry, and a divergence between
  the two would be invisible until it reached the press.
- **The ZIP keeps its per-item segment.** §7 item 6 writes `order/NB-2026-0417/{index}_{name}/…`
  with no item level; the existing archive already nests every artefact under an item index, and the
  unit folders nest inside it. **Why:** a non-personalised order's ZIP is then byte-identical to
  today's, and an order carrying two configured lines — one personalised, one not — stays
  unambiguous. §7's shape is honoured where it matters: the graduate folder is `{index}_{name}` and
  it is what the acceptance opens.


### Phase 6 decisions (2026-08-31, during T7)

Two states Q5 and Q6 did not reach, taken with the product owner before any T7 code.

- **A roster a cart line is sold against may not be emptied.** `PUT /personalization-sets/{id}/rows`
  with zero rows is refused with `personalization.set_in_cart` (422) while a `cart_item` references
  the set; removing the line lifts the refusal, and replacing sixty rows with fifty-eight is
  untouched. **Why:** a personalised line's quantity *is* the row count (Q5) and
  `cart_item.quantity > 0` is a CHECK, so zero rows is a state the line cannot hold — and §13.1's
  posture is to reject the *input* that would break an invariant, with its own code, at the moment
  it is submitted. Rejected: silently dropping the customer's cart line (a line vanishing without
  their asking), and raising at price time (a cart that answers 422 to every read *including the
  `DELETE` that would fix it*). Costs one indexed query on the write path.
- **Checkout closes the class link.** `PersonalizationSet.entries_open` is set false inside the
  transaction that freezes the order. **Why:** the order is frozen at that point, so a name arriving
  through the class link afterwards would never be manufactured and the classmate who typed it would
  get no signal that they were too late. The representative still sees the whole roster; only
  submissions stop. T9 builds the link itself against a set that can now say it is closed.

### Phase 6 decisions (2026-08-30, resolving docs/phases/phase-6.md §4 Q1–Q20)

Adopted by the product owner at the planning session, all twenty at their recommended answer, before
any Phase-6 code exists. Recorded here rather than only in the phase plan, for the reason the Phase-4
block gives: a phase plan is not somewhere you can look a decision up.

- **Q1 — a personalised field is a `personalizationField` string key on a text object.** The canvas
  carries a *name*, never the substituted text — the same Rule-3 shape as `clipArtId` and
  `curvature`, read by a shared `core/fabric` function with a frontend twin. **Two objects may share
  a key and are substituted together**, because a stole has two side panels and the graduate's name
  usually belongs on both; a key is a *field*, not an object id. Keys are lowercase ASCII/digits/
  underscore, ≤32 chars, so one can also be a folder-name component and a CSV header unescaped.
- **Q2 — quantity tiers resolve through a new nullable `StoleStyle.product_id`.** §4 says tiers come
  from `PriceTier` rows; `PriceTier` hangs off `Product`; a design references a `StoleBase`, which
  had no product. The FK makes §4 literally true, lets the shop edit tiers in the catalogue CRUD it
  already has, stops the storefront product page and the configurator quote from being able to
  disagree, and lets two cuts tier differently. Unset → no tiers, which is today's behaviour. **The
  only schema change the phase's pricing work needs.** Rejected: a `Setting` naming a product slug —
  no migration, but one global tier table for every cut, and an indirection that reads as a
  workaround.
- **Q3 — a tier replaces the `base` term only.** `unit_price = tier_price(quantity) +
  method_surcharge + printed_area_cost + press_pass_cost`. **This is a stated refinement of §4**,
  whose `apply_quantity_tier(unit_price, quantity)` reads as if the tier applies to the whole
  computed unit price. It does not, deliberately: the volume break is on the garment, while ink area
  and press passes are per-unit consumption — a vinyl colour is still cut, weeded and pressed sixty
  times — so tiering them would hand a customer a volume discount on labour and material.
  **REFINED at T6 (2026-08-31), with the product owner:** the "replaces" half did not survive live
  verification. The ladder hangs on the **cut** while the price hangs on the **pair**, so an
  absolute band erased the seeded Maroon standard stole's 10 LYD colour premium — at quantity one.
  The tier is now the *delta* from the ladder's lowest band, `tier_price(quantity) −
  tier_price(list band)`, added beside the pair's own `base_price`. The half of Q3 quoted above —
  that the break moves the garment and never the ink, the passes or the labour — is unchanged and
  is what the refinement protects. See "Deviations from spec".
- **Q4 — `personalization_fee` is a per-unit `Setting`,** added to the unit price of every line
  carrying a personalisation set and itemised as its own breakdown component; absent row = 0
  (Rule 4). **Not** conditional on the values actually differing: sixty rows is sixty designs to
  derive, validate, render and file whether or not two graduates share a name.
- **Q5 — a personalised line's quantity is the row count, server-derived, and not editable.**
  `update_item` refuses to change it; the cart shows "60 names", not a stepper. Quantity and row
  count disagreeing is not a state with a correct interpretation.
- **Q6 — the N `Design` rows are materialised at checkout,** inside the transaction that freezes the
  order, with `PersonalizationEntry.design_id` linking back and the substituted canvases frozen into
  `OrderItem.design_json` (§3 — production never dereferences a live row). Before checkout a row is
  values and a preview is substituted on demand. Generating earlier would leave sixty rows per
  abandoned cart plus a staleness problem on every master edit, bought for nothing.
- **Q7 — both CSV and XLSX are accepted;** `openpyxl` (`read_only=True`) joins the backend
  dependencies. A class representative sends whatever the phone's spreadsheet app exports, and
  refusing the commoner of the two formats pushes the work onto the shop. Sniffed by magic bytes,
  capped while reading, never trusted by extension (§13.6).
- **Q8 — `personalization.max_rows` Setting, default 200.** The acceptance needs 60; a graduating
  class is rarely past 200; each row costs a ~17 ms scene build (measured at Phase-5 T2), so 200 is
  a ~3.5 s verdict pass. The number to revisit if a university ever orders as one set.
- **Q9 — overflow has two tiers.** A name that fits only by shrinking but stays at or above
  `configurator.min_text_height_mm` is a **soft warning** the rep may accept; a name that cannot fit
  even at the minimum is a **row error that blocks checkout**, carrying its own code and the size it
  would have needed. This is what reconciles §7 item 3's "warnings" with §5.4's "impossible to
  submit"; §15's "warnings for three that overflow" are the second kind.
- **Q10 — a field auto-shrinks to fit, never grows,** down to the §5.4 minimum, computed
  **server-side** and baked into the derived canvas so preview, proof and cut file carry one number.
- **Q11 — the set gets its own `share_token`, not the master design's.** A design token opens the
  editor on the whole design; a class link opens a name form. Different capability, different
  audience, and revoking one must not revoke the other.
- **Q12 — a classmate never sees the other names.** The public endpoint returns the field list, the
  stole name and the master thumbnail; a submission returns only that person's own row and verdict.
  A class list is personal data and the link is unauthenticated and freely forwardable. §13 has no
  rule either way, which is why this is recorded as a decision rather than cited as one.
- **Q13 — no post-submission edit or delete by the classmate;** duplicates allowed, the rep prunes.
  An edit capability needs a second per-entry credential system for a case the rep fixes in seconds.
- **Q14 — `{index}_{name}` is a zero-padded 1-based index plus the primary field's value, kept in
  Arabic** and sanitised (path separators, control characters, leading dots, Windows reserved names;
  40-char cap), falling back to the index alone when nothing survives. The press operator reads
  Arabic; transliterating would make the folder harder to match against the garment. The master
  index PDF carries the full unsanitised value and is the authoritative mapping. Storage keys keep
  their existing `production/{order_number}/…` namespace — §7's shape is the **ZIP member path**,
  which is what the acceptance opens.
- **Q15 — every unit gets its own manufacturing artefacts; the documents stay at order level.** Per
  unit: the sublimation transfer or the per-colour cut files and weeding guide, per panel. Per
  order: one proof, one job sheet, one master index — §6 already specifies the proof as carrying a
  "per-unit personalisation list", so one approval gates all sixty (§8). Consequence: sixty units ×
  two panels is the largest render job the pipeline has faced, so generation commits incrementally
  and the ZIP download streams instead of being assembled whole in memory.
- **Q16 — the class table is its own route** (`/[locale]/configure/class/[setId]`), not a panel
  inside the editor: sixty rows with previews and warnings is a page of work, the person doing it is
  often not the person who drew the design, and the Phase-5 bottom-sheet layout has no room for a
  table on a phone. Import shows the parsed rows for review before committing.
- **Q17 — the Playwright harness is built in this phase (T11), and runs in `make test-e2e`, not
  `make test`.** §14 names it non-negotiable, it has never existed, and the defect it would have
  caught (the Phase-5 T15 cart break) survived two phases. It needs a running API, a worker, a
  seeded database and a built frontend, so `make test` stays the fast hermetic gate it is today.
  **This is the decision that takes the phase from fifteen tasks to sixteen.**
- **Q18 — Phase 6 proceeds with the Safari/iOS shaping gate still open,** unchanged in kind from
  Phase 3 and Phase 5 but larger in volume: the class link puts the platform on dozens of phones the
  shop does not own. If Apple hardware appears during the phase, run it at T14 where mobile and
  Arabic input are already the subject. The class-link page itself renders names in HTML, not on a
  canvas, so it adds no new shaping exposure.
- **Q19 — a design with marked fields is still an ordinary design** and can be bought on its own,
  printing the placeholder text as drawn. Field marking is metadata the bulk flow reads; it changes
  no existing path — which is what keeps T1 from breaking every Phase-3 to Phase-5 test.
- **Q20 — inventory is unchanged:** `services/inventory.py` decrements by `OrderItem.quantity` at
  `in_production` and restocks on cancellation, and Q5 makes that number the row count. Confirmed
  rather than assumed, because a class order is the first time it is large enough for an off-by-one
  to empty a shelf.

**Two further Phase-6 decisions, taken at T3 (2026-08-30) because §7 is ambiguous and the task
could not proceed without them.**

- **The room a personalised field has is the run its panel offers at the object's angle, capped by
  where the field actually sits** — not the master Textbox's own `width`. §7 item 3 says "names too
  long for the field's **bounding box**", which reads as if the master's box is a frame. It is not:
  the editor's `autoFitWidth` (`components/configurator/StoleCanvas.tsx`) makes a field's box **hug
  its own placeholder**, capped at `platenRunLength`, so the `width` in the canvas is a consequence
  of the placeholder text. Measuring against it would flag every name longer than the placeholder,
  including ones the shop prints without noticing. **So the room is the panel's:**
  `platen_run_length(panel.width, panel.height, angle, cross_axis)` — the same number the editor
  caps at, ported to `app/core/textfit.py` as a twin — **taken together with the headroom the field
  has from where it sits** (`_forward_headroom`). The second term is the server's own: the editor
  does not need position because it *clamps a growing box back inside the panel*, and the server
  cannot move a name it is only measuring. Without it a field anchored near a strip's far end would
  be told it has the whole 1600 mm, and the row would pass the table only for T7's re-validation to
  refuse the derived design with `design.object_out_of_bounds` — a checkout blocked by a message
  about the design when the fact is about the row. **Cheap to revisit:** both terms are geometry,
  not stored data. **Cost:** the headroom assumes the run grows **forward** along the baseline,
  which is what Fabric does (the box is pinned by `left`/`top` and its width grows) — asserted
  against the renderer itself in `tests/test_personalization_rows.py` rather than derived from the
  transform, so a change to the placement model fails a test instead of silently mis-measuring.
- **An empty cell is a row error that blocks checkout, not a warning.** §7 item 3 lists "empty
  cells" among the validations without saying what they cost, and Q9 makes only a below-minimum
  overflow a hard block. **Reason:** an unfilled field does not print blank.
  `personalization.substitute` leaves an object the row does not fill exactly as the master drew it
  (T1, deliberately — so the empty cell is *visible* rather than papered over), which means the
  garment is pressed with the **placeholder** on it: a stole reading "اسم". That is unfixable once
  the press has closed and no customer asked for it. **Cheap to revisit:** severity is one field on
  the issue; nothing else changes.

**Two further Phase-6 decisions, taken at T4 (2026-08-30) because §7 item 2 and the phase plan are
silent on both, and the parser cannot be written without them.**

- **Every column of an imported file must name a declared field; a header is matched to a field
  key, never guessed at.** A header resolves by normalising it — NFKC, edge marks and whitespace
  stripped, casefolded, inner spaces to underscores — and matching a declared key exactly. Anything
  else is refused **naming that column** (`unknown_column`): an Arabic label such as `الاسم`, a
  serial-number column, a field the master no longer declares. A declared field with no column is
  `missing_column`. **Reason:** Q1 is explicit that nothing may assume header == key, which makes
  the resolution a step that has to exist and therefore a step that has to be able to *fail*. The
  two alternatives both lose data quietly — ignoring an unrecognised column means a `department`
  the master dropped is silently not printed, and resolving a lone column positionally means a file
  that turned out to have **no header row** has its first graduate eaten as a header. A refusal that
  names the column tells the representative exactly what to rename. **Cheap to revisit:** a
  header-mapping UI at T12 (or an alias map passed in) extends this without changing the contract,
  because the resolution is one named function with one code.
- **A cell longer than the per-cell cap refuses the file, naming the row and the column.**
  `personalization.max_cell_length`, default 200 characters (Rule 4; the row is seeded with the
  other Phase-6 settings at T6, and the pure parser takes the resolved number). **Reason:** this is
  the memory/abuse bound, not a fit rule — whether a name fits a panel is measured with harfbuzz in
  T3 — and a 200-plus-character cell is a mis-parsed file (a whole paragraph landing in one cell),
  not a long name. §13.1's "reject, never silently correct" and T9's "refused, not truncated" both
  point the same way: truncating would press a cut-off name onto a stole. **Cheap to revisit:** the
  cap is a `Setting` and the severity is one raise.

Cheap to revisit once the thing is running (all `Setting` values or UI policy): Q4's amount, Q8's
cap, Q7, Q12, Q13, Q14. Expensive to reverse, and therefore the ones to challenge before T1: Q1,
Q3, Q5, Q6, Q9/Q10, Q11, Q15.

### Phase 5 decisions (2026-08-29, during T15)
- **Q16 resolved — the order queue's print-method filter ships; the production-day view and
  low-stock alerting do not.** §11 lists all three and §15 assigns none of them to a phase. The
  filter rode along here because Phase 5 is the phase that makes method mix real: before it, every
  configured order was effectively one kind of job. The other two go to Phase 7 with the rest of the
  admin reporting. *Implementation consequence worth recording:* the filter reads the method off
  `OrderItem.design_json`, the same frozen field the renderer reads, rather than a denormalised
  column — so there is no second source of truth to drift, and no migration.
- **The §15 acceptance walkthrough is a throwaway script, not a committed harness.** The Phase-5
  acceptance genuinely needs a browser (touch, a pinch, the canvas), and one is available here
  (Chrome for Testing 151 + Playwright from the npx cache). It was driven by a scratchpad script and
  the *results* recorded, rather than adding a Playwright dev dependency and an `e2e/` tree inside a
  task whose plan says "no feature code". The missing harness is recorded as a gap instead, so it is
  visible rather than silently absent — see Known gaps.
- **`make lint` now typechecks the frontend.** `npm run typecheck` joins eslint in `lint-web`.
  eslint does not typecheck and vitest transpiles without checking, so a TypeScript-strict project
  had no gate on `tsc` at all — and was carrying a failing one. A rule nothing enforces is a
  preference.


### Numeral system (2026-08-29, post-Phase-5 fix)
- **The Arabic locale displays Western (Latin) digits, not Arabic-Indic ones.** `numeralSystemForLocale`
  (`frontend/lib/format/numerals.ts`) now maps *both* locales to `latn` through an explicit
  `Record<Locale, NumeralSystem>` table. *Rationale:* reported by the shop — Libya writes numbers
  with Western digits in Arabic text; ٠١٢٣ is Egyptian/Levantine/Gulf usage and reads as foreign
  here. The previous `ar → arab` mapping was an assumption, not a §12 requirement (SPEC §12 only
  lists the numeral system as a future *user preference*). The `"arab"` member of `NumeralSystem`
  and the explicit `numeralSystem` argument on every formatter are untouched, so that preference
  toggle still plugs in as an addition — only the locale default changed. Prices, dates and counts
  all route through the three formatters, so this is the single point of change.
- **The same convention applies to seeded Arabic *content*.** `backend/scripts/seed.py` wrote its
  Arabic strings with Arabic-Indic digits; all five are now Western: the two template lines
  (`خريج 2026`, `دفعة 2026`), the two free-shipping rate names (`فوق 500 د.ل`, `فوق 800 د.ل`) and the
  `shop.hours` setting. Both upserts overwrite on re-run, so `make seed` migrates an existing
  database. *Consequence worth knowing:* a template line is now a **mixed** Arabic/Latin-digit run,
  which is exactly the case T5's standing bidi deferral does not itemise — the server shapes the
  line as one RTL run, so the digits print in reverse (`2026` → `6202`), while the browser's bidi
  shows them correctly in the editor. This is **not new** — `٢٠٢٦` reversed to `٦٢٠٢` the same way,
  measured on the seeded Cairo through `shape_clusters` — but the demo templates are now a standing
  example of the deferred case, so bidi itemisation should be picked up before the templates are
  printed rather than merely previewed.

### Phase 5 decisions (2026-08-28, during T7)
- **A curved text object carries a `curvature` scalar; the arc is re-derived, never trusted.**
  Fabric serializes the `Path` it draws the letters along, and both tiers ignore it — the server
  rebuilds the arc from `curvature` + the box width (`render/curve.py`, `lib/canvas/curve.ts`).
  *Rationale:* the phase-5 Q3 clip-art precedent applied to the second thing on the canvas that has
  geometry. The alternative — parsing the client's path command array — puts arbitrary
  customer-supplied geometry on the validation hot path and needs a command allowlist and a
  segment cap to be safe. The cost is one formula held in two languages, the same arrangement
  `app.core.arabic` / `lib/arabic.ts` already have, and `tests/test_curve.py` reads the TS source
  to keep the shared constants honest.
- **"Bounds computed along the path" is delivered by the renderer, not by a curved estimate in the
  validator.** `design_metrics.measure_design` measures by building the design through the
  production renderer, and CONVENTIONS §6 forbids a second way to size an object — *"a parallel
  estimate beside the renderer's layout is free to drift from what actually prints"*. So T7 taught
  `render/scene` to place a curved line's glyphs on the arc and the bounds check followed for free,
  rather than overriding the flat bounds with an envelope that T8 would have deleted. It also
  closed, before it opened, the window in which a curved design would have measured curved and
  rendered flat. The residue for T8 is narrower than planned: swap per-grapheme shaping for one
  shaped run with per-glyph advances, and add the artefact-level checks.

- No Docker. Native dev setup; systemd + Caddy in production.
- Database: PostgreSQL 16 local, database `nibras_dev`, role `nibras`.
- Arabic text rendering — two-tier architecture (ADR-001, supersedes SPEC §5.5):
  native browser shaping via `fabric.Textbox` in the editor, harfbuzz shaping →
  glyph outlines server-side for production artefacts. The proof PDF is generated
  by the production pipeline, so the existing proof-approval gate is the
  reconciliation point for any client/server shaping divergence. A `TextShaper`
  interface is defined in the frontend from the start, with `NativeShaper` as the
  only implementation, so `HarfbuzzShaper` can drop in if needed.
  Detail, guardrails and Phase 3 acceptance criteria: `docs/decisions/ADR-001-arabic-text.md`.

### Phase 4 decisions (2026-08-23/24, resolving docs/phases/phase-4.md §4 Q1–Q11)

Consolidated here because they were previously spread across the phase plan and thirteen task
entries, which is not somewhere you can look a decision up.

- **Q1 — renderer language: Python** (not a Node headless-Fabric service). `uharfbuzz` + `fontTools`
  + `svgwrite` + `cairosvg`/ReportLab inside the existing RQ worker. No second runtime to deploy,
  monitor or keep font-synced. Accepted trade-off: the editor and the server are different shapers,
  so they can disagree — **the proof gate exists precisely to catch that** before material is cut.
- **Q2 — vector/PDF split (partly REVISED at T9):** SVG scene → `cairosvg` for the true-size vector
  artefacts (sublimation, weeding guide); vinyl cut files stay SVG (a cutter consumes SVG directly);
  ReportLab for the paginated proof + job sheet. T9's revision: the proof/job-sheet **Arabic** runs
  are drawn as **outlines** like everything else rather than as ReportLab text, so Rule 1 holds
  uniformly and Arabic shaping is correct in the documents the customer actually approves.
- **Q3 — proof credential: a `proof_token` column on `Order`** (+ `proof_sent_at`/
  `proof_approved_at`, later `proof_reminder_sent_at`), one active proof per order. Re-proofing
  mints a new token and kills the old link.
- **Q4 — pricing gains `printed_area_cost`**: mm² × a `Setting` rate, computed from the exact
  harfbuzz area. Plugged into the single `PricingService` as another breakdown component, never a
  second formula (Rule 2).
- **Q5 — sublimation colour correction (confirmed at T7):** a two-layer `Setting`-backed table — an
  exact swatch map consulted first, then a per-channel gain/offset curve for the rest of the space
  (sublimation lets a customer pick any hex). Ships as **identity**; see the calibration caveat under
  "Known gaps".
- **Q6 — §5.4 minimum thresholds** (`configurator.min_text_height_mm`,
  `configurator.min_vinyl_stroke_mm`) as `Setting`-backed `design_validation` rules with their own
  `design.*` error codes, on the cart-add and checkout paths.
- **Q7 — inventory (confirmed at T11):** exact decrement for stoles; **estimated** vinyl length from
  the frozen design's bounds + a `Setting` waste margin. Decrement on `in_production`, restock on
  `cancelled`, both in the same transaction as the status change. Low-stock *alerting* UI deferred.
- **Q8 — the 24 h reminder is a systemd timer** (confirmed at T11), not `rq-scheduler`: one hourly
  query does not justify a new dependency and a second supervised process, and the sweep is
  idempotent (`proof_reminder_sent_at`), which is what makes the cheaper option safe.
- **Q9 — rejection returns the order to `payment_confirmed`** (confirmed at T11) and **clears the
  token**, so the rejected proof's link dies. Customer-side editing of a placed design is out of
  scope.
- **Q10 — `PrintMethod` stays a structural enum** (confirmed at T8): a new print *technology* is a
  structural change, whereas a new stole colour is only a DB row. This is not a Rule-4 violation —
  Rule 4 governs colours/prices/rules, not the two spec'd methods.
- **Q11 — stands at its recommended default.**

Two calls made during implementation rather than at planning time, both recorded at their call
sites: **the proof render is not behind the production gate** (it is the gate's *input*; gating it
would deadlock the pipeline), and **`proof_approved` is not an admin-reachable transition** (only
the customer's token sets it, mirroring how `payment_confirmed` is reachable only through
`verify_payment`).

### Phase 1 decisions (2026-08-13, resolving docs/phases/phase-1.md §4)
- **Auth (Q1):** httpOnly, SameSite session cookies backed by a Redis session store,
  with CSRF tokens on session-cookie routes (SPEC §13.7). No JWT.
- **Schema scope (Q2):** the initial migration creates only the Phase-1 subset —
  Category, Product, ProductVariant, ProductImage, PriceTier, User, Address, Setting.
  Configurator/design/order/cart tables are added via additive Alembic migrations in
  their own phases. No placeholder tables for future phases.
- **Currency precision (Q3):** money stored as integers in dirham = 1/1000 LYD (scale
  factor 1000, 3 decimal places). Scale factor documented in a `Setting` row and in
  `.env.example`. No floats or Decimal-as-currency columns.
- **Guest scope (Q4):** Phase 1 delivers guest sessions (proceed without an account) and
  the User/Address plumbing only. Guest order lookup (order# + phone, §13.8) lands in
  Phase 2 with orders.
- **Variants/tiers (Q5):** ProductVariant and PriceTier tables and admin CRUD for their
  stored fields ship in Phase 1, but no pricing math — that is Phase 2 (Rule 2 / §4).
  Product pages display `base_price` as a hint only.
- **Product images (Q6):** build the `StorageBackend` interface + local-FS impl now;
  admin image upload persists the URL only, never base64 (§13.3).
- **Deploy artefacts (Q7):** systemd units, Caddyfile and backup script are deferred to
  Phase 7 hardening. Phase 1 ships a working dev environment + `SETUP.md` only.
- **SEO depth (Q8):** minimal per-page title/OG metadata in Phase 1; sitemap.xml,
  robots.txt and JSON-LD `Product` schema deferred to Phase 7. **— CLOSED at phase-7 T22,
  2026-09-11.** All of it exists, plus canonical + `hreflang` and Open Graph on the product and
  category pages. Q21 (is §14's SEO work in scope at all, given §15's Phase-7 list does not name
  it) is answered as D39: yes.

### Phase 2 decisions (2026-08-18, resolving docs/phases/phase-2.md §4 Q1–Q4)
- **Cart lines are always variant-based (Q1).** Every purchasable `standard` product must have
  at least one (default) `ProductVariant`; `CartItem` references `product_variant_id` (or the
  Phase-3 `design_id`) faithfully to SPEC §3 — **no** `product_id` column is added. The T7 seed
  is extended so all standard products (the classic stole already has 3 variants; the cap gets
  ≥1) are purchasable. Adding an `upload`/`configurable` product to the cart is rejected with a
  specific code until its phase lands (ties to Q7).
- **Tax is on the discounted goods subtotal; shipping is not taxed (Q2).** `tax =
  round_half_even(rate_percent × (subtotal − discount))`, with `rate_percent` read from the
  `tax.rate_percent` **Setting** row (Rule 4), not a constant. The `PricingService` also reads
  the **minor-unit scale from the `currency.minor_unit_scale` Setting** — this makes the DB
  Setting the single authoritative backend money-scale source and **resolves the Phase-1
  "two backend currency sources" gap** (`core.config` stays the frontend-mirror/build-time
  value; pricing math reads the Setting). All arithmetic integer dirham, banker's rounding once
  at the end.
- **The §8 order state machine is kept whole, but a standard order skips proof + production
  (Q3).** Standard path: `draft → awaiting_payment → payment_confirmed → ready_for_pickup |
  shipped → completed` (+ `cancelled`/`refunded`). `proof_sent`/`proof_approved`/`in_production`/
  `quality_check` remain in the enum, dormant until configured/upload orders (Phase 3/4). The
  T10 transition validator encodes which transitions are legal per order composition, so the
  proof gate activates automatically when design line items exist.
- **Backend notification templates live in a backend-owned bilingual registry (Q4).**
  `services/notifications/templates/` holds `ar`/`en` template sets keyed by template name,
  selected by the order's language with graceful fallback — mirroring the frontend "no literals,
  strings in message files" rule on the server side. **Not** shared with next-intl (different
  runtime). Recipient phone/email stay covered by the §13.7 PII log redaction.

### Phase 2 decisions (2026-08-18, resolving docs/phases/phase-2.md §4 Q5/Q6/Q8)
- **Payment state: `payment_method`/`payment_status` on `Order` (per §3) plus a dedicated
  `Payment` table (Q5).** The `Payment` row holds provider metadata, the bank-transfer
  **receipt URL** (via `StorageBackend`, never base64 §13.3), `verified_by`, and `verified_at` —
  a cleaner audit trail than columns on `Order`, and it gives the card-gateway stub a home. This
  is a **modelling addition beyond §3's explicit table list** (§3 names no `Payment` table);
  recorded under "Deviations from spec". One `Payment` per order in Phase 2 (COD/pickup rows
  carry method+status with no receipt).
- **Coupon fields + canonical value units (Q6):** `code` (unique, upper-cased on save),
  `discount_type` (`percent` | `fixed_amount`, non-native enum + CHECK), `value` (integer),
  `min_order_total` (nullable, dirham), `max_uses` / `used_count`, `starts_at` / `expires_at`
  (nullable), `is_active`. **Value units are canonical by type:** `percent` → a whole integer
  percent 0–100 (discount = `round_half_even(value × taxable_base / 100)`); `fixed_amount` →
  integer **dirham**. Fractional-percent coupons are out of scope (revisit with basis points if
  ever needed). All coupon validation (window, min-order, uses, active) is server-side in the
  `PricingService` (Rule 4) — no coupon logic on the client.
- **Order number `NB-{YYYY}-{seq:04d}`, per-year sequence via a row-locked counter (Q8).**
  Prefix `NB`, four-digit zero-pad that **widens** past 9999 rather than truncating
  (`NB-2026-0417`, matching the §3 example). The per-year counter lives in a dedicated
  `order_sequence(year PK, last_value)` table incremented with `SELECT … FOR UPDATE` inside the
  checkout transaction — **not** `COUNT(*)+1` (which races under concurrent checkout) and not a
  global Postgres sequence (those don't reset per year). The counter advances in the same
  transaction that inserts the `Order`, so a rolled-back checkout doesn't burn a number's row
  but may leave a gap — gaps are acceptable, uniqueness + monotonicity within a year are not.

### Phase 1 decisions (2026-08-14, during T3)
- **User auth columns deferred to T4.** T3's `User` carries identity/contact fields only
  (`email`, `full_name`, `phone`, `is_active`). `password_hash` and the `role` enum are
  T4's (auth), added by an additive migration then — keeps the task boundary clean at the
  cost of one intra-phase migration.
- **Address field set:** standard shipping fields — `recipient_name`, `phone`, `line1`,
  `line2` (nullable), `city`, `region`, `notes` (nullable), `is_default` — SPEC §3 lists
  `Address` with no fields; chosen for Libyan addressing (no reliable postal codes).
- **`Product.type` as non-native enum with CHECK.** `Enum(..., native_enum=False,
  create_constraint=True)` renders VARCHAR + a CHECK constraint rather than a native PG
  ENUM type. DB-level value enforcement, and downgrade drops cleanly with the table (no
  orphan type). The default `create_constraint=False` in SQLAlchemy 2.0 would have left the
  column unconstrained — set it explicitly.
- **Alembic version files excluded from ruff** (`extend-exclude = ["migrations/versions"]`
  in `backend/pyproject.toml`). Autogenerated column lines exceed the 100-char limit and are
  rewritten on every `--autogenerate`; `migrations/env.py` and the mako template stay linted.

### Phase 1 decisions (2026-08-14, during T4)
- **Testing now uses a real `nibras_test` database — supersedes T3's "DB round-trips are
  manual, tests stay DB-free" assumption.** Postgres is a confirmed local prerequisite
  (SETUP.md). Session-scoped `alembic upgrade head` against `TEST_DATABASE_URL` (also
  exercises migrations); function-scoped rollback-per-test session
  (`AsyncSession(join_transaction_mode="create_savepoint")`); `fakeredis` keeps Redis out of
  the suite; `@pytest.mark.db` + `make test-fast` split DB tests from pure units; a missing
  or unreachable `TEST_DATABASE_URL` **fails loudly, never skips**. New key `TEST_DATABASE_URL`
  added to `config.py` + `.env.example`; `nibras_test` created once (SETUP.md).
- **Login/register/guest are CSRF-exempt; logout is CSRF-protected.** These three *mint* the
  CSRF token, so they cannot require one; SameSite=lax + credential checks cover them. CSRF
  is enforced on state-changing routes over an existing session (logout now; cart/orders in
  Phase 2).
- **Guest session shape:** `SessionData` with `user_id=None`, `role=None`, `is_guest=True`
  (decision Q4 — a session without a `User` row). `require_role` rejects guests outright.
- **API returns error *codes*, not sentences.** Every failure is `HTTPException(detail=
  {"code": "auth.…"})`; the frontend resolves codes to localized strings (Rule: no
  user-facing literals in code). Codes: `auth.email_taken`, `auth.invalid_credentials`,
  `auth.inactive_account`, `auth.not_authenticated`, `auth.forbidden`, `auth.csrf_invalid`.
- **Email is a plain `str`** (normalised lower-case, light `@` check) rather than Pydantic
  `EmailStr`, to avoid the `email-validator` runtime dependency in Phase 1. Swappable later
  without changing the wire shape.
- **ruff: `Depends`/`Query`/`Path`/`Header` marked immutable** (`flake8-bugbear.
  extend-immutable-calls`) so FastAPI's dependency-injection idiom does not trip B008.

### Phase 1 decisions (2026-08-14, during T5)
- **Catalogue read responses are locale-resolved, not bilingual passthrough.** Endpoints take
  `locale` (`ar`|`en`, default `ar`); the read layer resolves each `*_ar`/`*_en` pair with
  fallback to the other locale, so the client displays a single value. Honours "the fallback
  lives in the read layer, not the DB/client" (CONVENTIONS §3, T3 model docstring). Each
  response echoes the `locale` it was resolved for.
- **Variant inventory is exposed only as a derived `availability` band, never a raw count.**
  `PublicVariantOut` is a *separate* public schema (not a field-exclusion on an admin model —
  exclusion lists rot silently when a column is later added) with `availability` ∈
  {`in_stock`,`low_stock`,`out_of_stock`} and **no** `stock_qty`. The band is computed
  server-side against `Setting["inventory.low_stock_threshold"]` — a DB row (Rule 4), not a
  code constant — defaulting to `0` (low band collapses to in/out of stock) when the row is
  absent or unparseable. The threshold `Setting` is seeded in T7.
- **Public product routes serve active products only** (`is_active = true`); an inactive or
  unknown slug returns `404 {"code": "catalogue.product_not_found"}`. Admin preview of inactive
  products is a T6/T10 concern on a separate, role-guarded surface.
- **No `Cache-Control` header yet.** The read routes are pure, cookie-free GETs (inherently
  CDN/SSR-cacheable, §14); explicit cache headers + an invalidation story that survives admin
  edits (T6) are deferred to Phase 7 hardening. **— ADDRESSED at phase-7 T22, 2026-09-11, in the
  web tier rather than here.** These three routes are the only `lib/api` calls allowed to carry
  Next cache options, precisely because of the property this note states; the pages built on them
  are cached and invalidated by slug. No header was added to the API response itself — that would
  be a second copy of the policy with nothing able to invalidate it.
- **Category tree built in Python from one flat, `sort_order`-ordered query** rather than a
  recursive CTE — adequate for Phase-1 catalogue sizes and dialect-agnostic. Revisit if the
  tree grows large.

### Phase 1 decisions (2026-08-14, during T6)
- **Variant CRUD and admin read endpoints are part of T6** (user-confirmed this session). The
  T6 task-file file list named only Product + ProductImage + PriceTier, but decision Q5 says
  ProductVariant admin CRUD ships in Phase 1 and T6 is the *only* admin catalogue-CRUD task, so
  variant CRUD lands here. Admin `GET` list/detail were added too: the public T5 API is
  locale-resolved, active-only and hides `stock_qty`, so it cannot back the T10 edit form — the
  admin surface returns the raw bilingual rows incl. inactive + stock.
- **Deactivate, not delete.** `DELETE /admin/products/{id}` sets `is_active=False` and returns
  the row; catalogue rows are never hard-deleted because Phase-2 orders snapshot them. Variants
  and image rows *are* hard-deletable (not order-referenced in Phase 1).
- **Price tiers are replaced as a whole set** (`PUT /price-tiers`) rather than per-row CRUD —
  matches how the T10 admin form edits a tier table, and lets the ladder be validated as a unit
  (non-overlapping, ascending; only the top tier open-ended; gaps allowed). This is data
  integrity, not pricing math (Rule 2 stays Phase 2) → invalid ladder is 422
  `admin.price_tier_invalid`.
- **Uploads validated by magic bytes, not extension (§13.6), at the point bytes are accepted.**
  `core/imagetype.sniff_image` accepts PNG/JPEG/WebP/GIF by signature; the client-supplied
  filename/`Content-Type` is ignored. Only the storage URL is persisted (§13.3); a 10 MiB cap
  guards the read. Signed/expiring URLs + virus scan remain Phase 7.
- **Storage stays behind the interface; the service is web-agnostic.** The router owns
  `UploadFile`/`Form` and `get_storage()`; the service takes/returns plain values (incl. the
  image URL, so the router can drop the stored object on delete). Deleting the object recovers
  the key by stripping the local backend's base URL (best-effort; a non-matching prefix skips
  the object delete but still removes the row).

### Phase 1 decisions (2026-08-14, during T8)
- **Locale validation is a local `isValidLocale` type guard, not next-intl's `hasLocale`.**
  `hasLocale` was added in next-intl **4.0**; the installed line is **3.26.5**, so it isn't
  exported. `routing.ts` provides `isValidLocale(value): value is Locale` against
  `routing.locales`. Swap to `hasLocale` if/when the project moves to next-intl v4.
- **Hard Rule 5 is enforced with an ESLint `no-restricted-syntax` rule, not a Tailwind ESLint
  plugin and not `eslint-config-next`.** Two selectors match physical classes
  (`ml-/mr-/pl-/pr-/left-/right-/text-left/text-right`) in `className` string **and** template
  literals; the regex tolerates variant/`!`/negative prefixes and does not trip `text-red-*`.
  Chosen to keep T1's pinned dependency set unchanged (no new devDeps). Trade-off: it does not
  catch physical classes built in `clsx()`/helper variables — acceptable for Phase 1; revisit
  if class composition grows. `next build` warns the Next ESLint plugin is absent (benign — we
  run our own `eslint .`).
- **`pl-`/`pr-` are banned too, beyond CONVENTIONS §5's literal list.** §5 spells out
  `ml-/mr-/left-/right-/text-left/text-right`; physical padding has the same RTL hazard and
  logical equivalents (`ps-`/`pe-`), so the lint rule bans it as well. (CONVENTIONS §5 could be
  updated to match; not done this task.)
- **A minimal `app/[locale]/page.tsx` ships in T8 even though T9 owns storefront pages.** The
  T8 acceptance criteria require `/ar`→`dir=rtl` and `/en`→`dir=ltr` to actually render, which
  needs a page for the route to resolve. It is a commented verification probe (site name +
  locale + `dir` + one Arabic/one Latin line, no data/nav) that T9 replaces — not future-phase
  scaffolding.
- **UI-chrome fonts: Cairo (Arabic) + Inter (Latin) via `next/font/google`**, self-hosted at
  build (satisfies §5.8-6 "never CDN at runtime"). These are separate from the Phase-3
  `DesignFont` canvas/print binaries (which must be byte-identical frontend↔server); the UI
  font choice does not constrain that later decision.
- **API client targets un-prefixed backend routes** (`/catalogue/...`, not `/api/catalogue/
  ...`) — main.py mounts routers without an `/api` prefix. `NEXT_PUBLIC_API_BASE_URL` carries
  only the origin.

### Phase 1 decisions (2026-08-15, during T9)
- **Currency code + minor-unit scale are build-time config on the frontend**
  (`NEXT_PUBLIC_CURRENCY_CODE`/`NEXT_PUBLIC_CURRENCY_MINOR_UNIT_SCALE`), mirroring the backend
  `.env.example` (§2), **not** fetched from a DB Setting row. One `formatMoney` utility
  (`lib/format/numerals.ts`) is the sole reader of the scale; no component reads it or calls
  `Intl` directly. A DB-driven `/settings` currency source is deferred; `formatMoney` is the
  single seam to move it behind. **Guard against drift:** the backend exposes its code+scale at
  public `GET /meta`, and a **dev-only** `CurrencyEnvCheck` `console.error`s if the frontend env
  disagrees (a silent scale mismatch would ×/÷ every displayed price by ten).
- **Numeral system is locale-derived for now**, via `ar-LY`/`en-LY` + `Intl`
  `numberingSystem`. The core formatter takes an **explicit `numeralSystem`** param so the §12
  *independent user preference* (deferred) plugs in there as an addition, not a refactor; the
  Phase-1 caller derives it from the active locale (`numeralSystemForLocale`).
- **SSR is done with TanStack Query prefetch + `HydrationBoundary` + `useSuspenseQuery`**, not
  bare server-component fetching, to honour CONVENTIONS §4 ("all server data flows through
  TanStack Query") and set the pattern for T10 / Phase-2 client data. A per-request
  `getServerQueryClient = cache(makeQueryClient)` lets a page and its `generateMetadata` share
  one fetch. `server-only` is **not** imported (package absent; not added to keep T1's deps) —
  the cached client module is imported by server components exclusively.
- **The home page is `dynamic="force-dynamic"`**; category/product pages are already dynamic
  (dynamic `[slug]`, no `generateStaticParams`). Storefront pages render on demand so a clean
  `next build` / `make dev-web` doesn't require the API to be up. Static/CDN caching +
  invalidation-on-admin-edit is Phase 7 (consistent with T5's "no Cache-Control yet").
- **`/meta` sources currency from `core.config`, not the DB Setting rows** T7 seeds
  (`currency.code`/`currency.minor_unit_scale`). Two sources exist; the config one is the
  build-time truth the frontend mirrors. Reconcile (one authoritative source) if/when currency
  becomes DB-driven.
- **A backend endpoint (`/meta`) shipped inside a frontend-focused task.** T9's file list is
  frontend-only, but the user-requested currency-drift guard needs the backend to publish its
  code+scale; `/meta` is the minimal, reusable surface for it (also a future home for
  locales/currency if this goes API-driven).

### Phase 1 decisions (2026-08-15, during T10)
- **The admin surface is client-side TanStack Query, not SSR prefetch.** Unlike the storefront
  (T9: server `fetchQuery`+`HydrationBoundary`+`useSuspenseQuery`), admin pages are `'use client'`
  components that fetch/mutate on the client with `apiFetch`'s `credentials:"include"` (the httpOnly
  session cookie). Rationale: the surface is interactive and auth-gated, and SSR prefetch would need
  to forward the request cookie into the server query client — avoidable complexity for zero SEO
  benefit (admin is non-indexed). The single `["me"]` query is the source of both the role (guard)
  and the CSRF token (mutations), so they can't drift.
- **Client-side role guard (`RequireAdmin`) is UX, not security.** It redirects non-admins to
  `/admin/login`; the real authority is the server — every `/admin/*` route is
  `require_role(admin)`+`require_csrf` (T6). Never treat the client guard as an access control.
- **Category options for the product form reuse the public `/catalogue/categories` tree**
  (flattened to id+name), rather than adding an admin category-list endpoint. Category CRUD is not
  in Phase 1; the public read is sufficient to pick a `category_id`. Revisit when admin category
  management lands.
- **Money is entered in major units (LYD) and converted view-side.** `lib/format/numerals` gained
  `majorToMinorUnits`/`minorUnitsToMajor` (inverse of `formatMoney`); the form shows LYD, the API
  contract stays integer dirham. This is presentation parsing, **not** pricing math (Rule 2) — no
  formulas, tier math or totals exist on the client. `formatMoney`/these helpers remain the only
  place the minor-unit scale is read.
- **`ProductType` is mirrored as a frontend Zod enum** (`z.enum(["standard","upload",
  "configurable"])`), consistent with how `lib/api/catalogue` mirrors the Pydantic contract. It is a
  structural domain enum, not the colour/method/price *business data* Rule 4 governs (which must come
  from DB rows).
- **Variant CRUD UI deferred (task-scope decision).** The T10 file list names bilingual fields +
  price tiers + image upload, not variants; the §15 acceptance loop needs only product fields. The
  T6 variant admin API is unused by the UI for now — ~~a later task (or Phase 2) can add the
  editor~~. **Still unbuilt at 2026-09-02**, five phases later: "a later task" named no owner, which
  is exactly the failure the working agreement's new backend-complete / UI-deferred rule exists to
  prevent. Now tracked under "Known gaps / deferred" with a phase.
- **CSRF token is replayed in `X-CSRF-Token`** (a `CSRF_HEADER` constant in `lib/api/auth`, matching
  the backend `settings.csrf_header_name` default). Image upload sends `FormData` **without** a
  Content-Type header so the browser sets the multipart boundary; only the CSRF header is added.

### Phase 1 decisions (2026-08-14, during T2)
- **`.env` location:** ~~a single `.env` at the repo root~~ **superseded (2026-08-14, after
  T4): `.env` and `.env.example` now live in `backend/`.** `app/core/config.py` anchors
  `env_file` to `parents[2]/".env"` (= `backend/.env`) as an absolute path so it loads
  regardless of cwd. The frontend gets its own env config when it is wired up (T8); Next.js
  reads env from `frontend/`, so it never depended on the root file.
- **`/health` criticality model:** dependencies are classified **critical** vs
  **non-critical** — database is critical; Redis and storage are non-critical. Overall
  status: any critical down → `"unhealthy"`/HTTP 503; only non-critical down →
  `"degraded"`/HTTP 200; all up → `"healthy"`/HTTP 200. Each dependency reports its own
  `critical` flag. **Supersedes T2's original "503 if any dependency is down" behaviour.**
  New dependencies default to non-critical unless the app cannot serve without them.
  Recorded in `docs/CONVENTIONS.md` §3.

## Known gaps / deferred
- **The sitemap carries no `lastmod`** — phase-7 T22, 2026-09-11, **a deliberate omission**. The
  public `ProductSummary` / `CategoryNode` contracts carry no timestamp, and the alternative —
  `new Date()` per request — would tell every crawler the whole catalogue changes continuously,
  which is worse for ranking than saying nothing. **What closing it takes:** an `updated_at` on
  `schemas/catalogue.ProductSummary` (and the category tree), its Zod mirror, the T20 contract
  check and `openapi.json` — a backend contract change, declined inside a task named "(frontend)"
  for the same reason T18 declined one. **Owner if it is taken up: whoever next changes
  `backend/app/schemas/catalogue.py`**, since that is the file the change lands in and it is a
  two-line addition once someone is already there. **Trigger:** Search Console reporting crawl
  staleness, or the catalogue growing past a few hundred products.
- **There is no default social card image** — phase-7 T22, 2026-09-11. `frontend/public/` holds the
  four pinned fonts and the §5.6 stole assets and nothing else, so the site-level Open Graph tags
  ship with no `og:image` and `twitter:card` is `summary` rather than `summary_large_image`.
  Product pages are unaffected — they use the product's own first image, with its `alt`. Inventing
  a brand card the shop has not supplied would be fabricating an asset, which is why the field is
  absent rather than pointing at a placeholder. **Owner: the shop** — this needs a designed
  1200×630 image, not code. **What closing it takes:** drop the file in `frontend/public/`, add
  `openGraph.images` and switch `twitter.card` in `app/[locale]/layout.tsx` — under ten lines.
  **Trigger:** the shop supplying the image.
- **`next/image` optimisation is unbuilt, and the comment that deferred it named no owner** —
  raised at phase-7 T22, 2026-09-11. `components/ProductCard.tsx` and `ProductDetailView.tsx` use
  plain `<img>` with a comment reading *"next/image domain config and optimisation are deferred to
  Phase 7 (§14)"*. **That pointer is wrong on both halves and is corrected here rather than
  carried:** §14's text never asks for image optimisation (it asks for lazy-loading Fabric and the
  clip-art library, which Phase 5 did), and T22 — the only §14 frontend task — did not take it,
  because its file list does not name those components and the change needs
  `next.config` `remotePatterns` for the storage host plus a look at what that does to the §14
  bundle budget. It is a **performance improvement, not a defect**: the images render, they are
  storage-hosted and already reasonably sized by the seed. **Owner if it is taken up: whoever next
  works on storefront performance**, with T24's load check the natural moment. **Trigger:** the
  load check finding image weight on the critical path, or the shop uploading unoptimised
  photographs at full camera resolution.
- **A dropped cache tag is served stale once** — phase-7 T22, 2026-09-11, **behaviour, not a
  defect, recorded because it looks like one**. `revalidateTag` marks the entry stale and Next
  serves it `stale-while-revalidate` while regenerating, so an admin edit can need a second reload
  to appear. `e2e/seo.spec.ts` re-reads rather than reading once for exactly this reason, and
  `docs/RUNBOOK.md` tells an operator to give it one more reload before hunting for a fault. No
  action; it is the documented semantics of the mechanism §14 asked for.
- **~~The §11 reporting dashboard has no screen — the API is the only way in~~ — CLOSED at
  phase-7 T18, 2026-09-10.** `/admin/reports` exists, `AdminNav` links it, and every one of the five
  §11 report lines renders. The entry's own list of what T18 inherited ready-made held up: the
  presets came off `period_presets` rather than out of TypeScript, the resolved `range.timezone` is
  stated on the screen, the `currency` scale drives every money field, and both measures ride on
  every ranked row — though **only one of them can be a ranking**, which is the one thing the entry
  did not anticipate and is carried as its own gap below. `AdminReports` went from the two error
  codes to 42 keys in both locales, and `test_message_parity`'s `ADMIN_BAGS` guard did its job.
  **One correction to this entry's last sentence, since it is now testable rather than aspirational:**
  §12 does not put Arabic-Indic numerals on `/ar`. `numeralSystemForLocale` maps both locales to
  `latn` for Libya and has since Phase 1; what §12 requires and what T18 does is route every figure
  through `lib/format/numerals` rather than formatting in a component.
- **Top products can be ranked by revenue or by units, and only revenue is available** — phase-7
  T18, 2026-09-10, **a deliberate limit with a named cost**, not an oversight. `services/reports`
  ranks by revenue and truncates to `reports.top_products_limit`; `units` rides on each surviving
  row, so the dashboard can *show* units and cannot *rank* by them — a client-side re-sort would be
  the revenue top N reordered, silently missing whichever cheap high-volume product fell outside the
  cut. The screen is honest about it in copy rather than offering a toggle that lies. **What closing
  it takes:** a second ranked list from the backend (`top_products_by_units`, truncated on its own
  measure) plus its schema, Zod mirror and tests — a T17 contract change, declined inside a task
  named "(frontend)". **Trigger:** the shop asking to see unit leaders, which it has not; the
  product owner chose the column over the toggle on 2026-09-09 knowing this. **Owner if it is taken
  up: whoever next touches `services/reports`** — there is no later phase to point at, and this is
  a feature request rather than a defect.
- **The §11 low-stock WhatsApp alert is silent until the shop gives its number** — phase-7 T15,
  2026-09-09, **deliberate (D25)**, and the same disposition as the platen ceiling seeded at 0
  (D24) and `configurator.min_text_height_mm` before it. `notifications.low_stock_recipient` ships
  **empty**, and an empty row means no message is sent — deliberately, because the seed's demo bank
  details are shown to a customer who can see they are wrong, whereas an invented phone number here
  would dispatch real WhatsApp messages to whoever owns it. Everything else is live: the crossing is
  detected, the template exists in both locales, and the dashboard banner — which needs no
  recipient, being derived from current stock — shows every low material on every load. **Trigger:**
  the shop giving its own number. One `Setting` row, no code.
- **~~One of the five configurator-inventory screens is still unbuilt~~ — CLOSED at phase-7
  T14d, 2026-09-08.** All five exist: **vinyl colours** (T14a), the three stole resources —
  **styles, fabric colours and the pairs** (T14b) — **design fonts** (T14c), and **clip art +
  templates** (T14d). `ConfiguratorNav` links all of them and `e2e/admin-clip-art.spec.ts` walks the
  last two in `ar`. The entry's warning was right and was acted on: the phase plan pairs clip art
  and templates as "both multipart upload forms that can share a component", and a template is not
  an upload at all — `POST /admin/configurator/templates` names an existing **design id** and copies
  that row server-side (Rule 3) — so T14d built two independent forms rather than one form twice.
- **~~The T13 admin error codes still have no wording~~ — CLOSED at phase-7 T14b, 2026-09-07.**
  All nine now have bilingual wording in `AdminConfigurator.errors` (`admin.style_in_use`,
  `admin.duplicate_panel_role`, `admin.panel_exceeds_platen`, `admin.style_code_taken`,
  `admin.stole_pair_taken`, `admin.stole_colour_not_found`, `admin.stole_style_not_found`,
  `admin.stole_not_found`, `admin.product_not_found`), added with the screens that can raise them.
  `admin.style_in_use`'s wording names the operation that does work — retire this cut, add the new
  one — rather than restating the refusal.
- **~~No admin screen writes a stole style or a fabric colour — the API is the only way in~~ —
  CLOSED at phase-7 T14b, 2026-09-07.** `/admin/configurator/stole-styles`, `/stole-colours` and
  `/stoles` are built, and `e2e/admin-stoles.spec.ts` performs the §15 loop through them in `ar`.
  The original entry, kept for the reasoning it records: T13 built the write surface for a
  stole's two dimensions (`/admin/configurator/stole-colours`, `/stole-styles`, and
  `PUT /stole-styles/{id}/panels`); nothing in `frontend/app/[locale]/(shop)/admin/` calls it, and
  `AdminNav.tsx` still links no configurator page at all. Until then the §15 promise is performable
  by a developer with an HTTP client, not by the shop — which is §11's actual requirement. **This is
  the phase plan's own split, not a shortfall of T13:** T13 is named "(backend)" and **T14 (admin
  UI: the five configurator-inventory screens)** declares `Depends on: T13` and is the named closer.
  T14's own size note already anticipates splitting at the seam, with **T14a** taking exactly this
  surface (stoles / styles / colours — the hardest forms). **No `admin.*` message keys were added in
  either locale**, deliberately: the new codes (`admin.style_in_use`, `admin.duplicate_panel_role`,
  `admin.panel_exceeds_platen`, `admin.style_code_taken`, `admin.stole_pair_taken`,
  `admin.stole_colour_not_found`, `admin.stole_style_not_found`, `admin.product_not_found`) have no
  screen to resolve them yet — nor do Phase-3 T4's `admin.stole_not_found` and the rest of that set.
  The only message bag with `admin_*` strings is `AdminProducts.errors` (Phase-1 T10), which happens
  to carry `admin_product_not_found` already; the configurator codes have nowhere to live until the
  screens do. `test_message_parity` does not cover `admin.*` — its forcing function is scoped to the
  `design.*` constants, the production-file kinds and the §7 row verdicts — so nothing fails, and a
  key added now would sit unread in both locales. ~~**T14a adds the screens and the keys
  together.**~~ **Corrected: T14a took foundation + vinyl and T14b took this surface**, with the
  screens and their keys landing together as the entry intended.
- **The platen ceiling is seeded at 0, so no panel size is refused until the shop measures its
  press** — phase-7 T13, 2026-09-07, **deliberate (D24)**, and the same disposition as
  `configurator.min_text_height_mm` / `min_vinyl_stroke_mm`, which have shipped at 0 since Phase-5
  T2. `configurator.max_panel_width_mm` / `max_panel_height_mm` exist, are read on every style
  write, and reject with `admin.panel_exceeds_platen` — but only once someone sets them. Picking a
  number here would be the hardcoded manufacturing rule Rule 4 exists to prevent. **Trigger:** the
  shop measuring its press bed. Two `Setting` rows, no code. The structural checks (a repeated role,
  ≥1 panel, dimensions ≥ 1 mm, valid behaviour enums) are live regardless.
- **§13.6's *separate domain* half is ready to switch on, and off by default** — phase-7 T10 took
  the header (D21); **T21 wrote the vhost** (2026-09-11), which is what it was waiting for. §13.6
  offers "a separate domain **or** `Content-Disposition: attachment`". The header ships and is
  enforced on `assets/` and `receipts/`; `deploy/Caddyfile` now carries a **commented
  `{$NIBRAS_MEDIA_HOST}` vhost** proxying only `/media/*`, with the four steps to enable it in
  place — and it is **validated in both states**, so the half that ships commented is known to
  parse. Switching it on touches no application code: every stored URL derives from
  `STORAGE_LOCAL_BASE_URL`. **This is an accepted risk with a name against it, not a deferral:**
  the two measures are additive, the header alone closes the actual risk (a served file executing
  in the app's origin), and a second host is a DNS and certificate obligation the shop takes on.
  **Decided by the product owner, 2026-09-11 (D35); the shop turns it on when it wants it.**
- **A design thumbnail is public to whoever holds its URL** — phase-7 T10, 2026-09-07, **deliberate
  and recorded as D21**, not an oversight. `designs/` is unsigned because a thumbnail is generated
  rather than uploaded (§13.5's noun), because Q12 names it as content meant to render inline, and
  because it is the only public object rendered on a page with no session at all — the §7 class
  link. Its address is an unguessable UUIDv4 and the shop is the only party that ever emits one.
  What is *not* fully covered: a thumbnail composites the customer's own uploaded photo at low
  resolution, so signing `assets/` while leaving its thumbnail open is partial cover for that image.
  **Trigger:** a shop that wants it closed. It is one line in `PUBLIC_STORAGE_POLICY` plus five read
  sites (designs, cart, template picker, class link, admin), each of which would call the same
  `storage.reissue_url` the receipts path already uses — and the §7 class link is the one that has
  to be thought about, since a signed thumbnail there needs a TTL longer than a mailed link's life.
- **An upload order gets no proof and no production artefacts** — phase-7 T5, 2026-09-05. Every
  production path filters on `design_id is not None` (`production.py:881`, `proof.py:108`,
  `inventory._configured_items`, `api/admin/production.py:168`), so an upload line checks out,
  freezes and is tracked, and then the shop has an order whose artwork is reachable only through
  T7's admin panel — no proof PDF, no job sheet, no ZIP. This is **not** an oversight of T5's scope:
  §6's pipeline renders configured stoles from canvas JSON, and printing a customer-supplied file is
  a different operation the spec does not describe. What T5 guarantees is that everything the
  pipeline would need is frozen and reachable: `OrderItem.uploaded_asset_id` plus
  `artwork_snapshot.storage_key`, and the §9 scan gate already covers the asset. **T7 answered the
  question this was waiting on** (2026-09-05): the shop opens the order, reads the frozen preflight
  report, looks at the §9 preview and **downloads the customer's file to print it** — an upload
  order walks the *standard* §8 graph (`_allowed_targets` picks the configured graph only for a
  design line), so it never reaches `proof_sent` or `in_production` and has no §6 artefact to
  generate. What remains is therefore **not a gap but a shape**: an upload order's "production file"
  is the customer's own file, served by the T7 route. If the shop later wants a job sheet or a
  ZIP for upload lines, that is new scope for a phase to pick up, not an unbuilt piece of this one.
- **~~The §11 low-stock surface will show three upload variants that can never run out~~ — CLOSED
  at phase-7 T15, 2026-09-09**, by the first of the two dispositions the entry named ("exclude
  upload variants from it"), and structurally rather than by a filter: `inventory_view` enumerates
  **`StoleBase` and `VinylColor`**, the two things `services/inventory` actually moves, and never
  touches `ProductVariant` at all. There is no row to exclude, so there is no rule to get wrong
  later. A `PRINT-UPLOAD-*` size cannot appear on the stock screen or in the banner, and cannot
  raise an alert. **The variants' own `stock_qty` is untouched and still visible on the product
  screens that own it** — §11's "catalogue CRUD" — which is where a nominal number on a
  made-to-order line belongs. The original entry, for the record — (found at Phase-7 T5,
  2026-09-05). The seeded `PRINT-UPLOAD-*` variants carry a nominal `stock_qty`; `services/
  inventory` moves stock only for design lines, so an upload order consumes nothing on
  `in_production` and restocks nothing on cancellation. That is correct — a print service is made to
  order and the variant is a *size*, not a countable item — and **the cart no longer measures a run
  against it** (`cart.STOCK_EXEMPT_TYPES`, decided during T5). What is left is purely a display
  question: a low-stock report that lists rows with no stock to be low on is noise. **Trigger:**
  T15, which builds that surface and should either exclude upload variants from it or give them a
  meaningful unit. **Owner: T15.**
- ~~**An infected asset does not flag the order it is on**~~ — phase-7 T4, **CLOSED at T7,
  2026-09-05** (`virusscan.flag_orders_for_infected_asset`, **D19**). `record_scan` now walks from
  the infected asset to every **live** order naming it — an §9 upload line through
  `OrderItem.uploaded_asset_id`, a §5.7 canvas image through the frozen `design_json`, both
  confirmed against `order_asset_ids` — and appends a §8 event that **changes no status**
  (`status → the same status`, actor `system`, note `virusscan.infected`). §8 has no "flagged"
  state and a thirteenth one would be a state neither transition table can leave; the hard stop
  stays `assert_order_assets_clean` at the two staff doors. Settled orders are left alone and the
  flag is written once however often the scan re-runs. Walked live: an infected result on
  `NB-2026-0001` put the row on the timeline, in Arabic, with the order still `awaiting_payment`.
- ~~**There is no admin route that serves a customer's artwork bytes yet**~~ — phase-7 T4,
  **CLOSED at T7, 2026-09-05**. `GET /admin/orders/{order_number}/artwork/{asset_id}` serves the
  file and calls `virusscan.assert_clean` on the **live** row, exactly as the gap predicted: the
  route inherited the rule rather than restating it. Walked at each scan status — `pending` → 409
  `virusscan.pending`, `infected` → 409 `virusscan.infected`, `clean` → the customer's own bytes as
  a named attachment.
- **The §9 preflight has no PDF or EPS preview** — phase-7 T3, **D11**, 2026-09-05. §9 asks for "a
  raster preview thumbnail for the admin view"; it ships for PNG/JPG/TIFF and SVG and is
  `{"status": "unavailable", "reason": "no_rasterizer_for_format"}` for PDF and EPS, because
  rasterising either needs Ghostscript, poppler or pdfium and none is installed. **This matters
  because PDF is the format most upload customers bring**, so the common case reaches T7's admin
  screen as text — format · pages · page size · colour mode — rather than a picture. The other five
  §9 checks all work on a PDF, so nothing else is degraded. **Trigger:** the shop asking for PDF
  previews *and* accepting a new dependency. **Owner when it fires:** `pypdfium2` (a self-contained
  pip wheel, no system package) plus `preflight.render_thumbnail`, which is the single function that
  changes — the record already carries a `status`/`reason` shape that becomes `stored` with no
  caller change. Not launch-blocking: an operator can open the customer's own file.
- **A truncated TIFF is not detected as corrupt** — phase-7 T3, 2026-09-05. `_profile_raster` reads
  headers and never decodes (deliberately: a few megabytes of PNG can declare a gigapixel canvas and
  §9 accepts 50 MB), so truncation is caught by an O(1) terminator check — `IEND…` for PNG, `FFD9`
  for JPEG. **TIFF has no terminator**: its IFD chain can legally end anywhere. A TIFF cut off
  mid-transfer therefore profiles successfully and surfaces only as a missing preview. Pinned by
  `test_a_truncated_tiff_is_a_known_gap_not_a_guarantee` so the claim and the code cannot drift.
  **Trigger:** truncated TIFFs actually reaching the press floor. **Owner when it fires:** a bounded
  `Image.verify()` behind the existing `DecompressionBombError` guard, in `_profile_raster`.
- **PDF DPI is not measured inside form XObjects** — phase-7 T3, 2026-09-05. The content-stream CTM
  walk reads image placements at the page level and does not descend into form XObjects, so an image
  placed inside one contributes no placement. Illustrator, InDesign and Word all place images at the
  page level, so this is rare. When it happens the DPI check reports on **what it did see** and
  never a clean bill of health for what it did not. **Trigger:** a customer file whose DPI warning
  is visibly wrong. **Owner when it fires:** `preflight._pdf_walk_content`, recursing into `/Form`
  subtypes with a depth cap.
- **A substituted name wraps at the master's placeholder-hugging box, mid-word** — **RESOLVED at
  T16** (2026-09-04); the entry is kept because what the fix uncovered is worth more than the fix.
  Found 2026-09-03 during T13's live run, by the preview itself; **the defect was in what the shop
  presses, not in the preview**. A field's Textbox hugs its own placeholder — the editor's
  `autoFitWidth` — and
  `derive_canvas` deliberately leaves `width` as the master drew it, so every graduate whose name is
  longer than the placeholder is wrapped by the renderer at that width. Side-panel text also carries
  `splitByGrapheme: true` (the §5.4 single-line auto-fit), so the break is **mid-word**.
  - **Measured on the server, not inferred from the picture.** The T13 master: `Textbox`, text
    «سارة», `width` **80.375 mm**, `fontSize` 50, `angle` 90, `splitByGrapheme` true. Running
    `derive_canvas` and then the production renderer's own `render/scene._lines_of` with the seeded
    Cairo binary:

    | row | value | verdict | lines the renderer produces |
    |---|---|---|---|
    | 0 | `سارة المبروك` | **ok** | 3 — `سارة` / ` الم` / `بروك` |
    | 1 | a 95-character name | warning (shrunk to 29.6 mm) | **27**, all mid-word |

    Row 0 is the important line: the server said **ok**, and the press would print a two-word name
    across three lines, split inside a word.
  - **Why the verdict does not catch it.** T3 measures a row against the **panel's run length** at
    the object's angle (`core/textfit.platen_run_length`, 1600 mm down a side strip), which is the
    right room to measure — the master's box is a consequence of the placeholder, not a frame around
    the field, as `services/personalization_rows` states. Nothing then re-fits the box to the run the
    name actually needs, so a name that fits the *panel* is still wrapped by the *box*.
  - **The fix is one line in the wrong task.** `derive_canvas` should size the derived Textbox to
    the run the verdict solved for — the server-side equivalent of the editor's `autoFitWidth`,
    which already exists as `lib/canvas/text-fit.fitBoxWidth` and whose backend twin
    (`core/textfit`) deliberately ported only `platen_run_length`, noting *"baking the derived canvas
    is T7's job"*. It changes the bytes that reach a print file for every personalised unit, so it
    needs its own verification (bounds re-check per panel, the proof render, the cut files) and a
    decision on whether a shrink may also widen. **ASSIGNED to T16**, which runs the §15 acceptance
    end to end and would otherwise ship sixty stoles with broken names; it must not be left to
    Phase 7, because §15's Phase-6 acceptance is exactly this flow.
  - Nothing about T13 changed when it was fixed: the preview draws whatever `derive_canvas`
    produces, which is the property that made it visible in the first place.
  - **How T16 closed it** (decided with the product owner 2026-09-04: *hug, both directions*).
    `derive_canvas` now writes `width` beside `fontSize`, from a number the verdict solves —
    `core/textfit.fit_box_width`, the ported twin of the editor's own `fitBoxWidth`, so a name
    substituted from a spreadsheet gets the box the editor would have drawn had that graduate typed
    it. It widens for a long name and narrows for a short one. It is **skipped** where the master's
    width is a choice rather than a leftover: a hand-sized box (`autoFitWidth: false`), a wrapping
    back yoke, a non-Textbox, or a curved run (an arc's length *is* the box width, and the run model
    describes a straight line).
  - **Two things the fix turned up that the one-line description did not predict.**
    1. **The room had to be bounded by the box's anchor as well as by the ink.** `run_length_mm` was
       `min(ceiling, master ink run + forward headroom)`, measured forward from where the master's
       ink sits. A placeholder long enough to wrap in its own box makes `_master_run_mm` count the
       whole string as one run and overstate that — harmless while nothing used the number to size a
       box, and not harmless afterwards: a name shrunk to fill the overstated run measured **1630.9
       mm down a 1600 mm strip**. `field_slots` now takes the headroom from the object's anchor too
       and keeps the tighter. The two agree to within a glyph's bearing on any field the editor
       drew, so the room is now conservative by a couple of millimetres rather than optimistic by
       thirty.
    2. **Hugging to the run's advance is not enough, because the wrap measures prefixes.** A shaped
       Arabic advance is not monotonic in prefix length — adding a letter changes the preceding
       letter's joining form, and a ligature the full word forms can be narrower than a prefix of
       it. Measured on the seeded Amiri at 50 mm: «فاطمة القذافي» shapes to 219.8 mm whole, while
       one of its own prefixes passes 221.8 mm, so a box hugged to 221.8 still broke it one letter
       from the end. The width now comes from `render/scene.single_line_width_mm`, exported from the
       module that owns the wrap so the rule is not re-derived beside it.
- **~~The editor's default placement leaves an alef 0.1 mm off the platen~~ — CLOSED by Phase-7 T1**
  (2026-09-04). Both halves shipped in one session, as this entry required. The cause was not the
  alef and not the tenth of a millimetre: the editor reserved a text object's cross axis as a
  *height measured down from its pivot* while the renderer inks a *band offset from it* by
  `fontSize × 1.13 − ascent` — +0.30 mm for the seeded Amiri at 50 mm, and **negative** for Cairo.
  `core/textfit.cross_axis_band` ⇄ `lib/canvas/crossAxisBand` is now the one definition both tiers
  clamp and ink to; the row verdict gained the cross-axis term (`personalization.row_off_panel`) so
  `materialise_units` can make the refusal its docstring promised; and the renderer raises
  `RenderFailed` rather than dropping geometry or emitting an orphan weeding guide. The measured
  before/after is in the T1 entry under "Completed tasks". **Nothing was migrated** (D4): a design
  saved under the old placement keeps `design.stale_placement`, which is what tells its customer to
  re-open and save it, and that is now an action that works. The original record follows.
  (found 2026-09-03 while
  writing T12's browser spec; **pre-existing, Phase-3/Phase-5 territory, nothing to do with class
  lists**). Add a text object to a side panel of the seeded stole, accept the placement the editor
  gives it, and type an Arabic word beginning with **alef**: the design is refused
  `design.object_out_of_bounds` and the customer is told to "move it inside and try again", having
  moved nothing.
  - **Measured, not inferred.** Through the server's own `services/design_metrics.measure_design`
    against `StoleBase` 1 (LEFT panel x=[0, 250] mm), at the editor's default `left=88, top=640,
    angle=90, fontSize=50`:

    | text | declared box | inked x | panel |
    |---|---|---|---|
    | `اسم` | 62.50 | **[−0.10, 66.25]** | NONE |
    | `سارة` | 80.38 | [20.04, 67.81] | LEFT |
    | `اسم الخريج` | 170.88 | **[−0.10, 66.70]** | NONE |
    | `دفعة النور` | 160.25 | [17.45, 67.20] | LEFT |

    It is **not a size problem** — the narrowest string fails and the widest passes. It is the
    initial glyph's ascender: an alef reaches 0.1 mm further across the cross axis than the default
    placement leaves room for, and `panels.panel_of` correctly answers `None`. The validator is
    right; the *placement* is what is wrong, and it is wrong by a tenth of a millimetre, which is
    why some ordinary Arabic words work and others do not.
  - **Why it matters more than the number suggests.** Alef-initial words are extremely common in
    Arabic (اسم, احمد, ابراهيم, الدفعة…), the customer did nothing to cause it, and the message
    names an action — move it inside — whose required magnitude is invisible on screen. It is the
    exact failure CONVENTIONS §8 already warns about in another form: *"Curve is bounds-checked
    against the path, not the box… the same applies to any future object whose ink and box
    disagree."* Fabric's box and the renderer's ink disagree here, and the editor places by the box.
  - **T16 was asked to confirm this does not affect the §15 acceptance. It does, and the
    confirmation is withdrawn** (2026-09-04, measured on `nibras_scratch` at sixty units). The
    earlier note was written about the *master's* placeholder, which the class-table spec works
    around by typing a non-alef sample. The bulk path does not get that choice: **the graduate's
    name is the ink**, and it is substituted into a box the editor placed for a shorter,
    lower-ascender placeholder. Every derived unit whose name contains «إ» inks to **x = −0.104 mm**
    against a panel starting at x = 0 — the same tenth of a millimetre — so `panels.panel_of`
    answers `None` and the renderer emits nothing for it.
    | | |
    |---|---|
    | units in the acceptance order | 60 |
    | units whose ink lands on no panel | **6** (indices 18, 28, 29, 38, 48, 58) |
    | `vinyl_cut` files in the ZIP | **54** |
    | `weeding_guide` files in the ZIP | 60 — six of them orphans, named `weeding_guide.pdf` with no panel suffix and no cut file beside them |

    It is not only alef-**initial**: «محمد بن إبراهيم الورفلي» overshoots by the identical 0.104 mm,
    because in a 90°-rotated run the cross axis is x and the **tallest glyph anywhere in the line**
    sets `min_x`. Any name containing the glyph is affected, wherever it sits.
  - **And the unit is dropped silently, which is the worse half.** `materialise_units` states in its
    own docstring that a row which cannot be pressed is refused — *"Never a silent drop: a name that
    cannot be pressed is the customer's to fix, and a class of sixty arriving fifty-nine strong is
    the failure this refusal exists to prevent"* — but the refusal it runs is the **row verdict**,
    which measures the run the name grows along and not the cross axis it is tall in. So the order
    is accepted, paid for, proof-approved and filed, and the shop opens a ZIP with six graduates
    missing and nothing anywhere saying which or why. **This is a launch blocker for the class
    flow**, not a cosmetic placement bug, and it is recorded here as its own defect rather than as a
    footnote to the 0.1 mm one.
  - **~~ASSIGNED to Phase 7 hardening, both halves together, and they are one task.~~ BUILT as
    Phase-7 T1, 2026-09-04.** Making the loss loud without fixing the placement blocks the §15
    acceptance outright on seeded data; fixing the placement without making the loss loud leaves the
    next ink/box disagreement silent. Both shipped together. The placement fix turned out **not** to
    be "an inset derived from the measured extent" but a *band with an origin*: the height was
    already right, and the offset was the whole defect.
  - **~~Worked around in `e2e/class-table.spec.ts`~~ — the workaround is gone and inverted** (T1).
    The fixture typed a non-alef sample with a comment explaining the bug; it now types «إبراهيم»,
    so a regression in `crossAxisBand` breaks the class flow in a browser instead of hiding.
    `e2e/class-order.spec.ts` never worked around it, and passes on its **unchanged** `NAME_POOL`.
- **~~A click-after-reload can open a second, empty class roster~~ — CLOSED by Phase-7 T23** (2026-09-11; recorded 2026-09-03 with T12).
  `POST /personalization-sets` creates; `GET /personalization-sets/{id}` reads one by id; there is
  **no lookup by master design**. T12's entry point remembers the set it created in
  `useConfiguratorStore.personalizationSetId` (cleared whenever `designId` changes), so a second
  click *within the editor session* navigates to the table already being filled in. After a full
  page reload that memory is gone, and clicking again opens a fresh roster beside the old one — the
  representative's sixty names are not lost, but the only way back to them is the
  `/configure/class/{setId}` URL.
  - **CORRECTION 2026-09-04 (Phase-7 re-verification): T14 did not close this, and the entry said it
    would.** T14 shipped 2026-09-03; the gap is intact at `8b066c2`. `POST /personalization-sets`
    still always creates (`api/personalization.py:217`, `status_code=201`), there is still no lookup
    by master design, and `DesignActions.tsx:133` still resolves the set only from
    `useConfiguratorStore.personalizationSetId` (`lib/store/configurator.ts:63/219`), which a reload
    clears. **Re-assigned to Phase-7 T23** (`docs/phases/phase-7.md`), which builds the
    owner-scoped `GET /personalization-sets?master_design_id=…` the original entry described as the
    fallback shape. Recorded as a correction rather than an edit because the pattern matters: an
    entry that names a closer nobody checked is how three entries sat unbuilt for five phases.
  - **~~ASSIGNED to T14~~** (superseded — see the correction above), which is where it closes
    without new API surface: T14 puts the set on the
    cart line, and a set reachable from the cart is a set the editor can resolve instead of
    creating. If T14 finds it needs one anyway, the shape is
    `GET /personalization-sets?master_design_id=…`, owner-scoped, with the same generic-404
    boundary the other routes use.
  - Not launch-blocking: the failure is a confusing empty table, not lost data or a wrong order.
  - **CLOSED 2026-09-11 by T23, with evidence.** The lookup this entry described as the fallback
    shape is built: `GET /personalization-sets?master_design_id=…`, owner-scoped, oldest first, with
    the same generic-404 boundary (`api/personalization.py`, `services.personalization.
    sets_for_master`). `DesignActions.onOpenClassList` resolves before it creates, and reopens the
    oldest roster still open — `entries_open`, so a second class off the same master is not sent to
    a frozen one (D42). Proved in a browser rather than argued: `e2e/class-table.spec.ts` reloads the
    **editor**, clicks through and asserts the same set id with one `GET` and no `POST` — and fails
    on the pre-fix handler; `e2e/class-order.spec.ts` asserts the *new* roster after a placed order.
    Five API tests in `test_personalization_api.py`. **Nothing carries forward from this entry.**
- **§11's configurator-inventory admin UI does not exist; the routers behind it do** (found by the
  2026-09-01 spec audit, recorded 2026-09-02). §11 lists *"configurator inventory CRUD (stoles,
  vinyl colours, fonts, clip art, templates)"* among the admin dashboard's surfaces. All five write
  surfaces are **built, guarded and tested** on the backend (`api/admin/configurator.py`, router-level
  `require_role(admin)` + `require_csrf`) — Phase-3 T4 for stoles/colours/fonts, Phase-5 T3 for clip
  art, Phase-5 T11 for templates. What is missing is the **frontend**: `frontend/app/[locale]/admin/`
  has `login`, `products/*` and `orders/*` and nothing else, and `AdminNav` links no configurator
  page. So the shop changes configurator inventory by calling the API directly, not through the
  dashboard — the §15 "add a stole colour with no code deploy" promise holds at the API and not yet
  at the UI. **ASSIGNED to Phase 7**, beside §11's other outstanding dashboard surfaces already
  deferred there (the reporting dashboard, the production-day view, low-stock alerting). The task is
  five CRUD screens over routers that have stopped moving; nothing is blocked on a decision.
  The three task entries stay **complete** — the backend they shipped is finished work, and marking
  them incomplete would invite someone to rebuild it — each now carries a UI-deferred pointer to
  this entry.
  - **LAUNCH-BLOCKING — the only one of Phase 7's three §11 dashboard gaps that is** (triaged
    2026-09-02). The reporting dashboard and low-stock alerting are *observability*: without them
    the shop is less informed, but every order still flows. This one is *operations* — it sits on
    the path of a routine weekly act, restocking the configurator. Launch without it and the shop
    cannot change what it sells without an engineer.
  - **Triaged against the seeding path, and it is worse than "no UI" in one place.** The five
    surfaces are not equally reachable:
    - **Vinyl colours, fonts, clip art, templates** — full CRUD routes exist
      (`POST/PATCH/DELETE /admin/configurator/{vinyl-colors,fonts,clip-art,templates}`). Adding a
      vinyl colour is therefore **not** direct SQL: it is a hand-written authenticated HTTP call,
      which still goes through Pydantic validation, the magic-byte sniff and the CSRF guard. Ugly
      and not shop-operable, but safe and reversible.
    - **A new stole *style* or a new stole *colour* has no write surface at all — not even an API.**
      `POST /admin/configurator/stoles` creates one cell of the style x colour matrix and requires
      `stole_colour_id` + `stole_style_id` to **already exist**. There is no `StoleStyle`,
      `StolePanel` or `StoleColour` route; `StoleColourCreate`/`StoleColourUpdate` sit in
      `schemas/admin_configurator.py` **unrouted and unreferenced** (dead schemas). The only
      creation path is `_upsert_style` / `_upsert_colour` in `backend/scripts/seed.py`, driven by
      the `STYLES` constant at `seed.py:698` — i.e. **editing Python and deploying**, or
      hand-written SQL against `stole_style` + `stole_panel`.
    - **So §15's "add a stole colour with no code deploy" claim is true only in the narrow
      reading** — offering an *existing* fabric colour in an *existing* cut, via `POST /stoles`. It
      is **false** for a genuinely new colour or a new cut. The Phase-3 T4 entry asserts that claim
      without the qualifier; corrected there.
    - **Consequence for the Phase-7 task:** it is not purely five CRUD screens. It needs a
      `StoleStyle`/`StolePanel`/`StoleColour` **write API first** (with the panel-geometry
      validation that `stole_layout` already implies), and only then the screens. Size the task
      accordingly.
- **§11's inventory / low-stock UI does not exist; the backend does** (Phase-4 T12 deferral,
  surfaced into this list by the 2026-09-02 re-check). §11 requires *"Inventory: stole stock, vinyl
  roll remaining length with low-stock alerts, automatic decrement on `in_production` and restock on
  cancellation"*. The **decrement/restock half is built and live** (Phase-4 T11); the
  `inventory.low_stock_threshold` Setting is seeded and read. What is missing is the admin **screen**
  that shows remaining roll length and raises the alert. **ASSIGNED to Phase 7. Not launch-blocking:**
  it is observability, not operations — stock still decrements correctly and orders still flow; the
  shop is merely uninformed, and can read roll length through `GET /admin/configurator/vinyl-colors`
  in the meantime. Contrast the configurator CRUD UI above, which *is* launch-blocking because it
  sits on the path of a routine act.
- **~~The admin variant CRUD UI does not exist; the T6 API does~~ — CLOSED at phase-7 T16,
  2026-09-09.** `components/admin/VariantEditor.tsx` is mounted on `/admin/products/{id}` beside the
  price-tier ladder and the image manager, and `e2e/admin-variants.spec.ts` walks the whole loop in
  `ar` — created, corrected, stock-adjusted, seen on the storefront product page, deleted. This was
  the **oldest** entry in this list: the deferral was written at Phase-1 T10 on 2026-08-14 and its
  wording, *"a later task (or Phase 2) can add the editor"*, is the sentence the working agreement's
  backend-complete / UI-deferred rule was added to prevent. The original entry, kept for the
  reasoning it records: (Phase-1 T10 deferral, surfaced into this list by the 2026-09-02 re-check —
  it had sat in two task entries for five phases without a closing phase named). §11 requires
  *"Catalogue CRUD including price tiers"*; the admin product editor covers bilingual fields, price
  tiers and images, but a product's **variants** (SKU, attributes, stock) can only be changed
  through the Phase-1 T6 API or the seed script. The original note said "a later task (or Phase 2)
  can add the editor" — no owner, so no one did. **ASSIGNED to Phase 7**, with the configurator CRUD
  screens it resembles. **Not launch-blocking** for the configurator business: a graduation stole is
  a `configurable` product priced through the stole matrix, not through variants, so the gap bites
  only the `standard` merchandise lines. Re-triage if the shop starts selling standard stock in
  volume before the fix lands.
- **~~`admin.*` refusal codes reach the dashboard as "something went wrong"~~ — CLOSED at phase-7
  T16, 2026-09-09**, and closed *structurally*. This was never written down as its own entry, which
  is part of why it kept happening: T13's nine codes waited for T14b, and
  `admin.variant_sku_taken` / `admin.variant_not_found` / `admin.image_not_found` waited from
  Phase-1 T6 until T16 — the whole life of the variant API before it had a screen. Every `admin.*`
  and `admin_orders.*` code the backend can raise now has wording in both locales, and
  `backend/tests/test_message_parity.py` asserts that as an invariant rather than trusting the next
  task to notice. It is a **floor**: it proves *some* admin surface can say what a code means, not
  that the screen raising it has its own better wording — a surface that wants to override still
  just adds the key to its own bag and wins by being step 1 of `useApiErrorMessage`.
- **~~§11 names a `viewer` role but never defines its scope~~ — RESOLVED 2026-09-04 by REMOVING
  the role** (commit `28efad8`, migration `c8e1b4d7f306`). **This supersedes the 2026-09-02
  disposition** recorded here by commit `087a946`, which was *"record the gap, decide the PII scope
  in Phase 7, change no guard and no enum"*. That deferral was correct on what was known then; the
  Phase-7 review took the other branch and instructed removal instead — see
  `docs/decisions/phase-7-decisions.md` D1.
  - **What the role was.** §11's role line reads *"`admin`, `production_staff` (order queue and
    files only), `viewer`"* — it scopes `production_staff` in a parenthesis and leaves `viewer`
    bare. `UserRole.viewer` existed; **no route ever accepted it**, and `api/admin/orders.py:5`
    documented the exclusion deliberately. It was spec underspecification, not a wiring oversight,
    and it failed *closed*.
  - **Why removal rather than scoping.** There is no admin user-management router and
    self-registration hardcodes `role=UserRole.customer` (`services/auth.py:48`), so a viewer
    account could only ever be created by hand-written SQL. A role that cannot be created is not a
    role. Scoping it would have meant writing customer-data policy to serve an account nobody could
    open.
  - **What was removed.** The enum member (`models/user.py`), the `viewer` arm of the `user_role`
    CHECK constraint (migration `c8e1b4d7f306`), the docstring mention in `api/admin/orders.py:5`,
    and the two test references (`test_auth_guards.py:43`, `test_admin_production_api.py:123`).
    **No guard was collapsed, because none existed to collapse** — every production guard is
    `require_role(admin)` or `require_role(admin, production_staff)`, so nothing was left
    always-passing. Neither test was deleted: both assert guard behaviour that still exists, with
    `viewer` only as the vehicle, and were re-pointed at `production_staff` and `customer`.
  - **Rows carrying the role: zero — counted, not assumed, on three separate occasions.**
    `SELECT count(*) FROM "user" WHERE role = 'viewer'` run read-only against every configured
    database: by the audit **2026-09-02**, **2026-09-04 before the migration was written**, and
    **2026-09-04 after it was applied**. Every run: `nibras_dev` 0, `nibras_test` 0,
    `nibras_scratch` 0, and no row anywhere carries a role outside the three surviving members.
    **Nobody is locked out**, and no account needed rescuing. The migration also carries the check
    permanently: it counts `viewer` rows and **refuses to run** if it finds any, rather than
    silently demoting a staff account to `customer` — the safe direction for a database this
    session cannot see.
  - **Pinned, and unaffected by the removal:** production-file downloads stay
    `admin | production_staff`. `GET /admin/orders/{n}/production-files/{id}` and the ZIP route are
    the shop floor's own surface (§11 scopes `production_staff` to "order queue and files only").
  - **The open PII decision this entry used to carry is VOID** — it asked whether a *viewer* may see
    customer name, phone and delivery address, and there is no viewer. What replaced it is a
    standing rule rather than a question (`docs/decisions/phase-7-decisions.md` D2): **customer PII
    is never exposed to any non-admin role**; a future read-only role gets order volumes, statuses,
    methods, quantities, line totals and production queues, not identities. It binds any new
    surface, which is what the unbuilt §11 reporting dashboard needs.
  - **A separate, still-open finding came out of auditing that rule** (2026-09-04) and is **not**
    the void one: `production_staff` is a non-admin role and currently sees full customer PII —
    name, email, phone, delivery address on `AdminOrderDetailOut`, a customer name on the queue,
    and graduates' names on the §11 personalisation table. It is deliberate and documented in the
    schema itself (`schemas/admin_order.py:71` — staff match a table row against a press-floor
    directory), and §11 is ambiguous about whether "order queue and files only" includes the
    address needed to ship the parcel. **Nothing was changed; it is reported.** The question for
    the product owner: does "non-admin role" mean `production_staff` too, or only future read-only
    roles? Full audit table in the decisions file.
  - **Re-adding a read-only role**, if the shop ever wants one, is an enum line plus a constraint
    migration. The expensive half is the **admin user-management router** that would let such an
    account be created at all — it does not exist, and it is carried as deferred in
    `docs/phases/phase-7.md` §5 with that trigger.
- **§10's `weight_based` shipping rate is not implemented** (Phase-2 Q9 deferral, surfaced by the
  2026-09-01 spec audit and recorded here 2026-09-02). §10 specifies `ShippingRate` as *"flat,
  weight-based, or free above threshold"*; `models/commerce.py:43-49` implements the first and third
  only. The deferral was reasoned at the time and is argued in the model's own docstring — nothing in
  the catalogue carries a **weight**, so a weight-based rate would have no input to compute from, and
  inventing a `weight_grams` column per variant is a data-entry obligation for the shop, not a
  schema line. The gap is that Phase 2 is marked complete and this never reached this list, so it
  read as shipped.
  - **This is not unstarted engineering work, and it should not be picked up as though it were**
    (clarified 2026-09-02). No code change unblocks it. The seam is already the right shape:
    `ShippingRateType` (`models/commerce.py:43`) takes a fourth member without a redesign, and
    `services/shipping.py:82-90` resolves rates through a single branch per type, so
    `weight_based` is an `elif` beside `free_above_threshold` — perhaps an hour's work **once the
    input exists**. It does not exist: `grep` for `weight` across `backend/app/models` and
    `backend/app/schemas` returns only this deferral's own docstring. There is nothing to compute
    from.
  - **What is specifically needed:** a per-variant shipping weight — `ProductVariant` is the row
    that carries physical identity (`catalogue.py:128` already has a JSONB `attributes`, though a
    typed integer-grams column is the better home, consistent with the codebase's float-free
    integer-units rule). Every sellable variant needs a value, including configured stoles, whose
    weight varies by style. A partial catalogue is worse than none: a rate that silently treats a
    missing weight as zero under-charges, and one that refuses blocks checkout.
  - **Who supplies it:** the shop, not engineering. Someone has to physically weigh each product
    and enter the numbers — this is catalogue data entry of the same kind as prices and bilingual
    names, and it is a standing obligation, since every future product needs a weight at creation
    time or the rate type silently degrades.
  - **What triggers revisiting:** the shop asking for weight-based shipping *and* committing to
    weigh the catalogue — both, in that order. Absent the second, the answer is still no. A
    courier contract that prices by weight is the likeliest trigger; §10's flat and
    free-above-threshold rates cover the current Libyan delivery arrangement, which is why this
    was deferred rather than built and left unused.
- **The editor does not warn before the personalised-field cap; it reports afterwards** (Phase 6,
  T10, 2026-09-01). `personalization.max_fields` is a `Setting` and is **not** on
  `GET /configurator/config`, so `TextTool` offers no client-side cap: a design over it is refused by
  the live quote with `design.too_many_fields`, which now has its own localized message. Deliberate,
  not an oversight — the vinyl-colour cap is exposed for its palette (`max_vinyl_colors`) and a field
  cap could be exposed the same way, but the feedback here is immediate (the quote re-runs on every
  debounced edit), the cap is 5 against §7's "typically a name field, sometimes a department or
  year", and hardcoding a number in TypeScript to pre-empt it would be the Rule-4 violation the
  phase plan names by name. Revisit if the shop asks for a pre-emptive warning.
- **~~§14's Playwright coverage does not exist~~ — CLOSED by Phase-6 T11 (2026-09-02).** The
  harness exists: `frontend/playwright.config.ts`, `frontend/e2e/` and `make test-e2e`, covering both
  happy paths in `ar` on a desktop lane and a 393 px mobile lane, with the revert proof recorded in
  the T11 entry. Kept here with its original text because the *reason* it was a gap is still the
  argument for keeping every later browser claim in the harness rather than in a throwaway script.
  The original entry, for the record — (found at Phase-5 T15, 2026-08-29). §14 lists
  *"Playwright for the checkout and configurator happy paths"* among the non-negotiable tests, and
  the repo has **no Playwright harness at all** — not a dev dependency, no `e2e/` directory, nothing
  in `make test`. This is not academic: the T15 acceptance run found that adding a configured stole
  to the cart reported an error to the customer and then bricked the cart page, a Phase-3-era client
  contract break that had survived two whole phases because nothing drives the browser. `make test`
  covers the pure `lib/` modules in vitest and the backend in pytest; **every claim that depends on a
  real browser is currently made by a manual walkthrough.** The T15 walkthrough was written as a
  throwaway script (touch taps, a CDP two-finger pinch, the Fabric canvas read through the React
  fiber) and deliberately not committed — turning it into a maintained harness is a task, not a line
  item inside a verification pass. **ASSIGNED 2026-08-30 to Phase-6 T11** (phase plan Q17): the
  harness plus the checkout and configurator happy paths, run by a new `make test-e2e` rather than
  `make test`, which stays the fast hermetic gate. T11's own verification is that reverting the
  `lib/api/cart.ts` fix makes the configurator spec fail.
- **~~Nothing verifies the frontend↔backend wire contract~~ — CLOSED by Phase-7 T20**
  (2026-09-10). The Zod mirrors in `frontend/lib/api/*.ts` were hand-maintained copies of the
  Pydantic schemas, and when one side gained a nullable field the other was not told — the Phase-5
  T15 cart defect was exactly that, and it survived two phases. **Evidence it is closed:**
  `frontend/lib/api/contract.test.ts` compares every one of the **97** places `lib/api` turns a
  response body into a typed value against the committed `openapi.json`, in both directions and
  including nullability; `backend/tests/test_openapi_contract.py` keeps that document fresh; and
  `make test` is red on either half. The gate is revert-proved in four directions (the T20 entry
  records the exact failure text for each). **It found six drifts on its first run**, one of them a
  live checkout defect — a §4 price change during a configured-stole checkout failed to parse, so
  the customer saw a generic error instead of the re-confirm §4 requires.
  **What it does not cover is stated in the T20 entry as a boundary, not a deferral:** request
  bodies, error statuses no `// contract:` directive pins, and endpoints the frontend never calls.
- **~~A guest's uploaded assets are never reclaimed~~ — CLOSED by Phase-7 T11** (2026-09-07).
  `uploaded_asset.session_id` gave a guest ownership of their image, and nothing swept the rows (or
  the stored bytes) when the session lapsed without a design or an order. The retention rule was
  held open deliberately, as a shop decision rather than a number to invent; the product owner
  answered it as **D22** (30 days, `assets.guest_retention_days`, Rule 4) and
  `services/assets.sweep_expired_guest_assets` behind `deploy/nibras-asset-sweep.timer` now
  reclaims the row, the file and its §9 `artwork/` preview. An asset held by a design, a cart line
  or any order — including a frozen `OrderItem` snapshot — is never swept at any age. **What
  remains is the narrower boundary below**, which is scope, not the same gap.
- **A registered account's upload is never swept — CLOSED-UNLESS-TRIGGERED, not deferred**
  (Phase 7, T11 — D22, confirmed by the product owner 2026-09-07). The sweep reclaims rows with
  `user_id IS NULL` only. This was written up as a gap when T11 shipped; the shop has since
  confirmed it as the wanted behaviour, so it is **a settled scope decision with a trigger**, in
  the same class as Q17's weight-based shipping — not work waiting to be done. An `UploadedAsset`
  owned by a real account that no design, cart line or order references is kept indefinitely, and
  a future session should not "fix" it.
  **Why.** The gap T11 closed was recorded as *"no owner able to reclaim them"*: a lapsed guest
  session is unreachable, a registered account is not. Deleting a live account's files is a
  different decision from reclaiming ownerless bytes, and it is not one anything has asked for.
  **What it costs, stated plainly:** those bytes accumulate, bounded by the
  `configurator.max_image_bytes` cap and the §13.4 upload rate limit and by nothing else, and there
  is no "my uploads" screen on which the customer would notice either way.
  **The trigger** is registered-account storage actually growing enough for the shop to care —
  measured, not assumed — and the shop asking. The change would then be one predicate in
  `sweep_expired_guest_assets` (the reference walk and the storage handling are already
  owner-agnostic) plus a second `Setting`, since a registered upload would almost certainly want a
  longer window than a guest one.
- **Nothing scans an upload for viruses** (Phase 5, T9). `virus_scan_status` is recorded `pending`
  and never advances: ClamAV is **Phase 7** (§9), and the column exists so the scanner has somewhere
  to write. Uploads are customer-supplied bytes served from the local storage backend, so this is a
  real gap, not a formality — it is closed before launch, with §13.6's separate-domain /
  `Content-Disposition: attachment` serving rule.
- **~~Curved text is shaped grapheme by grapheme until T8~~ — CLOSED by Phase-5 T8; the entry was
  never struck** (noticed 2026-09-04 during the Phase-7 re-verification, not by a new fix).
  `scene._curved_line_paths` shapes the line **once** and splits it by harfbuzz's own per-cluster
  advances (`backend/app/services/render/scene.py:845-847`, whose docstring says so: *"The line is
  shaped once and then split, not shaped character by character (Phase-5 T8)"*), so kerning and
  cross-character ligatures survive onto the arc. The text below describes the **pre-T8** behaviour
  and is kept only for the reasoning; it is no longer true of the code. Struck rather than deleted so
  the ledger shows the entry was checked. Original entry follows.
- **Curved text is shaped grapheme by grapheme until T8** (Phase 5, T7). `scene._curved_line_paths`
  shapes each grapheme on its own to place it on the arc, which is what Fabric itself measures with
  (`_measureChar` walks the string character by character), so the two tiers place the same way —
  but it forgoes kerning and any cross-grapheme ligature, so a kerned Latin pair sits a fraction
  wider than the editor drew it. Bounded by a few tenths of a millimetre per pair, and the ordinary
  §5.5 divergence the proof gate surfaces. T8 replaces it with a single shaped run whose per-glyph
  advances drive the same parameterisation.
- **Admin-uploaded design fonts are not resolvable by the render/measure tier** (found at Phase-5
  T2, 2026-08-25; a Phase-4 T4 gap, not a T2 regression). `POST /admin/configurator/fonts` saves the
  binary through the `StorageBackend` as `fonts/<uuid>.woff2` and records its sha256, but
  `services/render/fonts.resolve_font` reads `<render_fonts_dir>/<family lowercased>.woff2` — so a
  font the shop adds through the admin UI resolves for **no** server tier. Before T2 the consequence
  was a failed proof render after the customer had paid; T2 moves the failure to the quote
  (`design.font_unavailable`), which is the right time to fail but makes the gap immediately
  visible: such a font is now plainly unusable rather than quietly broken later. The fix is a
  decision about where design fonts live — have `resolve_font` read through the `StorageBackend`, or
  have the upload write into `render_fonts_dir` — plus a path for the four seeded families. Not
  urgent while the shop uses the seeded fonts; it blocks the "add your own font" story.
  **CLOSED 2026-09-07 (Phase-7 T12).** Q18 answered as D23: storage is the source of truth and both
  local directories are caches. `resolve_font` now tries the shipped bundle, then a
  content-addressed fetch cache, then storage by the row's new `DesignFont.storage_key` (migration
  `a2c4e6b8d0f1`), verifying the row's sha256 at every step; the seed writes the four seeded
  binaries into storage so both paths agree. A font uploaded through the admin API quotes and
  renders. **The editor half of the same defect is the entry below.**

- **~~The editor never registers a shop-uploaded font, so it is measured against a substitute
  face~~ — CLOSED at phase-7 T14c, 2026-09-07.** `StoleCanvas` and `RowPreview` build their face
  list from `GET /configurator/fonts` through `designFontAssets`, with the bundled four as a floor;
  `e2e/admin-fonts.spec.ts` uploads a family and asserts the customer's font set holds a *loaded*
  face for it. Two things the fix turned up, both recorded in the T14c entry: `loadDesignFont`
  hardcoded `format("woff2")`, which would have silently refused the first TTF the shop uploaded,
  and the file itself carried a committed NUL byte that made it binary to git and invisible to
  `grep -I`. The original entry follows, for the reasoning it records.
  (Opened at Phase-7 T12, 2026-09-07 — the frontend half of the entry above; decided with the
  product owner the same day). `TextTool.tsx` lists **every** active `DesignFont` returned by
  `GET /configurator/fonts`, but `StoleCanvas.tsx` calls `designFontsReady()` with its default
  argument — `BUNDLED_DESIGN_FONTS` in `frontend/lib/fonts/design-fonts.ts`, a hardcoded manifest of
  the four families shipped under `public/fonts/`. A family the shop uploads is therefore
  **selectable in the text tool and never added to `document.fonts`**, so Fabric measures and draws
  it with a fallback face while the server quotes, validates and prints it correctly from the real
  binary. That divergence is the exact thing §5.8-6 exists to prevent, one tier down: the customer
  positions text against metrics the print will not have. Not a T12 regression — the family was
  wholly unusable before T12 and is now usable everywhere except the canvas. **Not built at T12
  because its file list is backend-only**, and the fix is frontend wiring plus a Playwright spec:
  feed the API rows' `{family_name, file_path}` into `designFontsReady()` (the loader already
  accepts an asset list and the manifest's own comment anticipates exactly this), then drop the
  measurement caches as the existing `.then()` already does. ~~**Owner: phase-7 T14**~~ — **closed
  there, at T14c**, alongside the fonts screen, which is indeed where a shop font first becomes a
  thing anyone would try to use. The predicted fix was right in outline; what it did not
  anticipate was that the loader's `format("woff2")` would have refused half the containers the
  upload route accepts.
- **~~§16 deliverables not needed for Phase-1 acceptance are deferred~~ — CLOSED by Phase-7 T21**
  (2026-09-11). Every item on §16's checklist now exists. The original deferral (T11,
  user-confirmed, decision Q7) held back four things and each is now built with evidence:
  **`deploy/nibras-api.service` + `deploy/nibras-web.service`** (`systemd-analyze verify` clean),
  **`deploy/Caddyfile`** (`caddy validate` — valid both with §13.6's `media.` vhost commented and
  uncommented), **`backend/scripts/backup_db.sh`** (dump + rotation + a `--check` that restores and
  compares; run against `nibras_scratch`, and proved able to *fail* on a truncated dump), and the
  **Bruno collection** — which the deferral was right about and which T20 is what made possible:
  it is **generated from `openapi.json`**, not authored, so the "would go stale immediately"
  objection is answered by a generator plus a freshness test rather than by discipline.
  **`ARCHITECTURE.md`** was written earlier (configurator at Phase 3, production pipeline at
  Phase-4 T13).
- **Currency code + scale are build-time config (frontend env), not DB-driven** (T9). The
  storefront formats prices from `NEXT_PUBLIC_CURRENCY_*`, asserted in dev against the backend
  `GET /meta`. Revisit if multi-currency is ever needed; `lib/format/numerals.formatMoney` is
  the single insertion point to make it API/DB-driven. Also reconcile the two backend sources
  (`core.config` vs the T7-seeded `currency.*` Setting rows) at that time.
- **Numeral system is locale-derived** (ar→Arabic-Indic, en→Western) (T9). The §12 *independent
  user preference* is deferred; the formatter already takes an explicit `numeralSystem`, so the
  toggle plugs into `lib/format/numerals.ts` without a refactor.
- **Storefront pages render dynamically (SSR on demand); no static/CDN caching yet** (T9). §14
  "statically cacheable" — cache headers + invalidation on admin edits — is Phase 7, alongside
  T5's deferred `Cache-Control`. **— CLOSED at phase-7 T22, 2026-09-11.** The catalogue pages now
  answer `s-maxage=3600, stale-while-revalidate` and an admin write drops the affected pages
  through the site's `/api/revalidate`. The backend read routes still set no `Cache-Control` of
  their own and deliberately so: the caching that §14 asks for is the **page** cache in the web
  tier, which is where the invalidation can be addressed to a slug — a header on the API response
  would be a second, uninvalidatable copy of the same policy. See D40 and D41.
- No curved/arc Arabic text at launch (text-on-path breaks shaping in Fabric.js).
- Cross-browser verification of Arabic shaping incomplete — 2 of 4 engines done as of
  2026-08-13. Chromium 151 and Firefox 153 pass every check, and the §5.8 guardrail
  breakages (per-char styles, charSpacing, justify, path) reproduce identically in both,
  so those guardrails are engine-independent rather than Chromium workarounds. Safari
  desktop and Safari on iOS are still untested and need Apple hardware — WebKit on Linux
  is not a substitute, it shapes with HarfBuzz like the other two rather than CoreText.
  Blocks Phase 3 acceptance only — not Phase 1 or Phase 2, neither of which touches the
  canvas editor. To run it: open `spike/arabic-canvas.html` in the
  browser under test (self-contained, no server or network) and read the results table
  and user-agent banner it prints. Detail in `docs/decisions/ADR-001-arabic-text.md`.
- ~~Server shaping stack not yet chosen.~~ **RESOLVED at Phase-4 Q1 (2026-08-23): Python** —
  `uharfbuzz` + `fontTools` in the existing RQ worker, no Node service. Rationale and the accepted
  trade-off (a small editor/server parity risk, which the proof gate exists to catch) are in the
  Phase 4 decisions section below.
- `npm install` reports advisories from transitive/pinned deps of the fresh frontend
  (as of 2026-08-13: 1 critical node-tar, high in postcss/sharp/fabric, moderate next-intl).
  Not fixed in T1 because `npm audit fix --force` would break the SPEC-required exact Fabric
  v6 pin and the framework majors. Fabric advisories are dormant (unused until Phase 3);
  revisit dep bumps during Phase 7 hardening and re-check Fabric before Phase 3.
- Local dev Python is 3.14; the project targets 3.12+ (`.python-version` pins `3.12`). All
  deps incl. `asyncpg` built cleanly on 3.14 here — no action needed, just noting the drift.
- **Phase 3 audit note — dormant Hard Rules become live once the configurator lands** (from the
  2026-08-20 Phase 1–2 spec audit, which found zero violations in the completed phases). Hard
  Rules 1, 3, 4 and 6 governing the canvas/Fabric/Zustand configurator and configurator inventory
  are legitimately *untouched* today only because that surface arrives in Phase 3. They are NOT
  satisfied — they are unexercised. When Phase 3 code is written, these are the first places
  violations become possible and must be checked in the next audit:
  - **Rule 4 (no hardcoded rules):** colour names and print-method names must come from DB rows.
    Watch for literals like `if color === "Black"`, hardcoded method lists, or price/vinyl deltas
    baked into components instead of read from the catalogue/rules tables.
  - **Rule 2 (server-side pricing):** the configurator will surface live price hints as the user
    edits — those must stay display-only. The order path must still re-price server-side from DB
    rules (mirror the existing checkout 409 re-confirm), never trusting a client-computed design price.
  - **Rule 3 (design re-validation):** design payloads (`design_json`, currently `None` at
    `checkout.py:182`) must be re-validated against DB rows before an order is accepted — same
    contract the cart already enforces at add/checkout. Reject on mismatch; never silently correct.
  - **Rule 1 / Rule 6 (canvas boundary):** `canvas.toJSON()` is never a print file (production
    artefacts render server-side at physical dimensions, §6); Fabric owns geometry, Zustand owns
    config, one-way canvas→store debounced sync. Re-audit for any React→Fabric property writes or
    any attempt to treat the serialized canvas as the print artefact.
  - Also re-check the Fabric v6 advisories (currently dormant, see the `npm install` note above)
    and re-run the §5.8 Arabic-shaping cross-browser verification (Safari desktop + iOS still
    untested) — both gate Phase 3 acceptance.

## Deviations from spec
- **`DesignFont` gains a `storage_key`, beyond §3's column list** (Phase 7, T12 —
  `models/configurator.py`, migration `a2c4e6b8d0f1`; decided with the product owner 2026-09-07 as
  D23/Q18). §3 lists `DesignFont` as *id, family_name, supports_arabic, file_path, google_font_name,
  file_sha256, is_active*. One column is added. **Reason:** §5.8-6 requires the *identical* binary on
  both tiers, which means the server tier must be able to **read the bytes back** — and `file_path`
  is the public URL a browser fetches (§13.3), which cannot be reversed into an object once storage
  is S3. This is the same column, added for the same reason and with the same rule about never
  appearing in an API response, as `production_file.storage_key` (migration `e2f3a4b5c6d7`) and
  `uploaded_asset.storage_key` (migration `b4d6f8a1c3e5`). It is storage plumbing, not a new domain
  concept: the row means exactly what §3 says it means, and a row without the key (one predating the
  migration) resolves from the shipped bundle as before. Note that §3's own name for the URL column,
  `file_path`, reads either way — "a path" or "a key" — and the model comment has said *"Path/key to
  the shipped binary (StorageBackend)"* since Phase 3; T12 separates the two readings rather than
  choosing one, because the editor needs the address and the renderer needs the key.
- **`OrderItem` gains `uploaded_asset_id` + `artwork_snapshot`, `CartItem` gains
  `uploaded_asset_id`, and `UploadedAsset` gains `acknowledged_warnings` + `acknowledged_at`**
  (Phase 7, T5 — migration `d4f6a8c1b3e5`; the column choice decided with the product owner
  2026-09-05). §3 names none of the five. **Reason:** §9 requires an upload order to exist at all
  (the artwork has to attach to a line, and D10 chose the shape the model already uses three times)
  and requires *"a record of the customer's acknowledgement of each warning"*, which is a fact about
  a person's decision and lives nowhere else in the schema. `artwork_snapshot` is the freezing
  discipline §3 already states for `OrderItem` — *"a frozen copy of the design JSON and the price
  breakdown"*, applied to the third thing an order line can carry — kept out of `product_snapshot`
  because that column is catalogue data and this is not. All five are nullable with no backfill and
  are NULL on every line that is not an §9 upload. A dimensional addition to §3's list in the same
  sense `personalization_set_id` was, not a new domain concept.
- **§9's TIFF is classic TIFF; BigTIFF is refused** (Phase 7, T2 — `core/artworktype._is_tiff`).
  §9 names "TIFF" without qualification, and both classic byte orders (`II*\0` / `MM\0*`) are
  accepted. BigTIFF — the 64-bit variant, version 43, `II+\0` / `MM\0+` — is **not**.
  **Reason:** nothing in the stack can read it. Pillow does not open it, so T3's preflight could
  compute no DPI, no colour mode and no page count, and the customer would have an accepted file
  that nobody can check and no thumbnail can be made of — which is exactly the "clean bill of
  health" §9's posture forbids (phase-7 Q5: a check that cannot run emits `not_checked`, and a
  format where *no* check can run should not be accepted at all). A one-line predicate change if a
  reader is ever added; the refusal is the `artwork.unsupported_type` an unaccepted format gets, so
  the customer is told plainly rather than failing later.
- **The §9 accepted-type `Setting` carries six format codes for §9's seven format names** (Phase 7,
  T2 — `upload.accepted_types`, decided with the product owner 2026-09-05 as
  `docs/decisions/phase-7-decisions.md` D8). §9 lists PDF, AI, EPS, PNG, JPG, SVG, TIFF. The row
  lists `pdf`, `eps`, `png`, `jpg`, `svg`, `tiff`. **All seven are accepted** — an `.ai` file
  uploads, is sniffed, is preflighted and is labelled `ai` for the operator — because a modern
  Illustrator file *is* a PDF with a private data block, so it has no magic bytes of its own to be
  sniffed by. The consequence, and the only reason this is written down: AI is **not
  independently switchable**, so a shop that removes `pdf` from the row removes both. A
  representation refinement of §9's list, not a narrowing of it.
- **`GET /meta` carries the §9 upload block, which SPEC names no endpoint for** (Phase 7, T2 —
  `api/meta.py`). §9 states the rules ("accepted types …", "max size configurable") and §13.6 states
  the magic-byte discipline; neither names a route that publishes them. **Reason:** Rule 4. The
  alternative to publishing the list is the T6 widget hardcoding §9's formats in a TypeScript array
  beside the Python tuple, which the phase plan names as the drift the rule exists to prevent. It is
  an unauthenticated, side-effect-free read of two `Setting` rows, riding on the call the storefront
  already makes before rendering a product page; it enforces nothing (`services/artwork.accept_artwork`
  does, server-side, on the bytes), so a client that never calls it cannot thereby upload a format
  the shop refuses. An affordance over §9, not a change to it.
- **A vinyl order that inks nothing gets no weeding guide, and a class unit that inks nothing fails
  the render** (Phase 7, T1). §6's vinyl output lists *"a `weeding_guide.pdf`"* unconditionally
  beside the cut files, and this now emits it only when at least one cut file was emitted.
  **Reason:** the guide is *"a single visual sheet showing all colours composited, with a layering
  order for the press operator"* — a sheet **about** the cut files beside it. On its own it is a page
  telling an operator how to weed nothing, and it is the artefact that hid the §15 acceptance
  failure: the ZIP carried a folder and a PDF for every graduate, so it looked complete while six of
  sixty were unmakeable. A genuinely ink-free order (a cleared canvas bought as a plain garment)
  keeps its §6 proof and job sheet, which is the paperwork the shop actually needs for it. The
  stricter half — a *class unit* that inks nothing raises `RenderFailed` instead of yielding nothing
  — is not a §6 divergence at all but §7 item 6 enforced: sixty folders means sixty, and a graduate
  whose stole would come off the press blank is the "fifty-nine strong" failure `materialise_units`
  exists to prevent. Refused at the table first (`personalization.row_no_ink`), so the render-time
  refusal is a backstop, not the customer's experience.
- **`personalization_rows` measures a row through the renderer, so a stale roster costs more than
  the module's stated budget** (Phase 7, T1). The module documents *"a 200-row set (Q8's cap) is
  therefore tens of milliseconds, not the ~3.5 s a scene build per row would have cost"*. That still
  holds for a correctly placed master — measured at **21 ms for sixty rows** — because
  `render/scene.text_ink_bound` answers from harfbuzz glyph extents at ~0.05 ms a row. A roster whose
  master is mis-placed falls through to `measure_design` per row (~5.7 ms each), so a 200-row stale
  table costs ~1.1 s. **Reason:** the bound is a deliberate over-estimate and only ever proves ink is
  *inside* a panel; proving it is *outside* is a refusal aimed at a customer, and refusing a graduate
  on an estimate would be this very defect turned around. Paying full price on the table that is
  about to be refused is the right way round, and it is bounded by Q8's row cap.
- **SPEC §11's `viewer` role is not implemented — the role was removed** (Phase-7 review,
  2026-09-04; commit `28efad8`, migration `c8e1b4d7f306`;
  `docs/decisions/phase-7-decisions.md` D1). §11's role line names three staff roles:
  *"`admin`, `production_staff` (order queue and files only), `viewer`"*. The codebase now has two,
  plus `customer`.
  - **This is a BREAKING CHANGE** — the commit is `feat(auth)!`. `UserRole.viewer` is gone from the
    enum and `'viewer'` is gone from the `user_role` CHECK constraint, so any external caller or
    fixture constructing that value now fails at the model or at the database. **Nothing in this
    repository does**, and no data required conversion.
  - **Reason.** §11 names the role and never scopes it — it scopes `production_staff` in a
    parenthesis and leaves `viewer` bare. No route ever accepted it, and there is no admin
    user-management router; self-registration hardcodes `role=UserRole.customer`
    (`services/auth.py:48`). A viewer account could therefore only be created by hand-written SQL.
    Scoping the role would have meant writing customer-data policy to serve an account nobody could
    open, so the review took removal instead. **This superseded the 2026-09-02 disposition**
    (commit `087a946`), which recorded the gap and deferred the scope question to Phase 7 with no
    enum or guard change; that entry is rewritten under "Known gaps / deferred".
  - **Who authorised the reversal, since the two records contradict each other.** The product
    owner, in the Phase-7 review instruction of 2026-09-04, whose Task 1 read *"remove the viewer
    role … A role that cannot be created is not a role. Remove it"* and named **the role
    enum/constants, the DB column default or check constraint, all route guards and dependency
    functions, tests and seeds**, and asked for an Alembic migration by name. It is a deliberate
    reversal of `087a946`'s option, not a drift from it. **What should have happened alongside:**
    the contradiction with a three-day-old recorded disposition should have been raised *before*
    acting, not surfaced afterwards — noted here so the next reader sees the reversal was
    instructed, and that flagging it was the step that was missed.
  - **Rows affected: zero — a count that was run, three times, not an assumption.**
    `SELECT count(*) FROM "user" WHERE role = 'viewer'` against every configured database, executed
    read-only: by the audit on **2026-09-02** (`087a946`), again on **2026-09-04 before the
    migration was written**, and again on **2026-09-04 after it was applied**. Every run:
    `nibras_dev` 0, `nibras_test` 0, `nibras_scratch` 0 — and no row anywhere carries a role outside
    the three surviving members. **This is the fact that makes the removal safe and cheap to
    reverse**, so it is recorded as measured rather than inferred. The migration additionally
    **refuses to run** if it ever finds one, rather than silently demoting a staff account.
  - **What replaces the scope question:** a standing rule, not a role — **customer PII is never
    exposed to any non-admin role** (D2). It binds any new read-only surface, including §11's
    unbuilt reporting dashboard.
  - **Reversing it** is an enum line plus a constraint migration; the real work would be the admin
    user-management router that makes such an account creatable at all, carried as deferred in
    `docs/phases/phase-7.md` §5.
- **SPEC §5.7's model-based background removal will not be built — the deferral is now a closure**
  (Phase-7 review, 2026-09-04; commit `45f680f`; `docs/decisions/phase-7-decisions.md` D5). §5.7
  says *"Offer background removal … model-based removal is deferred to Phase 7"*, and §15 makes it
  conditional: *"build it only if sublimation photo uploads have proven to be real demand by
  then"*.
  - **Reason.** The condition cannot be met before launch — there is no production traffic, so no
    demand evidence can exist. Deferred three times; **closed rather than carried a fourth**, since
    carrying it again would be pretending the condition might resolve. Adding an ML dependency to a
    no-container VPS deployment for unproven demand is the wrong trade.
  - **§5.7's requirement itself is still met.** The white-background threshold remover shipped at
    Phase 5 (`services/assets.remove_white_background`, gated on the
    `configurator.background_removal` Setting) covers the logos and marks customers actually upload.
    The deviation is the absence of the *model-based* variant only.
  - **No code was removed, because none was ever written** — no stub, no dead branch, no feature
    flag and no dependency (the backend carries no ML package of any kind). Two docstrings in
    `services/assets.py` that pointed at "Phase 7" were corrected to point at the closure.
  - **Trigger that reopens it:** sublimation photo uploads appearing in real orders.
- **A configured stole's quantity tier is a *delta* from the ladder's list band, not the ladder's
  absolute unit price** (Phase 6, T6 — `services/pricing.py` `_configured_tier_adjustment`; decided
  with the product owner 2026-08-31). §4 says `apply_quantity_tier(unit_price, quantity)` and
  phase-6 Q3 refined that to "the tier **replaces** the `base` term"; `PriceTier.unit_price` is an
  absolute per-unit price, and on the catalogue-variant path (`_resolve_unit_base`) it still is.
  On the configured path it is read as `tier_price(quantity) − tier_price(lowest band)` instead.
  **Reason:** Q3 was written before the pair/cut mismatch was visible. A configured stole's price
  hangs on the **pair** (`stole_base`, style × colour — the 2026-08-28 "price on the pair"
  decision), while a `PriceTier` ladder hangs on the **cut** through `StoleStyle.product_id`, so an
  absolute band overrules the more specific row: verified live on `nibras_scratch`, the seeded
  Maroon standard stole's deliberate 10 LYD colour premium vanished and it priced identically to
  White **at quantity one**, where there is no volume at all. Reading the ladder as the *shape* of
  the break keeps both decisions true — the pair keeps its price, the break is the same money off
  whichever colour is chosen, and a quantity in the list band discounts nothing. **The cost, stated
  plainly:** `PriceTier.unit_price` now means two things depending on the path it is read from.
  That is the reason to revisit this if the shop ever wants a cut's ladder to *be* its price list.
  Q3's actual point — that the break moves the garment and never the ink, the press passes or the
  labour — is untouched.
- **`StoleStyle.product_id` is added beyond §3's explicit domain-model list** (Phase 6, Q2, built
  in T6 — `models/configurator.py`, migration `a3c5e7b9d1f4`). §3 gives `StoleStyle` no product
  edge, and §4 says quantity tiers come from `PriceTier` rows, which hang off `Product`; a design
  references a `StoleBase`, so the two statements could not both be true. The nullable FK is the
  missing edge. **Nullable with no backfill: unset means no tiers, which is exactly the pre-T6
  behaviour**, so it cannot move a price on its own. A pricing edge only — the style's *geometry*
  is its panels, which is why `stole_layout.freeze_style` does not carry it into a frozen order.
  The minimal faithful realisation of §4, not a new domain concept.
- **`personalization_entry` is a table §3's domain-model list does not name** (Phase 6, T2 —
  `models/personalization.py`, migration `f7a1c4e6b9d2`). §3 names `PersonalizationSet` only
  indirectly, through `CartItem.personalization_set_id`, and §7 item 5 names it by name; **neither
  names a row table for the entries themselves**. **Reason:** §7 items 2 and 3 require the variable
  data to be *stored, listed, per-row validated and per-row previewed* — an imported table the
  customer edits, each row carrying its own verdict and, after checkout, its own derived design.
  That is a row per graduate; the alternative, a JSONB array on the set, would make `row_index`
  uniqueness, the `design_id` link (Q6) and the per-row queries T5/T9/T13 need into application
  bookkeeping instead of database facts, and would put the public class-link form's appends into a
  read-modify-write race. The minimal faithful realisation of a specified concept, in the same class
  as `payment` and `order_number_counter` before it — not a new domain concept: `PersonalizationSet`
  is exactly the thing §7 names, and an entry is one of its rows.
- **A `DesignTemplate` table is added beyond §3's explicit domain-model list** (Phase 5, T11 —
  `models/template.py`, migration `c1e4a7b9d2f5`; phase-5 **Q9**). §3 names no template table, while
  §5.7 requires templates ("pre-built stole designs a customer can load and edit") and §11 lists
  them in the configurator inventory CRUD — so the concept is specified and only the row is missing.
  **Reason:** the alternative is flagging `Design` rows as shop content, which would put catalogue
  content in the customer-designs table and force `user_id` nullability and `share_token` semantics
  to mean two different things depending on which kind of row you are holding. A template is
  bilingual, categorised, sortable content the shop owns; a design is a customer's work. **Shape:**
  the same columns §3 would have given it — `name_ar`/`name_en`, `stole_base_id` (RESTRICT, like
  `Design`), `method`, `canvas_json`, `thumbnail_url`, `category`, `sort_order`, `is_active` — and
  the same rules as every other configurator-inventory row (soft-delete, admin CRUD, public
  active-only read). **There is deliberately no edge from `design` to it:** a customer's design is a
  server-side *copy*, re-validated on creation like any other save, so editing or retiring a
  template cannot reach into work already saved. Structural catalogue content, not a new domain
  concept — the same relationship `ClipArt` has to a design, minus the reference.
- **A shared design carrying a customer image cannot be quoted by the recipient** (Phase 5, T10 —
  `services/design_validation._resolve_images`; the ownership half decided with the product owner
  2026-08-29). §3 makes a `Design` resumable from anywhere by its opaque `share_token`, and until
  T10 a resumed design could be quoted and bought by whoever held the link. An image object is
  scoped to the session that uploaded the asset, so a *different* session opening a shared design
  that carries one gets `design.image_asset_not_found` — and must re-upload the image to buy it.
  **Reason:** the alternative is that an asset URL becomes a bearer token for printing, since §13.5's
  signed expiring URLs are Phase 7 and today's URLs are plain. Sharing a *layout* is the §3/§7 use
  case (a class order's names); sharing the right to print someone else's photograph is not.
  **Cost, and how it is paid:** the failure has its own machine code and its own bilingual message
  telling the recipient to upload the image again, rather than a generic error. Text, clip art and
  every other design capability share unchanged. Revisit with Phase 7's signed URLs, where "may this
  session use this asset" gets a real answer that is not "did they upload it". **The signing
  primitive landed at T9 (2026-09-06); `assets` is not yet a signed prefix, so this still stands —
  T10 is the owner.**
- **The API serves the local storage root at `/media`** (Phase 5, T10 — `app/main.py`). SPEC §13.6
  says user content should be served from a separate domain or as an attachment, and §13.5 requires
  signed, expiring URLs; both are Phase-7 hardening, and an S3-backed deployment serves these objects
  itself. Nothing served the local root at all, which was invisible for Phases 1–4 (a product image
  that 404s in dev is cosmetic) and fatal for §5.7: the configurator hands an asset URL to Fabric,
  which fetches it to draw the bitmap, so the editor could not place an image. The mount is guarded
  on `storage_backend == "local"`, so it cannot silently make a production API a file server, and
  the existing CORS middleware covers it — which is what lets the canvas load the bitmap
  `crossOrigin="anonymous"` and stay untainted (a tainted canvas cannot produce the design
  thumbnail). Development affordance; the §13.5/§13.6 obligations are unchanged and still open.
  **NARROWED 2026-09-01 (audit fix).** The mount served the storage *root*, which included
  `production/` — so §13.5's "Production files are never publicly reachable" was being violated
  outright, not deferred. `app.main` now mounts one route per entry in
  `core.storage.PUBLIC_STORAGE_PREFIXES` (`assets`, `designs`, `fonts`, `products`, `receipts`), and
  production artefacts are served only by `/admin/orders/{order_number}/production-files/{id}` and
  `/proof/{token}/file`. The deviation above stands for what remains: those five prefixes are still
  plain URLs and still owe signed, expiring links and a separate domain in Phase 7.
  **HALF-CLOSED 2026-09-06 (Phase-7 T9).** §13.5's signing **mechanism** now exists and every public
  mount goes through it: `core.storage` signs an HMAC over the key and the expiry
  (`url_for(key, expires_in=…)`, `?exp=…&sig=…`) and `app.main.SignedStaticFiles` verifies it before
  serving. **What is still owed is the policy** — `SIGNED_STORAGE_PREFIXES` ships empty, so all five
  prefixes are still served as plain URLs and this deviation stands in full for them. **Owner:
  phase-7 T10** (`docs/phases/phase-7.md`, "apply signing to every prefix; §13.6 attachment
  serving"), which also owns §13.6's attachment header and the read-layer change signing forces:
  `Payment.receipt_url` and `UploadedAsset.stored_url` persist URLs, and a signed URL must be minted
  from the key at read time instead.
- **`UploadedAsset` has a guest owner (`session_id`) and a `storage_key`, beyond §3's column list**
  (Phase 5, T9 — `models/asset.py`, migration `b4d6f8a1c3e5`; the ownership half decided with the
  product owner 2026-08-29). §3 lists `UploadedAsset` as *id, user_id, original_filename,
  stored_url, mime, size_bytes, preflight_result, virus_scan_status*. Two columns are added.
  **`session_id`:** §3 gives the row a registered owner only, but the configurator is guest-usable
  — a `Design` is owned by `user_id` **or** a guest `session_id` (Phase-3 Q6) — and §13.8 permits
  guest checkout, so a user-only asset table would put a login wall in the middle of the editor for
  the one feature that needs it least. The column mirrors `design.session_id` exactly, including
  the `_owns` scoping and the same-`404`-for-foreign-as-missing boundary. **Cost, now paid:** a
  guest's assets outlived their session with no owner able to reclaim them, and the sweep that
  answers it landed at **Phase-7 T11** (`services/assets.sweep_expired_guest_assets`, D22 — 30 days
  as a `Setting`, guest-owned rows only, never an asset a design, cart line or order references). **`storage_key`:** `stored_url` is the
  public address and cannot be reversed into an object (an S3 URL is not a key), and the T10
  sublimation render must read the bytes **back** through the `StorageBackend` to embed the raster
  at true mm. This is the same column, added for the same reason, as
  `production_file.storage_key` (migration `e2f3a4b5c6d7`); it is never exposed in an API response.
  Both are storage/ownership plumbing, not new domain concepts — the row means exactly what §3 says
  it means.
- **`GET /assets/{id}/dpi-report` exists as a read route** (Phase 5, T9 — `api/assets.py`; decided
  with the product owner 2026-08-29). SPEC names no such endpoint; §5.7 only states the rule. The
  route exists because the rule is stated **at placed size**, which upload time does not know, so
  without it §5.7's actual behaviour would be unobservable until T10's validator and invisible to
  the editor while a customer drags a scale handle. It is read-only and owner-scoped, and it is
  **not** the enforcement point: the T10 validator re-checks on every quote, so a client that never
  calls this route still cannot submit an under-resolution design (Rule 3). An affordance over §5.7,
  not a change to it.
- **A stole is a style x colour pair, and a style is a set of per-panel print areas** (2026-08-28;
  decided with the product owner across three rounds — a real second print surface, then per-colour
  panel geometry, then price on the pair). SPEC §3 gives `StoleBase` a single
  `print_area_width_mm/height_mm` plus the colour fields; §5.4 draws "the print area" as one dashed
  rectangle; §6 emits one artefact set per order item. **Reason:** a graduation stole is sold in
  three cuts, each pressed panel by panel, and the back yoke is 450 x 450 where a side is
  250 x 1600 — one width and one height cannot describe that. Modelled as `stole_style` +
  `stole_panel` (geometry and text behaviour per panel) and `stole_colour` (fabric facts), with
  `stole_base` as the availability matrix carrying each pair's price; one shared layout module per
  tier (`core/panels`, `lib/canvas/panels`); bounds checked per panel; a press pass per colour *per
  panel*; and one artefact set per panel. A dimensional refinement of §3/§5.4/§6 — the same rules
  applied to each pressing and each pair — not a new concept: a single-panel stole in one colour
  behaves exactly as the spec describes.
- **A stole has `panel_count` print areas, not one** (2026-08-28; decided with the product owner,
  who chose "a real second print surface" over a mirror or a preview). SPEC §3 gives `StoleBase` a
  single `print_area_width_mm/height_mm`, §5.4 draws "the print area" as one dashed rectangle, and
  §6 emits one artefact set per order item. **Reason:** a graduation stole hangs as two panels, one
  down each side, and the shop presses each on its own — so the spec'd print area is the platen
  limit of *one pressing*, and the garment has two of them with different content. Modelled as
  `panel_count` / `panel_gap_mm` rows on `stole_base` (Rule 4) defaulting to the exact pre-panel
  geometry, one shared layout module per tier (`core/panels`, `lib/canvas/panels`), bounds checked
  per panel, a press pass charged per colour *per panel*, and one production artefact set per panel.
  A dimensional refinement of §3/§5.4/§6 — the same rules applied to each pressing — not a new
  concept: a single-panel stole behaves exactly as the spec describes, byte for byte.
- **An `order_number_counter` table is added beyond §3's explicit domain-model list** (Phase 2, Q8
  decision, **built in T8** — `models/order.py` `OrderNumberCounter`, migration `a7b8c9d0e1f2`). §3
  names no counter/sequence table. T8 adds a one-row-per-year counter (`year` PK, `next_value`) so
  the `NB-YYYY-NNNN` order number (Q8) is allocated race-free with a single atomic upsert-increment
  (`INSERT … ON CONFLICT (year) DO UPDATE SET next_value = next_value + 1 RETURNING next_value`),
  rather than a `COUNT(*)+1` that races under concurrent checkout. **Reason:** Q8's recommended
  (adopted) answer is exactly "a Postgres sequence or a row-locked counter"; a per-year *reset*
  needs a counter row (a plain sequence doesn't reset per year), so this is the minimal faithful
  realisation. Structural support data, not business data (Rule 4 untouched).
- **A `Payment` table is added beyond §3's explicit domain-model list** (Phase 2, Q5 decision,
  **built in T6** — `models/payment.py`, migration `e6f3a4b5c7d8`). §3 models payment only as
  `payment_method`/`payment_status` columns on `Order` and names no `Payment` table. T6 adds one
  `Payment` row per order (unique `order_id`) to hold provider metadata, the bank-transfer receipt
  URL, the applied COD surcharge, and verifier/verified-at, because §10's bank-transfer flow
  (receipt upload → admin verify) and the card-gateway stub need an auditable home that
  column-stuffing on `Order` would not give. **`Order.payment_status` stays the authoritative
  status column (§3); the `Payment` row is a metadata sidecar** (providers transition
  `Order.payment_status`, no status column on `Payment`). **Reason:** §10 requires a first-class
  bank-transfer verify flow; the table is the minimal faithful way to model it.
- **Pricing rounds at each fractional step, not "once, at the end"** (Phase 2, T3). §4 says "Round
  once, at the end", but `PricingService.quote` quantizes twice: the percent-coupon discount
  (`services/pricing.py`, `_apply_coupon`) and the tax on the discounted subtotal are each
  `round_half_even`-ed to a whole minor unit before `grand_total` is summed. **Reason:** the §4
  itemised breakdown requires each order-level field (`subtotal`/`discount`/`tax`/`shipping`/
  `grand_total`, all `int` in `schemas/pricing.py`) to be a standalone displayable integer *and*
  to satisfy the invariant `subtotal − discount + tax + shipping == grand_total` (asserted in
  `test_tax_on_discounted_base_not_shipping`). Carrying `Decimal` internally and quantizing only
  `grand_total` would make the displayed integer `discount`/`tax` fields no longer sum to the
  total, breaking that invariant. Rounding each fractional step is the standard way an itemised
  total stays self-consistent; the max divergence from a single-rounding total is ≤ 1 dirham.
  Each step still uses banker's rounding (`ROUND_HALF_EVEN`), and all fixed/integer inputs
  (tier prices, `price_delta`, fixed-amount coupons) are exact — only the two genuinely fractional
  operations round.
- **`VinylColor` stock length is stored as integer millimetres (`stock_length_mm`), not §3's
  `stock_length_m` metres** (Phase 3, T1 — `models/configurator.py`, migration `b8d1f2a3c4e5`; user
  chose this option 2026-08-20). §3 names the column `stock_length_m`. **Reason:** remaining vinyl on
  a roll is routinely fractional, so a plain integer of *metres* is lossy for the low-stock tracking
  §11/§14 will need, and the codebase is strictly float-free (no `Numeric`/float in the schema).
  Storing **integer millimetres** keeps it float-free *and* precise, and is consistent with the
  existing physical dimensions (`stole_base.print_area_*_mm`) and the §5.4 "1 canvas unit = 1 mm"
  system; metres are derived for display at the read layer (T3). The §5.1 rule only needs `> 0`
  (in-stock vs greyed swatch), so precision is not yet exercised. A minor name/unit refinement of
  §3, not a modelling addition.
- **`ClipArt.svg_path` stores the normalised path `d` string, not a file path** (Phase 5, T3 —
  `models/configurator.py`, migration `a1c3e5b7d9f0`; decided with the product owner 2026-08-25).
  §3 names the column `svg_path`, which reads either as "a path to an SVG file" or as "an SVG path".
  T3 takes the second reading and stores the sanitised, normalised geometry in the column (TEXT).
  **Reason:** the design validator resolves clip-art geometry on **every quote** (phase-5 Q3 has the
  canvas carry only a `clipArtId`), so resolving must be a column read — a storage fetch plus an SVG
  re-parse per quote would put a parser on the hot path and hand it internet-supplied bytes. The
  same choice lets the uploaded document be **discarded** rather than kept somewhere it could later
  be served. The row also carries three columns §3 does not name — `view_width_mm`,
  `view_height_mm`, `content_sha256` — which are the normalisation's output: the mark's integer mm
  extents (§5.4) and its two-tier identity hash, the same role `DesignFont.file_sha256` plays.
  A naming/derived-column refinement of §3, not a modelling addition.
- **ADR-001 Safari desktop + iOS cross-browser gate left OPEN at Phase-3 close** (Phase 3, T11;
  decided with the product owner 2026-08-23). SPEC §15 + ADR-001 (Q2) make the four Arabic spike
  strings rendering correctly in Chromium, Firefox, **Safari desktop, and Safari on iOS** a hard
  Phase-3 acceptance criterion. Chromium 151 + Firefox 153 pass (2026-08-13); the T11 build
  environment has **no browser binary and no Apple device**, so the Safari/iOS leg could not be run.
  **Reason / disposition:** the two-tier decision is settled and the §5.8 guardrails are enforced in
  the shipped UI + canvas + T5 validator (each violation returns a specific `design.arabic_*` code,
  verified live), so the divergence risk is bounded to *browser shaping fidelity*, which the Phase-4
  proof-PDF gate reconciles before material is consumed. Phase 3 is declared complete and verified on
  the two available engines; **the Safari/iOS check is handed to the shop** to run on real Apple
  hardware (`spike/arabic-canvas.html` + the shipped `/configure` editor) before production launch,
  with `HarfbuzzShaper` escalation ready via the `TextShaper` seam. Tracked in the ADR-001 open item.
- **§5.4 minimum text-height / minimum vinyl-stroke-width enforcement deferred to Phase 4** (Phase 3,
  T10/T11; decided with the product owner 2026-08-23). §5.4 requires rejecting a design whose text is
  below a minimum height or whose vinyl stroke is too thin to weed ("must be impossible to submit").
  The Phase-3 validator enforces bounds + the §5.8 structural constraints + vinyl-colour rules but
  **not** the min-size thresholds. **Reason:** the thresholds are a manufacturing-safety refinement
  not exercised by the §15 Phase-3 acceptance scenario, and they pair naturally with the harfbuzz-exact
  bounds recomputation already slated for Phase 4 (the Phase-3 bounds are a deliberate conservative
  estimate, Q3). The server bounds + §5.8 checks remain authoritative in the meantime; a below-threshold
  design is a print-quality risk, not a validation bypass. To be added as a small `design_validation`
  rule (with its own `design.*` code) in Phase 4.
  **RESOLVED at Phase-5 T2/T6.** T2 added both thresholds as `Setting` rows
  (`configurator.min_text_height_mm`, `configurator.min_vinyl_stroke_mm`, Rule 4) with their own
  codes `design.text_too_small` / `design.vinyl_stroke_too_thin`. The stroke half stayed *unreachable*
  until T6, because until then no stroked design could be submitted at all — the validator refused
  every stroke as an unsupported property. T6 makes strokes buildable and the threshold live, and
  corrects its scale factor from `max(|scaleX|, |scaleY|)` to `min`: weeding fails at the band's
  narrowest point, which is what "impossible to submit" has to measure. No longer a deviation.