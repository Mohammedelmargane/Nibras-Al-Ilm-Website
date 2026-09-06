import path from "path";

import { expect, type Page } from "@playwright/test";

import { waitForApiJson } from "./api";
import { UPLOAD_PRODUCT_SLUG } from "./checkout-data";
import { t, tPrefix, type Locale } from "./messages";

// The §9 upload-order fixture: one genuine print file, and the steps a customer takes with it
// (phase-7 T8). Extracted from the spec for the same reason `class-master.ts` was — the desktop
// lane and the 393 px lane walk the **same acceptance**, and two copies of it would drift.
//
// **Rule 4 runs through this file.** Nothing here names a format, a DPI threshold, a page count or
// a printed size. The size the file is checked at is whatever the shop has seeded on the first
// variant of its upload product, and it is read back off the server's response rather than
// asserted; the warnings the customer acknowledges are the ones the **server** reported, never a
// list this module knows in advance. The measurements below describe the fixture, not the shop.

// --- The fixture file ---------------------------------------------------------------------------

// **The low-DPI PDF §15's Phase-7 acceptance is stated in terms of**, and it is a real one: an A4
// page carrying a 794 × 1123 px RGB bitmap drawn edge to edge, plus a Helvetica caption. 794 × 1123
// *is* A4 at 96 DPI, so "low-DPI" here is a round number a reader can check by hand.
//
// Run through `backend/app/services/preflight` at the seeded thresholds (`upload.warn_dpi` = 300,
// `upload.expected_pages` = 1), it answers — measured, not assumed:
//
//     ordered at A4 (210 × 297)   dpi 96.0     warn
//     ordered at A3 (297 × 420)   dpi 67.9     warn
//     ordered at A2 (420 × 594)   dpi 48.0     warn
//     colour_mode  rgb                         warn
//     bleed        no TrimBox                  warn
//     fonts        Helvetica, not embedded     warn   (a standard-14 font never is)
//     transparency none                        ok
//     page_count   1 of 1                      ok
//
// **It warns at every size the shop seeds**, which is why the spec can take the widget's default
// size and still be testing something — and it is ~3× under the threshold at the sharpest of them,
// so a shop recalibrating `upload.warn_dpi` would have to move it a very long way before this file
// silently became a passing one. §9 gets no preview out of it (no rasteriser for PDF — D11), which
// the staff panel is asserted to say in so many words.
//
// **Provenance.** Generated once with the backend venv's reportlab + Pillow — the same two
// libraries `backend/tests/test_preflight.py::_pdf` builds its fixtures with, so this is a real
// producer's output rather than a hand-rolled minimal PDF. To rebuild it byte-for-byte, run this
// from `backend/` with `.venv/bin/python`:
//
//     from io import BytesIO
//     from PIL import Image, ImageDraw
//     from reportlab.lib.utils import ImageReader
//     from reportlab.pdfgen import canvas as pdfcanvas
//
//     A4_PT = (595.275590551181, 841.8897637795275)
//     art = Image.new("RGB", (794, 1123), (250, 247, 240))
//     draw = ImageDraw.Draw(art)
//     draw.rectangle([40, 40, 753, 1082], outline=(31, 58, 108), width=10)
//     draw.rectangle([120, 300, 673, 500], fill=(198, 60, 44))
//     draw.ellipse([260, 640, 533, 913], fill=(31, 58, 108))
//     buffer = BytesIO()
//     canvas = pdfcanvas.Canvas(buffer, pagesize=A4_PT)
//     canvas.drawImage(ImageReader(art), 0, 0, width=A4_PT[0], height=A4_PT[1])
//     canvas.setFont("Helvetica", 14)
//     canvas.drawString(120, 120, "Class of 2026")
//     canvas.showPage()
//     canvas.save()
//     open("../frontend/e2e/fixtures/artwork/low-dpi-a4.pdf", "wb").write(buffer.getvalue())
export const LOW_DPI_PDF = path.join(__dirname, "artwork", "low-dpi-a4.pdf");

// --- What the API answers -----------------------------------------------------------------------

/** One §9 check's verdict. The detail bag is per-check, so it stays `unknown` at the leaf. */
export type PreflightFinding = {
  code: string;
  severity: string;
  detail: Record<string, unknown>;
};

/** `POST /uploads/artwork`. Only the fields a spec reads back — not a mirror of the schema. */
export type ArtworkAsset = {
  id: string;
  original_filename: string;
  checked_at_size: { width_mm: number; height_mm: number } | null;
  findings: PreflightFinding[];
  virus_scan_status: string;
};

/** The severity §9 asks the customer to accept. There is no blocking member (D11 / T3). */
export const SEVERITY_WARN = "warn";

/** §9's headline check — the one §15's acceptance sentence is about. */
export const DPI_CODE = "preflight.dpi";

/** The findings the customer must tick, in the order the server reported them. */
export function warnings(artwork: ArtworkAsset): PreflightFinding[] {
  return artwork.findings.filter((finding) => finding.severity === SEVERITY_WARN);
}

// --- The steps ----------------------------------------------------------------------------------

/**
 * Open the seeded upload product and send the low-DPI PDF, at the size the widget offers first.
 *
 * The size is left at the widget's own default rather than chosen: which variant the shop seeds
 * first is the shop's business (Rule 4), and the fixture is under the threshold at every size it
 * seeds. What the file was measured against comes back on the response as `checked_at_size`, which
 * is where the spec reads it.
 *
 * Returns the server's own bytes. Every assertion about *what was found* is made against these and
 * never against the report the page happens to be drawing (Rule 3).
 */
export async function uploadArtwork(page: Page, locale: Locale): Promise<ArtworkAsset> {
  await page.goto(`/${locale}/product/${UPLOAD_PRODUCT_SLUG}`);
  await expect(page.locator("html")).toHaveAttribute("dir", locale === "ar" ? "rtl" : "ltr");
  await expect(page.getByRole("heading", { name: t(locale, "Upload.widget.title") })).toBeVisible();
  // Size before file, and that is §9's rule rather than a layout choice: "effective DPI **at the
  // ordered size**" is unanswerable without one (D12).
  await expect(page.getByLabel(t(locale, "Upload.widget.sizeLabel"))).toBeVisible();

  const uploaded = waitForApiJson<ArtworkAsset>(page, "POST", "/uploads/artwork");
  await page.getByLabel(t(locale, "Upload.widget.chooseFile")).setInputFiles(LOW_DPI_PDF);
  return uploaded;
}

/**
 * Tick §9's acknowledgement — one box per warning the **server** reported.
 *
 * §9: "record the customer's acknowledgement of each warning". Each is a separate consent to a
 * separate statement, so this asserts the page offers exactly as many ticks as there are warnings
 * before ticking them; a page that offered one blanket tick would pass a count-free version of this
 * and fail here.
 */
export async function acknowledgeWarnings(
  page: Page,
  locale: Locale,
  count: number,
): Promise<void> {
  const ticks = page.getByLabel(t(locale, "Upload.widget.acknowledgeLabel"));
  await expect(ticks).toHaveCount(count);
  for (const tick of await ticks.all()) {
    await tick.check();
  }
}

/**
 * The sentence the DPI warning puts on screen, matched on its placeholder-free head.
 *
 * The numbers in it — the measured figure, the required one, the ordered millimetres — are the
 * server's, formatted in the locale's numerals by the page, so matching the whole string would be
 * asserting on formatting rather than on behaviour (the `class-order.spec.ts` rule).
 */
export function dpiWarningText(locale: Locale): string {
  return tPrefix(locale, "Preflight.dpi.warn");
}
