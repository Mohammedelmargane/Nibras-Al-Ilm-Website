import { currencyCode, currencyMinorUnitScale } from "../config";
import { bcp47Locale, type Locale } from "../../i18n/routing";

// Numeral-system + money formatting (SPEC §12, §2). The core formatters take an **explicit**
// `numeralSystem` so a future user-preference store (independent of locale, §12) plugs in here
// as an addition, not a refactor. In Phase 1 the only callers derive it from the active locale
// via `numeralSystemForLocale`. No component formats numbers or reads the currency scale
// directly — everything routes through these two functions.

export type NumeralSystem = "latn" | "arab";

// Locale-derived numeral system. Libya writes numbers with Western (Latin) digits in both
// languages — Arabic-Indic digits (٠١٢٣) are Egyptian/Levantine/Gulf usage and read as foreign
// here — so Arabic maps to `latn` too. The `arab` branch stays reachable through the explicit
// `numeralSystem` argument for the §12 preference toggle; it is just not the locale default.
const localeNumeralSystem: Record<Locale, NumeralSystem> = { ar: "latn", en: "latn" };

export function numeralSystemForLocale(locale: Locale): NumeralSystem {
  return localeNumeralSystem[locale];
}

type FormatOptions = {
  locale: Locale;
  numeralSystem: NumeralSystem;
  // How many fraction digits a non-integer may show. Optional, and only `formatNumber` reads it:
  // the §7 row verdicts report a fitted text height in millimetres, and a press operator reads
  // "4.2 mm", not Intl's default three decimals of a harfbuzz solve. Rounding for display is
  // presentation and belongs here with every other digit decision (§12) — a component doing its own
  // `Math.round(x * 10) / 10` is arithmetic in a place that is not supposed to have any.
  maximumFractionDigits?: number;
};

// Libyan region tag (ar-LY / en-LY) so separators and currency conventions resolve correctly;
// `numberingSystem` overrides the digit set per the explicit numeral-system choice. The region
// itself lives in `i18n/routing` — Open Graph needs the same tag in a different shape (§14).
const bcp47 = bcp47Locale;

export function formatNumber(
  value: number,
  { locale, numeralSystem, maximumFractionDigits }: FormatOptions,
): string {
  return new Intl.NumberFormat(bcp47(locale), {
    numberingSystem: numeralSystem,
    maximumFractionDigits,
  }).format(value);
}

// Formats an ISO datetime string (e.g. an OrderEvent `created_at`) for display, routing the digit
// set through the same explicit numeral-system choice as the number/money formatters (§12).
export function formatDateTime(value: string, { locale, numeralSystem }: FormatOptions): string {
  return new Intl.DateTimeFormat(bcp47(locale), {
    dateStyle: "medium",
    timeStyle: "short",
    numberingSystem: numeralSystem,
  }).format(new Date(value));
}

// Formats a bare calendar date — `YYYY-MM-DD`, as the §11 reporting contract sends its range
// bounds and bucket starts — with **no timezone conversion at all**.
//
// `formatDateTime` above cannot serve this, and the difference is a real wrong number rather than a
// stylistic one. It does `new Date("2026-09-01")`, which JavaScript reads as UTC midnight and Intl
// then renders in the *browser's* zone: a staff member west of Greenwich would read every revenue
// bucket a day early. These dates are not instants — they are calendar dates in `reports.timezone`
// (phase-7 D30), already resolved server-side, and the shop's boundary is the whole reason that
// setting exists. So the date is rebuilt as a UTC midnight and formatted **as** UTC, which makes
// the string on the screen the string on the wire.
//
// A value that is not a well-formed `YYYY-MM-DD` is returned unchanged rather than rendered as
// "Invalid Date": the caller is a report, and showing the raw wire value is the more diagnosable
// failure of the two.
const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;

export function formatDate(value: string, { locale, numeralSystem }: FormatOptions): string {
  const match = ISO_DATE.exec(value);
  if (!match) {
    return value;
  }
  const [, year, month, day] = match;
  const at = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day)));
  return new Intl.DateTimeFormat(bcp47(locale), {
    dateStyle: "medium",
    timeZone: "UTC",
    numberingSystem: numeralSystem,
  }).format(at);
}

// Joins a list for display in the reader's language — "A, B and C" / "أ وب وج". The §9 preflight
// report interpolates one of these into a single ICU placeholder (the fonts finding carries an
// array of names behind `{missing}`), and the separator and conjunction are locale conventions, not
// punctuation a component should be choosing. Same reason as every function above it: no component
// formats anything itself (§12).
export function formatList(values: readonly string[], { locale }: { locale: Locale }): string {
  return new Intl.ListFormat(bcp47(locale), { style: "long", type: "conjunction" }).format(values);
}

// Formats integer minor units (dirham) for display only. Dividing by the scale is presentation,
// not pricing math (Rule 2) — the server owns every real price. LYD carries three fraction
// digits, matching the 1/1000 minor unit.
export function formatMoney(minorUnits: number, { locale, numeralSystem }: FormatOptions): string {
  const major = minorUnits / currencyMinorUnitScale;
  return new Intl.NumberFormat(bcp47(locale), {
    style: "currency",
    currency: currencyCode,
    numberingSystem: numeralSystem,
  }).format(major);
}

// Major-unit <-> minor-unit conversion for form fields that display prices in whole LYD while the
// API contract is integer dirham. This is presentation parsing (the inverse of `formatMoney`),
// NOT pricing math — the server owns every real price (Rule 2). No formulas, tiers or totals here.
export function minorUnitsToMajor(minorUnits: number): number {
  return minorUnits / currencyMinorUnitScale;
}

// Fractional digits the money scale carries (1000 → 3); the scale is always a power of ten.
const minorUnitDigits = String(currencyMinorUnitScale).length - 1;

// A **machine-readable** decimal for the same integer minor units: no locale, no numeral system,
// no currency symbol — `45001` -> `"45.001"`. `formatMoney` is for a human reading a page; this is
// for a consumer that parses, which today means the §14 JSON-LD `Offer.price` (schema.org requires
// a plain decimal with a `.` separator, and would read `formatMoney`'s grouping separators or
// Arabic-Indic digits as a malformed price).
//
// Derived from the integer minor units, never from `minorUnitsToMajor`'s float: `45001 / 1000` is
// not exactly 45.001 in binary floating point, and a price that renders as `45.000999999999998`
// is a rich snippet Google rejects.
export function formatMoneyDecimal(minorUnits: number): string {
  const rounded = Math.trunc(minorUnits);
  const abs = Math.abs(rounded);
  const whole = Math.floor(abs / currencyMinorUnitScale);
  const fraction = abs % currencyMinorUnitScale;
  const body =
    minorUnitDigits === 0
      ? String(whole)
      : `${whole}.${String(fraction).padStart(minorUnitDigits, "0")}`;
  return rounded < 0 ? `-${body}` : body;
}

// Parses a major-unit price *string* — the raw value of a number input, e.g. "45.5" — straight
// into integer minor units, reading the fractional digits as integer dirham so no fractional
// float is ever multiplied (money stays integer, §2/CONVENTIONS §2). Excess precision beyond the
// scale is truncated; a value that is not a well-formed non-negative decimal yields `NaN`, which
// the (required, min=0, step=0.001) input already excludes for a submitted form.
export function majorToMinorUnits(major: string): number {
  const match = major.trim().match(/^(\d*)(?:\.(\d*))?$/);
  if (!match || (match[1] === "" && (match[2] ?? "") === "")) {
    return NaN;
  }
  const whole = match[1] === "" ? 0 : Number(match[1]);
  const fraction = Number((match[2] ?? "").slice(0, minorUnitDigits).padEnd(minorUnitDigits, "0"));
  return whole * currencyMinorUnitScale + fraction;
}

// The same parse for a field whose contract is **signed**. `ProductVariant.price_delta` is the
// only one (`schemas/admin_catalogue`: "signed minor units") — a variant may legitimately cost less
// than its product's base price, e.g. a smaller size of a printed sheet. `majorToMinorUnits` is
// deliberately left non-negative, because every other money field it serves (`base_price`,
// `unit_price`) is validated `ge=0` server-side and a minus typed into one of those should stay the
// NaN that keeps it out of the payload.
//
// The sign is stripped before parsing and reapplied after, so the magnitude still goes through the
// integer path — no fractional float is multiplied (§2), and `-0` cannot be produced.
export function signedMajorToMinorUnits(major: string): number {
  const trimmed = major.trim();
  const negative = trimmed.startsWith("-");
  const magnitude = majorToMinorUnits(negative ? trimmed.slice(1) : trimmed);
  return negative && magnitude !== 0 ? -magnitude : magnitude;
}
