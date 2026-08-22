import { getTranslations } from "next-intl/server";

import { LanguageSwitch } from "./LanguageSwitch";
import { Link } from "../i18n/navigation";

// Minimal storefront chrome on every page: the site name links home, plus the language
// switch. Logical properties only (Hard Rule 5) so it mirrors under `dir`.
export async function SiteHeader() {
  const t = await getTranslations("Common");

  return (
    <header className="flex items-center justify-between border-b px-6 py-4">
      <Link href="/" className="text-xl font-bold">
        {t("siteName")}
      </Link>
      <div className="flex items-center gap-4">
        <Link href="/configure">{t("designStole")}</Link>
        <Link href="/orders/track">{t("trackOrder")}</Link>
        <Link href="/cart">{t("cart")}</Link>
        <LanguageSwitch />
      </div>
    </header>
  );
}
