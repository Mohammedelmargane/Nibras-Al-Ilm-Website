"use client";

import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { readImagePreflight, removeAssetBackground, uploadAsset } from "../../lib/api/assets";
import type { UploadedAsset } from "../../lib/api/assets";
import { configQuery, dpiReportQuery, sessionQuery } from "../../lib/api/queries";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import { useConfiguratorStore } from "../../lib/store/configurator";
import type { Locale } from "../../i18n/routing";
import { useCanvasController } from "./CanvasControllerContext";

// The customer image tool (SPEC §5.7 / §12 / §14). Rendered only for **sublimation** — §5.7 permits
// an uploaded image for that method alone, because vinyl cannot reproduce a photograph — and
// lazy-loaded from ConfiguratorView so its chunk stays out of the initial /configure bundle.
//
// Three jobs. Upload (the server decides the type by magic bytes, never the filename). Insert, at
// the size the asset's own preflight says is free of the §5.7 "below 300 DPI" warning, through the
// imperative canvas controller (Rule 6 — an event handler, never a store→Fabric effect). And report
// the live verdict as the customer scales it: the badge is a *preview* of the server's answer, not
// an opinion of the client's — the enforcing copy of the same check runs on every quote, so a
// `fail` here is a design the server will refuse (Rule 3).
//
// Background removal appears only when the shop has enabled it (`configurator.background_removal`,
// Rule 4). It produces a new asset and the original is kept, so the customer can go back.

// A newly inserted image is capped to this share of the platen's width, so a large upload lands as
// a placed element the customer can see and drag rather than filling the whole stole. Editor
// ergonomics, not a manufacturing rule — the §5.7 limits are all `Setting` rows on the server.
const INSERT_WIDTH_SHARE = 0.6;

export function ImageTool() {
  const t = useTranslations("Configurator.imageTool");
  const locale = useLocale() as Locale;
  const errorMessage = useApiErrorMessage("Configurator.errors");
  const controllerRef = useCanvasController();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const session = useQuery(sessionQuery());
  const csrf = session.data?.csrf_token ?? null;
  const config = useQuery(configQuery(locale));
  const activeImage = useConfiguratorStore((state) => state.activeImage);

  // The assets uploaded in this session, most recent first — the tool's own list, not server data
  // duplicated into a store (§5.2). It is what the "remove background" button acts on.
  const [assets, setAssets] = useState<UploadedAsset[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The live §5.7 verdict for whatever is selected on the canvas, at its *current* placed size.
  const report = useQuery(
    dpiReportQuery({
      assetId: activeImage?.assetId ?? null,
      widthMm: activeImage?.placedWidthMm ?? 0,
      heightMm: activeImage?.placedHeightMm ?? 0,
    }),
  );

  const selected = assets.find((asset) => asset.id === activeImage?.assetId) ?? assets[0] ?? null;

  const insert = async (asset: UploadedAsset) => {
    const preflight = readImagePreflight(asset);
    if (!preflight) return;
    // The widest placement free of the "below 300" warning, so a new image starts sharp. Capped
    // again on the canvas against the actual platen (`addImage`), which is the only thing that
    // knows the panel's size.
    const width = preflight.ideal_placed_width_mm;
    const height = preflight.ideal_placed_height_mm;
    await controllerRef.current?.addImage({
      assetId: asset.id,
      src: asset.stored_url,
      placedWidthMm: width * INSERT_WIDTH_SHARE,
      placedHeightMm: height * INSERT_WIDTH_SHARE,
    });
  };

  const onFile = async (file: File | null) => {
    if (!file || !csrf) return;
    setBusy(true);
    setError(null);
    try {
      const asset = await uploadAsset(file, csrf);
      setAssets((current) => [asset, ...current]);
      await insert(asset);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
      // Clear the input so re-choosing the same file fires `change` again.
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const onRemoveBackground = async () => {
    if (!selected || !csrf) return;
    setBusy(true);
    setError(null);
    try {
      const derived = await removeAssetBackground(selected.id, csrf);
      setAssets((current) => [derived, ...current]);
      await insert(derived);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setBusy(false);
    }
  };

  const verdict = report.data?.status ?? null;
  const badgeClass =
    verdict === "fail"
      ? "bg-red-100 text-red-800"
      : verdict === "warn"
        ? "bg-amber-100 text-amber-900"
        : "bg-emerald-100 text-emerald-900";

  return (
    <section aria-labelledby="image-tool-heading" className="space-y-3">
      <h2 id="image-tool-heading" className="text-sm font-medium">
        {t("title")}
      </h2>
      <p className="text-xs text-neutral-500">{t("sublimationOnly")}</p>

      <label className="block text-sm">
        <span className="sr-only">{t("chooseFile")}</span>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/*"
          disabled={busy || csrf === null}
          onChange={(event) => void onFile(event.target.files?.[0] ?? null)}
          aria-label={t("chooseFile")}
          className="w-full text-sm file:me-2 file:rounded file:border file:border-neutral-300 file:px-2 file:py-1 file:text-sm"
        />
      </label>

      {busy && <p className="text-sm text-neutral-500">{t("working")}</p>}
      {error && (
        <p role="alert" className="text-sm text-red-600">
          {error}
        </p>
      )}

      {assets.length > 0 && (
        <ul className="grid grid-cols-3 gap-2">
          {assets.map((asset) => (
            <li key={asset.id}>
              <button
                type="button"
                onClick={() => void insert(asset)}
                aria-label={t("insertLabel", { name: asset.original_filename })}
                title={asset.original_filename}
                className="flex w-full flex-col items-center gap-1 rounded-md border border-neutral-300 p-2 hover:border-neutral-900"
              >
                {/* A stored URL, never base64 (§13.3). A plain `img` rather than `next/image`:
                    the storage origin is not a configured image host, and this is a thumbnail of
                    the customer's own upload rather than catalogue content to optimise. */}
                <img
                  src={asset.stored_url}
                  alt={asset.original_filename}
                  className="h-12 w-12 object-contain"
                />
                <span className="line-clamp-1 text-[10px]">{asset.original_filename}</span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {/* §5.7: the DPI verdict at the *placed* size, re-asked as the customer scales. `fail` is
          what the server will refuse at quote and checkout, so it is stated as a blocker. */}
      {activeImage !== null && report.data && (
        <p className={`rounded px-2 py-1 text-xs ${badgeClass}`} role="status">
          {t(`dpi.${report.data.status}`, {
            dpi: Math.round(report.data.effective_dpi),
            floor: Math.round(report.data.min_dpi),
            warn: Math.round(report.data.warn_dpi),
          })}
        </p>
      )}

      {config.data?.background_removal && (
        <div className="space-y-1">
          <button
            type="button"
            disabled={busy || selected === null || csrf === null}
            onClick={() => void onRemoveBackground()}
            className="rounded border px-2 py-1 text-sm disabled:opacity-50"
          >
            {t("removeBackground")}
          </button>
          <p className="text-xs text-neutral-500">{t("removeBackgroundHint")}</p>
        </div>
      )}
    </section>
  );
}
