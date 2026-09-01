"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { configQuery, vinylColorsQuery } from "../../lib/api/queries";
import { isColorBlockedByCap } from "../../lib/canvas/color-cap";
import { useConfiguratorStore } from "../../lib/store/configurator";
import { useCanvasController } from "./CanvasControllerContext";
import type { Locale } from "../../i18n/routing";

// Vinyl palette (SPEC §5.1). The hex picker is **absent** — vinyl reproduces only stocked swatches.
// The grid is the `VinylColor` rows (Rule 4): in-stock (`stock_length_mm > 0`) are selectable,
// out-of-stock render greyed with a label. A live counter shows the distinct colours used (each is
// a press pass).
//
// **This is where the §5.1 cap is enforced**, because this is the only door a vinyl colour comes
// through: there is no hex picker for vinyl, so every fill and every §5.7 stroke the design can
// carry is an `activeColor` some swatch here put in the store. §5.1 says *block* the fifth colour,
// not warn about it — a swatch that would introduce one renders disabled and says why, and the
// `setActiveColor` handler re-checks against the **live** canvas so two quick paints inside one
// debounce interval cannot both slip past a stale count. A swatch already in the design is never
// blocked; repainting in a colour the design carries changes no count.
//
// The cap is a `Setting` (`configurator.max_vinyl_colors`, Q8) read through the config query — never
// a constant (Rule 4) — and the server's `design.too_many_colors` remains the authority. This makes
// the editor agree with it instead of discovering it one quote later.
export function VinylPalette() {
  const t = useTranslations("Configurator");
  const locale = useLocale() as Locale;
  const colors = useQuery(vinylColorsQuery(locale));
  const config = useQuery(configQuery(locale));
  const controllerRef = useCanvasController();
  const usedColors = useConfiguratorStore((state) => state.usedColors);
  const activeColor = useConfiguratorStore((state) => state.activeColor);
  const setActiveColor = useConfiguratorStore((state) => state.setActiveColor);

  const max = config.data?.max_vinyl_colors ?? 0;
  const usedCount = usedColors.length;
  const atCap = max > 0 && usedCount >= max;

  // What the *grid* draws: the store's debounced list, which is what makes this component re-render
  // when the canvas changes. Reading Fabric during render would be reaching across the boundary for
  // a number that arrives here on its own a moment later.
  const blockedInGrid = (hex: string) => isColorBlockedByCap(usedColors, hex, max);

  // What the *gesture* is decided on: the live canvas. Same rule, one debounce fresher — see
  // `CanvasController.usedColors`.
  const select = (hex: string) => {
    const live = controllerRef.current?.usedColors() ?? usedColors;
    if (isColorBlockedByCap(live, hex, max)) return;
    setActiveColor(hex);
  };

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
            // Two different refusals with two different explanations: the shop has none of this
            // vinyl, versus the design already carries as many colours as it may.
            const overCap = blockedInGrid(color.hex);
            const disabled = !inStock || overCap;
            return (
              <li key={color.id}>
                <button
                  type="button"
                  disabled={disabled}
                  aria-disabled={disabled}
                  aria-pressed={selected}
                  title={
                    !inStock
                      ? t("vinyl.outOfStock")
                      : overCap
                        ? t("vinyl.max", { max })
                        : color.name
                  }
                  onClick={() => !disabled && select(color.hex)}
                  className={`flex w-16 flex-col items-center gap-1 rounded-md border p-2 ${
                    selected ? "border-neutral-900 ring-2 ring-neutral-900" : "border-neutral-300"
                  } ${disabled ? "cursor-not-allowed opacity-40" : ""}`}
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
