"use client";

import { useLocale, useTranslations } from "next-intl";

import type { AdminPersonalization } from "../../../lib/api/admin-orders";
import { formatNumber, numeralSystemForLocale } from "../../../lib/format/numerals";
import type { Locale } from "../../../i18n/routing";

// §11's **personalisation table** on the staff order detail (phase-6 T15). One row per graduate:
// their place in the roster, the `{index}_{name}` folder their production files are filed under
// (§7 item 6), and the values the order was frozen with.
//
// **The folder column is why this is a table and not the customer's collapsed list.** A staff
// member reads it with the production ZIP open on the press-floor machine, matching a directory to
// a garment; the customer's `OrderDetail` shows the same names without it, because they have no
// archive to match. The folder is composed server-side by the same `services/production` helpers
// the renderer files by, so this can never name a graduate's directory differently from the ZIP —
// and it is shown before anything is generated, which is exactly when the shop checks the roster.
//
// **Rule 3:** every value here comes off the *frozen* snapshot. The class table stays editable
// after checkout; correcting a name there does not move this table, because it must not disagree
// with the stoles being pressed.
//
// **Rule 4:** the columns are `personalization.fields` — the master's own keys, in canvas order.
// This component names no field, so a master carrying a department or a year grows a column
// without a code change. Logical Tailwind only (Rule 5); every heading from message files (§12).
export function PersonalizationTable({
  personalization,
}: {
  personalization: AdminPersonalization;
}) {
  const t = useTranslations("AdminOrders.detail.personalization");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const count = (value: number) => formatNumber(value, { locale, numeralSystem });

  return (
    <div className="space-y-2">
      <h3 className="font-medium">
        {t("title")}
        <span className="ms-2 text-sm font-normal text-gray-600">
          {t("unitCount", { count: count(personalization.unit_count) })}
        </span>
      </h3>
      {/* Sixty rows of Arabic names against a field set that can grow: the table scrolls inside
          its own box rather than pushing the page sideways. */}
      <div className="overflow-x-auto rounded border">
        <table className="w-full min-w-max text-sm">
          <thead className="bg-gray-50 text-start">
            <tr>
              <th scope="col" className="px-3 py-2 text-start font-medium">
                {t("index")}
              </th>
              <th scope="col" className="px-3 py-2 text-start font-medium">
                {t("folder")}
              </th>
              {personalization.fields.map((field) => (
                <th key={field} scope="col" className="px-3 py-2 text-start font-medium">
                  {field}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {personalization.units.map((unit) => (
              <tr key={unit.unit_index} className="border-t">
                <td className="px-3 py-2 text-gray-500">{count(unit.unit_index)}</td>
                {/* `dir="ltr"` on the folder: it is a filesystem path component, and it is read
                    against a directory listing, so it must render the way the listing does even
                    when it carries Arabic. Latin digits for the same reason — the folder's index
                    is the one number on this page that is not a display value. */}
                <td dir="ltr" className="whitespace-nowrap px-3 py-2 font-mono text-xs">
                  {unit.folder}
                </td>
                {personalization.fields.map((field) => (
                  <td key={field} dir="auto" className="px-3 py-2">
                    {unit.field_values[field] ?? ""}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
