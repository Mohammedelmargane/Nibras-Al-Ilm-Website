import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { AdminNav } from "../../../../components/admin/AdminNav";
import { LowStockBanner } from "../../../../components/admin/LowStockBanner";
import { ProductTable } from "../../../../components/admin/ProductTable";
import { RequireAdmin } from "../../../../components/admin/RequireAdmin";
import { isValidLocale } from "../../../../i18n/routing";

type PageParams = { locale: string };

// Admin home: the product list, role-guarded on the client (the API is guarded server-side too).
// The §11 low-stock banner sits above it (Q16/D25) because this is the surface staff open daily —
// the WhatsApp alert fires once, on the crossing, and this is what still says so tomorrow.
export default async function AdminHomePage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <LowStockBanner />
      <ProductTable />
    </RequireAdmin>
  );
}
