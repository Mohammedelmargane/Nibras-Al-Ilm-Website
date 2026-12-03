"use client";

import { useLocale, useTranslations } from "next-intl";

import {
  SEVERITY_NOT_CHECKED,
  SEVERITY_OK,
  SEVERITY_WARN,
  findingMessageKey,
  findingValues,
} from "../../lib/preflight/findings";
import { numeralSystemForLocale } from "../../lib/format/numerals";
import type { PreflightFinding } from "../../lib/api/uploads";
import type { Locale } from "../../i18n/routing";

// The §9 preflight report, and the acknowledgement §9 asks for (SPEC §9, §12, §14).
//
// **Every finding is shown, always — all six.** A report that listed only the warnings would read
// as a clean bill of health for the checks the format could not answer, which is exactly the
// failure D11 made structural on the server: `run_checks` emits one finding per check and a check
// that cannot run says so with a reason. Hiding the `ok` and `not_checked` rows here would throw
// that away at the last step.
//
// **Warnings are not blocks** (§9). Print customers frequently know their files are unconventional
// and want them printed anyway, so the copy is informative rather than obstructive: a note, a
// number, and a tick that says "print it as it is". The only thing that refuses a file is one that
// will not open, and that never reaches this component — it comes back as `preflight.corrupt` on
// the upload request.
//
// Presentational: the tick state lives in the parent, because it is what gates the parent's button
// and what it sends at cart-add. Nothing here decides anything the server does not decide again
// (Rule 3).

// Severity → the chip's colours. Neutral-to-amber, deliberately: nothing in this report is an
// error, and a red badge beside "we will print it as it is" would say otherwise.
const CHIP_CLASS: Record<string, string> = {
  [SEVERITY_OK]: "bg-emerald-100 text-emerald-900",
  [SEVERITY_WARN]: "bg-amber-100 text-amber-900",
  [SEVERITY_NOT_CHECKED]: "bg-neutral-100 text-neutral-700",
};

export function PreflightReport({
  findings,
  acknowledged,
  onToggle,
}: {
  findings: readonly PreflightFinding[];
  acknowledged: ReadonlySet<string>;
  onToggle: (code: string, ticked: boolean) => void;
}) {
  const t = useTranslations("Upload.widget");
  // The wording the backend shipped with the checks that emit it (D13) — keyed
  // `Preflight.<check>.<severity>` and pinned in both locales by `test_message_parity`.
  const tPreflight = useTranslations("Preflight");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);

  return (
    <ul className="space-y-3">
      {findings.map((finding) => {
        const isWarning = finding.severity === SEVERITY_WARN;
        const inputId = `preflight-${finding.code.replace(/\./g, "-")}`;
        return (
          <li key={finding.code} className="space-y-2 border-b border-neutral-200 pb-3">
            <div className="flex items-start gap-2">
              <span
                className={`shrink-0 rounded px-2 py-0.5 text-xs ${
                  CHIP_CLASS[finding.severity] ?? CHIP_CLASS[SEVERITY_NOT_CHECKED]
                }`}
              >
                {t.has(`severity.${finding.severity}`)
                  ? t(`severity.${finding.severity}`)
                  : finding.severity}
              </span>
              <p className="text-sm">
                {tPreflight(
                  findingMessageKey(finding),
                  findingValues(finding, { locale, numeralSystem }),
                )}
              </p>
            </div>

            {isWarning && (
              <label className="flex items-start gap-2 ps-2 text-sm" htmlFor={inputId}>
                <input
                  id={inputId}
                  type="checkbox"
                  checked={acknowledged.has(finding.code)}
                  onChange={(event) => onToggle(finding.code, event.target.checked)}
                  className="mt-1 shrink-0"
                />
                <span>{t("acknowledgeLabel")}</span>
              </label>
            )}
          </li>
        );
      })}
    </ul>
  );
}
