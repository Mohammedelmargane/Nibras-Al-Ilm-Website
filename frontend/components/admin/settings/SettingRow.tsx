"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { updateSetting, type Setting } from "../../../lib/api/admin-settings";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";

// One `Setting` row, edited in place.
//
// **The input is chosen by the server's `kind`, not by the key name.** A fee gets a number field, a
// cutter flag a checkbox, a JSON swatch map a textarea. Matching on prefixes here would be a second
// copy of a classification the server already owns and validates against, free to drift from it.
//
// **The server is the authority on the value, and the row shows what it stored.** Every save
// replaces the local draft with the response, so a normalisation — `" 15 "` → `"15"`,
// `"TRUE"` → `"true"`, a re-serialised JSON map — is visible rather than leaving the shop looking
// at what it typed and believing that is what is saved. The `type="number"` inputs are a keyboard
// affordance only: `admin.setting_invalid` remains the real check, because a browser that ignores
// `step` is not a reason to store `0.8mm`.
//
// A blocked row renders read-only with the reason, rather than being hidden — see the API mirror.
export function SettingRow({ setting }: { setting: Setting }) {
  const t = useTranslations("AdminSettings");
  const errorMessage = useApiErrorMessage("AdminSettings.errors");
  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  const [draft, setDraft] = useState(setting.value);
  const [saved, setSaved] = useState(false);

  const mutation = useMutation({
    mutationFn: () => updateSetting(setting.key, draft, csrfToken ?? ""),
    onSuccess: async (fresh) => {
      // The stored value, which may differ from the draft — that is the point.
      setDraft(fresh.value);
      setSaved(true);
      await queryClient.invalidateQueries({ queryKey: ["admin-settings"] });
    },
  });

  const dirty = draft !== setting.value;
  const busy = mutation.isPending;
  const disabled = !setting.editable || csrfToken === null || busy;

  const onChange = (value: string) => {
    setDraft(value);
    setSaved(false);
  };

  const field = () => {
    if (setting.kind === "boolean") {
      return (
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={draft === "true"}
            disabled={disabled}
            onChange={(event) => onChange(event.target.checked ? "true" : "false")}
          />
          <span className="text-sm">{draft === "true" ? t("on") : t("off")}</span>
        </label>
      );
    }
    if (setting.kind === "json_object") {
      return (
        <textarea
          value={draft}
          disabled={disabled}
          dir="ltr"
          rows={3}
          onChange={(event) => onChange(event.target.value)}
          aria-label={setting.key}
          className="w-full rounded border px-2 py-1 font-mono text-xs"
        />
      );
    }
    const numeric = setting.kind === "integer" || setting.kind === "decimal";
    return (
      <input
        type={numeric ? "number" : "text"}
        // A decimal row is a millimetre or a gain, so thousandths; an integer row is dirham or a
        // count. Neither constrains the server, which re-parses whatever arrives.
        step={setting.kind === "decimal" ? "0.001" : numeric ? "1" : undefined}
        value={draft}
        disabled={disabled}
        dir="ltr"
        onChange={(event) => onChange(event.target.value)}
        aria-label={setting.key}
        className="w-full rounded border px-2 py-1 text-sm"
      />
    );
  };

  return (
    <li className="space-y-1 border-b py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <code className="text-xs font-semibold" dir="ltr">
          {setting.key}
        </code>
        <span className="text-xs text-gray-500">{t(`kinds.${setting.kind}`)}</span>
      </div>

      {setting.description && (
        <p className="max-w-prose text-xs text-gray-600">{setting.description}</p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-0 flex-1">{field()}</div>
        {setting.editable ? (
          <>
            <button
              type="button"
              onClick={() => mutation.mutate()}
              disabled={disabled || !dirty}
              className="rounded border px-3 py-1 text-sm disabled:opacity-40"
            >
              {busy ? t("saving") : t("save")}
            </button>
            {dirty && !busy && (
              <button
                type="button"
                onClick={() => onChange(setting.value)}
                className="rounded border px-3 py-1 text-sm"
              >
                {t("revert")}
              </button>
            )}
          </>
        ) : (
          <span className="text-xs text-gray-600">{t("developerOwned")}</span>
        )}
      </div>

      {saved && !dirty && !mutation.isError && (
        <p className="text-xs text-green-700">{t("savedNotice")}</p>
      )}
      {mutation.isError && (
        <p className="text-xs text-red-600" role="alert">
          {errorMessage(mutation.error)}
        </p>
      )}
    </li>
  );
}
