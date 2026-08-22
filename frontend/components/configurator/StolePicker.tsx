"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { stolesQuery } from "../../lib/api/queries";
import { useConfiguratorStore } from "../../lib/store/configurator";
import type { Locale } from "../../i18n/routing";

// Stole picker (SPEC §5.1). The list comes straight from the T3 read API (Rule 4) — a stole row
// added to the DB appears here with no code change (§15). Selecting one writes `selectedStoleId`;
// the swatch fill is the stole's own `hex`, so it is an inline style (data-driven, not a hardcoded
// colour). Display only — no pricing here (Rule 2).
export function StolePicker() {
  const t = useTranslations("Configurator.stolePicker");
  const locale = useLocale() as Locale;
  const stoles = useQuery(stolesQuery(locale));
  const selectedStoleId = useConfiguratorStore((state) => state.selectedStoleId);
  const selectStole = useConfiguratorStore((state) => state.selectStole);

  return (
    <section aria-labelledby="stole-picker-heading" className="space-y-2">
      <h2 id="stole-picker-heading" className="text-sm font-medium">
        {t("title")}
      </h2>
      {stoles.isPending ? (
        <p className="text-sm text-neutral-500">{t("loading")}</p>
      ) : stoles.isError ? (
        <p role="alert" className="text-sm text-red-600">
          {t("error")}
        </p>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {stoles.data.stoles.map((stole) => {
            const selected = stole.id === selectedStoleId;
            return (
              <li key={stole.id}>
                <button
                  type="button"
                  onClick={() => selectStole(stole.id)}
                  aria-pressed={selected}
                  className={`flex items-center gap-2 rounded-md border px-3 py-2 text-sm ${
                    selected ? "border-neutral-900 ring-2 ring-neutral-900" : "border-neutral-300"
                  }`}
                >
                  <span
                    className="inline-block h-5 w-5 rounded-full border"
                    style={{ backgroundColor: stole.hex }}
                    aria-hidden
                  />
                  <span>{stole.name}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
