"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useRef, useState } from "react";

import { PreflightReport } from "./PreflightReport";
import { addCartUploadItem } from "../../lib/api/cart";
import { getArtwork, uploadArtwork } from "../../lib/api/uploads";
import type { ArtworkAsset } from "../../lib/api/uploads";
import { cartQuery, metaQuery, sessionQuery } from "../../lib/api/queries";
import {
  acceptAttribute,
  acceptedExtensions,
  unacknowledgedCodes,
  variantOrderedSize,
  variantSizeLabel,
  warningCodes,
} from "../../lib/preflight/findings";
import { formatNumber, numeralSystemForLocale } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { Link } from "../../i18n/navigation";
import type { Locale } from "../../i18n/routing";
import type { ProductDetail, PublicVariant } from "../../lib/api/catalogue";

// The §9 upload-order widget: the storefront half of the vertical slice T2–T5 built (SPEC §9, §12,
// §14; phase-7 T6). Size, file, report, acknowledgement, quantity, cart.
//
// **Size first, and that is a rule rather than a layout choice.** §9's headline check is "effective
// DPI **at the ordered size**", so a file on its own cannot answer it: the same A4 export measures
// 92 DPI ordered at A4 and 46 at A2. The size select is therefore above the picker and defaulted,
// and the chosen variant rides on the upload as `?variant_id=`. Changing it afterwards re-asks
// `GET /uploads/artwork/{id}` rather than re-uploading (D12) — the `assets/dpi-report` precedent,
// for the same reason.
//
// **The acknowledgement clears when the report changes** (a new file, or a new size). A tick is
// consent to a specific statement — "92 DPI at A4" — and at A2 the same file says 46. Carrying the
// tick across would record the customer accepting a claim they were never shown.
//
// **Nothing here is authoritative.** The button's gate is a preview of the server's answer: the
// same six findings are recomputed at cart-add and again inside the checkout transaction, against
// the size actually ordered and the thresholds in force then, and what gets recorded is the
// server's warning set and never this list (Rule 3, §9). A customer who defeats the gate meets
// `cart.artwork_warnings_unacknowledged`.
//
// Rule 2: no price is computed here — the quantity ladder shown on the page is the server's, and
// the line is priced by `PricingService` at cart-add. Rule 4: no format, extension or size cap is
// named in this file; `accept`, the accepted-formats line and the pre-flight size check all come
// from `GET /meta`'s Setting rows, and the millimetres come from the variant's own `attributes`.

// Bytes per megabyte, for the two places a cap is shown to a human — **binary**, because the
// `upload.max_bytes` row is 52 428 800, which is §9's stated 50 MB counted the way file managers
// and export dialogues count it. Dividing by a million would print "52 MB" for a shop setting of
// 50, so the customer and the row would disagree about the shop's own rule. Presentation only: the
// server enforces the cap whatever this says.
const BYTES_PER_MB = 1024 * 1024;

export function ArtworkUpload({ product }: { product: ProductDetail }) {
  const locale = useLocale() as Locale;
  const t = useTranslations("Upload.widget");
  const uploadError = useApiErrorMessage("Upload.errors");
  const cartError = useApiErrorMessage("Cart.errors");
  const queryClient = useQueryClient();
  const numeralSystem = numeralSystemForLocale(locale);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const session = useQuery(sessionQuery());
  const csrfToken = session.data?.csrf_token ?? null;
  const meta = useQuery(metaQuery());

  // Every variant, unfiltered by availability — an upload variant names a **size**, not a shelf.
  // A print service is made to order, nothing decrements its nominal stock, and since T5 the cart
  // does not measure a run against it either (`cart.STOCK_EXEMPT_TYPES`). Hiding a size here would
  // hide one the server would happily sell.
  const variants = product.variants;
  const [variantId, setVariantId] = useState(() => variants[0]?.id ?? 0);
  const [quantity, setQuantity] = useState("1");

  // The uploaded file's report at the currently chosen size, and the codes ticked against it.
  const [artwork, setArtwork] = useState<ArtworkAsset | null>(null);
  const [acknowledged, setAcknowledged] = useState<ReadonlySet<string>>(new Set());
  const [localError, setLocalError] = useState<string | null>(null);

  const selectedVariant: PublicVariant | undefined = variants.find((v) => v.id === variantId);
  const orderedSize = selectedVariant ? variantOrderedSize(selectedVariant.attributes) : null;
  const maxBytes = meta.data?.upload.max_bytes ?? null;

  const sizeOptionLabel = (variant: PublicVariant): string => {
    const label = variantSizeLabel(variant.attributes, locale) ?? variant.sku;
    const size = variantOrderedSize(variant.attributes);
    if (!size) return label;
    const dimensions = t("sizeDimensions", {
      width: formatNumber(size.widthMm, { locale, numeralSystem }),
      height: formatNumber(size.heightMm, { locale, numeralSystem }),
    });
    return `${label} — ${dimensions}`;
  };

  // A new report supersedes whatever was ticked against the old one.
  const adopt = (fresh: ArtworkAsset) => {
    setArtwork(fresh);
    setAcknowledged(new Set());
  };

  const uploadMutation = useMutation({
    mutationFn: (file: File) => uploadArtwork(file, variantId, csrfToken ?? ""),
    onSuccess: adopt,
  });

  // Re-ask the same file at a different size. Not a `useQuery` on purpose: the report is the
  // widget's own working state (the ticks hang off it), and a background refetch that silently
  // replaced it would clear a customer's ticks mid-form.
  const resizeMutation = useMutation({
    mutationFn: (nextVariantId: number) => getArtwork(artwork?.id ?? "", nextVariantId),
    onSuccess: adopt,
  });

  const addMutation = useMutation({
    mutationFn: () =>
      addCartUploadItem(
        {
          variantId,
          quantity: Number(quantity),
          uploadedAssetId: artwork?.id ?? "",
          acknowledgedWarnings: [...acknowledged],
        },
        csrfToken ?? "",
        locale,
      ),
    onSuccess: (fresh) => {
      queryClient.setQueryData(cartQuery(locale).queryKey, fresh);
      void queryClient.invalidateQueries({ queryKey: ["cart"] });
    },
  });

  const onSizeChange = (nextVariantId: number) => {
    setVariantId(nextVariantId);
    setAcknowledged(new Set());
    setLocalError(null);
    addMutation.reset();
    if (artwork) {
      resizeMutation.mutate(nextVariantId);
    }
  };

  const onFile = (file: File | null) => {
    setLocalError(null);
    addMutation.reset();
    if (!file || !csrfToken) return;
    // Refused before the request rather than after: §9 accepts 50 MB by default, and spending that
    // upload to be told it was one byte too many is a poor trade on a 4G connection (§14). The
    // server checks the same cap regardless — this is a courtesy, not the enforcement.
    if (maxBytes !== null && file.size > maxBytes) {
      setLocalError(
        t("tooLarge", {
          size: formatNumber(file.size / BYTES_PER_MB, {
            locale,
            numeralSystem,
            maximumFractionDigits: 1,
          }),
          max: formatNumber(maxBytes / BYTES_PER_MB, {
            locale,
            numeralSystem,
            maximumFractionDigits: 1,
          }),
        }),
      );
      return;
    }
    uploadMutation.mutate(file, {
      // Clear the input either way, so re-choosing the same file fires `change` again.
      onSettled: () => {
        if (fileInputRef.current) fileInputRef.current.value = "";
      },
    });
  };

  const findings = artwork?.findings ?? [];
  const warnings = warningCodes(findings);
  const outstanding = unacknowledgedCodes(findings, acknowledged);
  const parsedQty = Number(quantity);
  const busy = uploadMutation.isPending || resizeMutation.isPending || addMutation.isPending;

  const canAdd =
    csrfToken !== null &&
    artwork !== null &&
    variantId !== 0 &&
    outstanding.length === 0 &&
    Number.isInteger(parsedQty) &&
    parsedQty >= 1 &&
    !busy;

  const failure =
    localError ??
    (uploadMutation.isError
      ? uploadError(uploadMutation.error)
      : resizeMutation.isError
        ? uploadError(resizeMutation.error)
        : addMutation.isError
          ? cartError(addMutation.error)
          : null);

  return (
    <section aria-labelledby="artwork-upload-heading" className="space-y-4 rounded border p-4">
      <h2 id="artwork-upload-heading" className="text-lg font-semibold">
        {t("title")}
      </h2>
      <p className="text-sm text-gray-600">{t("intro")}</p>

      <label className="block">
        <span className="mb-1 block text-sm">{t("sizeLabel")}</span>
        <select
          value={variantId}
          onChange={(event) => onSizeChange(Number(event.target.value))}
          disabled={busy}
          className="w-full rounded border px-3 py-2"
        >
          {variants.map((variant) => (
            <option key={variant.id} value={variant.id}>
              {sizeOptionLabel(variant)}
            </option>
          ))}
        </select>
      </label>

      <div className="space-y-1">
        <label className="block">
          <span className="mb-1 block text-sm">{t("chooseFile")}</span>
          <input
            ref={fileInputRef}
            type="file"
            accept={meta.data ? acceptAttribute(meta.data.upload.accepted_types) : undefined}
            disabled={busy || csrfToken === null || variantId === 0}
            onChange={(event) => onFile(event.target.files?.[0] ?? null)}
            className="w-full text-sm file:me-2 file:rounded file:border file:border-neutral-300 file:px-2 file:py-1 file:text-sm"
          />
        </label>
        {meta.data && (
          <>
            <p className="text-xs text-gray-500">
              {t("acceptedTypes", {
                formats: acceptedExtensions(meta.data.upload.accepted_types)
                  .join(" · ")
                  .toUpperCase(),
              })}
            </p>
            <p className="text-xs text-gray-500">
              {t("maxSize", {
                size: formatNumber(meta.data.upload.max_bytes / BYTES_PER_MB, {
                  locale,
                  numeralSystem,
                  maximumFractionDigits: 0,
                }),
              })}
            </p>
          </>
        )}
      </div>

      {(uploadMutation.isPending || resizeMutation.isPending) && (
        <p className="text-sm text-gray-600" role="status">
          {t("uploading")}
        </p>
      )}

      {failure && (
        <p className="text-sm text-red-600" role="alert">
          {failure}
        </p>
      )}

      {artwork && (
        <section aria-labelledby="preflight-heading" className="space-y-3">
          <h3 id="preflight-heading" className="text-base font-semibold">
            {t("reportHeading")}
          </h3>
          <p className="text-sm text-gray-600">
            {t("fileSummary", { filename: artwork.original_filename, format: artwork.label })}
          </p>
          {orderedSize && (
            <p className="text-xs text-gray-500">
              {t("reportAtSize", {
                width: formatNumber(orderedSize.widthMm, { locale, numeralSystem }),
                height: formatNumber(orderedSize.heightMm, { locale, numeralSystem }),
              })}
            </p>
          )}

          {warnings.length > 0 ? (
            <p className="text-sm">{t("acknowledgePrompt")}</p>
          ) : (
            <p className="text-sm text-emerald-800">{t("noWarnings")}</p>
          )}

          <PreflightReport
            findings={findings}
            acknowledged={acknowledged}
            onToggle={(code, ticked) =>
              setAcknowledged((current) => {
                const next = new Set(current);
                if (ticked) next.add(code);
                else next.delete(code);
                return next;
              })
            }
          />

          {outstanding.length > 0 && (
            <p className="text-sm text-amber-900">
              {t("acknowledgeRemaining", {
                count: formatNumber(outstanding.length, { locale, numeralSystem }),
              })}
            </p>
          )}
        </section>
      )}

      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (canAdd) addMutation.mutate();
        }}
      >
        <label className="block">
          <span className="mb-1 block text-sm">{t("quantity")}</span>
          <input
            type="number"
            min={1}
            step={1}
            value={quantity}
            disabled={busy}
            onChange={(event) => setQuantity(event.target.value)}
            className="w-24 rounded border px-3 py-2"
          />
        </label>

        {artwork === null && <p className="text-sm text-gray-600">{t("needFile")}</p>}

        {addMutation.isSuccess && (
          <p className="text-sm text-green-700">
            {t("added")}{" "}
            <Link href="/cart" className="underline">
              {t("viewCart")}
            </Link>
          </p>
        )}

        <button
          type="submit"
          disabled={!canAdd}
          className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
        >
          {t("addToCart")}
        </button>
      </form>
    </section>
  );
}
