// Physical lengths between the unit the shop speaks and the unit the database stores.
//
// SPEC §3 names the vinyl stock column `stock_length_m` and §11 asks for "vinyl roll remaining
// length"; both are **metres**, because that is what is printed on a roll and what someone says
// out loud while restocking. The column stores integer **millimetres** instead (a recorded
// deviation, Phase-3 T1): remaining vinyl is routinely fractional, so a plain integer of metres
// would be lossy, and the schema is strictly float-free. So the wire is mm, the field is metres,
// and the conversion belongs in one place rather than in each form that touches a roll.
//
// **Deliberately not in `numerals.ts`.** The scale here is millimetres-per-metre — a fact about
// the SI, fixed forever. `numerals.ts` carries `currencyMinorUnitScale`, a fact about the currency
// (§2 says the currency is configurable). They are 1000 apart by coincidence today; sharing the
// constant would mean a shop switching currency silently rescaled every vinyl roll.

// Millimetres in one metre, and therefore the fractional digits a metre value can carry.
const MM_PER_M = 1000;
const METRE_FRACTION_DIGITS = String(MM_PER_M).length - 1;

/**
 * Parse a metre *string* — the raw value of a number input, e.g. "12.5" — into integer
 * millimetres.
 *
 * The fractional digits are read as an integer count of millimetres rather than multiplied as a
 * float, the same technique `majorToMinorUnits` uses for money, so `"12.5"` is exactly 12500 and
 * never 12499.999999999998. Precision beyond a millimetre is truncated: a tenth of a millimetre of
 * vinyl is not a quantity the shop can measure or the platform needs. A value that is not a
 * well-formed non-negative decimal yields `NaN`, which the (required, min=0, step=0.001) input
 * already excludes for a submitted form.
 */
export function metresToMillimetres(metres: string): number {
  const match = metres.trim().match(/^(\d*)(?:\.(\d*))?$/);
  if (!match || (match[1] === "" && (match[2] ?? "") === "")) {
    return NaN;
  }
  const whole = match[1] === "" ? 0 : Number(match[1]);
  const fraction = Number(
    (match[2] ?? "").slice(0, METRE_FRACTION_DIGITS).padEnd(METRE_FRACTION_DIGITS, "0"),
  );
  return whole * MM_PER_M + fraction;
}

/**
 * Integer millimetres as metres, for display and for seeding an edit field.
 *
 * The inverse of {@link metresToMillimetres} for every value it can produce, which is what makes a
 * roll length survive a load-edit-save round trip unchanged.
 */
export function millimetresToMetres(millimetres: number): number {
  return millimetres / MM_PER_M;
}
