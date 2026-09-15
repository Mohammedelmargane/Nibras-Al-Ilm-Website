"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import {
  ContactForm,
  DeliveryAddressForm,
  OTHER_CITY,
  emptyCheckoutForm,
  type CheckoutForm,
} from "./AddressForm";
import { CheckoutSuccess } from "./CheckoutSuccess";
import { FulfilmentChoice } from "./FulfilmentChoice";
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
import {
  getShippingOptions,
  type ShippingOptionsRequest,
  type ShippingOptions as ShippingOptionsData,
} from "../../lib/api/shipping";
import { PAYMENT_METHODS, type PaymentMethod } from "../../lib/api/payments";
import { cartQuery, deliveryCitiesQuery, sessionQuery } from "../../lib/api/queries";
import { paymentMethodsFor, type Fulfilment } from "../../lib/checkout/fulfilment";
import { isValidPhone } from "../../lib/checkout/phone";
import { orderTotal } from "../../lib/checkout/total";
import { formatMoney, numeralSystemForLocale } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { Link } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";

// The checkout page body. Ensures a storefront session, guards the cart and collects the contact
// details, then asks how the order leaves the shop (§10). A **delivery** asks for the city from the
// shop's delivery list — each city with its fee (T42) — and prices that city's delivery rate the
// moment it is chosen; "any other city" asks for the name first. An **in-store pickup** asks for no
// address at all and lists the pickup rate straight away. The payment methods offered follow the
// same choice — cash at the door for a delivery, at the counter for a pickup — and the order is
// placed via T8. Money shown is server-computed (Rule 2): the displayed total is a hint the server
// re-verifies; on a §4 409 we show the server's fresh breakdown and require re-confirm. Strings from
// message files (§12); logical Tailwind only (Rule 5).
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
  const [fulfilment, setFulfilment] = useState<Fulfilment | null>(null);
  // A listed city's name, `OTHER_CITY`, or nothing chosen yet.
  const [cityChoice, setCityChoice] = useState<string | null>(null);
  const [shipping, setShipping] = useState<ShippingOptionsData | null>(null);
  const [selectedRateId, setSelectedRateId] = useState<number | null>(null);
  const [method, setMethod] = useState<PaymentMethod>("bank_transfer");
  const [success, setSuccess] = useState<CheckoutResponse | null>(null);

  const cities = useQuery({
    ...deliveryCitiesQuery(locale),
    enabled: session.isSuccess && fulfilment === "delivery",
  });

  const clearShipping = () => {
    setShipping(null);
    setSelectedRateId(null);
  };

  // A city typed under "any other city" invalidates the options resolved for the previous name.
  // Pickup options belong to no city, so an address edit leaves them alone.
  const onFormChange = (next: CheckoutForm) => {
    if (fulfilment === "delivery" && next.city !== form.city) {
      clearShipping();
    }
    setForm(next);
  };

  const shippingMutation = useMutation({
    mutationFn: (request: ShippingOptionsRequest) =>
      getShippingOptions(request, csrfToken ?? "", locale),
    onSuccess: (data) => {
      setShipping(data);
      setSelectedRateId(data.options[0]?.rate_id ?? null);
    },
  });

  // A listed city is priced as soon as it is chosen; "any other city" waits for its name.
  const chooseCity = (choice: string) => {
    setCityChoice(choice);
    clearShipping();
    shippingMutation.reset();
    if (choice === OTHER_CITY) {
      setForm({ ...form, city: "" });
      return;
    }
    setForm({ ...form, city: choice });
    shippingMutation.mutate({ fulfilment: "delivery", city: choice });
  };

  const buildRequest = (expectedGrandTotal: number): CheckoutRequest => ({
    customer_name: form.customer_name,
    customer_email: form.customer_email || undefined,
    customer_phone: form.customer_phone,
    customer_phone_alt: form.customer_phone_alt || undefined,
    language: locale,
    // Only a delivery sends an address. A pickup freezes none (§3), so nothing typed into a
    // delivery form the customer then abandoned travels with the order.
    shipping_address:
      fulfilment === "delivery"
        ? {
            recipient_name: form.recipient_name,
            phone: form.recipient_phone,
            line1: form.line1,
            line2: form.line2 || undefined,
            city: form.city,
            notes: form.notes || undefined,
          }
        : undefined,
    shipping_rate_id: selectedRateId ?? 0,
    payment_method: method,
    expected_grand_total: expectedGrandTotal,
  });

  const placeMutation = useMutation({
    mutationFn: (expectedGrandTotal: number) => placeOrder(buildRequest(expectedGrandTotal), csrfToken ?? ""),
    onSuccess: setSuccess,
  });

  // Delivery and pickup have different rates and different cash methods, so switching clears the
  // options and any error about them, and moves the payment method off a cash method that no longer
  // applies. Pickup needs no address, so its options are fetched at once; returning to a delivery
  // re-prices the city already chosen.
  const chooseFulfilment = (next: Fulfilment) => {
    if (next === fulfilment) return;
    setFulfilment(next);
    clearShipping();
    shippingMutation.reset();
    placeMutation.reset();
    if (!paymentMethodsFor(next, PAYMENT_METHODS).includes(method)) {
      setMethod("bank_transfer");
    }
    if (next === "pickup") {
      shippingMutation.mutate({ fulfilment: "pickup" });
    } else if (cityChoice !== null && cityChoice !== OTHER_CITY) {
      shippingMutation.mutate({ fulfilment: "delivery", city: cityChoice });
    }
  };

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
  // The server refuses a malformed phone with a validation error nobody could act on, so the button
  // waits until every number it will check is one it accepts (`lib/checkout/phone`).
  const phonesValid =
    isValidPhone(form.customer_phone) &&
    (form.customer_phone_alt === "" || isValidPhone(form.customer_phone_alt)) &&
    (fulfilment !== "delivery" || isValidPhone(form.recipient_phone));
  const canPlace = shipping !== null && selectedRateId !== null && phonesValid && !notReady;

  const shippingError = shippingMutation.error && (
    <p className="text-red-600" role="alert">
      {errorMessage(shippingMutation.error)}
    </p>
  );

  return (
    <section className="space-y-8">
      <h1 className="text-2xl font-bold">{t("title")}</h1>

      <ContactForm value={form} onChange={onFormChange} disabled={notReady} />

      <FulfilmentChoice selected={fulfilment} onSelect={chooseFulfilment} disabled={notReady} />

      {fulfilment === "delivery" && (
        <>
          <DeliveryAddressForm
            value={form}
            onChange={onFormChange}
            disabled={notReady}
            cities={cities.data}
            cityChoice={cityChoice}
            onCityChoice={chooseCity}
            money={money}
          />
          {cities.error && (
            <p className="text-red-600" role="alert">
              {errorMessage(cities.error)}
            </p>
          )}

          <div className="space-y-4">
            <h2 className="text-lg font-semibold">{t("sections.shippingMethod")}</h2>
            {shipping !== null ? (
              <ShippingOptions
                options={shipping.options}
                selectedRateId={selectedRateId}
                onSelect={setSelectedRateId}
                money={money}
                disabled={notReady}
                emptyLabel={t("shipping.none")}
              />
            ) : cityChoice === OTHER_CITY ? (
              <button
                type="button"
                onClick={() =>
                  shippingMutation.mutate({ fulfilment: "delivery", city: form.city.trim() })
                }
                disabled={notReady || form.city.trim() === ""}
                className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
              >
                {t("getShippingOptions")}
              </button>
            ) : shippingMutation.isPending ? (
              <p>{tCommon("loading")}</p>
            ) : (
              <p className="text-sm text-gray-600">{t("shipping.chooseCityFirst")}</p>
            )}
            {shippingError}
          </div>
        </>
      )}

      {fulfilment === "pickup" && (
        <div className="space-y-4">
          <h2 className="text-lg font-semibold">{t("sections.pickupPoint")}</h2>
          {shipping === null ? (
            shippingMutation.isPending && <p>{tCommon("loading")}</p>
          ) : (
            <ShippingOptions
              options={shipping.options}
              selectedRateId={selectedRateId}
              onSelect={setSelectedRateId}
              money={money}
              disabled={notReady}
              emptyLabel={t("shipping.nonePickup")}
            />
          )}
          {shippingError}
        </div>
      )}

      {fulfilment !== null && shipping !== null && (
        <>
          <div className="space-y-4">
            <h2 className="text-lg font-semibold">{t("sections.paymentMethod")}</h2>
            <PaymentMethods
              methods={paymentMethodsFor(fulfilment, PAYMENT_METHODS)}
              selected={method}
              onSelect={setMethod}
              cod={shipping.cod ?? null}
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
