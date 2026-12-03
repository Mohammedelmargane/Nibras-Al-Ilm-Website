import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { AdminNav } from "../../../../../components/admin/AdminNav";
import { InventoryTable } from "../../../../../components/admin/InventoryTable";
import { RequireAdmin } from "../../../../../components/admin/RequireAdmin";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string };

// §11's inventory screen: stole stock and vinyl roll length, banded against the shop's own
// low-stock thresholds. Guarded per page like the products and orders screens — the configurator
// section hoists its guard into a layout because it has seven screens; this one is on its own.
export default async function AdminInventoryPage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <InventoryTable />
    </RequireAdmin>
  );
}
