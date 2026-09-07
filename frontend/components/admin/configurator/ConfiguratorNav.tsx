"use client";

import { useTranslations } from "next-intl";

import { Link } from "../../../i18n/navigation";

// Sub-nav for the §11 configurator-inventory section. **It lists only screens that exist**: the
// remaining ones (clip art, templates) each add their own entry when they land, rather than this
// shipping links to a 404. Logical properties only (Rule 5), so the row mirrors under `dir`.
//
// The three stole entries are ordered the way the shop builds a stole, not alphabetically: a cut
// and a fabric are described first, and the pair that makes them purchasable last — which is also
// the order in which forgetting a step leaves nothing on the storefront.
export function ConfiguratorNav() {
  const t = useTranslations("AdminConfigurator");

  return (
    <nav
      aria-label={t("title")}
      className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-6 py-3"
    >
      <span className="text-sm font-medium">{t("title")}</span>
      <Link href="/admin/configurator/stole-styles" className="text-sm underline">
        {t("stoleStylesNav")}
      </Link>
      <Link href="/admin/configurator/stole-colours" className="text-sm underline">
        {t("stoleColoursNav")}
      </Link>
      <Link href="/admin/configurator/stoles" className="text-sm underline">
        {t("stolesNav")}
      </Link>
      <Link href="/admin/configurator/vinyl" className="text-sm underline">
        {t("vinylNav")}
      </Link>
      <Link href="/admin/configurator/fonts" className="text-sm underline">
        {t("fontsNav")}
      </Link>
    </nav>
  );
}
