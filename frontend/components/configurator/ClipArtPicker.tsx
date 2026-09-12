"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { clipArtQuery } from "../../lib/api/queries";
import { newObjectFill } from "../../lib/configurator/fill";
import { useConfiguratorStore } from "../../lib/store/configurator";
import type { Locale } from "../../i18n/routing";
import { useCanvasController } from "./CanvasControllerContext";

// The searchable clip-art library (SPEC §5.7 / §12 / §14). Lazy-loaded (via a dynamic import in
// ConfiguratorView) so its chunk stays out of the initial /configure bundle. Search hits both
// name_ar and name_en server-side (§12); category chips come from the response (Rule 4 — no
// hardcoded category enum). Inserting a mark and recolouring the selected one both go through the
// imperative canvas controller (Rule 6 — event handlers, never a store→Fabric effect); the picker
// never prices (Rule 2 — the live quote re-fetches off the canvas→store sync).
//
// **A mark is not inserted until there is a colour to insert it in.** On vinyl every fill must be a
// `VinylColor` row, so `newObjectFill` answers `null` until a swatch is chosen and the tiles are
// disabled rather than inserting a mark in an invented hex the quote would refuse (Rule 4).
const SEARCH_DEBOUNCE_MS = 300;

export function ClipArtPicker() {
  const t = useTranslations("Configurator.clipArt");
  const locale = useLocale() as Locale;
  const controllerRef = useCanvasController();
  const activeColor = useConfiguratorStore((state) => state.activeColor);
  const activeClipArtId = useConfiguratorStore((state) => state.activeClipArtId);
  const method = useConfiguratorStore((state) => state.selectedMethod);
  const fill = newObjectFill(method, activeColor);

  const [rawSearch, setRawSearch] = useState("");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState<string | null>(null);

  // Debounce the search box so a request isn't fired per keystroke (§14).
  useEffect(() => {
    const timer = setTimeout(() => setSearch(rawSearch.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [rawSearch]);

  const marks = useQuery(
    clipArtQuery({ locale, q: search || undefined, category: category ?? undefined }),
  );

  const insert = (mark: { id: number; svg_path: string }) => {
    if (fill === null) return;
    controllerRef.current?.addClipArt({
      clipArtId: mark.id,
      svgPath: mark.svg_path,
      fill,
    });
  };

  return (
    <section aria-labelledby="clip-art-heading" className="space-y-3">
      <h2 id="clip-art-heading" className="text-sm font-medium">
        {t("title")}
      </h2>

      <input
        type="search"
        value={rawSearch}
        onChange={(event) => setRawSearch(event.target.value)}
        placeholder={t("searchPlaceholder")}
        aria-label={t("searchPlaceholder")}
        className="w-full rounded border px-2 py-1 text-sm"
      />

      {marks.data && marks.data.categories.length > 0 && (
        <div className="flex flex-wrap gap-1">
          <button
            type="button"
            aria-pressed={category === null}
            onClick={() => setCategory(null)}
            className={`rounded-full border px-2 py-1 text-xs ${
              category === null
                ? "border-neutral-900 ring-2 ring-neutral-900"
                : "border-neutral-300"
            }`}
          >
            {t("allCategories")}
          </button>
          {marks.data.categories.map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={category === name}
              onClick={() => setCategory(name)}
              className={`rounded-full border px-2 py-1 text-xs ${
                category === name
                  ? "border-neutral-900 ring-2 ring-neutral-900"
                  : "border-neutral-300"
              }`}
            >
              {name}
            </button>
          ))}
        </div>
      )}

      {marks.isPending ? (
        <p className="text-sm text-neutral-500">{t("loading")}</p>
      ) : marks.isError ? (
        <p role="alert" className="text-sm text-red-600">
          {t("error")}
        </p>
      ) : marks.data.items.length === 0 ? (
        <p className="text-sm text-neutral-500">{t("empty")}</p>
      ) : (
        <>
        {fill === null && (
          <p className="text-xs text-neutral-600">{t("chooseColourFirst")}</p>
        )}
        <ul className="grid grid-cols-3 gap-2">
          {marks.data.items.map((mark) => (
            <li key={mark.id}>
              <button
                type="button"
                onClick={() => insert(mark)}
                disabled={fill === null}
                aria-label={t("insertLabel", { name: mark.name })}
                title={fill === null ? t("chooseColourFirst") : mark.name}
                className="flex w-full flex-col items-center gap-1 rounded-md border border-neutral-300 p-2 hover:border-neutral-900 disabled:opacity-50"
              >
                <svg
                  viewBox={`0 0 ${mark.view_width_mm} ${mark.view_height_mm}`}
                  className="h-12 w-12 text-neutral-800"
                  aria-hidden
                  preserveAspectRatio="xMidYMid meet"
                >
                  <path d={mark.svg_path} fill="currentColor" />
                </svg>
                <span className="line-clamp-1 text-[10px]">{mark.name}</span>
              </button>
            </li>
          ))}
        </ul>
        </>
      )}

      {/* §5.7: a placed mark is recolourable — apply the picker's selected colour (which the vinyl
          palette / hex picker already constrain per method). Enabled only when a mark is selected. */}
      <div className="space-y-1">
        <button
          type="button"
          disabled={activeClipArtId === null || activeColor === null}
          onClick={() => activeColor && controllerRef.current?.recolourActive(activeColor)}
          className="rounded border px-2 py-1 text-sm disabled:opacity-50"
        >
          {t("recolour")}
        </button>
        {activeClipArtId === null ? (
          <p className="text-xs text-neutral-500">{t("recolourHint")}</p>
        ) : activeColor === null ? (
          <p className="text-xs text-neutral-500">{t("noColour")}</p>
        ) : null}
      </div>
    </section>
  );
}
