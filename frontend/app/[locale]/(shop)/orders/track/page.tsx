import { setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";

import { OrderTrackView } from "../../../../../components/orders/OrderTrackView";
import { isValidLocale } from "../../../../../i18n/routing";

type PageParams = { locale: string };
type PageSearch = { order?: string };

// Guest order tracking is credential/session-scoped (§13.8 — order# + phone), so it can't be
// server-prefetched; OrderTrackView fetches client-side (like the cart/checkout pages). The
// confirmation links here with `?order=` so the number is prefilled — the phone is always entered
// on the page (it is the credential, §13.8). This page validates the locale and frames the view.
export default async function OrderTrackPage({
  params,
  searchParams,
}: {
  params: Promise<PageParams>;
  searchParams: Promise<PageSearch>;
}) {
  const { locale } = await params;
  if (!isValidLocale(locale)) {
    notFound();
  }
  setRequestLocale(locale);

  const { order } = await searchParams;

  return (
    <main className="p-6">
      <OrderTrackView defaultOrderNumber={order ?? ""} />
    </main>
  );
}
