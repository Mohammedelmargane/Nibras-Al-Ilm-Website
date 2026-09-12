import { z } from "zod";

import { apiFetch } from "./client";
import { CSRF_HEADER } from "./auth";

// Zod mirror of the admin settings contract (backend/app/schemas/admin_setting.py) — the surface
// that lets the shop supply the numbers only it can know: the platen ceiling, the weeding minimum,
// the sublimation correction, the surcharges, the bank details.
//
// **`kind` is the server's answer, not a guess from the key name.** It is what lets the screen
// render a number field for a fee, a checkbox for `mirror_cut` and a textarea for a JSON map,
// rather than one text box for sixty-three rows of different shapes. Matching on key prefixes here
// would put a second copy of that classification in the client, free to drift from the one the
// server validates against.
//
// **`editable: false` rows are shown, not filtered.** They are the structural rows a developer
// owns — the currency scale, the upload allowlist, the §7 limits — and the shop seeing the value
// beside "a developer changes this" is more useful than a row that appears not to exist.

export const settingKinds = [
  "integer",
  "decimal",
  "boolean",
  "text",
  "json_object",
  "timezone",
  "csv_integers",
] as const;

export const settingKindSchema = z.enum(settingKinds);
export type SettingKind = z.infer<typeof settingKindSchema>;

export const settingSchema = z.object({
  key: z.string(),
  // Always a string on the wire, whatever the kind: `Setting.value` is a text column and the
  // server normalises on the way in, so the client is never asked to guess whether a fee travels
  // as 25000 or "25000".
  value: z.string(),
  // Shipped with the code and overwritten by `make seed`, so it is documentation rather than shop
  // content — displayed, never posted back.
  description: z.string().nullable(),
  kind: settingKindSchema,
  editable: z.boolean(),
});

export const settingListSchema = z.object({
  settings: z.array(settingSchema),
});

export type Setting = z.infer<typeof settingSchema>;

export function listSettings(): Promise<z.infer<typeof settingListSchema>> {
  return apiFetch("/admin/settings", settingListSchema);
}

// `PUT`, because the row has exactly one field the shop owns: the request carries its whole
// editable state and is idempotent. The response is the **stored** value, so a normalisation the
// server applied (`" 15 "` → `"15"`, `"TRUE"` → `"true"`) is what the screen shows afterwards —
// the shop sees what was saved rather than what it typed.
export function updateSetting(key: string, value: string, csrfToken: string): Promise<Setting> {
  return apiFetch(`/admin/settings/${encodeURIComponent(key)}`, settingSchema, {
    method: "PUT",
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify({ value }),
  });
}
