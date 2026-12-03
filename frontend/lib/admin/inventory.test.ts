import { describe, expect, it } from "vitest";

import { lowStockItems } from "./inventory";
import type { AdminInventory, StoleStock, VinylStock } from "../api/admin-inventory";

// The §11 low-stock banner's one piece of logic. What is worth asserting off the DOM is that the
// banner reads the **server's** band rather than re-deriving one from the raw numbers — a screen
// that computes "low" for itself is a screen that can contradict the WhatsApp message the shop just
// received — and that a stole is named by both halves of the pair it is.

function stole(overrides: Partial<StoleStock> = {}): StoleStock {
  return {
    id: 1,
    style_code: "THREE_PLACE",
    style_name_ar: "ثلاثي",
    style_name_en: "Three-place",
    name_ar: "زمردي",
    name_en: "Emerald",
    hex: "#0B6E4F",
    stock_qty: 3,
    is_low: true,
    ...overrides,
  };
}

function vinyl(overrides: Partial<VinylStock> = {}): VinylStock {
  return {
    id: 1,
    name_ar: "أزرق",
    name_en: "Blue",
    hex: "#1D3B8B",
    finish: "standard",
    stock_length_mm: 1_500,
    is_low: true,
    ...overrides,
  };
}

function inventory(overrides: Partial<AdminInventory> = {}): AdminInventory {
  return {
    stole_low_stock_qty: 5,
    vinyl_low_stock_mm: 2_000,
    stoles: [],
    vinyl: [],
    ...overrides,
  };
}

describe("lowStockItems", () => {
  it("is empty when nothing is low, whatever the raw numbers are", () => {
    expect(
      lowStockItems(
        inventory({
          stoles: [stole({ stock_qty: 0, is_low: false })],
          vinyl: [vinyl({ stock_length_mm: 0, is_low: false })],
        }),
      ),
    ).toEqual([]);
  });

  it("takes the band from the server rather than comparing to the threshold itself", () => {
    // Well above both thresholds, and flagged anyway: the server banded it, so the banner shows it.
    const items = lowStockItems(
      inventory({
        stoles: [stole({ stock_qty: 500, is_low: true })],
        vinyl: [vinyl({ stock_length_mm: 90_000, is_low: true })],
      }),
    );
    expect(items).toHaveLength(2);
  });

  it("names a stole by both halves of the pair, in both locales", () => {
    const [item] = lowStockItems(inventory({ stoles: [stole()] }));
    expect(item.name_en).toBe("Three-place Emerald");
    expect(item.name_ar).toBe("ثلاثي زمردي");
  });

  it("keeps stoles ahead of vinyl and keys the two lists apart", () => {
    const items = lowStockItems(
      inventory({ stoles: [stole({ id: 7 })], vinyl: [vinyl({ id: 7 })] }),
    );
    expect(items.map((item) => item.material)).toEqual(["stole", "vinyl"]);
    // The two id sequences are independent, so the ids alone would collide as React keys.
    expect(new Set(items.map((item) => item.key)).size).toBe(2);
  });

  it("carries only the low rows through from a mixed list", () => {
    const items = lowStockItems(
      inventory({
        vinyl: [
          vinyl({ id: 1, name_en: "Blue", is_low: false }),
          vinyl({ id: 2, name_en: "Gold", is_low: true }),
          vinyl({ id: 3, name_en: "Silver", is_low: false }),
        ],
      }),
    );
    expect(items.map((item) => item.name_en)).toEqual(["Gold"]);
  });
});
