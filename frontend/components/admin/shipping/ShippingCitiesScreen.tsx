"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";

import {
  createShippingCity,
  deleteShippingCity,
  updateShippingCity,
  type ShippingCity,
  type ShippingCityInput,
} from "../../../lib/api/admin-shipping";
import { adminShippingCitiesQuery } from "../../../lib/api/queries";
import { majorToMinorUnits, minorUnitsToMajor } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";

// The delivery-city table (SPEC §10 zones × rates, §11 extension, T42): every city the shop delivers
// to and the fee the customer pays for it, edited in place. The checkout's city list is this table.
//
// **The fee is typed in LYD and sent as integer dirham** (§2) — the one conversion this screen makes,
// the same one every other admin money field makes, and not arithmetic on a price (Rule 2). Each row
// saves on its own and shows what the server stored. "Any other city" is listed last and can be
// renamed and re-priced but not switched off or deleted; the server enforces that, the screen only
// stops offering it. Strings from message files (§12); logical Tailwind only (Rule 5).

type Draft = { name_ar: string; name_en: string; fee: string; is_active: boolean };

const EMPTY_DRAFT: Draft = { name_ar: "", name_en: "", fee: "", is_active: true };

function draftOf(city: ShippingCity): Draft {
  return {
    name_ar: city.name_ar,
    name_en: city.name_en,
    fee: String(minorUnitsToMajor(city.fee)),
    is_active: city.is_active,
  };
}

/** The request body, or null while a name is blank or the fee is not a non-negative amount. */
function toInput(draft: Draft): ShippingCityInput | null {
  const fee = majorToMinorUnits(draft.fee);
  const name_ar = draft.name_ar.trim();
  const name_en = draft.name_en.trim();
  if (Number.isNaN(fee) || name_ar === "" || name_en === "") {
    return null;
  }
  return { name_ar, name_en, fee, is_active: draft.is_active };
}

const INPUT = "w-full rounded border px-2 py-1 disabled:opacity-40";
const BUTTON = "rounded border px-3 py-1 text-sm disabled:opacity-40";

export function ShippingCitiesScreen() {
  const t = useTranslations("AdminShipping");
  const errorMessage = useApiErrorMessage("AdminShipping.errors");
  const { data, isPending, isError, error } = useQuery(adminShippingCitiesQuery());

  if (isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }
  if (isError) {
    return (
      <p className="p-6 text-red-600" role="alert">
        {errorMessage(error)}
      </p>
    );
  }

  return (
    <main className="space-y-6 p-6">
      <div>
        <h1 className="mb-2 text-2xl font-bold">{t("title")}</h1>
        <p className="max-w-prose text-sm text-gray-600">{t("intro")}</p>
      </div>

      <NewCityForm />

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b">
              <th className="py-2 pe-2 text-start">{t("nameAr")}</th>
              <th className="py-2 pe-2 text-start">{t("nameEn")}</th>
              <th className="py-2 pe-2 text-start">{t("fee")}</th>
              <th className="py-2 pe-2 text-start">{t("active")}</th>
              <th className="py-2 text-start">{t("actions")}</th>
            </tr>
          </thead>
          <tbody>
            {data.cities.map((city) => (
              <CityRow key={city.id} city={city} />
            ))}
          </tbody>
        </table>
      </div>
    </main>
  );
}

function NewCityForm() {
  const t = useTranslations("AdminShipping");
  const errorMessage = useApiErrorMessage("AdminShipping.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);

  const create = useMutation({
    mutationFn: (input: ShippingCityInput) => createShippingCity(input, csrfToken ?? ""),
    onSuccess: async () => {
      setDraft(EMPTY_DRAFT);
      await queryClient.invalidateQueries({ queryKey: ["admin-shipping-cities"] });
    },
  });

  const input = toInput(draft);
  const disabled = csrfToken === null || create.isPending;
  const set = (patch: Partial<Draft>) => setDraft({ ...draft, ...patch });

  return (
    <section className="space-y-3 rounded border p-4">
      <h2 className="font-semibold">{t("addTitle")}</h2>
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="block text-sm">
          <span className="mb-1 block">{t("nameAr")}</span>
          <input
            value={draft.name_ar}
            dir="rtl"
            disabled={disabled}
            onChange={(event) => set({ name_ar: event.target.value })}
            className={INPUT}
          />
        </label>
        <label className="block text-sm">
          <span className="mb-1 block">{t("nameEn")}</span>
          <input
            value={draft.name_en}
            dir="ltr"
            disabled={disabled}
            onChange={(event) => set({ name_en: event.target.value })}
            className={INPUT}
          />
        </label>
        <label className="block text-sm">
          <span className="mb-1 block">{t("fee")}</span>
          <input
            type="number"
            min="0"
            step="0.001"
            value={draft.fee}
            dir="ltr"
            disabled={disabled}
            onChange={(event) => set({ fee: event.target.value })}
            className={INPUT}
          />
        </label>
      </div>
      <button
        type="button"
        onClick={() => input && create.mutate(input)}
        disabled={disabled || input === null}
        className={BUTTON}
      >
        {create.isPending ? t("adding") : t("add")}
      </button>
      {create.isError && (
        <p className="text-sm text-red-600" role="alert">
          {errorMessage(create.error)}
        </p>
      )}
    </section>
  );
}

function CityRow({ city }: { city: ShippingCity }) {
  const t = useTranslations("AdminShipping");
  const errorMessage = useApiErrorMessage("AdminShipping.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(() => draftOf(city));
  const [saved, setSaved] = useState(false);
  const [confirming, setConfirming] = useState(false);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["admin-shipping-cities"] });

  const save = useMutation({
    mutationFn: (input: ShippingCityInput) => updateShippingCity(city.id, input, csrfToken ?? ""),
    onSuccess: async (fresh) => {
      // What the server stored — trimmed names, the fee in whole dirham — not what was typed.
      setDraft(draftOf(fresh));
      setSaved(true);
      await refresh();
    },
  });

  const remove = useMutation({
    mutationFn: () => deleteShippingCity(city.id, csrfToken ?? ""),
    onSuccess: refresh,
  });

  const stored = draftOf(city);
  const dirty =
    draft.name_ar !== stored.name_ar ||
    draft.name_en !== stored.name_en ||
    draft.fee !== stored.fee ||
    draft.is_active !== stored.is_active;
  const input = toInput(draft);
  const busy = save.isPending || remove.isPending;
  const disabled = csrfToken === null || busy;
  const failure = save.error ?? remove.error;

  const set = (patch: Partial<Draft>) => {
    setDraft({ ...draft, ...patch });
    setSaved(false);
  };

  return (
    <tr className="border-b align-top">
      <td className="py-2 pe-2">
        <input
          value={draft.name_ar}
          dir="rtl"
          aria-label={t("nameAr")}
          disabled={disabled}
          onChange={(event) => set({ name_ar: event.target.value })}
          className={INPUT}
        />
        {city.is_other && <p className="mt-1 max-w-xs text-xs text-gray-600">{t("otherHint")}</p>}
      </td>
      <td className="py-2 pe-2">
        <input
          value={draft.name_en}
          dir="ltr"
          aria-label={t("nameEn")}
          disabled={disabled}
          onChange={(event) => set({ name_en: event.target.value })}
          className={INPUT}
        />
      </td>
      <td className="py-2 pe-2">
        <input
          type="number"
          min="0"
          step="0.001"
          value={draft.fee}
          dir="ltr"
          aria-label={t("fee")}
          disabled={disabled}
          onChange={(event) => set({ fee: event.target.value })}
          className={INPUT}
        />
      </td>
      <td className="py-2 pe-2">
        <input
          type="checkbox"
          checked={draft.is_active}
          aria-label={t("active")}
          disabled={disabled || city.is_other}
          onChange={(event) => set({ is_active: event.target.checked })}
        />
      </td>
      <td className="space-y-1 py-2">
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => input && save.mutate(input)}
            disabled={disabled || !dirty || input === null}
            className={BUTTON}
          >
            {save.isPending ? t("saving") : t("save")}
          </button>
          {!city.is_other &&
            (confirming ? (
              <>
                <button
                  type="button"
                  onClick={() => remove.mutate()}
                  disabled={disabled}
                  className={`${BUTTON} border-red-600 text-red-700`}
                >
                  {t("confirmDelete")}
                </button>
                <button type="button" onClick={() => setConfirming(false)} className={BUTTON}>
                  {t("cancel")}
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => setConfirming(true)}
                disabled={disabled}
                className={BUTTON}
              >
                {t("delete")}
              </button>
            ))}
        </div>
        {confirming && <p className="max-w-xs text-xs text-gray-600">{t("deleteWarning")}</p>}
        {saved && !dirty && !save.isError && (
          <p className="text-xs text-green-700">{t("savedNotice")}</p>
        )}
        {failure && (
          <p className="text-xs text-red-600" role="alert">
            {errorMessage(failure)}
          </p>
        )}
      </td>
    </tr>
  );
}
