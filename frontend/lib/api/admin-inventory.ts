import { z } from "zod";

import { apiFetch } from "./client";
import { vinylFinishSchema } from "./admin-configurator";

// Zod mirror of the §11 inventory read contract (`backend/app/schemas/admin_inventory.py`).
//
// Read-only on purpose, and the mirror says so: there is no create/update shape here. Restocking a
// roll or a pair is editing the row that holds the number, which `./admin-configurator` already
// does — two write paths onto one column is how the two of them drift.
//
// Units are the stored ones. `stock_length_mm` is integer millimetres exactly as the column holds
// it, and `lib/format/length` turns it into the metres the shop measures in, the same conversion
// the vinyl edit screen uses. The **band** is not derived here: `is_low` and the two thresholds
// come from the server, computed against the `Setting` rows the alert itself fired against (Rule
// 4), so the screen can never disagree with the message the shop received.

export const stoleStockSchema = z.object({
  id: z.number().int(),
  style_code: z.string(),
  style_name_ar: z.string(),
  style_name_en: z.string(),
  name_ar: z.string(),
  name_en: z.string(),
  hex: z.string(),
  stock_qty: z.number().int(),
  is_low: z.boolean(),
});

export const vinylStockSchema = z.object({
  id: z.number().int(),
  name_ar: z.string(),
  name_en: z.string(),
  hex: z.string(),
  finish: vinylFinishSchema,
  stock_length_mm: z.number().int(),
  is_low: z.boolean(),
});

export const adminInventorySchema = z.object({
  stole_low_stock_qty: z.number().int(),
  vinyl_low_stock_mm: z.number().int(),
  stoles: z.array(stoleStockSchema),
  vinyl: z.array(vinylStockSchema),
});

export type StoleStock = z.infer<typeof stoleStockSchema>;
export type VinylStock = z.infer<typeof vinylStockSchema>;
export type AdminInventory = z.infer<typeof adminInventorySchema>;

export function getAdminInventory(): Promise<AdminInventory> {
  return apiFetch("/admin/inventory", adminInventorySchema);
}
