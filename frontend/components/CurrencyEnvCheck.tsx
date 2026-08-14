"use client";

import { useEffect } from "react";

import { getMeta } from "../lib/api/meta";
import { currencyCode, currencyMinorUnitScale } from "../lib/config";

// Dev-only guard: the frontend formats prices from its own env (currencyCode / scale), while
// the backend owns the real values. If the two disagree, every displayed price is silently
// wrong by a factor of the scale ratio. This fetches the backend's /meta once and logs a loud
// error on mismatch. Renders nothing; the layout mounts it only outside production.
export function CurrencyEnvCheck() {
  useEffect(() => {
    let cancelled = false;
    void getMeta()
      .then((meta) => {
        if (cancelled) return;
        const codeMismatch = meta.currency.code !== currencyCode;
        const scaleMismatch = meta.currency.minor_unit_scale !== currencyMinorUnitScale;
        if (codeMismatch || scaleMismatch) {
          console.error(
            "[currency] Frontend env disagrees with backend /meta — every displayed price " +
              `will be wrong. env=${currencyCode}/${currencyMinorUnitScale} ` +
              `backend=${meta.currency.code}/${meta.currency.minor_unit_scale}`,
          );
        }
      })
      .catch(() => {
        // /meta unreachable in dev (API down) — not this guard's concern.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return null;
}
