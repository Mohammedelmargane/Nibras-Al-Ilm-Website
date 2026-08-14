// Single point that reads the public currency env. Documented in frontend/.env.example and
// mirrored from the backend's .env.example (SPEC §2). Nothing else reads these vars, and no
// component reads the scale directly — `formatMoney` (lib/format/numerals.ts) is the only
// consumer of `currencyMinorUnitScale`. If currency becomes DB/API-driven later, this is the
// seam. NEXT_PUBLIC_* are inlined at build time, so referencing them by full name is required.
function parseScale(raw: string | undefined): number {
  const value = Number(raw);
  return Number.isInteger(value) && value > 0 ? value : 1000;
}

export const currencyCode = process.env.NEXT_PUBLIC_CURRENCY_CODE ?? "LYD";

export const currencyMinorUnitScale = parseScale(
  process.env.NEXT_PUBLIC_CURRENCY_MINOR_UNIT_SCALE,
);
