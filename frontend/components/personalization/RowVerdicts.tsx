"use client";

import { useLocale, useTranslations } from "next-intl";

import type { RowIssue } from "../../lib/api/personalization";
import { formatNumber, numeralSystemForLocale } from "../../lib/format/numerals";
import type { Locale } from "../../i18n/routing";

// §7 item 3's warnings for one row — *"names too long for the field's bounding box at minimum
// legible size"*, empty cells, and characters the chosen font cannot draw.
//
// **This component prints a verdict; it never reaches one (Rule 3).** Every value below arrives on
// a `RowIssue` the server produced by shaping the name with harfbuzz against the master's own panel
// geometry. There is no measurement here, no `len()` and no font metric — for Arabic, string length
// is not even monotonic in printed width (§5.8-5), which is exactly why the answer is the server's.
//
// Two severities (phase-6 Q9), and the difference is the whole point of the column: a `warning` is
// a name that fits only by shrinking but stays at or above `configurator.min_text_height_mm` — the
// representative may accept it and print it. An `error` is a name that cannot fit even at that
// minimum, and it blocks the order for that row. Both are shown here, which is why §15 can call
// them all "warnings"; only the second stops anything.
//
// Severity is carried by a **word as well as a colour**: a red chip and an amber chip are the same
// chip to a customer who cannot distinguish them, and this column is the only place the difference
// between "smaller than you drew it" and "cannot be printed" is stated.

// A machine code resolves to `Personalization.rowIssues.<code with dots→underscores>` — message
// keys cannot contain dots (next-intl reads them as nesting), the same mapping
// `lib/hooks/useApiErrorMessage.ts` uses for `design.*` and `cart.*`. An unknown code falls back to
// the generic wording rather than rendering the raw key at a customer.
function messageKey(code: string): string {
  return code.replace(/\./g, "_");
}

export function RowVerdicts({ issues }: { issues: RowIssue[] }) {
  const t = useTranslations("Personalization.rowIssues");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);

  if (issues.length === 0) {
    return (
      <span className="text-xs text-neutral-500">{t("none")}</span>
    );
  }

  // Millimetres formatted through the shared numeral formatter, then passed into the message as a
  // string: next-intl would otherwise apply its own digit set, and §12 makes the numeral system a
  // display preference this project resolves in one place (`lib/format/numerals.ts`). One decimal —
  // a press operator reads "4.2 mm", and the further digits of a shrink solve are noise. The
  // rounding is the formatter's, so this file contains no arithmetic at all.
  const mm = (value: number | null, maximumFractionDigits = 1): string =>
    value === null ? "" : formatNumber(value, { locale, numeralSystem, maximumFractionDigits });

  return (
    <ul className="space-y-1">
      {issues.map((issue, index) => (
        <li
          key={`${issue.code}-${issue.field}-${issue.object_index}-${index}`}
          className={
            issue.severity === "error"
              ? "text-xs text-red-700"
              : "text-xs text-amber-700"
          }
        >
          <span className="font-medium">
            {issue.severity === "error" ? t("severityError") : t("severityWarning")}
          </span>{" "}
          {t.has(messageKey(issue.code))
            ? t(messageKey(issue.code), {
                // The field key is machinery, not a label — lowercase ASCII by construction, so it
                // is the same identifier in both locales and the T10 editor chip shows it the same
                // way. A bilingual label for a field is a thing the shop does not have.
                field: issue.field,
                characters: issue.characters.join(" "),
                fitted: mm(issue.fitted_size_mm),
                required: mm(issue.required_size_mm),
                // Two decimals, unlike every other measurement here: an overshoot is the one
                // number that is *interesting* below a millimetre. The T1 defect was 0.2 mm off the
                // platen, and rounding that to "0 mm" would print a sentence saying nothing is
                // wrong (phase-7 T1).
                overshoot: mm(issue.off_panel_mm, 2),
              })
            : t("generic")}
        </li>
      ))}
    </ul>
  );
}
