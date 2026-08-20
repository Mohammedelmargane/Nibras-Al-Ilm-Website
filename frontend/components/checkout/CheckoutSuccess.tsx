"use client";

import { useTranslations } from "next-intl";

import { ReceiptUpload } from "./ReceiptUpload";
import type { CheckoutResponse } from "../../lib/api/checkout";
import { Link } from "../../i18n/navigation";

// The order is placed. Shows the order number (the guest's tracking credential with their phone,
// §13.8), the amount due, and — for bank transfer — the data-driven account details (Rule 4) plus
// the receipt-upload widget (§10). Every label from message files (§12); logical Tailwind (Rule 5).

// The bank account fields, in display order; only those the backend returned are shown. Labels are
// resolved from message keys — the values are data (Rule 4), never hardcoded here.
const BANK_DETAIL_KEYS = ["bank_name", "account_name", "account_number", "iban"] as const;

export function CheckoutSuccess({
  response,
  phone,
  money,
}: {
  response: CheckoutResponse;
  phone: string;
  money: (minor: number) => string;
}) {
  const t = useTranslations("Checkout");
  const tCommon = useTranslations("Common");
  const isBankTransfer = response.payment_method === "bank_transfer";

  return (
    <section className="space-y-6">
      <div className="space-y-2">
        <h1 className="text-2xl font-bold">{t("success.title")}</h1>
        <p>{t("success.orderNumber", { number: response.order_number })}</p>
      </div>

      <dl className="space-y-2">
        <div className="flex justify-between gap-4">
          <dt>{t("success.amountDue")}</dt>
          <dd className="font-medium">{money(response.amount_due)}</dd>
        </div>
        {response.cod_surcharge > 0 && (
          <div className="flex justify-between gap-4 text-sm text-gray-600">
            <dt>{t("success.codSurcharge")}</dt>
            <dd>{money(response.cod_surcharge)}</dd>
          </div>
        )}
      </dl>

      {isBankTransfer && (
        <div className="space-y-4 rounded border p-4">
          <h2 className="text-lg font-semibold">{t("success.bankDetailsTitle")}</h2>
          <dl className="space-y-1">
            {BANK_DETAIL_KEYS.filter((key) => response.payment_instructions[key]).map((key) => (
              <div key={key} className="flex justify-between gap-4">
                <dt className="text-gray-600">{t(`bankDetails.${key}`)}</dt>
                <dd className="font-medium">{response.payment_instructions[key]}</dd>
              </div>
            ))}
          </dl>
          <div className="border-t pt-4">
            <h3 className="mb-2 font-semibold">{t("receipt.title")}</h3>
            <ReceiptUpload orderNumber={response.order_number} phone={phone} />
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-4">
        <Link
          href={`/orders/track?order=${encodeURIComponent(response.order_number)}`}
          className="inline-block rounded border px-4 py-2"
        >
          {tCommon("trackOrder")}
        </Link>
        <Link href="/" className="inline-block rounded border px-4 py-2">
          {t("success.continueShopping")}
        </Link>
      </div>
    </section>
  );
}
