"use client";

import { useMutation } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import {
  downloadOrderArtwork,
  orderArtworkPreviewObjectUrl,
  type AdminOrderArtwork,
} from "../../../lib/api/admin-orders";
import { artworkDownloadState, fileSize } from "../../../lib/preflight/artwork";
import { findingMessageKey, findingValues } from "../../../lib/preflight/findings";
import {
  formatDateTime,
  formatNumber,
  numeralSystemForLocale,
} from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import type { Locale } from "../../../i18n/routing";

// §9's preflight review on the staff order detail (phase-7 T7) — the shop's half of the upload
// slice. T2–T6 built the file, the checks, the scan, the line and the customer's widget; until this
// panel the shop opened an upload order and saw a price, a SKU and no way to reach the one artefact
// the job exists to print.
//
// Hung under its line rather than at order level, beside <PersonalizationTable>, for the same
// reason that table is: artwork is a property of one line. The two never co-occur — a class order
// prints designs the customer configured, an upload order prints a file they sent.
//
// **Everything except the scan status is read off the frozen `OrderItem.artwork_snapshot`**
// (Rule 3, D10). The asset row keeps changing after the order — a re-run preflight, a recalibrated
// `upload.warn_dpi`, a quarantine — and "what do the warnings say now" is a different question from
// the one this panel answers, which is what the customer was shown and agreed to. The scan status
// is the opposite question ("may I open it now"), so it is the one live field.
//
// **All six findings, never only the warnings** — D11's reason, sharper here than on the customer's
// page: an operator deciding whether to run a job needs to know which checks *could not* be made on
// this format, and a list of warnings alone reads as a clean bill of health for the rest.
//
// Rule 5: logical properties only, every string from the message files, and the panel's own
// `AdminOrders.artwork.*` wording rather than the customer's — `Upload.widget.severity.*` is
// deliberately soft ("Note", "we'll print it as it is") because §9's warnings are not blocks, and
// what the shop needs is the operational reading.

// Severity → the chip's colours. The staff reading, not the customer's: a warning the customer
// accepted is still the thing an operator checks the proof against, so it carries emphasis here.
const CHIP_CLASS: Record<string, string> = {
  ok: "bg-emerald-100 text-emerald-900",
  warn: "bg-amber-100 text-amber-900",
  not_checked: "bg-neutral-100 text-neutral-700",
};

// The §9 preview (§9: "generate a raster preview thumbnail for the admin view"), fetched with the
// staff session into an object URL and revoked on the way out — the <ProductionPanel> proof-preview
// pattern, for the same reason: the `artwork/` prefix has no public address (§13.5), so the image
// cannot be an `<img src>` pointing at storage.
//
// **Not gated on the virus scan** (D18): this is a PNG the server rendered from the file, never the
// customer's bytes, so it shows while the scan is still running and after an infected file is
// quarantined — which is what lets staff tell the customer what actually arrived.
function ArtworkPreview({ orderNumber, assetId }: { orderNumber: string; assetId: string }) {
  const t = useTranslations("AdminOrders.artwork");
  const [preview, setPreview] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let url: string | null = null;
    let cancelled = false;
    setFailed(false);
    void orderArtworkPreviewObjectUrl(orderNumber, assetId).then(
      (objectUrl) => {
        if (cancelled) {
          URL.revokeObjectURL(objectUrl);
          return;
        }
        url = objectUrl;
        setPreview(objectUrl);
      },
      () => {
        if (!cancelled) setFailed(true);
      },
    );
    return () => {
      cancelled = true;
      setPreview(null);
      if (url !== null) URL.revokeObjectURL(url);
    };
  }, [orderNumber, assetId]);

  if (failed) {
    return <p className="text-sm text-gray-600">{t("previewFailed")}</p>;
  }
  if (preview === null) {
    return null;
  }
  return (
    // Boxed and contained: a customer's artwork is any aspect ratio at all, and this sits inside an
    // order line that must not grow a page-height image or push the layout sideways.
    <img
      src={preview}
      alt={t("previewTitle")}
      className="max-h-64 w-auto max-w-full rounded border border-neutral-200 bg-white object-contain"
    />
  );
}

export function ArtworkPanel({
  orderNumber,
  artwork,
}: {
  orderNumber: string;
  artwork: AdminOrderArtwork;
}) {
  const t = useTranslations("AdminOrders.artwork");
  // The finding wording the backend shipped with the checks that emit it (D13), keyed
  // `Preflight.<check>.<severity>` and pinned in both locales by `test_message_parity`. The staff
  // panel renders the same sentences the customer was shown, which is the point.
  const tPreflight = useTranslations("Preflight");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const errorMessage = useApiErrorMessage("AdminOrders.errors");

  const acknowledged = new Set(artwork.acknowledged);
  // Millimetres and megabytes to one decimal place, the way the backend reports them
  // (`preflight._round`), through the §12 numeral formatter rather than ICU's locale default.
  const decimal = (value: number) =>
    formatNumber(value, { locale, numeralSystem, maximumFractionDigits: 1 });

  const { canDownload, noticeKey } = artworkDownloadState(artwork.virus_scan_status);
  const assetId = artwork.asset_id;
  // KB below a megabyte, MB above — a 5 KB file printed as "0 MB" tells an operator nothing. The
  // unit word is a message key, not a suffix this component concatenates (Rule 5).
  const size = fileSize(artwork.size_bytes);

  const downloadMutation = useMutation({
    mutationFn: () => downloadOrderArtwork(orderNumber, assetId ?? ""),
  });

  return (
    <section className="space-y-3 rounded border border-neutral-200 p-3">
      <h3 className="font-medium">{t("title")}</h3>

      <div className="space-y-1 text-sm">
        <p>
          {t("filename")}: <span dir="auto">{artwork.filename}</span>
        </p>
        <p className="text-gray-600">
          {t(`fileSummary.${size.unit}`, {
            label: artwork.label,
            size: decimal(size.value),
          })}
        </p>
        {artwork.ordered_size && (
          <p className="text-gray-600">
            {t("checkedAt", {
              width: decimal(artwork.ordered_size.width_mm),
              height: decimal(artwork.ordered_size.height_mm),
            })}
          </p>
        )}
      </div>

      {assetId !== null &&
        (artwork.preview_available ? (
          <ArtworkPreview orderNumber={orderNumber} assetId={assetId} />
        ) : (
          // A PDF or an EPS: T3 declined to take Ghostscript or poppler as a dependency, so the
          // honest answer is "download it", not a placeholder image (D11).
          <p className="text-sm text-gray-600">{t("previewUnavailable")}</p>
        ))}

      <div className="space-y-2">
        <h4 className="text-sm font-medium">{t("findingsTitle")}</h4>
        <ul className="space-y-2">
          {artwork.findings.map((finding) => (
            <li key={finding.code} className="flex items-start gap-2 text-sm">
              <span
                className={`shrink-0 rounded px-2 py-0.5 text-xs ${
                  CHIP_CLASS[finding.severity] ?? CHIP_CLASS.not_checked
                }`}
              >
                {t.has(`severity.${finding.severity}`)
                  ? t(`severity.${finding.severity}`)
                  : finding.severity}
              </span>
              <span>
                {tPreflight(
                  findingMessageKey(finding),
                  findingValues(finding, { locale, numeralSystem }),
                )}
                {acknowledged.has(finding.code) && (
                  <span className="ms-2 text-xs text-gray-500">✓ {t("acknowledged")}</span>
                )}
              </span>
            </li>
          ))}
        </ul>
        <p className="text-xs text-gray-500">
          {artwork.acknowledged.length > 0 && artwork.acknowledged_at
            ? t("acknowledgedAt", {
                when: formatDateTime(artwork.acknowledged_at, { locale, numeralSystem }),
              })
            : t("acknowledgedNone")}
        </p>
        <p className="text-xs text-gray-500">{t("frozenNote")}</p>
      </div>

      {/* The download, and why it is unavailable when it is. The server runs the same gate on the
          live row for every request (Rule 3) — this only decides what staff are shown. */}
      {noticeKey !== null && (
        <p className="text-sm text-amber-800" role="status">
          {t(noticeKey)}
        </p>
      )}
      {downloadMutation.isError && (
        <p className="text-sm text-red-600" role="alert">
          {errorMessage(downloadMutation.error)}
        </p>
      )}
      <button
        type="button"
        onClick={() => downloadMutation.mutate()}
        disabled={!canDownload || assetId === null || downloadMutation.isPending}
        className="rounded bg-black px-4 py-2 text-sm text-white disabled:opacity-40"
      >
        {downloadMutation.isPending ? t("downloading") : t("download")}
      </button>
    </section>
  );
}
