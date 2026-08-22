"use client";

import { useTranslations } from "next-intl";

import { useConfiguratorStore } from "../../lib/store/configurator";

// Sublimation colour control (SPEC §5.1): a full hex/RGB picker (sublimation can print any colour)
// plus the persistent note that screen colours are approximate versus printed output. The selected
// colour is held in the store for T10's text tool to paint with; nothing is priced here (Rule 2).
// The default is the picker's initial value, not a rule colour.
const DEFAULT_COLOR = "#000000";

export function SublimationColor() {
  const t = useTranslations("Configurator");
  const activeColor = useConfiguratorStore((state) => state.activeColor);
  const setActiveColor = useConfiguratorStore((state) => state.setActiveColor);
  const value = activeColor ?? DEFAULT_COLOR;

  return (
    <section aria-labelledby="sublimation-heading" className="space-y-2">
      <h2 id="sublimation-heading" className="text-sm font-medium">
        {t("color.title")}
      </h2>
      <div className="flex items-center gap-2">
        <input
          type="color"
          value={value}
          onChange={(event) => setActiveColor(event.target.value)}
          aria-label={t("color.pick")}
          className="h-9 w-12 rounded border"
        />
        <input
          type="text"
          value={value}
          onChange={(event) => setActiveColor(event.target.value)}
          aria-label={t("color.hex")}
          className="w-28 rounded border px-2 py-1 text-sm"
        />
      </div>
      <p className="text-xs text-neutral-500">{t("sublimation.note")}</p>
    </section>
  );
}
