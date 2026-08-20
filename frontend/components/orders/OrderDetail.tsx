"use client";

import { useLocale, useTranslations } from "next-intl";

import type { OrderDetail as OrderDetailData } from "../../lib/api/orders";
import {
  formatDateTime,
  formatMoney,
  numeralSystemForLocale,
} from "../../lib/format/numerals";
import type { Locale } from "../../i18n/routing";

// The tracked order (SPEC §8, §11, §13.8). Renders the frozen totals, itemised lines and the
// OrderEvent status timeline — every money value is a server-computed integer only divided for
// presentation (Rule 2), status/payment labels come from message files (Rule 4). The `actor` on
// each event is deliberately not shown (it may be an admin uuid — §13.7). All strings from message
// files (§12); logical Tailwind only (Rule 5).
export function OrderDetail({ order }: { order: OrderDetailData }) {
  const t = useTranslations("Orders");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minor: number) => formatMoney(minor, { locale, numeralSystem });
  const dateTime = (iso: string) => formatDateTime(iso, { locale, numeralSystem });

  // Enum values carry no dots, so they map straight to `status.<value>` / `paymentStatus.<value>`.
  // Guarded so a dormant Phase-3/4 status (or any unknown value) degrades to the raw value, never a
  // missing-key throw.
  const statusLabel = (value: string): string =>
    t.has(`status.${value}`) ? t(`status.${value}`) : value;
  const paymentStatusLabel = (value: string): string =>
    t.has(`paymentStatus.${value}`) ? t(`paymentStatus.${value}`) : value;

  const totals: [string, number][] = [
    ["subtotal", order.subtotal],
    ["discount", -order.discount],
    ["tax", order.tax],
    ["shipping", order.shipping_total],
  ];

  return (
    <section className="space-y-6">
      <div className="space-y-2">
        <h1 className="text-2xl font-bold">{order.order_number}</h1>
        <div className="flex flex-wrap gap-2 text-sm">
          <span className="rounded bg-gray-100 px-2 py-1">
            {t("detail.status")}: {statusLabel(order.status)}
          </span>
          <span className="rounded bg-gray-100 px-2 py-1">
            {t("detail.paymentStatus")}: {paymentStatusLabel(order.payment_status)}
          </span>
        </div>
        <p className="text-sm text-gray-600">{dateTime(order.created_at)}</p>
      </div>

      {(order.shipping_method || order.waybill_number) && (
        <dl className="space-y-1 text-sm">
          {order.shipping_method && (
            <div className="flex justify-between gap-4">
              <dt className="text-gray-600">{t("detail.shippingMethod")}</dt>
              <dd>{order.shipping_method}</dd>
            </div>
          )}
          {order.waybill_number && (
            <div className="flex justify-between gap-4">
              <dt className="text-gray-600">{t("detail.waybill")}</dt>
              <dd>{order.waybill_number}</dd>
            </div>
          )}
        </dl>
      )}

      <div className="space-y-3">
        <h2 className="text-lg font-semibold">{t("detail.items")}</h2>
        <ul className="space-y-2">
          {order.items.map((item, index) => (
            <li key={index} className="flex justify-between gap-4 border-b pb-2">
              <span>
                {item.product_name}
                <span className="text-gray-600"> × {item.quantity}</span>
              </span>
              <span className="font-medium">{money(item.line_total)}</span>
            </li>
          ))}
        </ul>
      </div>

      <dl className="space-y-1">
        {totals.map(([key, value]) => (
          <div key={key} className="flex justify-between gap-4 text-sm">
            <dt className="text-gray-600">{t(`detail.${key}`)}</dt>
            <dd>{money(value)}</dd>
          </div>
        ))}
        <div className="flex justify-between gap-4 border-t pt-2 font-semibold">
          <dt>{t("detail.total")}</dt>
          <dd>{money(order.grand_total)}</dd>
        </div>
      </dl>

      <div className="space-y-3">
        <h2 className="text-lg font-semibold">{t("detail.timeline")}</h2>
        <ol className="space-y-3">
          {order.events.map((event, index) => (
            <li key={index} className="border-s-2 ps-4">
              <p className="font-medium">{statusLabel(event.to_status)}</p>
              <p className="text-sm text-gray-600">{dateTime(event.created_at)}</p>
              {event.note && <p className="text-sm">{event.note}</p>}
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
