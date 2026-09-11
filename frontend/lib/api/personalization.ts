import { z } from "zod";

import { apiFetch, queryString } from "./client";
import { CSRF_HEADER } from "./auth";

// Zod mirror + fetchers for the §7 class-roster API (backend/app/schemas/personalization.py,
// Phase-6 T5). A **set** is one master design plus a table of graduates; a **row** is that
// graduate's field values and the server's verdict on them.
//
// Only the representative's own routes are mirrored here. The public `/class/{token}` shapes a
// classmate sees are a different audience with a deliberately narrower view (Q12) and land with
// the page that opens them (T14).
//
// **Rule 3 lives in what is absent.** No row carries substituted text, a font size or a price: a
// row is *values*, the canvas that reaches a print file is built server-side at checkout, and the
// fitted size is the server's own harfbuzz measurement. **Rule 2:** nothing in this module, and
// nothing that consumes it, computes a price — a personalised line's quantity is the row count and
// the server derives it. **Rule 4:** the field keys come off the set, never a list in TypeScript.

// One thing wrong with one row, in one field (§7 item 3). `severity` is phase-6 Q9's two tiers: a
// `warning` is a shrink the representative may accept, an `error` stops the order.
export const rowIssueSchema = z.object({
  code: z.string(),
  severity: z.enum(["warning", "error"]),
  field: z.string(),
  object_index: z.number().int(),
  // The glyphs the chosen font cannot draw — the honest answer to §7's "characters unsupported by
  // the chosen font", rather than a generic failure nobody can act on.
  characters: z.array(z.string()),
  fitted_size_mm: z.number().nullable(),
  required_size_mm: z.number().nullable(),
  // How far this name's ink would fall outside the print area (phase-7 T1) — "outside" and
  // "outside by a tenth of a millimetre" call for different actions from whoever reads the table.
  off_panel_mm: z.number().nullable(),
});

export type RowIssue = z.infer<typeof rowIssueSchema>;

export const personalizationRowSchema = z.object({
  row_index: z.number().int(),
  values: z.record(z.string(), z.string()),
  source: z.enum(["import", "inline", "self_service"]).nullable(),
  status: z.enum(["ok", "warning", "error"]),
  blocks_checkout: z.boolean(),
  issues: z.array(rowIssueSchema),
  // Master object index → the size that object is pressed at for this row (Q10, auto-shrink never
  // grow); an absent index means the master's own size stands. JSON object keys are strings even
  // though the server keys them by integer index. Nothing in the table reads this — it is what the
  // per-row preview draws with (T13) — and it is mirrored because this is the wire contract.
  fitted_sizes: z.record(z.string(), z.number()),
  // Same index space, one dimension over: the box width that object gets for this row (T16). It is
  // why the preview draws a long name on the line the press will print it on instead of wrapping it
  // at whatever width the master's placeholder happened to need.
  fitted_widths: z.record(z.string(), z.number()),
  // Null until checkout materialises the derived design (Q6). A row that has been ordered is not a
  // row the table may still edit.
  design_id: z.string().nullable(),
});

export type PersonalizationRow = z.infer<typeof personalizationRowSchema>;

export const personalizationSetSchema = z.object({
  id: z.string(),
  master_design_id: z.string(),
  // The **set's own** class-link credential, never the master design's (Q11). Unused until T14
  // builds the page it opens.
  share_token: z.string(),
  entries_open: z.boolean(),
  // The master's marked fields, in canvas order — the table's columns and the only keys a row may
  // carry. Read off the master by the server, so this is the authority the table is built from.
  fields: z.array(z.string()),
  row_count: z.number().int(),
  created_at: z.string(),
  updated_at: z.string(),
});

export type PersonalizationSet = z.infer<typeof personalizationSetSchema>;

// The same shape, listed. One mirror for one roster and for many, like `fontListSchema`.
export const personalizationSetListSchema = z.array(personalizationSetSchema);

// `flagged_count` and `blocks_checkout` are the server's own counts. They are derivable from
// `rows` and are returned anyway so no client re-derives the rule that an empty cell blocks and a
// shrink does not (Rule 3) — the table prints these numbers, it does not count them.
const tableShape = {
  fields: z.array(z.string()),
  rows: z.array(personalizationRowSchema),
  row_count: z.number().int(),
  flagged_count: z.number().int(),
  blocks_checkout: z.boolean(),
};

export const personalizationRowsSchema = z.object({
  set_id: z.string(),
  ...tableShape,
});

export type PersonalizationRows = z.infer<typeof personalizationRowsSchema>;

// A parsed class list, measured but **not saved** (Q16). The representative reviews it and commits
// it with `replacePersonalizationRows`; nothing about the set has changed when this arrives.
// `source_format` is what the **bytes** turned out to be, which is not necessarily what the
// filename claimed (§13.6).
export const importPreviewSchema = z.object({
  source_format: z.enum(["csv", "xlsx"]),
  ...tableShape,
});

export type ImportPreview = z.infer<typeof importPreviewSchema>;

// How a table is written: `inline` was typed into the table, `import` was reviewed off a file.
// `self_service` is deliberately absent — a classmate's own submission arrives through the class
// link, never through the representative's table.
export type RowsSource = "inline" | "import";

// JSON mutation with the CSRF token replayed in the configured header (§13.7), like
// lib/api/designs.ts.
function jsonInit(method: string, csrfToken: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrfToken },
    body: JSON.stringify(body),
  };
}

// Open a roster against a master design this session owns (§7 item 1). The master's id is the
// **entire** payload: the field keys are read off its canvas server-side, never declared here. A
// master with no marked field is refused with `personalization.master_has_no_fields`.
export function createPersonalizationSet(
  masterDesignId: string,
  csrfToken: string,
): Promise<PersonalizationSet> {
  return apiFetch(
    "/personalization-sets",
    personalizationSetSchema,
    jsonInit("POST", csrfToken, { master_design_id: masterDesignId }),
  );
}

// The rosters this session already opened against one master (phase-7 T23) — **oldest first**, the
// order the server decided, because the first roster is the one holding the names and the one whose
// class link the graduates were given.
//
// This is the question the editor asks before creating one. A set id lives in the configurator
// store only as long as the page does, so without this a reload followed by a second click on
// "class list" opened an empty roster beside the sixty names already typed. Owner-scoped on the
// **master**: a design this session does not own answers the same generic 404 as a missing one,
// never an empty list. A master with no roster yet answers `[]`, which is what `create` is for.
export function listPersonalizationSets(masterDesignId: string): Promise<PersonalizationSet[]> {
  return apiFetch(
    `/personalization-sets${queryString({ master_design_id: masterDesignId })}`,
    personalizationSetListSchema,
  );
}

// The roster's own facts — its master, its class link, its size. Owner-scoped: a set this session
// does not own answers the same 404 as a missing one.
export function getPersonalizationSet(setId: string): Promise<PersonalizationSet> {
  return apiFetch(
    `/personalization-sets/${encodeURIComponent(setId)}`,
    personalizationSetSchema,
  );
}

// The stored table, **re-measured** (§7 item 3). Not a cheap read: a verdict pass shapes every name
// against the master's panel geometry, which is why the route is rate-limited alongside the writes.
export function getPersonalizationRows(setId: string): Promise<PersonalizationRows> {
  return apiFetch(
    `/personalization-sets/${encodeURIComponent(setId)}/rows`,
    personalizationRowsSchema,
  );
}

// Replace the whole table and read back its verdicts (§7 item 2) — the set's one write path, for
// inline entry *and* for a reviewed import. Whole-table replace rather than per-row edits because
// the row cap, the verdicts and the line's quantity are all properties of the table as a unit.
export function replacePersonalizationRows(
  setId: string,
  rows: Record<string, string>[],
  source: RowsSource,
  csrfToken: string,
): Promise<PersonalizationRows> {
  return apiFetch(
    `/personalization-sets/${encodeURIComponent(setId)}/rows`,
    personalizationRowsSchema,
    jsonInit("PUT", csrfToken, { source, rows: rows.map((values) => ({ values })) }),
  );
}

// Parse an uploaded class list and hand it back for review — **nothing is committed** (Q16).
// Multipart, so no Content-Type header: the browser sets the boundary. The file is never read in
// the browser at all; the format is decided server-side by the leading bytes and never by the
// filename (§13.6), so a `.csv` that is really a workbook comes back as `xlsx`.
export function importPersonalizationRows(
  setId: string,
  file: File,
  csrfToken: string,
): Promise<ImportPreview> {
  const body = new FormData();
  body.append("file", file);
  return apiFetch(
    `/personalization-sets/${encodeURIComponent(setId)}/import`,
    importPreviewSchema,
    { method: "POST", headers: { [CSRF_HEADER]: csrfToken }, body },
  );
}
