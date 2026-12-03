"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import {
  ORDER_STATUSES,
  PAYMENT_METHOD_FILTERS,
  PRINT_METHOD_FILTERS,
  type AdminOrderFilters,
} from "../../../lib/api/admin-orders";
import { adminOrdersQuery } from "../../../lib/api/queries";
import {
  formatDateTime,
  formatMoney,
  numeralSystemForLocale,
} from "../../../lib/format/numerals";
import { Link } from "../../../i18n/navigation";
import type { Locale } from "../../../i18n/routing";

// The admin order queue (SPEC §11): every order, filterable by status, payment method **and print
// method** (so the vinyl operator sees only vinyl jobs — phase-5 Q16), with the per-status counts
// across the method-filtered set. Money is a frozen server integer only divided for display
// (Rule 2); status/method labels come from message files (Rule 4). All strings from message files
// (§12); logical Tailwind only (Rule 5).
export function AdminOrderQueue() {
  const t = useTranslations("AdminOrders");
  const tStatus = useTranslations("Orders.status");
  // The print-method labels the configurator already ships — one name for sublimation and vinyl
  // across the whole product, rather than a second admin-only translation to drift from it.
  const tPrintMethod = useTranslations("Configurator.method");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minor: number) => formatMoney(minor, { locale, numeralSystem });
  const dateTime = (iso: string) => formatDateTime(iso, { locale, numeralSystem });

  const [filters, setFilters] = useState<AdminOrderFilters>({});
  const { data, isPending, isError } = useQuery(adminOrdersQuery(filters));

  // Labels from the shared Orders bag; a dormant/unknown status degrades to the raw value.
  const statusLabel = (value: string): string =>
    tStatus.has(value) ? tStatus(value) : value;
  const methodLabel = (value: string): string =>
    t.has(`paymentMethod.${value}`) ? t(`paymentMethod.${value}`) : value;
  const printMethodLabel = (value: string): string =>
    tPrintMethod.has(value) ? tPrintMethod(value) : value;
  // The statuses where material has been or is being committed. `ready_for_pickup` and `shipped`
  // count: the stole exists by then, so an unpaid order at either is money outstanding on goods
  // already made.
  const COMMITTED = ["in_production", "quality_check", "ready_for_pickup", "shipped"];
  const unpaidInProduction = (order: { status: string; payment_status: string }) =>
    COMMITTED.includes(order.status) && order.payment_status !== "paid";

  // A standard catalogue order has nothing to print, which is a fact worth showing rather than a
  // blank cell.
  const printMethodsLabel = (values: string[]): string =>
    values.length === 0 ? t("printMethod.none") : values.map(printMethodLabel).join(" + ");

  return (
    <main className="p-6">
      <h1 className="mb-4 text-2xl font-bold">{t("queueTitle")}</h1>

      <div className="mb-6 flex flex-wrap gap-4">
        <label className="space-y-1">
          <span className="block text-sm font-medium">{t("filters.status")}</span>
          <select
            value={filters.status ?? ""}
            onChange={(event) =>
              setFilters((prev) => ({ ...prev, status: event.target.value || undefined }))
            }
            className="rounded border px-3 py-2"
          >
            <option value="">{t("filters.all")}</option>
            {ORDER_STATUSES.map((value) => (
              <option key={value} value={value}>
                {statusLabel(value)}
              </option>
            ))}
          </select>
        </label>

        <label className="space-y-1">
          <span className="block text-sm font-medium">{t("filters.paymentMethod")}</span>
          <select
            value={filters.paymentMethod ?? ""}
            onChange={(event) =>
              setFilters((prev) => ({ ...prev, paymentMethod: event.target.value || undefined }))
            }
            className="rounded border px-3 py-2"
          >
            <option value="">{t("filters.all")}</option>
            {PAYMENT_METHOD_FILTERS.map((value) => (
              <option key={value} value={value}>
                {methodLabel(value)}
              </option>
            ))}
          </select>
        </label>

        {/* §11: "filterable by method (so the vinyl operator sees only vinyl jobs)". This is the
            **print** method frozen on the order's configured lines — what the shop must make it
            with — not how the customer paid. */}
        <label className="space-y-1">
          <span className="block text-sm font-medium">{t("filters.printMethod")}</span>
          <select
            value={filters.printMethod ?? ""}
            onChange={(event) =>
              setFilters((prev) => ({ ...prev, printMethod: event.target.value || undefined }))
            }
            className="rounded border px-3 py-2"
          >
            <option value="">{t("filters.all")}</option>
            {PRINT_METHOD_FILTERS.map((value) => (
              <option key={value} value={value}>
                {printMethodLabel(value)}
              </option>
            ))}
          </select>
        </label>

        {/* §11's "production-day view". The day a job went **onto the bench** — its `in_production`
            transition — in the shop's own timezone, not the day the order was taken: the two
            diverge the moment anything takes more than an afternoon, and it is the press schedule
            this screen serves. Composes with the print method beside it, which is the pairing §11
            names in one sentence: today's vinyl jobs. */}
        <label className="space-y-1">
          <span className="block text-sm font-medium">{t("filters.productionDay")}</span>
          <div className="flex items-center gap-2">
            <input
              type="date"
              value={filters.productionDay ?? ""}
              onChange={(event) =>
                setFilters((prev) => ({
                  ...prev,
                  productionDay: event.target.value || undefined,
                }))
              }
              className="rounded border px-3 py-2"
            />
            {filters.productionDay && (
              <button
                type="button"
                onClick={() =>
                  setFilters((prev) => ({ ...prev, productionDay: undefined }))
                }
                className="rounded border px-3 py-2 text-sm"
              >
                {t("filters.clearDay")}
              </button>
            )}
          </div>
          <span className="block text-xs text-gray-600">{t("filters.productionDayHint")}</span>
        </label>

        {/* The designer's worklist (T44): the orders waiting on the shop to finish artwork it
            generated from a customer's guided answers. §11 gives the vinyl operator a filter for
            the same reason — a queue everyone shares is a queue nobody owns. */}
        <label className="space-y-1">
          <span className="block text-sm font-medium">{t("filters.needsDesign")}</span>
          <span className="flex items-center gap-2 py-2">
            <input
              type="checkbox"
              checked={filters.needsDesign === true}
              onChange={(event) =>
                setFilters((prev) => ({
                  ...prev,
                  needsDesign: event.target.checked ? true : undefined,
                }))
              }
              className="h-4 w-4"
            />
            <span className="text-sm">{t("filters.needsDesignOnly")}</span>
          </span>
          <span className="block text-xs text-gray-600">{t("filters.needsDesignHint")}</span>
        </label>
      </div>

      {isPending ? (
        <p>{t("loading")}</p>
      ) : isError ? (
        <p className="text-red-600">{t("errors.generic")}</p>
      ) : (
        <>
          {Object.keys(data.counts_by_status).length > 0 && (
            <div className="mb-6 flex flex-wrap gap-2 text-sm">
              {Object.entries(data.counts_by_status).map(([status, count]) => (
                <span key={status} className="rounded bg-gray-100 px-2 py-1">
                  {statusLabel(status)}: {count}
                </span>
              ))}
            </div>
          )}

          {data.orders.length === 0 ? (
            <p>{t("noOrders")}</p>
          ) : (
            <table className="w-full text-start">
              <thead>
                <tr className="border-b">
                  <th className="py-2 text-start">{t("columns.orderNumber")}</th>
                  <th className="py-2 text-start">{t("columns.customer")}</th>
                  <th className="py-2 text-start">{t("columns.status")}</th>
                  <th className="py-2 text-start">{t("columns.method")}</th>
                  <th className="py-2 text-start">{t("columns.printMethod")}</th>
                  <th className="py-2 text-start">{t("columns.total")}</th>
                  <th className="py-2 text-start">{t("columns.createdAt")}</th>
                </tr>
              </thead>
              <tbody>
                {data.orders.map((order) => (
                  <tr key={order.order_number} className="border-b">
                    <td className="py-2">
                      <Link
                        href={`/admin/orders/${order.order_number}`}
                        className="underline"
                      >
                        {order.order_number}
                      </Link>
                      {/* §4 rush: the customer was told this moves their order up the queue, and
                          this is the queue. */}
                      {order.is_rush && (
                        <span className="ms-2 whitespace-nowrap rounded-full border border-red-600 px-2 py-0.5 text-xs font-semibold text-red-700">
                          {t("rushFlag")}
                        </span>
                      )}
                      {/* T44: this one's artwork was generated from the customer's answers and
                          nobody has drawn it yet. Without it a guided order reads in this queue
                          exactly like one whose customer designed their own. */}
                      {order.needs_design && (
                        <span className="ms-2 whitespace-nowrap rounded-full border border-sky-600 px-2 py-0.5 text-xs font-semibold text-sky-700">
                          {t("needsDesignFlag")}
                        </span>
                      )}
                    </td>
                    <td className="py-2">{order.customer_name}</td>
                    <td className="py-2">
                      {statusLabel(order.status)}
                      {/* Your exposure, at a glance: a cash order is allowed into production
                          before the money arrives (T33), so material can be committed against an
                          order nobody has paid for. Shown only while that is actually true. */}
                      {unpaidInProduction(order) && (
                        <span className="ms-2 whitespace-nowrap rounded-full border border-amber-600 px-2 py-0.5 text-xs text-amber-700">
                          {t("unpaidFlag")}
                        </span>
                      )}
                    </td>
                    <td className="py-2">{methodLabel(order.payment_method)}</td>
                    <td className="py-2">{printMethodsLabel(order.print_methods)}</td>
                    <td className="py-2">{money(order.grand_total)}</td>
                    <td className="py-2">{dateTime(order.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </main>
  );
}
