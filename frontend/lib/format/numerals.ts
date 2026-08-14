import { currencyCode, currencyMinorUnitScale } from "../config";
import type { Locale } from "../../i18n/routing";

// Numeral-system + money formatting (SPEC §12, §2). The core formatters take an **explicit**
// `numeralSystem` so a future user-preference store (independent of locale, §12) plugs in here
// as an addition, not a refactor. In Phase 1 the only callers derive it from the active locale
// via `numeralSystemForLocale`. No component formats numbers or reads the currency scale
// directly — everything routes through these two functions.

export type NumeralSystem = "latn" | "arab";

// Locale-derived numeral system: Arabic → Arabic-Indic digits, English → Western. This is the
// single mapping a preference toggle would later override.
export function numeralSystemForLocale(locale: Locale): NumeralSystem {
  return locale === "ar" ? "arab" : "latn";
}

type FormatOptions = {
  locale: Locale;
  numeralSystem: NumeralSystem;
};

// Libyan region tag (ar-LY / en-LY) so separators and currency conventions resolve correctly;
// `numberingSystem` overrides the digit set per the explicit numeral-system choice.
function bcp47(locale: Locale): string {
  return `${locale}-LY`;
}

export function formatNumber(value: number, { locale, numeralSystem }: FormatOptions): string {
  return new Intl.NumberFormat(bcp47(locale), { numberingSystem: numeralSystem }).format(value);
}

// Formats integer minor units (dirham) for display only. Dividing by the scale is presentation,
// not pricing math (Rule 2) — the server owns every real price. LYD carries three fraction
// digits, matching the 1/1000 minor unit.
export function formatMoney(
  minorUnits: number,
  { locale, numeralSystem }: FormatOptions,
): string {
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

export function majorToMinorUnits(major: number): number {
  return Math.round(major * currencyMinorUnitScale);
}
