# Launch settings — the numbers only the shop can supply

**Nine** `Setting` rows ship at zero or blank, and the **seven-row** sublimation correction table
ships at identity — sixteen rows in all, every one of them deliberate. Each is a fact about the
shop's own press, cutter, tax position or phone, and inventing any of them in code is the hardcoded
manufacturing rule Hard Rule 4 exists to prevent. The rules that read them are built, live and
tested. They are waiting on measurements, not on engineering.

This file is the other half of those gap-register entries: what each number is, how to measure it,
and exactly how to write it.

> ## Two things to know before you start
>
> **1. There is now an admin screen — use it.** **Admin → Settings** (`/admin/settings`, `admin`
> role only) lists every row grouped by prefix, renders the right input for each one, and
> **validates before saving**: a fee will not accept `0.8mm`, a time zone will not accept
> `Mars/Olympus`, and a JSON map will not accept broken JSON. Tick *"show only the rows nobody has
> filled in yet"* and it becomes a launch checklist. Fifty-two of the sixty-three rows are editable
> there; the other eleven are structural and show as **"a developer changes this"** — the currency
> scale, the upload allowlist, the §7 limits, the retention policy and the document font (see
> `services/admin_settings.BLOCKED` for why each).
>
> The SQL in each section below is the fallback: for the eleven blocked rows, for a database with no
> admin user yet, and for scripting an install. **Prefer the screen** — it validates, and raw SQL
> does not.
>
> **2. A plain `make seed` overwrites these rows — use `SEED_ARGS=--keep-settings`.** The seed
> assigns every column it writes on every run, which is what lets it *repair* a row and add a key a
> new release introduced. It is also what would discard a measured platen ceiling or a colour
> calibration. Two protections now exist (T30):
>
> * **`make seed SEED_ARGS=--keep-settings`** creates any `Setting` key the database is missing and
>   **leaves existing values alone**, refreshing only the descriptions. This is the right way to
>   pick up new keys on a configured shop — and it is what §7 below needs, since `pricing.rush_fee`
>   is absent from any database seeded before T25.
> * **A plain `make seed` now refuses outright** on a database that holds orders or saved designs,
>   whatever the database is *called* — the name guard alone was not enough, because
>   `.env.example` ships `nibras_dev` and `_dev` passed silently. Overriding needs
>   `--over-real-data`, which also resets every price, the stock levels §11 tracks, the product copy
>   edited in the admin UI, and the admin password.
>
> **A brand-new shop with no orders yet is still exposed**: the refusal has nothing to fire on, so
> `--keep-settings` is what protects the measurements between install and the first sale.

## How to write a row by hand

`Setting` is `key` (primary key) / `value` (text) / `description`. Every value is stored as **text**
and parsed by its reader, so quote everything.

```bash
# The connection string lives in backend/.env as DATABASE_URL, in
# postgresql+asyncpg://user:pass@host:port/dbname form. psql wants it without the driver:
psql "postgresql://nibras:nibras@localhost:5432/nibras_dev"
```

**Always write an upsert, never a bare `UPDATE`.** A database seeded before a given row was
introduced simply does not have it — `pricing.rush_fee` did not exist until T25, and four of the
keys below are absent from a dev database seeded earlier. `UPDATE` on a missing row reports
`UPDATE 0` and changes nothing, which looks exactly like success if you are not reading the output.

```sql
-- Shape only — the real keys and values are in the numbered sections below.
INSERT INTO setting (key, value) VALUES ('<key>', '<measured>')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();

-- Then read it back. This is not optional: it is the only thing that catches a mistyped key.
SELECT key, value, updated_at FROM setting WHERE key = '<key>';
```

`created_at`/`updated_at` default to `now()`, so the two-column insert is complete; setting
`updated_at` on the conflict branch is what makes *"when was this calibrated?"* answerable later,
since raw SQL does not trigger the ORM's `onupdate`.

A wrong key name fails **silently** — nothing rejects it, and the reader finds no row and falls back
to its default, which for all of these is the "unset" behaviour you were trying to leave.

**Or run `make seed SEED_ARGS=--keep-settings`** to materialise every key the current code knows
about at its default while leaving anything already measured alone. That is safe in either order —
which the plain `make seed` warned about above is not.

**Every number in the examples below is illustrative.** `400`, `0.8`, `10`, `15` and the swatch
hexes are there to show the format, not to be copied: the whole reason these rows ship unset is that
nobody but the shop can know them. A plausible wrong number is worse than a zero, because a zero
visibly does nothing while a wrong minimum silently refuses work the press can handle.

---

## 1. The press bed — two rows, five minutes, no test print

**What:** the largest panel the heat press can actually press. Until set, no panel size is refused,
so a style can be created whose geometry the press cannot reach (`admin.panel_exceeds_platen` is
built and never fires).

**Measure:** a tape measure across the usable platen, in millimetres. Use the *usable* area, not the
outer casing.

```sql
INSERT INTO setting (key, value) VALUES ('configurator.max_panel_width_mm', '400')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
INSERT INTO setting (key, value) VALUES ('configurator.max_panel_height_mm', '500')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
```

Gap entry: *"The platen ceiling is seeded at 0…"* (D24).

## 2. The minimum weedable vinyl stroke — one row, one cutter test

**What:** the thinnest line the cutter can cut *and a human can weed*. Until set, a design with a
hairline outline is accepted and fails on the bench.

**Measure:** cut a test strip of descending stroke widths — 2.0, 1.5, 1.0, 0.8, 0.6, 0.4 mm — in the
vinyl you actually stock. Weed it. The thinnest band that lifts cleanly **without tearing or
stretching** is the number. Round up, not down.

```sql
INSERT INTO setting (key, value) VALUES ('configurator.min_vinyl_stroke_mm', '0.8')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
```

Note the rule measures the band at its **narrowest** point after scaling (`min` of the scale
factors, corrected at Phase-5 T6), because that is where weeding fails.

## 3. The minimum legible text height — one row, one press

**What:** the smallest text worth pressing. Until set, a customer can submit 2 mm text that presses
as a smudge.

**Measure:** press a strip of the same word at descending cap heights — 20, 15, 12, 10, 8, 6 mm — in
both a vinyl and a sublimation sample if you sell both. The smallest that is cleanly legible at
arm's length is the number. Arabic decides this, not Latin: the diacritics and the thin joins go
first, so test with Arabic text.

```sql
INSERT INTO setting (key, value) VALUES ('configurator.min_text_height_mm', '10')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
```

Gap entry (shared with §2 above): *"§5.4's minimum text height and minimum vinyl stroke width…"*

## 4. The sublimation colour correction — seven rows, one swatch print

**The one that costs a real test print, and the one most worth doing.** Until it is calibrated,
**every sublimation transfer is pressed with no colour correction at all** — the design's own hex
values go to the printer unmodified. Nothing is broken, and §5.1 already warns the customer that
screen colours are approximate; what is missing is printed output matching the proof.

**Measure:** print a swatch chart of the colours you actually sell — plus a neutral ramp — on the
real printer, paper and stole fabric, pressed at your real time and temperature. Then measure what
each design colour *became*.

Two ways to record it, and the swatch map is consulted **first**:

**(a) Exact swatch mapping** — best, and exact for the colours you listed. A JSON map of
*design hex → the hex you must send to get that colour out*:

```sql
INSERT INTO setting (key, value) VALUES ('production.sublimation.correction.swatches', '{"#1D3B8B":"#16327a","#C9A227":"#d4ab1f"}')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
```

**(b) Per-channel gain/offset curve** — the fallback for any colour not in the map, applied as
`clamp(gain × channel + offset)`. Ships as identity (`gain 1.0`, `offset 0`):

```sql
INSERT INTO setting (key, value) VALUES ('production.sublimation.correction.r_gain', '0.94')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
INSERT INTO setting (key, value) VALUES ('production.sublimation.correction.r_offset', '0')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
-- …and the same pair for g_ and b_.
```

Leave the curve at identity if you use the swatch map alone. A malformed value falls back to the
no-op rather than raising, so a typo here degrades to "uncalibrated" rather than breaking a render —
which also means **a typo is silent**, so read the row back.

Gap entry: *"§6's sublimation colour-correction table ships as identity…"*

## 5. The low-stock alert recipient — one row

**What:** where the §11 low-stock WhatsApp alert goes. Until set, stock is tracked and the alert is
computed and **dispatched nowhere**.

```sql
INSERT INTO setting (key, value) VALUES ('notifications.low_stock_recipient', '0910000000')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
```

Gap entry: *"The §11 low-stock WhatsApp alert is silent until the shop gives its number"* (D25).

## 6. Tax — one row, an accountant not a tape measure

**What:** `tax.rate_percent`, applied to the discounted subtotal and never to shipping (§4). Ships at
`0`, which is a real answer for a shop not registered for VAT — and an expensive wrong one for a
shop that is.

```sql
-- Example only: a 15% rate. Leave it at '0' if the shop is not VAT-registered.
INSERT INTO setting (key, value) VALUES ('tax.rate_percent', '15')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
```

## 7. Optional pricing rows the shop may want

These ship at `0`, which means "we do not charge for this". All three are live the moment they are
non-zero.

| key | what it charges |
|---|---|
| `pricing.rush_fee` | §4 rush turnaround, once per configured line (see the gap entry on per-line vs per-order) |
| `pricing.setup_fee` | §4 flat setup, once per configured line |
| `pricing.printed_area_rate` | §4 coverage, **dirham per mm²** — a rate, so a wrong magnitude is wrong by orders of magnitude. Check against a known design before trusting it |

`pricing.rush_fee` arrived at T25 and so is **absent** from any database seeded before then — which
is precisely why these are upserts and not updates (and why `--keep-settings` exists):

```sql
INSERT INTO setting (key, value) VALUES ('pricing.rush_fee', '25000')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();

INSERT INTO setting (key, value) VALUES ('pricing.setup_fee', '20000')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
```

Both are **dirham** — integer minor units, so `25000` is 25 LYD at the seeded
`currency.minor_unit_scale` of 1000, not 25 dirham. Getting the scale wrong here is a 1000× pricing
error that no validation will catch, because both numbers are legitimate integers.

---

## Verify everything at once

```sql
SELECT key, value FROM setting WHERE key IN (
  'configurator.max_panel_width_mm', 'configurator.max_panel_height_mm',
  'configurator.min_vinyl_stroke_mm', 'configurator.min_text_height_mm',
  'notifications.low_stock_recipient', 'tax.rate_percent',
  'pricing.rush_fee', 'pricing.setup_fee', 'pricing.printed_area_rate',
  'production.sublimation.correction.swatches'
) ORDER BY key;
```

Anything still `0` or empty is a rule that is built and not yet doing anything. That is a legitimate
state for every row here — a shop with no VAT, no rush service and no coverage charge is correctly
described by three zeroes. The four that should **not** stay unset before the first real order are
the platen ceiling, the two minimums, and the sublimation correction, because each of those is a
rule that exists to stop the shop making something it cannot make.
