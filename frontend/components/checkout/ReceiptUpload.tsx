"use client";

import { useMutation } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { uploadReceipt } from "../../lib/api/payments";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import type { Locale } from "../../i18n/routing";

// Bank-transfer proof-of-payment widget (§10 — the dominant, first-class flow). Shown after the
// order exists (its Payment row is awaiting_verification): the customer uploads the receipt as
// multipart (no base64, §13.3), gated server-side by the order number + their checkout phone
// (§13.8). All strings from message files (§12); logical Tailwind only (Rule 5).
export function ReceiptUpload({
  orderNumber,
  phone,
}: {
  orderNumber: string;
  phone: string;
}) {
  const t = useTranslations("Checkout");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("Checkout.errors");
  const [file, setFile] = useState<File | null>(null);

  const mutation = useMutation({
    mutationFn: (chosen: File) => uploadReceipt(orderNumber, phone, chosen, locale),
  });

  if (mutation.isSuccess) {
    return (
      <p className="rounded border border-green-500 bg-green-50 p-3 text-green-800" role="status">
        {t("receipt.uploaded")}
      </p>
    );
  }

  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (file) {
          mutation.mutate(file);
        }
      }}
    >
      <p className="text-sm">{t("receipt.instructions")}</p>
      <input
        type="file"
        accept="image/*"
        disabled={mutation.isPending}
        onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        className="block"
      />
      {mutation.isError && (
        <p className="text-red-600" role="alert">
          {errorMessage(mutation.error)}
        </p>
      )}
      <button
        type="submit"
        disabled={file === null || mutation.isPending}
        className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
      >
        {t("receipt.upload")}
      </button>
    </form>
  );
}
