"use client";

import { useEffect } from "react";
import { useLocale, useTranslations } from "next-intl";

import { stolesQuery } from "../../lib/api/queries";
import {
  coloursForStyle,
  findPair,
  isAvailable,
  pairOfStole,
  styleById,
} from "../../lib/configurator/catalogue";
import { useQuery } from "@tanstack/react-query";
import { useConfiguratorStore } from "../../lib/store/configurator";
import type { Locale } from "../../i18n/routing";

// The two product pickers (SPEC §5.1; product owner 2026-08-28): **style** and **colour**, chosen
// independently, resolving to the one matrix cell the quote and the design name.
//
// Style is picked first and decides the panel set the canvas opens with — three buttons, not the
// twelve swatches that modelling each cut as its own colour row produced. Both lists come straight
// from the read API (Rule 4), so a cut or a colour the shop adds appears with no code change (§15).
//
// **Availability is the presence of a cell**, so a colour the chosen style is not offered in renders
// disabled rather than being hidden: the customer can see the shop sells that colour, just not in
// this cut, which is the more useful thing to know.

export function StylePicker() {
  const t = useTranslations("Configurator.stylePicker");
  const locale = useLocale() as Locale;
  const stoles = useQuery(stolesQuery(locale));
  const selectedStyleId = useConfiguratorStore((state) => state.selectedStyleId);
  const selectStyle = useConfiguratorStore((state) => state.selectStyle);

  if (stoles.isPending) return <PickerNotice message={t("loading")} />;
  if (stoles.isError) return <PickerNotice message={t("error")} alert />;

  return (
    <section aria-labelledby="style-picker-heading" className="space-y-2">
      <h2 id="style-picker-heading" className="text-sm font-medium">
        {t("title")}
      </h2>
      <ul className="flex flex-wrap gap-2">
        {stoles.data.styles.map((style) => {
          const selected = style.id === selectedStyleId;
          return (
            <li key={style.id}>
              <button
                type="button"
                onClick={() => selectStyle(style.id)}
                aria-pressed={selected}
                className={`rounded-md border px-3 py-2 text-start text-sm ${
                  selected ? "border-neutral-900 ring-2 ring-neutral-900" : "border-neutral-300"
                }`}
              >
                <span className="block">{style.name}</span>
                {/* How many places this cut prints — the difference the customer is choosing. */}
                <span className="block text-xs text-neutral-500">
                  {t("panelCount", { count: style.panels.length })}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function ColourPicker() {
  const t = useTranslations("Configurator.stolePicker");
  const locale = useLocale() as Locale;
  const stoles = useQuery(stolesQuery(locale));
  const selectedStyleId = useConfiguratorStore((state) => state.selectedStyleId);
  const selectedColourId = useConfiguratorStore((state) => state.selectedColourId);
  const selectColour = useConfiguratorStore((state) => state.selectColour);
  const selectStyle = useConfiguratorStore((state) => state.selectStyle);
  const selectedStoleId = useConfiguratorStore((state) => state.selectedStoleId);
  const resolveStole = useConfiguratorStore((state) => state.resolveStole);

  const catalogue = stoles.data;

  // Keep the resolved matrix cell in step with the two halves, and repair a selection the customer
  // cannot hold: switching to a cut their colour is not offered in moves them to the first colour
  // that *is*, rather than leaving them on a pair that cannot be quoted. The store holds no third
  // piece of state to drift — `selectedStoleId` is only ever written from here.
  useEffect(() => {
    if (!catalogue) return;

    // Resume: a saved design names only the pair's id, so the two pickers are restored from it the
    // moment the catalogue arrives. Runs before the derivation below, because until it has the
    // halves are null and there is nothing to derive from.
    if (selectedStyleId === null && selectedStoleId !== null) {
      const pair = pairOfStole(catalogue, selectedStoleId);
      if (pair) {
        selectStyle(pair.styleId);
        selectColour(pair.colourId);
        return;
      }
    }

    const style = styleById(catalogue, selectedStyleId);
    if (!style) return;

    const available = coloursForStyle(catalogue, style.id);
    if (available.length === 0) {
      resolveStole(null);
      return;
    }
    const colourId =
      selectedColourId !== null && isAvailable(catalogue, style.id, selectedColourId)
        ? selectedColourId
        : available[0].id;
    if (colourId !== selectedColourId) selectColour(colourId);
    resolveStole(findPair(catalogue, style.id, colourId)?.id ?? null);
  }, [
    catalogue,
    selectedStyleId,
    selectedColourId,
    selectedStoleId,
    selectStyle,
    selectColour,
    resolveStole,
  ]);

  if (stoles.isPending) return <PickerNotice message={t("loading")} />;
  if (stoles.isError) return <PickerNotice message={t("error")} alert />;

  return (
    <section aria-labelledby="stole-picker-heading" className="space-y-2">
      <h2 id="stole-picker-heading" className="text-sm font-medium">
        {t("title")}
      </h2>
      <ul className="flex flex-wrap gap-2">
        {stoles.data.colours.map((colour) => {
          const selected = colour.id === selectedColourId;
          const available = isAvailable(stoles.data, selectedStyleId, colour.id);
          return (
            <li key={colour.id}>
              <button
                type="button"
                onClick={() => selectColour(colour.id)}
                aria-pressed={selected}
                disabled={!available}
                // A colour the chosen cut is not offered in: shown, greyed, and named as such,
                // rather than vanishing from a list the customer was just looking at.
                title={available ? undefined : t("unavailableInStyle")}
                className={`flex items-center gap-2 rounded-md border px-3 py-2 text-sm ${
                  selected ? "border-neutral-900 ring-2 ring-neutral-900" : "border-neutral-300"
                } ${available ? "" : "cursor-not-allowed opacity-40"}`}
              >
                <span
                  className="inline-block h-5 w-5 rounded-full border"
                  style={{ backgroundColor: colour.hex }}
                  aria-hidden
                />
                <span>{colour.name}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function PickerNotice({ message, alert = false }: { message: string; alert?: boolean }) {
  return alert ? (
    <p role="alert" className="text-sm text-red-600">
      {message}
    </p>
  ) : (
    <p className="text-sm text-neutral-500">{message}</p>
  );
}
