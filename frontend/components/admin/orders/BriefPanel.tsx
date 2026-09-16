"use client";

import { useTranslations } from "next-intl";

import type { AdminOrderBrief } from "../../../lib/api/admin-orders";

// What the customer actually asked for, on an order that came from the guided steps (T43, shown
// to staff at T44).
//
// **Why this is a panel and not a line in the timeline.** A guided customer never drew anything —
// they answered six questions, and the server laid the answers out. The shop then finishes that
// artwork. So the design on the screen beside this is not a record of the request: it is the shop's
// current answer to it, and it changes. The request does not, which is why T43 froze it onto the
// order and why it is worth a block of its own rather than a footnote under the canvas.
//
// **Shown past the §8 gate too.** The correction editor disappears once the customer has approved,
// but the question *what did they ask for* survives into production — it is what a press operator
// checks a finished stole against.
//
// Labels come from `GuidedOrder.panelRole`, the same bag the steps showed the customer, so staff
// read each answer under the heading it was given under (Rule 4 — the roles are rows, not literals).
export function BriefPanel({ brief }: { brief: AdminOrderBrief }) {
  const t = useTranslations("AdminOrders.brief");
  const tRole = useTranslations("GuidedOrder.panelRole");

  // A role the message bag does not know degrades to the raw value rather than an empty heading;
  // a side whose panel is missing from the frozen snapshot has no role at all.
  const roleLabel = (role: string | null, index: number): string =>
    role === null ? t("sideIndex", { index: index + 1 }) : tRole.has(role) ? tRole(role) : role;

  return (
    <section className="space-y-3 rounded border border-sky-200 bg-sky-50 p-3">
      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-sky-900">{t("title")}</h3>
        <p className="max-w-prose text-xs text-sky-900">{t("intro")}</p>
      </div>

      <ul className="space-y-2">
        {brief.sides.map((side, index) => (
          <li key={`${side.panel_index}-${index}`} className="space-y-1 text-sm">
            <p className="font-medium">{roleLabel(side.role, side.panel_index)}</p>
            <p className="break-words">{side.text}</p>
            <p className="flex flex-wrap items-center gap-2 text-xs text-gray-700">
              <span>{side.font_family}</span>
              {/* The ink colour as the customer chose it, as a swatch and as its own value — a
                  swatch alone cannot be read out over the phone, and a hex alone cannot be matched
                  against a roll on the bench. */}
              <span className="inline-flex items-center gap-1">
                <span
                  aria-hidden="true"
                  className="inline-block h-3 w-3 rounded-full border border-gray-400"
                  style={{ backgroundColor: side.fill }}
                />
                <span>{side.fill}</span>
              </span>
              {side.personalise && (
                <span className="rounded-full border border-sky-600 px-2 py-0.5 text-sky-800">
                  {t("personalised")}
                </span>
              )}
            </p>
          </li>
        ))}
      </ul>

      {brief.note && (
        <div className="space-y-1">
          <p className="text-xs font-medium text-sky-900">{t("note")}</p>
          <p className="max-w-prose whitespace-pre-line break-words text-sm">{brief.note}</p>
        </div>
      )}
    </section>
  );
}
