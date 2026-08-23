import { z } from "zod";

import { API_BASE_URL, ApiError, apiFetch, extractCode, queryString } from "./client";
import { CSRF_HEADER } from "./auth";

// Zod mirrors of the T10 production contract (backend/app/schemas/production.py) — the staff side
// of the §6 manufacturing pipeline: enqueue generation, poll the job, list the stored artefacts,
// download them as one ZIP (§11 "one-click production file generation and ZIP download").
//
// Every artefact reaches the client as a **URL** (`file_url`), never bytes (§13.3): these files are
// rendered server-side at true physical dimensions and are the print contract (Rule 1), so the
// browser links to them and never reconstructs one.

// The five ProductionFileKind values. A structural enum mirror like admin-orders.ts ORDER_STATUSES
// — Rule 4 governs colours/methods/prices, not the fixed artefact taxonomy §6 defines. Used only to
// order the list; the labels come from message files.
export const PRODUCTION_FILE_KINDS = [
  "proof",
  "job_sheet",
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
  id: z.number().int(),
  kind: z.string(),
  // Set only on the per-colour vinyl cut files (§6 — one SVG per distinct colour).
  color_hex: z.string().nullable(),
  file_url: z.string(),
  generated_at: z.string(),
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

// Pull the filename out of `Content-Disposition`, falling back to the order number. Not
// user-facing copy (it is a file name the backend chose), so it is not a message-file string.
function filenameFrom(disposition: string | null, orderNumber: string): string {
  const match = disposition?.match(/filename="?([^";]+)"?/);
  return match ? match[1] : `${orderNumber}-production.zip`;
}

// Download every artefact as one ZIP (§6, §11). Deliberately **not** a plain `<a href>` to the
// endpoint: `apiFetch` only speaks JSON, and a bare link would render the backend's 404
// `production.no_files` as a raw JSON page instead of a localized message. Fetching it here keeps
// the failure on the ApiError path with every other call, and the blob is same-origin so the
// `download` attribute is honoured even though the API is not.
export async function downloadProductionZip(orderNumber: string): Promise<void> {
  const response = await fetch(
    `${API_BASE_URL}/admin/orders/${encodeURIComponent(orderNumber)}/production-files.zip`,
    { credentials: "include" },
  );

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, extractCode(body));
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filenameFrom(response.headers.get("Content-Disposition"), orderNumber);
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}
