"use client";

import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import dynamic from "next/dynamic";

import { correctOrderDesign, type AdminOrderDetail } from "../../../lib/api/admin-orders";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useConfiguratorStore } from "../../../lib/store/configurator";
import type { Locale } from "../../../i18n/routing";

// §8/§11 staff correction of a rejected design (T37).
//
// **The dead end this ends.** When a customer rejects a proof the order goes back to a pre-proof
// state whose only offered action is "send the proof again" — and the proof renders from the frozen
// `design_json`, which nothing could write after checkout. So the re-send was byte-identical to the
// proof just rejected and the shop looped forever. This panel is what makes a re-send mean
// something.
//
// **It is deliberately not the customer's configurator.** The stole, the method, the style and the
// price are what was sold and are not editable here, so their pickers are absent rather than
// disabled — a control that cannot be used is a question the screen should not be asking. What is
// left is the artwork: the canvas, undo/redo, text, clip art, and the method's own colour tool.
//
// The editor is mounted only once the shop asks for it. It pulls in Fabric and the whole canvas
// stack, and most visits to an order detail are not corrections (§14).
const DesignCorrectionEditor = dynamic(
  () => import("./DesignCorrectionEditor").then((mod) => mod.DesignCorrectionEditor),
  { ssr: false },
);

// The §8 event shape a rejection leaves behind: the customer sent the order back from `proof_sent`
// to a pre-proof state. Only `proof.reject` writes that edge with `actor: "customer"` — approval
// goes to `proof_approved`, and a staff withdrawal carries a staff id — so this identifies a
// rejection without a second copy of the §8 graph living here.
function lastRejection(order: AdminOrderDetail) {
  return [...order.events]
    .reverse()
    .find(
      (event) =>
        event.from_status === "proof_sent" &&
        event.to_status !== "cancelled" &&
        event.to_status !== "proof_approved" &&
        event.actor === "customer",
    );
}

export function DesignCorrectionPanel({
  order,
  csrfToken,
  onCorrected,
}: {
  order: AdminOrderDetail;
  csrfToken: string | null;
  onCorrected: (next: AdminOrderDetail) => void;
}) {
  const t = useTranslations("AdminOrders.correction");
  const locale = useLocale() as Locale;
  // The same shared error block every other admin action reads, so a server code has exactly
  // one piece of wording on this screen (§13.1 — a code with no message reaches staff as the
  // generic one, which is the specificity thrown away).
  const errorMessage = useApiErrorMessage("AdminOrders.errors");
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [delta, setDelta] = useState<number | null>(null);

  const line = order.items.find((item) => item.design !== null);
  const design = line?.design ?? null;
  const rejection = lastRejection(order);

  // The store is a singleton shared with the customer configurator, so a correction session is
  // cleared on the way out — otherwise the next visit to /configure would resume a customer's
  // order inside a new design.
  useEffect(() => () => useConfiguratorStore.getState().reset(), []);

  if (design === null) {
    return null;
  }

  // Past the §8 gate the customer has approved a specific document and material may be committed,
  // so the editor is gone — but the rejection, if there was one, is still worth showing.
  const editable = order.design_editable;

  async function submit() {
    if (csrfToken === null || design === null) return;
    const canvasJson = useConfiguratorStore.getState().canvasJson;
    if (canvasJson === null) {
      setError(t("noChanges"));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await correctOrderDesign(
        order.order_number,
        {
          item_id: design.item_id,
          canvas_json: canvasJson as Record<string, unknown>,
          note: note.trim(),
        },
        locale,
        csrfToken,
      );
      setDelta(result.price_delta);
      setNote("");
      setOpen(false);
      onCorrected(result.order);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-3 rounded border p-4">
      <div className="space-y-1">
        <h2 className="text-lg font-semibold">{t("title")}</h2>
        <p className="max-w-prose text-sm text-gray-600">{t("intro")}</p>
      </div>

      {/* The rejection, said plainly. The §8 timeline records it as a move back to a pre-proof
          status, which reads as "payment confirmed" and is the opposite of what happened. */}
      {rejection && (
        <div className="space-y-1 rounded border border-amber-300 bg-amber-50 p-3">
          <p className="text-sm font-medium text-amber-900">{t("rejected")}</p>
          {rejection.note && <p className="text-sm text-amber-900">{rejection.note}</p>}
        </div>
      )}

      {design.revision_count > 0 && (
        <p className="text-sm text-gray-600">
          {t("revisions", { count: design.revision_count })}
        </p>
      )}

      {delta !== null && (
        <p className="text-sm text-gray-700">
          {delta === 0 ? t("saved") : t("savedWithDelta", { delta })}
        </p>
      )}

      {!editable && <p className="text-sm text-gray-600">{t("locked")}</p>}

      {editable && !open && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="rounded bg-black px-4 py-2 text-sm text-white"
        >
          {t("open")}
        </button>
      )}

      {editable && open && (
        <div className="space-y-3">
          <DesignCorrectionEditor design={design} />

          <label className="block space-y-1">
            <span className="text-sm font-medium">{t("noteLabel")}</span>
            <textarea
              value={note}
              onChange={(event) => setNote(event.target.value)}
              rows={2}
              className="w-full rounded border p-2 text-sm"
            />
          </label>

          {error && <p className="text-sm text-red-700">{error}</p>}

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={submit}
              disabled={busy || csrfToken === null || note.trim().length < 3}
              className="rounded bg-black px-4 py-2 text-sm text-white disabled:opacity-50"
            >
              {busy ? t("saving") : t("save")}
            </button>
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                setError(null);
              }}
              className="rounded border px-4 py-2 text-sm"
            >
              {t("cancel")}
            </button>
          </div>
          <p className="max-w-prose text-xs text-gray-500">{t("resendHint")}</p>
        </div>
      )}
    </section>
  );
}
