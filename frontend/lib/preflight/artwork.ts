// The pure half of §9's artwork surfaces that is not about a *finding* (SPEC §9; phase-7 T7).
// `lib/preflight/findings` turns one check's answer into a sentence; this holds the two things
// both the customer's widget and the staff panel need and neither of them should decide inline —
// how big a file is in the units a shop talks in, and whether staff may open one yet.
//
// Testable without a DOM, which on this frontend is the only kind of test there is.

// Binary kilobytes and megabytes, because that is what a file manager, an export dialogue and §9's
// "max size configurable (default 50 MB)" all mean by KB and MB. The seeded `upload.max_bytes` row
// is 52 428 800; dividing by a million printed "up to 52 MB" under a shop rule of 50 — the bug T6
// found by looking at the rendered page, and the reason this conversion lives in one place with a
// test on it rather than as a constant beside each caller.
export const BYTES_PER_KILOBYTE = 1024;
export const BYTES_PER_MEGABYTE = 1024 * 1024;

export function bytesToMegabytes(bytes: number): number {
  return bytes / BYTES_PER_MEGABYTE;
}

// One file's size, as the number to print and the unit to print it in.
//
// Megabytes alone are wrong for a *file*, as opposed to the cap: the shop's own seeded logo is a
// few kilobytes and a plain SVG is smaller still, and at one decimal place every one of them reads
// **"0 MB"** — which tells an operator nothing and looks like a broken upload. Found by looking at
// the rendered admin panel, the same way T6's divisor bug was.
//
// The caller formats `value` through the §12 numeral formatter and picks the message key from
// `unit`, so the unit word stays in the message files (Rule 5) and the digits stay locale-aware.
export type FileSize = { value: number; unit: "kb" | "mb" };

export function fileSize(bytes: number): FileSize {
  if (bytes < BYTES_PER_MEGABYTE) {
    return { value: bytes / BYTES_PER_KILOBYTE, unit: "kb" };
  }
  return { value: bytesToMegabytes(bytes), unit: "mb" };
}

// The `VirusScanStatus` domain (backend/app/models/asset.py). Structural, like `ORDER_STATUSES` in
// `lib/api/admin-orders` — a fixed enum the API validates, not shop data. Rule 4 governs colours,
// methods, prices and thresholds, and none of those appear here.
//
// `pending` is **the refused state, not a neutral one**: it covers "the job has not run yet" and
// "this deployment has no scanner at all", and §9's gate treats both the same way (D15).
export const SCAN_PENDING = "pending";
export const SCAN_CLEAN = "clean";
export const SCAN_INFECTED = "infected";

// What the staff panel may offer for one artwork file, and the sentence that explains it.
//
// **Nothing here is authoritative** (Rule 3). `admin_orders.load_downloadable_artwork` runs
// `virusscan.assert_clean` on the live row for every request, so defeating this returns the same
// 409 `virusscan.pending` / `virusscan.infected` the server has been raising since T4. What this
// decides is whether staff are shown a button or told why there isn't one.
//
// **Unknown fails closed**, which is the property worth a test: a status this frontend has never
// heard of — a scanner state added on the backend, a null from an order whose asset row was swept —
// must not read as permission. Only the exact string `clean` opens the download.
export type ArtworkDownloadState = { canDownload: boolean; noticeKey: string | null };

export function artworkDownloadState(status: string | null | undefined): ArtworkDownloadState {
  switch (status) {
    case SCAN_CLEAN:
      return { canDownload: true, noticeKey: null };
    case SCAN_PENDING:
      return { canDownload: false, noticeKey: "scanPending" };
    case SCAN_INFECTED:
      return { canDownload: false, noticeKey: "scanInfected" };
    default:
      // Includes `null` — the order names an artwork row the table no longer has, so there is
      // nothing to prove clean and nothing to hand over.
      return { canDownload: false, noticeKey: "scanUnavailable" };
  }
}
