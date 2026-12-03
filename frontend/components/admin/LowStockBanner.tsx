"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { lowStockItems } from "../../lib/admin/inventory";
import { adminInventoryQuery } from "../../lib/api/queries";
import { Link } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";

// The §11 low-stock banner (phase-7 Q16/D25), on the surface the shop already opens daily.
//
// The WhatsApp alert fires **once**, on the moment stock falls past the threshold, which is what
// keeps a busy day from sending forty messages — but it also means the one message can be missed or
// scrolled past, and the material stays low afterwards with nothing saying so. This is the standing
// half of the answer: derived from current stock on every load, so it appears without anything
// having to fire and clears itself the moment the shop restocks. There is no banner state to
// dismiss, and nothing to forget to update.
//
// Silent while the query is loading or failing: the dashboard's own content is what the staff
// member came for, and an error box above it about a *secondary* read would be noise. A missed
// banner degrades to the message and to the stock screen itself.

export function LowStockBanner() {
  const t = useTranslations("AdminInventory");
  const locale = useLocale() as Locale;
  const { data } = useQuery(adminInventoryQuery());

  if (!data) {
    return null;
  }
  const low = lowStockItems(data);
  if (low.length === 0) {
    return null;
  }

  return (
    <aside role="status" className="border-b border-amber-300 bg-amber-50 px-6 py-3 text-amber-900">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="font-semibold">{t("bannerTitle")}</span>
        <span className="text-sm">{t("bannerBody", { count: low.length })}</span>
        <Link href="/admin/inventory" className="text-sm underline">
          {t("bannerLink")}
        </Link>
      </div>
      <ul className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
        {low.map((item) => (
          <li key={item.key} className="flex items-center gap-2">
            <span
              aria-hidden
              className="inline-block h-3 w-3 rounded-full border"
              style={{ backgroundColor: item.hex }}
            />
            {locale === "ar" ? item.name_ar : item.name_en}
          </li>
        ))}
      </ul>
    </aside>
  );
}
