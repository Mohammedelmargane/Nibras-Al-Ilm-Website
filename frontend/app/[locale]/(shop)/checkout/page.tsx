import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { CheckoutView } from "../../../../components/checkout/CheckoutView";
import { isValidLocale } from "../../../../i18n/routing";

type PageParams = { locale: string };

// Checkout is session/cookie-scoped (cart + guest session), so it can't be server-prefetched —
// CheckoutView fetches everything client-side (like the cart page). This page validates the locale
// and frames the view.
export default async function CheckoutPage({ params }: { params: Promise<PageParams> }) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);

  return (
    <main className="p-6">
      <CheckoutView />
    </main>
  );
}
