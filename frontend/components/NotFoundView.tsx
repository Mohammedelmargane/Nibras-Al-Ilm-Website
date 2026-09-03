import { getTranslations } from "next-intl/server";

import { Link } from "../i18n/navigation";

// The localized 404 body, shared by the two `not-found.tsx` files the route groups need.
//
// There are two because a not-found renders inside the layouts **above** the segment that owns it,
// and the shop's chrome now lives in `app/[locale]/(shop)/layout.tsx`: a 404 raised inside the shop
// keeps the header, and one raised on a bare route (the §7 class link) has none to keep. The page
// itself is the same page either way, so it is written once here rather than twice there.
export async function NotFoundView() {
  const t = await getTranslations("NotFound");

  return (
    <main className="p-6">
      <h1 className="mb-2 text-2xl font-bold">{t("title")}</h1>
      <p className="mb-6">{t("message")}</p>
      <Link href="/" className="underline">
        {t("backHome")}
      </Link>
    </main>
  );
}
