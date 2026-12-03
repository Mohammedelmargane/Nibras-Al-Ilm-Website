"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { OrderDetail } from "./OrderDetail";
import { lookupOrder } from "../../lib/api/orders";
import { sessionQuery } from "../../lib/api/queries";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import type { Locale } from "../../i18n/routing";

// The guest order-tracking surface (SPEC §13.8). Proves ownership with the order number **plus**
// the phone used at checkout (never the number alone) and reads back the order + §8 status
// timeline. Needs the storefront session cookie (sessionQuery bootstraps a guest session); the
// lookup is not CSRF-guarded. The order number can be prefilled from the confirmation link, but the
// phone is always entered here — it is the credential (§13.8). All strings from message files
// (§12); logical Tailwind only (Rule 5).
export function OrderTrackView({ defaultOrderNumber = "" }: { defaultOrderNumber?: string }) {
  const t = useTranslations("Orders");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("Orders.errors");

  const session = useQuery(sessionQuery());

  const [orderNumber, setOrderNumber] = useState(defaultOrderNumber);
  const [phone, setPhone] = useState("");

  const mutation = useMutation({
    mutationFn: () => lookupOrder(orderNumber.trim(), phone.trim(), locale),
  });

  if (mutation.isSuccess) {
    return (
      <div className="space-y-6">
        <OrderDetail order={mutation.data} />
        <button
          type="button"
          onClick={() => mutation.reset()}
          className="rounded border px-4 py-2"
        >
          {t("track.another")}
        </button>
      </div>
    );
  }

  const notReady = !session.isSuccess || mutation.isPending;
  const canSubmit = orderNumber.trim() !== "" && phone.trim() !== "" && !notReady;

  return (
    <section className="space-y-6">
      <div className="space-y-2">
        <h1 className="text-2xl font-bold">{t("track.title")}</h1>
        <p className="text-gray-600">{t("track.intro")}</p>
      </div>

      <form
        className="max-w-md space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (canSubmit) {
            mutation.mutate();
          }
        }}
      >
        <label className="block space-y-1">
          <span className="text-sm font-medium">{t("track.orderNumber")}</span>
          <input
            type="text"
            value={orderNumber}
            onChange={(event) => setOrderNumber(event.target.value)}
            disabled={notReady}
            className="block w-full rounded border px-3 py-2"
          />
        </label>

        <label className="block space-y-1">
          <span className="text-sm font-medium">{t("track.phone")}</span>
          <input
            type="tel"
            value={phone}
            onChange={(event) => setPhone(event.target.value)}
            disabled={notReady}
            className="block w-full rounded border px-3 py-2"
          />
        </label>

        {(mutation.isError || session.isError) && (
          <p className="text-red-600" role="alert">
            {errorMessage(mutation.error ?? session.error)}
          </p>
        )}

        <button
          type="submit"
          disabled={!canSubmit}
          className="rounded bg-black px-6 py-3 text-white disabled:opacity-40"
        >
          {t("track.submit")}
        </button>
      </form>
    </section>
  );
}
