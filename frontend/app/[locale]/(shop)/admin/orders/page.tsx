import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { AdminNav } from "../../../../../components/admin/AdminNav";
import { AdminOrderQueue } from "../../../../../components/admin/orders/AdminOrderQueue";
import { RequireAdmin } from "../../../../../components/admin/RequireAdmin";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string };

// Admin order queue (SPEC §11) — role-guarded on the client (the API is guarded server-side too).
export default async function AdminOrdersPage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <AdminOrderQueue />
    </RequireAdmin>
  );
}
