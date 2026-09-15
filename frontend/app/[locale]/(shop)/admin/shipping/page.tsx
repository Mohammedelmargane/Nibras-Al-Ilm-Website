import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { AdminNav } from "../../../../../components/admin/AdminNav";
import { RequireAdmin } from "../../../../../components/admin/RequireAdmin";
import { ShippingCitiesScreen } from "../../../../../components/admin/shipping/ShippingCitiesScreen";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string };

// The delivery-city table (§10 zones × rates, §11 extension, T42): every city the shop delivers to
// and its fee, edited in the browser instead of in `scripts/seed.py`.
//
// `admin` only, and the API is the authority: `/admin/shipping/cities` refuses `production_staff`,
// because these are prices and §11 scopes that role to the order queue and files. `RequireAdmin` is
// the UX half of the same rule — the same posture as the settings screen.
export default async function AdminShippingPage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <ShippingCitiesScreen />
    </RequireAdmin>
  );
}
