"use client";

import { useTranslations } from "next-intl";

import { Link } from "../../../i18n/navigation";

// Sub-nav for the §11 configurator-inventory section. **It lists only screens that exist**: the
// remaining four (stoles/styles/colours, fonts, clip art, templates) each add their own entry when
// they land, rather than this shipping four links to a 404. Logical properties only (Rule 5), so
// the row mirrors under `dir`.
export function ConfiguratorNav() {
  const t = useTranslations("AdminConfigurator");

  return (
    <nav
      aria-label={t("title")}
      className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-6 py-3"
    >
      <span className="text-sm font-medium">{t("title")}</span>
      <Link href="/admin/configurator/vinyl" className="text-sm underline">
        {t("vinylNav")}
      </Link>
    </nav>
  );
}
