import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { AdminNav } from "../../../../../../components/admin/AdminNav";
import { AdminOrderDetail } from "../../../../../../components/admin/orders/AdminOrderDetail";
import { RequireAdmin } from "../../../../../../components/admin/RequireAdmin";
import { isValidLocale } from "../../../../../../i18n/routing";

type PageParams = { locale: string; orderNumber: string };

// Admin order detail (SPEC §8, §10, §11): full breakdown + snapshots, payment verify, transitions.
export default async function AdminOrderDetailPage({ params }: { params: Promise<PageParams> }) {
  const { locale, orderNumber } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <AdminOrderDetail orderNumber={decodeURIComponent(orderNumber)} />
    </RequireAdmin>
  );
}
