import { z } from "zod";

import { API_BASE_URL, ApiError, apiFetch, extractCode, queryString } from "./client";
import { CSRF_HEADER } from "./auth";

// Zod mirrors of the T10 production contract (backend/app/schemas/production.py) — the staff side
// of the §6 manufacturing pipeline: enqueue generation, poll the job, list the stored artefacts,
// download them as one ZIP (§11 "one-click production file generation and ZIP download").
//
// **No artefact carries an address.** §13.5: "Production files are never publicly reachable." A row
// arrives described (kind, colour, timestamp) and identified (`id`), and the bytes come from
// `/admin/orders/{order}/production-files/{id}` behind the staff role check. So every file here is
// fetched with credentials and handed to the browser as an object URL — never linked to directly.
// They are still server-rendered at true physical dimensions and are the print contract (Rule 1);
// the client displays them and never reconstructs one.

// The six ProductionFileKind values. A structural enum mirror like admin-orders.ts ORDER_STATUSES
// — Rule 4 governs colours/methods/prices, not the fixed artefact taxonomy §6 defines. Used only to
// order the list; the labels come from message files.
export const PRODUCTION_FILE_KINDS = [
  "proof",
  "job_sheet",
  "master_index",
  "sublimation_transfer",
  "vinyl_cut",
  "weeding_guide",
] as const;

export type ProductionFileKind = (typeof PRODUCTION_FILE_KINDS)[number];

// RQ statuses that mean "still working" — the file list polls while the job is in one of these.
const PENDING_JOB_STATUSES = ["queued", "started", "deferred", "scheduled"];

export const productionJobSchema = z.object({
  order_number: z.string(),
  job_id: z.string().nullable(),
  // Null when the queue has forgotten the job (RQ expires finished ones) — not an error.
  status: z.string().nullable(),
});

export const productionFileSchema = z.object({
  // The whole handle: useless without a staff session, which is the point (§13.5).
  id: z.number().int(),
  kind: z.string(),
  // Set only on the per-colour vinyl cut files (§6 — one SVG per distinct colour).
  color_hex: z.string().nullable(),
  generated_at: z.string(),
  // Which graduate this artefact is for (§7 item 6). Both null on the order-level documents — the
  // proof, the job sheet and the master index cover the whole set (phase-6 Q15) — and on every
  // artefact of an ordinary single-garment order. `unit_folder` is the ZIP's own directory name,
  // composed **server-side** with the order's padding width, so the panel's group heading and the
  // archive a staff member has open cannot disagree. A layout name, not an address (§13.5): the
  // bytes still come from the by-id download below.
  unit_index: z.number().int().nullable(),
  unit_folder: z.string().nullable(),
});

export const productionFileListSchema = z.object({
  order_number: z.string(),
  files: z.array(productionFileSchema),
  job_id: z.string().nullable(),
  job_status: z.string().nullable(),
});

export type ProductionJob = z.infer<typeof productionJobSchema>;
export type ProductionFile = z.infer<typeof productionFileSchema>;
export type ProductionFileList = z.infer<typeof productionFileListSchema>;

export function isJobPending(status: string | null | undefined): boolean {
  return status !== null && status !== undefined && PENDING_JOB_STATUSES.includes(status);
}

// Enqueue generation for an order (§6). **409 `production.proof_not_approved` unless the customer
// has approved the proof** (§8) — the gate is enforced at the boundary *and* inside the worker
// service, so a UI that never sends this request is a convenience, never the protection.
export function enqueueProductionFiles(
  orderNumber: string,
  csrfToken: string,
): Promise<ProductionJob> {
  return apiFetch(
    `/admin/orders/${encodeURIComponent(orderNumber)}/production-files`,
    productionJobSchema,
    { method: "POST", headers: { [CSRF_HEADER]: csrfToken } },
  );
}

// List an order's stored artefacts. `jobId` is the id handed back by the POST, replayed so the
// server can report that job's status — it keeps no job bookkeeping of its own.
export function listProductionFiles(
  orderNumber: string,
  jobId: string | null,
): Promise<ProductionFileList> {
  return apiFetch(
    `/admin/orders/${encodeURIComponent(orderNumber)}/production-files${queryString({
      job_id: jobId ?? undefined,
    })}`,
    productionFileListSchema,
  );
}

// Pull the filename out of `Content-Disposition`, falling back to what the caller suggests. Not
// user-facing copy (it is a file name the backend chose), so it is not a message-file string.
function filenameFrom(disposition: string | null, fallback: string): string {
  const match = disposition?.match(/filename="?([^";]+)"?/);
  return match ? match[1] : fallback;
}

// Fetch one production artefact with the staff session attached. The shared half of every call
// below: production files have no public address (§13.5), so the browser cannot reach one with a
// bare `<a href>` — and would not want to, because `apiFetch` only speaks JSON and a link would
// render the backend's 404 as a raw JSON page instead of a localized message. Failures stay on the
// ApiError path with every other call.
async function fetchArtefact(path: string): Promise<Response> {
  const response = await fetch(`${API_BASE_URL}${path}`, { credentials: "include" });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, extractCode(body));
  }
  return response;
}

// Hand a fetched blob to the browser as a download. The object URL is same-origin, so the
// `download` attribute is honoured even though the API is not.
function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}

// Download every artefact as one ZIP (§6, §11).
export async function downloadProductionZip(orderNumber: string): Promise<void> {
  const response = await fetchArtefact(
    `/admin/orders/${encodeURIComponent(orderNumber)}/production-files.zip`,
  );
  saveBlob(
    await response.blob(),
    filenameFrom(response.headers.get("Content-Disposition"), `${orderNumber}-production.zip`),
  );
}

// Download one artefact (§11 "open file"). The backend names it after its ZIP member path, so a
// saved file still says which order, item and graduate it belongs to.
export async function downloadProductionFile(
  orderNumber: string,
  fileId: number,
): Promise<void> {
  const response = await fetchArtefact(
    `/admin/orders/${encodeURIComponent(orderNumber)}/production-files/${fileId}`,
  );
  saveBlob(
    await response.blob(),
    filenameFrom(response.headers.get("Content-Disposition"), `${orderNumber}-${fileId}`),
  );
}

// An object URL for one artefact, for the panel's inline proof preview. The caller **must**
// `URL.revokeObjectURL` it when the preview goes away, or every poll of the file list leaks a PDF.
export async function productionFileObjectUrl(
  orderNumber: string,
  fileId: number,
): Promise<string> {
  const response = await fetchArtefact(
    `/admin/orders/${encodeURIComponent(orderNumber)}/production-files/${fileId}`,
  );
  return URL.createObjectURL(await response.blob());
}
