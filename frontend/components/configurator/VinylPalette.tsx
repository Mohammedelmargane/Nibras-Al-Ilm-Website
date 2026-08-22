"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { configQuery, vinylColorsQuery } from "../../lib/api/queries";
import { useConfiguratorStore } from "../../lib/store/configurator";
import type { Locale } from "../../i18n/routing";

// Vinyl palette (SPEC §5.1). The hex picker is **absent** — vinyl reproduces only stocked swatches.
// The grid is the `VinylColor` rows (Rule 4): in-stock (`stock_length_mm > 0`) are selectable,
// out-of-stock render greyed with a label. A live counter shows the distinct colours used (each is
// a press pass); the `max_vinyl_colors` cap (Q8, a Setting) is surfaced when reached — the server +
// T5 validator remain the authority. Colours accrue once the text tool (T10) paints objects.
export function VinylPalette() {
  const t = useTranslations("Configurator");
  const locale = useLocale() as Locale;
  const colors = useQuery(vinylColorsQuery(locale));
  const config = useQuery(configQuery(locale));
  const usedColors = useConfiguratorStore((state) => state.usedColors);
  const activeColor = useConfiguratorStore((state) => state.activeColor);
  const setActiveColor = useConfiguratorStore((state) => state.setActiveColor);

  const max = config.data?.max_vinyl_colors ?? 0;
  const usedCount = usedColors.length;
  const atCap = max > 0 && usedCount >= max;

  return (
    <section aria-labelledby="vinyl-heading" className="space-y-2">
      <h2 id="vinyl-heading" className="text-sm font-medium">
        {t("vinyl.title")}
      </h2>
      {colors.isPending ? (
        <p className="text-sm text-neutral-500">{t("stolePicker.loading")}</p>
      ) : colors.isError ? (
        <p role="alert" className="text-sm text-red-600">
          {t("stolePicker.error")}
        </p>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {colors.data.colors.map((color) => {
            const inStock = color.stock_length_mm > 0;
            const selected = activeColor?.toLowerCase() === color.hex.toLowerCase();
            return (
              <li key={color.id}>
                <button
                  type="button"
                  disabled={!inStock}
                  aria-disabled={!inStock}
                  aria-pressed={selected}
                  title={inStock ? color.name : t("vinyl.outOfStock")}
                  onClick={() => inStock && setActiveColor(color.hex)}
                  className={`flex w-16 flex-col items-center gap-1 rounded-md border p-2 ${
                    selected ? "border-neutral-900 ring-2 ring-neutral-900" : "border-neutral-300"
                  } ${inStock ? "" : "cursor-not-allowed opacity-40"}`}
                >
                  <span
                    className="inline-block h-6 w-6 rounded-full border"
                    style={{ backgroundColor: color.hex }}
                    aria-hidden
                  />
                  <span className="text-xs">{color.name}</span>
                  {!inStock && (
                    <span className="text-[10px] text-neutral-500">{t("vinyl.outOfStock")}</span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <p className="text-sm">{t("vinyl.counter", { count: usedCount })}</p>
      <p className="text-xs text-neutral-500">{t("vinyl.counterNote")}</p>
      {atCap && (
        <p role="alert" className="text-sm text-amber-700">
          {t("vinyl.max", { max })}
        </p>
      )}
    </section>
  );
}
