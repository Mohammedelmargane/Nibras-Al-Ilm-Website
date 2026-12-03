import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { AdminNav } from "../../../../../../components/admin/AdminNav";
import { ProductForm } from "../../../../../../components/admin/ProductForm";
import { RequireAdmin } from "../../../../../../components/admin/RequireAdmin";
import { isValidLocale } from "../../../../../../i18n/routing";

type PageParams = { locale: string; id: string };

// Edit a product: fields, variants, price-tier ladder and image manager, all sourced from the
// live row.
export default async function EditProductPage({ params }: { params: Promise<PageParams> }) {
  const { locale, id } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  const productId = Number(id);
  if (!Number.isInteger(productId)) {
    notFound();
  }
  setRequestLocale(locale);
  return (
    <RequireAdmin>
      <AdminNav />
      <ProductForm id={productId} />
    </RequireAdmin>
  );
}
