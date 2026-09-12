"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useMemo, useState } from "react";

import { SettingRow } from "./SettingRow";
import { adminSettingsQuery } from "../../../lib/api/queries";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";

// The shop's own configuration (SPEC §11 extension, T29).
//
// Sixteen of these rows ship at zero or blank because only the shop can know them — the platen
// ceiling, the weeding minimum, the legible text height, the sublimation correction — and five
// gap-register entries disposed of real requirements with "the shop sets a row" while there was no
// way for the shop to set one. This is that way.
//
// **Grouped by key prefix, which is the shop's own vocabulary rather than a taxonomy invented
// here.** `pricing.*`, `production.*`, `configurator.*` already name what they affect, so the
// grouping needs no table to maintain and a new row appears in the right place on its own.
//
// The unset-first filter exists because that is the launch question: sixty-three rows is a wall,
// and "what has nobody filled in yet" is the one view that answers *are we ready to sell*.
// `docs/LAUNCH_SETTINGS.md` carries how to measure each of them.
export function SettingsScreen() {
  const t = useTranslations("AdminSettings");
  const errorMessage = useApiErrorMessage("AdminSettings.errors");
  const { data, isPending, isError, error } = useQuery(adminSettingsQuery());
  const [unsetOnly, setUnsetOnly] = useState(false);

  // A row nobody has supplied: zero, empty, or an empty JSON map. Deliberately not "equals its
  // seeded default" — the seed is not on this side of the wire, and a shop that measured its
  // platen at exactly the seeded value has still answered the question.
  const isUnset = (value: string) => {
    const trimmed = value.trim();
    return trimmed === "" || trimmed === "0" || trimmed === "{}";
  };

  const groups = useMemo(() => {
    const rows = (data?.settings ?? []).filter((s) => !unsetOnly || isUnset(s.value));
    const byPrefix = new Map<string, typeof rows>();
    for (const row of rows) {
      const prefix = row.key.split(".")[0] ?? row.key;
      const bucket = byPrefix.get(prefix);
      if (bucket) {
        bucket.push(row);
      } else {
        byPrefix.set(prefix, [row]);
      }
    }
    return [...byPrefix.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [data, unsetOnly]);

  const unsetCount = (data?.settings ?? []).filter((s) => isUnset(s.value)).length;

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
    <main className="p-6">
      <h1 className="mb-2 text-2xl font-bold">{t("title")}</h1>
      <p className="mb-4 max-w-prose text-sm text-gray-600">{t("intro")}</p>

      <label className="mb-6 flex items-center gap-2">
        <input
          type="checkbox"
          checked={unsetOnly}
          onChange={(event) => setUnsetOnly(event.target.checked)}
        />
        <span className="text-sm">{t("unsetOnly", { count: unsetCount })}</span>
      </label>

      {groups.length === 0 ? (
        <p>{t("noneMatch")}</p>
      ) : (
        groups.map(([prefix, rows]) => (
          <section key={prefix} className="mb-8">
            <h2 className="mb-1 text-lg font-semibold" dir="ltr">
              {prefix}
            </h2>
            <ul>
              {rows.map((row) => (
                <SettingRow key={row.key} setting={row} />
              ))}
            </ul>
          </section>
        ))
      )}
    </main>
  );
}
