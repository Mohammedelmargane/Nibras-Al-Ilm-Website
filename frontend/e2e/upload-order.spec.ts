import { expect, test, type Page } from "@playwright/test";

import { signInAsAdmin } from "./fixtures/admin";
import { waitForApiJson } from "./fixtures/api";
import {
  DPI_CODE,
  SEVERITY_WARN,
  acknowledgeWarnings,
  dpiWarningText,
  uploadArtwork,
  warnings,
  type ArtworkAsset,
  type PreflightFinding,
} from "./fixtures/artwork";
import { placeGuestOrder } from "./fixtures/checkout";
import { t } from "./fixtures/messages";

// **The §15 Phase-7 acceptance, in a browser** (phase-7 T8):
//
// > a customer uploads a low-DPI PDF, sees the warning, acknowledges it, and completes the order;
// > the admin sees the preflight report attached to the order.
//
// All of it, both clauses, in the T11 harness — so it is repeatable rather than a run somebody did
// once by hand. That is the mistake Phase-6 T15 recorded and T16 closed for §7; this is the same
// closure for §9, taken before the phase ends rather than after.
//
// Run in `ar`, the default locale, on both lanes: §14's "a large share of customers will design on
// a phone" is at its most literal for a print shop, where the file being uploaded is very often on
// the phone that is uploading it.
//
// **What this spec may assert, and what it may not.** Rule 2 — no money, anywhere: the server
// computes every figure and pytest owns whether the arithmetic is right. Rule 3 — every claim
// about what was *recorded* is read off the API's own bytes (`POST /uploads/artwork`,
// `GET /admin/orders/{n}`), never off the ticks this spec just clicked; the acknowledgement
// asserted at the end is the set the **server** recomputed. Rule 4 — no format, threshold, size or
// price is named here; the fixture's own measurements live in `fixtures/artwork.ts` and everything
// else comes back from the shop's rows. Rule 5 — `dir="rtl"` is asserted and every selector is a
// message key.

const LOCALE = "ar";

/** The §9 check §15's sentence is about, out of the six the server always returns. */
function dpiFinding(artwork: ArtworkAsset): PreflightFinding {
  const finding = artwork.findings.find((candidate) => candidate.code === DPI_CODE);
  if (!finding) throw new Error(`e2e: no ${DPI_CODE} in the preflight report`);
  return finding;
}

/** How many of the six checks answered with this severity. */
function severityCount(findings: PreflightFinding[], severity: string): number {
  return findings.filter((finding) => finding.severity === severity).length;
}

/** The `AdminOrders.artwork.*` key the panel shows for a status that is not `clean`. */
function scanNoticeKey(status: string | null): string {
  if (status === "pending") return "scanPending";
  if (status === "infected") return "scanInfected";
  return "scanUnavailable";
}

/**
 * The customer's half of the acceptance: upload, see, acknowledge, complete.
 *
 * Returns the order number and the report the server produced, so the staff half can be asserted
 * against the same bytes the customer was answered with.
 */
async function orderTheLowDpiPdf(
  page: Page,
): Promise<{ orderNumber: string; artwork: ArtworkAsset }> {
  const artwork = await test.step("a customer uploads a low-DPI PDF", async () => {
    const uploaded = await uploadArtwork(page, LOCALE);

    // **All six checks come back, not just the ones that warn** (D11 / T3's Q5). A report that
    // omitted what it could not inspect would read as a clean bill of health, which is the failure
    // the server made structural — asserted here so the storefront cannot quietly undo it.
    expect(uploaded.findings).toHaveLength(6);
    // §9's headline check is stated "at the ordered size", so a file alone cannot answer it (D12).
    expect(uploaded.checked_at_size).not.toBeNull();

    const dpi = dpiFinding(uploaded);
    expect(dpi.severity).toBe(SEVERITY_WARN);
    // Low, and low **against the shop's own threshold** rather than against a number written here.
    // The fixture is measured under it at every size the seed ships (see `fixtures/artwork.ts`), so
    // this cannot pass by accident on whichever variant the widget offers first.
    expect(dpi.detail.dpi as number).toBeLessThan(dpi.detail.required as number);
    return uploaded;
  });

  await test.step("…sees the warning", async () => {
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "Upload.widget.reportHeading") }),
    ).toBeVisible();
    // The sentence carries the measured figure, the required one and the ordered millimetres —
    // none of which this page computed. Matched on its placeholder-free head for that reason.
    await expect(page.getByText(dpiWarningText(LOCALE))).toBeVisible();
    await expect(page.getByText(t(LOCALE, "Upload.widget.acknowledgePrompt"))).toBeVisible();
  });

  await test.step("…acknowledges it", async () => {
    const addToCart = page.getByRole("button", { name: t(LOCALE, "Upload.widget.addToCart") });
    // **The gate, before the tick.** §9's results are warnings and not blocks — nothing here
    // refuses the file — but the acknowledgement is the one thing §9 requires be *recorded*, so
    // the line cannot be added until it exists.
    await expect(addToCart).toBeDisabled();

    const outstanding = warnings(artwork);
    expect(outstanding.length).toBeGreaterThan(0);
    await acknowledgeWarnings(page, LOCALE, outstanding.length);

    await expect(addToCart).toBeEnabled();
    await addToCart.click();
    await expect(page.getByText(t(LOCALE, "Upload.widget.added"))).toBeVisible();
  });

  const order = await test.step("…and completes the order", async () => {
    const placed = await placeGuestOrder(page, LOCALE);
    expect(placed.order_number).toMatch(/^NB-\d{4}-\d{4}$/);
    return placed;
  });

  return { orderNumber: order.order_number, artwork };
}

/** The staff half: the report, the acknowledgement, the preview and §9's scan gate. */
async function theShopSeesTheReport(
  page: Page,
  orderNumber: string,
  customerReport: ArtworkAsset,
): Promise<void> {
  await test.step("the admin opens the order", async () => {
    await signInAsAdmin(page, LOCALE);
  });

  // The staff block, widened from the customer's by T7. Only the fields this spec reads back.
  type AdminArtwork = {
    filename: string;
    findings: PreflightFinding[];
    acknowledged: string[];
    acknowledged_at: string | null;
    ordered_size: { width_mm: number; height_mm: number } | null;
    virus_scan_status: string | null;
    preview_available: boolean;
  };
  type AdminOrder = { order_number: string; items: { artwork: AdminArtwork | null }[] };

  const artwork =
    await test.step("…and the preflight report is attached to it", async (): Promise<AdminArtwork> => {
      const detail = waitForApiJson<AdminOrder>(page, "GET", `/admin/orders/${orderNumber}`);
      await page.goto(`/${LOCALE}/admin/orders/${orderNumber}`);
      const order = await detail;

      const attached = order.items.map((item) => item.artwork).filter((one) => one !== null);
      expect(attached).toHaveLength(1);
      const staff = attached[0];

      // **Frozen, and frozen as the customer was answered** (Rule 3, D10): the same six findings,
      // the same file, the same ordered size the DPI verdict was reached at — read off
      // `OrderItem.artwork_snapshot`, not recomputed from the asset row as it stands today.
      expect(staff.findings).toEqual(customerReport.findings);
      expect(staff.filename).toBe(customerReport.original_filename);
      expect(staff.ordered_size).toEqual(customerReport.checked_at_size);

      // §9's "record the customer's acknowledgement of each warning" — and what is recorded is the
      // **server's** recomputed warning set, never the list the browser sent. The two agree here
      // because the customer ticked honestly; the assertion is that the shop reads its own answer.
      expect([...staff.acknowledged].sort()).toEqual(
        warnings(customerReport)
          .map((finding) => finding.code)
          .sort(),
      );
      expect(staff.acknowledged_at).not.toBeNull();
      return staff;
    });

  await test.step("…with every finding on the screen, and the ticks beside them", async () => {
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminOrders.artwork.title") }),
    ).toBeVisible();
    await expect(page.getByText(t(LOCALE, "AdminOrders.artwork.findingsTitle"))).toBeVisible();
    await expect(page.getByText(dpiWarningText(LOCALE))).toBeVisible();

    // One severity chip per check — the staff panel shows all six for the same reason the
    // customer's does, and an operator's reason is sharper: which checks *could not* be made on
    // this format is what decides whether the job is safe to run.
    for (const severity of ["ok", SEVERITY_WARN, "not_checked"]) {
      await expect(
        page.getByText(t(LOCALE, `AdminOrders.artwork.severity.${severity}`), { exact: true }),
      ).toHaveCount(severityCount(artwork.findings, severity));
    }
    await expect(page.getByText(t(LOCALE, "AdminOrders.artwork.acknowledged"))).toHaveCount(
      artwork.acknowledged.length,
    );
    await expect(page.getByText(t(LOCALE, "AdminOrders.artwork.frozenNote"))).toBeVisible();

    // §9 asks for a raster preview "for the admin view"; T3 declined Ghostscript, so a PDF gets a
    // sentence saying so instead of a placeholder image (D11). Asserted off the server's own
    // boolean, so the day a rasteriser lands this reads the other branch rather than failing.
    if (artwork.preview_available) {
      await expect(
        page.getByRole("img", { name: t(LOCALE, "AdminOrders.artwork.previewTitle") }),
      ).toBeVisible();
    } else {
      await expect(
        page.getByText(t(LOCALE, "AdminOrders.artwork.previewUnavailable")),
      ).toBeVisible();
    }
  });

  await test.step("…and the file itself stays shut until the scan clears it", async () => {
    // §9: "run a virus scan (ClamAV) **before the file is accessible to staff**". Asserted as the
    // coupling rather than as a status: `make test-e2e` starts no RQ worker, and a box with no
    // ClamAV fails closed at `pending` anyway (T4's `NullScanner`) — but writing `pending` in here
    // would encode one machine's configuration as the rule. The rule is that the download is
    // available exactly when the scan is clean.
    const clean = artwork.virus_scan_status === "clean";
    const download = page.getByRole("button", { name: t(LOCALE, "AdminOrders.artwork.download") });
    if (clean) {
      await expect(download).toBeEnabled();
    } else {
      await expect(download).toBeDisabled();
      // A refusal that says **why** — an operator who cannot open the file needs to know whether
      // to wait or to ring the customer, and those are different sentences.
      await expect(
        page.getByText(
          t(LOCALE, `AdminOrders.artwork.${scanNoticeKey(artwork.virus_scan_status)}`),
        ),
      ).toBeVisible();
    }
  });
}

test("a customer orders a low-DPI PDF and the shop sees the preflight report", async ({ page }) => {
  const { orderNumber, artwork } = await orderTheLowDpiPdf(page);
  await theShopSeesTheReport(page, orderNumber, artwork);
});

// The same acceptance at 393 px. §14 is mobile-first and this is the flow where it bites hardest:
// the customer is holding the device the artwork is on, and the report they must read before they
// can agree to it is six paragraphs long on a phone-width column.
test("@mobile a customer orders a low-DPI PDF from a phone", async ({ page }) => {
  const { orderNumber, artwork } = await orderTheLowDpiPdf(page);
  await theShopSeesTheReport(page, orderNumber, artwork);

  // The one assertion that only means something at this width. A page that scrolls sideways on a
  // phone is a page where the tick you must reach is off-screen — and the staff panel is the more
  // dangerous of the two, because a customer's artwork is any aspect ratio at all.
  const overflows = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  );
  expect(overflows).toBe(false);
});
