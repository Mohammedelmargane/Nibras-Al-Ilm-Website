"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { AddressForm, emptyCheckoutForm, type CheckoutForm } from "./AddressForm";
import { CheckoutSuccess } from "./CheckoutSuccess";
import { OrderSummary } from "./OrderSummary";
import { PaymentMethods } from "./PaymentMethods";
import { PriceChangedNotice } from "./PriceChangedNotice";
import { ShippingOptions } from "./ShippingOptions";
import { ApiError } from "../../lib/api/client";
import {
  placeOrder,
  PriceChangedError,
  type CheckoutRequest,
  type CheckoutResponse,
} from "../../lib/api/checkout";
import { getShippingOptions, type ShippingOptions as ShippingOptionsData } from "../../lib/api/shipping";
import { type PaymentMethod } from "../../lib/api/payments";
import { cartQuery, sessionQuery } from "../../lib/api/queries";
import { orderTotal } from "../../lib/checkout/total";
import { formatMoney, numeralSystemForLocale } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { Link } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";

// The checkout page body. Ensures a storefront session, guards the cart, collects the address, then
// (from T5) resolves shipping options, offers the §10 payment methods, and places the order via T8.
// Money shown is server-computed (Rule 2): the displayed total is a hint the server re-verifies; on
// a §4 409 we show the server's fresh breakdown and require re-confirm. Strings from message files
// (§12); logical Tailwind only (Rule 5).
export function CheckoutView() {
  const locale = useLocale() as Locale;
  const t = useTranslations("Checkout");
  const tCommon = useTranslations("Common");
  const errorMessage = useApiErrorMessage("Checkout.errors");

  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minorUnits: number) => formatMoney(minorUnits, { locale, numeralSystem });

  const session = useQuery(sessionQuery());
  const csrfToken = session.data?.csrf_token ?? null;
  const cart = useQuery({ ...cartQuery(locale), enabled: session.isSuccess });

  const [form, setForm] = useState<CheckoutForm>(emptyCheckoutForm);
  const [shipping, setShipping] = useState<ShippingOptionsData | null>(null);
  const [selectedRateId, setSelectedRateId] = useState<number | null>(null);
  const [method, setMethod] = useState<PaymentMethod>("bank_transfer");
  const [success, setSuccess] = useState<CheckoutResponse | null>(null);

  // Changing the delivery city/region invalidates any resolved options (they belong to a zone).
  const onFormChange = (next: CheckoutForm) => {
    if (next.city !== form.city || next.region !== form.region) {
      setShipping(null);
      setSelectedRateId(null);
    }
    setForm(next);
  };

  const shippingMutation = useMutation({
    mutationFn: () => getShippingOptions(form.city, form.region, csrfToken ?? "", locale),
    onSuccess: (data) => {
      setShipping(data);
      setSelectedRateId(data.options[0]?.rate_id ?? null);
    },
  });

  const buildRequest = (expectedGrandTotal: number): CheckoutRequest => ({
    customer_name: form.customer_name,
    customer_email: form.customer_email || undefined,
    customer_phone: form.customer_phone,
    language: locale,
    shipping_address: {
      recipient_name: form.recipient_name,
      phone: form.recipient_phone,
      line1: form.line1,
      line2: form.line2 || undefined,
      city: form.city,
      region: form.region,
      notes: form.notes || undefined,
    },
    shipping_rate_id: selectedRateId ?? 0,
    payment_method: method,
    expected_grand_total: expectedGrandTotal,
  });

  const placeMutation = useMutation({
    mutationFn: (expectedGrandTotal: number) => placeOrder(buildRequest(expectedGrandTotal), csrfToken ?? ""),
    onSuccess: setSuccess,
  });

  if (session.isError || cart.isError) {
    return (
      <p className="text-red-600" role="alert">
        {errorMessage(session.error ?? cart.error)}
      </p>
    );
  }

  if (!cart.data) {
    return <p>{tCommon("loading")}</p>;
  }

  if (success) {
    return <CheckoutSuccess response={success} phone={form.customer_phone} money={money} />;
  }

  if (cart.data.items.length === 0) {
    return (
      <section className="space-y-4">
        <h1 className="text-2xl font-bold">{t("title")}</h1>
        <p>{t("emptyCart")}</p>
        <Link href="/cart" className="inline-block rounded border px-4 py-2">
          {t("backToCart")}
        </Link>
      </section>
    );
  }

  const selectedOption = shipping?.options.find((o) => o.rate_id === selectedRateId) ?? null;
  const shippingCost = selectedOption?.cost ?? null;
  // The §4 "what the client displayed" figure, sent as `expected_grand_total`. One addition
  // mirroring the server's own (`lib/checkout/total`), never a second copy of §4's formula.
  const hintTotal = orderTotal(cart.data, shippingCost);

  // A §4 price change is carried on the place mutation's error; other errors localize normally.
  const priceChanged = placeMutation.error instanceof PriceChangedError ? placeMutation.error : null;
  const placeError = placeMutation.error instanceof ApiError ? placeMutation.error : null;

  const busy = shippingMutation.isPending || placeMutation.isPending;
  const notReady = csrfToken === null || busy;
  const canGetShipping = form.city.trim() !== "" && form.region.trim() !== "";
  const canPlace = shipping !== null && selectedRateId !== null && !notReady;

  return (
    <section className="space-y-8">
      <h1 className="text-2xl font-bold">{t("title")}</h1>

      <AddressForm value={form} onChange={onFormChange} disabled={notReady} />

      <div className="space-y-4">
        <h2 className="text-lg font-semibold">{t("sections.shippingMethod")}</h2>
        {shipping === null ? (
          <button
            type="button"
            onClick={() => shippingMutation.mutate()}
            disabled={notReady || !canGetShipping}
            className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
          >
            {t("getShippingOptions")}
          </button>
        ) : (
          <ShippingOptions
            options={shipping.options}
            selectedRateId={selectedRateId}
            onSelect={setSelectedRateId}
            money={money}
            disabled={notReady}
          />
        )}
        {shippingMutation.error && (
          <p className="text-red-600" role="alert">
            {errorMessage(shippingMutation.error)}
          </p>
        )}
      </div>

      {shipping !== null && (
        <>
          <div className="space-y-4">
            <h2 className="text-lg font-semibold">{t("sections.paymentMethod")}</h2>
            <PaymentMethods
              selected={method}
              onSelect={setMethod}
              cod={shipping.cod}
              money={money}
              disabled={notReady}
            />
          </div>

          <div className="space-y-4">
            <h2 className="text-lg font-semibold">{t("sections.summary")}</h2>
            <OrderSummary cart={cart.data} shippingCost={shippingCost} money={money} />
          </div>

          {priceChanged && (
            <PriceChangedNotice
              breakdown={priceChanged.breakdown}
              grandTotal={priceChanged.grandTotal}
              money={money}
              onConfirm={() => placeMutation.mutate(priceChanged.grandTotal)}
              disabled={notReady}
            />
          )}

          {placeError && (
            <p className="text-red-600" role="alert">
              {errorMessage(placeError)}
            </p>
          )}

          <button
            type="button"
            onClick={() => placeMutation.mutate(hintTotal)}
            disabled={!canPlace}
            className="rounded bg-black px-6 py-3 text-white disabled:opacity-40"
          >
            {t("placeOrder")}
          </button>
        </>
      )}
    </section>
  );
}
