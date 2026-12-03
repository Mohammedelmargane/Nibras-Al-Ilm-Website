import type { AdminInventory } from "../api/admin-inventory";

// What the §11 low-stock banner reads out of the inventory payload.
//
// The banner sits on the admin dashboard and answers one question — *is anything low right now* —
// and it answers it from **current stock** rather than from anything stored, which is what makes it
// clear itself the moment the shop restocks (phase-7 D25). The two materials arrive as two lists
// with two different units, so flattening them into one list of "things that are low" is the whole
// job; the counting and the wording happen in the component, against the message files.
//
// The `is_low` flag is the server's (computed against the `Setting` thresholds the alert fired
// against), never re-derived here: a threshold comparison written twice is a threshold comparison
// that eventually disagrees with itself, and the copy on the screen is the one the shop would
// believe.

/** One low material, reduced to what a banner has to say about it. */
export type LowStockItem = {
  /** Which list it came from — the unit its remaining figure is in. */
  material: "stole" | "vinyl";
  /** Stable across the two lists, whose ids are independent sequences. */
  key: string;
  name_ar: string;
  name_en: string;
  hex: string;
};

/**
 * Every material at or below its threshold, stoles first.
 *
 * Stoles lead because a stole is the garment: running out of one stops the order outright, while a
 * short roll of one vinyl colour usually stops only the designs that use it.
 */
export function lowStockItems(inventory: AdminInventory): LowStockItem[] {
  const stoles: LowStockItem[] = inventory.stoles
    .filter((row) => row.is_low)
    .map((row) => ({
      material: "stole",
      key: `stole-${row.id}`,
      // A pair is a colour cut in a style, so naming it needs both halves; the component joins
      // them, because the separator is copy.
      name_ar: `${row.style_name_ar} ${row.name_ar}`,
      name_en: `${row.style_name_en} ${row.name_en}`,
      hex: row.hex,
    }));

  const vinyl: LowStockItem[] = inventory.vinyl
    .filter((row) => row.is_low)
    .map((row) => ({
      material: "vinyl",
      key: `vinyl-${row.id}`,
      name_ar: row.name_ar,
      name_en: row.name_en,
      hex: row.hex,
    }));

  return [...stoles, ...vinyl];
}
