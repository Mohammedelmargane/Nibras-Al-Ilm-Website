import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { CartView } from "../../../../components/cart/CartView";
import { isValidLocale } from "../../../../i18n/routing";

type PageParams = { locale: string };

// The cart is session/cookie-scoped, so it can't be server-prefetched — CartView fetches it
// client-side (like the admin surfaces). This page just validates the locale and frames the view.
export default async function CartPage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);

  return (
    <main className="p-6">
      <CartView />
    </main>
  );
}
