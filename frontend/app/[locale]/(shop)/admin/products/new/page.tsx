import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { AdminNav } from "../../../../../../components/admin/AdminNav";
import { ProductForm } from "../../../../../../components/admin/ProductForm";
import { RequireAdmin } from "../../../../../../components/admin/RequireAdmin";
import { isValidLocale } from "../../../../../../i18n/routing";

type PageParams = { locale: string };

// Create a product. On save the form redirects to the edit route (where tiers + images live).
export default async function NewProductPage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <ProductForm />
    </RequireAdmin>
  );
}
