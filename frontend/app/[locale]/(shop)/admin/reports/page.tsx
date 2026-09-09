import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { AdminNav } from "../../../../../components/admin/AdminNav";
import { ReportsDashboard } from "../../../../../components/admin/reports/ReportsDashboard";
import { RequireAdmin } from "../../../../../components/admin/RequireAdmin";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string };

// §11's reporting screen: revenue by period, top products, method mix, average order value and
// abandoned configurator sessions, over one window. Guarded per page like the stock and orders
// screens — the configurator section hoists its guard into a layout because it has seven screens;
// this one is on its own.
//
// `admin` only, and the API is the authority: `GET /admin/reports` refuses `production_staff`,
// because §11 scopes that role to "order queue and files only" and revenue is not a shop-floor
// concern. `RequireAdmin` is the UX half of the same rule.
export default async function AdminReportsPage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <ReportsDashboard />
    </RequireAdmin>
  );
}
