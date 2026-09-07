import path from "node:path";

import { expect, test } from "@playwright/test";

import { signInAsAdmin } from "./fixtures/admin";
import { getApiJson } from "./fixtures/api";
import { t } from "./fixtures/messages";

// **A font the shop uploads reaches the customer's canvas, not just the customer's font list**
// (phase-7 T14c).
//
// The gap this closes had been open since Phase-4 T4 and half-closed at T12. `TextTool` has always
// offered every active `DesignFont`, and since T12 the server resolves an uploaded one for quotes,
// proofs and print. The canvas registered only the four families bundled under `public/fonts/` — so
// a shop font was **selectable and never in `document.fonts`**, and Fabric measured and drew it
// with a substitute face while the press used the real binary. §5.8-6 exists to stop exactly that
// divergence; this asserts it is gone.
//
// The load-bearing assertion is over the contents of `document.fonts`, because the font set is what
// a `<canvas>` consults. A spec that only found the family in the `<select>` would have passed for
// the whole life of the bug.
//
// **Not `document.fonts.check()`** — measured here, it answers `true` for a family nothing ever
// registered, because an unresolvable family falls back to a system face and a shorthand that
// resolves to *something* counts as available. It cannot see this bug at all. Asking the set which
// faces it actually holds, and whether they loaded, is the question with an answer.
//
// Run in `ar`, the default locale.
//
// **What this spec may not do.** Rule 4 — it names no seeded family; the one family it names is the
// one it uploads. Rule 2 — no prices anywhere near this surface.

const LOCALE = "ar";

// The family this spec creates, and the binary it uploads for it.
//
// The bytes are the bundled Amiri face, uploaded under a **new** family name: a family name is
// unique on the row, so this is a genuinely new family as far as every tier is concerned, while the
// face really can shape Arabic — which is what makes ticking "supports Arabic" a true claim rather
// than a fixture's convenient lie.
const NEW_FONT = {
  family: "Harness Naskh",
  googleName: "Harness Naskh",
  file: path.join(__dirname, "..", "public", "fonts", "amiri.woff2"),
} as const;

const STYLE_PANEL = 'section[aria-labelledby="style-picker-heading"]';
const COLOUR_PANEL = 'section[aria-labelledby="stole-picker-heading"]';
const TEXT_PANEL = 'section[aria-labelledby="text-tool-heading"]';

/** The admin rows, read back to assert what was stored rather than what was typed. */
type AdminFont = {
  id: number;
  family_name: string;
  supports_arabic: boolean;
  google_font_name: string | null;
  file_path: string;
  file_sha256: string | null;
  is_active: boolean;
};

/**
 * Whether the browser's font set holds a **loaded** face for `family`.
 *
 * The set is what a `<canvas>` consults, and this is the state the gap was about: the family was
 * offered in the tool and no `FontFace` for it was ever added. `status` matters as much as
 * presence — a face that failed to fetch is still in the set, marked `"error"`, and would shape as
 * a substitute exactly like an absent one.
 *
 * Polled by the caller rather than read once: the editor mounts before the faces settle, on purpose
 * (so it appears immediately), which is the whole reason the canvas re-measures afterwards.
 */
async function fontIsRegistered(page: import("@playwright/test").Page, family: string) {
  return page.evaluate((name) => {
    for (const face of document.fonts) {
      // The family is stored as the constructor was given it; a quoted form is still the same
      // family, so compare unquoted.
      if (face.family.replace(/^["']|["']$/g, "") === name && face.status === "loaded") {
        return true;
      }
    }
    return false;
  }, family);
}

/** Open the editor on the first cut and colour the shop offers, with the canvas mounted. */
async function openEditor(page: import("@playwright/test").Page): Promise<void> {
  await page.goto(`/${LOCALE}/configure`);
  await expect(page.locator(`${STYLE_PANEL} button`).first()).toBeVisible();
  await page.locator(`${STYLE_PANEL} button`).first().click();
  await page.locator(`${COLOUR_PANEL} button:not([disabled])`).first().click();
  await expect(page.locator("canvas[aria-label]")).toBeVisible();
}

test("a font the shop uploads is registered with the customer's canvas", async ({ page }) => {
  await test.step("the family does not exist yet, so the canvas cannot shape with it", async () => {
    await openEditor(page);
    // The negative half is what makes the positive one mean something, and it earned its place:
    // the first version of this spec used `document.fonts.check`, and *this* step is what caught
    // that `check` answers true for a family nothing has registered.
    expect(await fontIsRegistered(page, NEW_FONT.family)).toBe(false);
  });

  await test.step("the shop uploads it", async () => {
    await signInAsAdmin(page, LOCALE);
    await page.getByRole("link", { name: t(LOCALE, "Admin.configuratorNav") }).click();
    await page.getByRole("link", { name: t(LOCALE, "AdminConfigurator.fontsNav") }).click();
    await expect(page).toHaveURL(new RegExp(`/${LOCALE}/admin/configurator/fonts$`));
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    await expect(
      page.getByRole("heading", { name: t(LOCALE, "AdminConfigurator.fonts.title") }),
    ).toBeVisible();

    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.fonts.new") }).click();
    await page.getByLabel(t(LOCALE, "AdminConfigurator.fonts.file")).setInputFiles(NEW_FONT.file);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.fonts.familyName")).fill(NEW_FONT.family);
    await page
      .getByLabel(t(LOCALE, "AdminConfigurator.fonts.googleFontName"))
      .fill(NEW_FONT.googleName);
    await page.getByLabel(t(LOCALE, "AdminConfigurator.fonts.supportsArabic")).check();
    await page.getByRole("button", { name: t(LOCALE, "AdminConfigurator.fonts.create") }).click();

    await expect(page.getByRole("cell", { name: NEW_FONT.family })).toBeVisible();
  });

  await test.step("the row records the binary, not the filename", async () => {
    const fonts = await getApiJson<AdminFont[]>(page, "/admin/configurator/fonts");
    const saved = fonts.find((font) => font.family_name === NEW_FONT.family);
    expect(saved, "the uploaded family is not in the admin inventory").toBeDefined();
    expect(saved?.supports_arabic).toBe(true);
    expect(saved?.google_font_name).toBe(NEW_FONT.googleName);
    expect(saved?.is_active).toBe(true);
    // The identity half of the §5.8-6 / ADR-001 two-tier guard: a stored URL (never base64, §13.3)
    // and the hash of the bytes the server actually received.
    expect(saved?.file_path).toBeTruthy();
    expect(saved?.file_sha256).toMatch(/^[0-9a-f]{64}$/);
  });

  await test.step("the customer's canvas can now shape with it", async () => {
    await openEditor(page);
    // The assertion the whole task is about. Polled, because registration completes after mount.
    await expect
      .poll(() => fontIsRegistered(page, NEW_FONT.family), {
        message: "the uploaded family never reached document.fonts",
      })
      .toBe(true);
  });

  await test.step("and the text tool offers it", async () => {
    await page
      .locator(TEXT_PANEL)
      .getByRole("button", { name: t(LOCALE, "Configurator.textTool.addText") })
      .click();
    const fontSelect = page.locator(TEXT_PANEL).getByLabel(t(LOCALE, "Configurator.textTool.font"));
    await expect(fontSelect).toBeVisible();
    // Selectable, not merely listed: this is the pairing that was broken — offered in the tool,
    // absent from the font set.
    await fontSelect.selectOption(NEW_FONT.family);
    await expect(fontSelect).toHaveValue(NEW_FONT.family);
  });

  await test.step("retiring it takes it back out of the editor", async () => {
    await page.goto(`/${LOCALE}/admin/configurator/fonts`);
    const row = page.getByRole("row", { name: new RegExp(NEW_FONT.family) });
    await row.getByRole("button", { name: t(LOCALE, "AdminConfigurator.retire") }).click();
    // Soft-delete, never a hard one: a saved design names its font by family and is still quoted,
    // proofed and printed after the shop stops offering it.
    await expect(row.getByText(t(LOCALE, "AdminConfigurator.inactive"))).toBeVisible();

    const fonts = await getApiJson<AdminFont[]>(page, "/admin/configurator/fonts");
    expect(fonts.find((font) => font.family_name === NEW_FONT.family)?.is_active).toBe(false);

    await openEditor(page);
    await page
      .locator(TEXT_PANEL)
      .getByRole("button", { name: t(LOCALE, "Configurator.textTool.addText") })
      .click();
    await expect(
      page
        .locator(TEXT_PANEL)
        .getByLabel(t(LOCALE, "Configurator.textTool.font"))
        .locator(`option[value="${NEW_FONT.family}"]`),
    ).toHaveCount(0);
  });
});
