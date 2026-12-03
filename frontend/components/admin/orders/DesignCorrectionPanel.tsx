"use client";

import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import dynamic from "next/dynamic";

import { BriefPanel } from "./BriefPanel";
import {
  PROOF_SENT,
  canSendCorrectedProof,
  openRejection,
} from "../../../lib/admin/proof-correction";
import {
  correctOrderDesign,
  transitionOrder,
  type AdminOrderDetail,
} from "../../../lib/api/admin-orders";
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
// **Sending the corrected proof happens here too** (T39). A saved correction is never the last step
// — the customer has to see it — and the only way to send used to be the status dropdown at the
// bottom of the page, past the production panel. So once a correction is saved and not yet sent,
// the send button sits where the save button was. It is the same `proof_sent` transition the
// dropdown drives, enforced by the same server graph: placement, not a second route.
//
// The editor is mounted only once the shop asks for it. It pulls in Fabric and the whole canvas
// stack, and most visits to an order detail are not corrections (§14).
const DesignCorrectionEditor = dynamic(
  () => import("./DesignCorrectionEditor").then((mod) => mod.DesignCorrectionEditor),
  { ssr: false },
);

export function DesignCorrectionPanel({
  order,
  csrfToken,
  onChanged,
}: {
  order: AdminOrderDetail;
  csrfToken: string | null;
  onChanged: (next: AdminOrderDetail) => void;
}) {
  const t = useTranslations("AdminOrders.correction");
  const locale = useLocale() as Locale;
  // The same shared error block every other admin action reads, so a server code has exactly
  // one piece of wording on this screen (§13.1 — a code with no message reaches staff as the
  // generic one, which is the specificity thrown away).
  const errorMessage = useApiErrorMessage("AdminOrders.errors");
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [delta, setDelta] = useState<number | null>(null);

  const line = order.items.find((item) => item.design !== null);
  const design = line?.design ?? null;
  // Both read off the server's own fields, so a reload shows the same thing (T39).
  const rejection = openRejection(order);
  const readyToSend = canSendCorrectedProof(order);

  // The store is a singleton shared with the customer configurator, so a correction session is
  // cleared on the way out — otherwise the next visit to /configure would resume a customer's
  // order inside a new design.
  useEffect(() => () => useConfiguratorStore.getState().reset(), []);

  if (design === null) {
    return null;
  }

  // Past the §8 gate the customer has approved a specific document and material may be committed,
  // so the editor is gone.
  const editable = order.design_editable;

  async function submit() {
    if (csrfToken === null || design === null) return;
    const canvasJson = useConfiguratorStore.getState().canvasJson;
    if (canvasJson === null) {
      setError(t("noChanges"));
      return;
    }
    setSaving(true);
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
      setSent(false);
      onChanged(result.order);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setSaving(false);
    }
  }

  async function sendProof() {
    if (csrfToken === null) return;
    setSending(true);
    setError(null);
    try {
      const next = await transitionOrder(
        order.order_number,
        PROOF_SENT,
        null,
        null,
        locale,
        csrfToken,
      );
      setDelta(null);
      setSent(true);
      onChanged(next);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setSending(false);
    }
  }

  return (
    <section className="space-y-3 rounded border p-4">
      <div className="space-y-1">
        <h2 className="text-lg font-semibold">{t("title")}</h2>
        <p className="max-w-prose text-sm text-gray-600">{t("intro")}</p>
      </div>

      {/* Nobody has drawn this yet (T44). A guided order arrives carrying artwork the *server* laid
          out from the customer's answers — real, priced and printable, but a draft. Said here as
          well as badged in the queue, because this is the screen where the work gets done. */}
      {order.needs_design && (
        <div className="rounded border border-sky-300 bg-sky-50 p-3">
          <p className="max-w-prose text-sm text-sky-900">{t("needsDesign")}</p>
        </div>
      )}

      {/* What was asked for, beside what the design now says. Shown past the §8 gate too: the
          editor goes away once the customer has approved, but the request is what a press operator
          checks the finished stole against. */}
      {design.brief && <BriefPanel brief={design.brief} />}

      {/* The rejection, said plainly — until the shop has corrected the design or sent a new proof.
          The §8 timeline records it as a move back to a pre-proof status, which reads as "payment
          confirmed" and is the opposite of what happened. */}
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

      {sent && <p className="text-sm text-gray-700">{t("sent")}</p>}

      {!editable && <p className="text-sm text-gray-600">{t("locked")}</p>}

      {error && !open && (
        <p className="text-sm text-red-700" role="alert">
          {error}
        </p>
      )}

      {editable && !open && (
        <div className="flex flex-wrap gap-2">
          {readyToSend && (
            <button
              type="button"
              onClick={sendProof}
              disabled={sending || csrfToken === null}
              className="rounded bg-black px-4 py-2 text-sm text-white disabled:opacity-50"
            >
              {sending ? t("sending") : t("send")}
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              setOpen(true);
              setError(null);
              setSent(false);
            }}
            disabled={sending}
            className={
              readyToSend
                ? "rounded border px-4 py-2 text-sm disabled:opacity-50"
                : "rounded bg-black px-4 py-2 text-sm text-white disabled:opacity-50"
            }
          >
            {readyToSend ? t("openAgain") : t("open")}
          </button>
        </div>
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

          {error && (
            <p className="text-sm text-red-700" role="alert">
              {error}
            </p>
          )}

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={submit}
              disabled={saving || csrfToken === null || note.trim().length < 3}
              className="rounded bg-black px-4 py-2 text-sm text-white disabled:opacity-50"
            >
              {saving ? t("saving") : t("save")}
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
