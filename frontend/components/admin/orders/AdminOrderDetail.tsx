"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { ArtworkPanel } from "./ArtworkPanel";
import { DesignCorrectionPanel } from "./DesignCorrectionPanel";
import { MessagePanel } from "./MessagePanel";
import { PersonalizationTable } from "./PersonalizationTable";
import { ProductionPanel } from "./ProductionPanel";
import { isProofRejection } from "../../../lib/admin/proof-correction";
import {
  recordCashPayment,
  transitionOrder,
  verifyPayment,
  type AdminOrderDetail as AdminOrderDetailData,
} from "../../../lib/api/admin-orders";
import { adminOrderQuery } from "../../../lib/api/queries";
import { formatDateTime, formatMoney, numeralSystemForLocale } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import type { Locale } from "../../../i18n/routing";

// The staff order-detail surface (SPEC §8, §10, §11). Shows the customer contact (admin is
// authorized — unlike the §13.7-redacted tracking view), the frozen itemised breakdown + totals
// (read not recomputed, Rule 2), the T6 Payment sidecar (receipt as a URL link, never bytes —
// §13.3), the §8 event timeline, and the two staff actions: verify a bank-transfer payment (§10)
// and drive a §8 transition (mandatory note on cancellation, §11). Transition legality is
// server-authoritative (an illegal edge → localized 409); the note is gated here for UX only.
// Status/method labels come from message files (Rule 4); logical Tailwind only (Rule 5).
//
// Phase-4 T12 adds the §11 production half — the rendered proof, the §8 gate state, generation and
// the ZIP — as <ProductionPanel>, mounted only for a configured order. The transition dropdown now
// lists `order.allowed_transitions` (the server's own §8 graph) instead of every status: notably
// `proof_approved` is never in it, because only the customer's tokenised approval may set it.
//
// Phase-6 T15 adds the last §11 item the detail was missing: the **personalisation table**, hung
// under the line it belongs to, because a roster is a property of one order line rather than of the
// order — a class order can in principle carry a second, unpersonalised line beside it.
//
// Phase-7 T7 hangs §9's **artwork panel** in the same place and for the same reason: the preflight
// report the order was accepted under, what the customer acknowledged, the preview, and the
// download the shop prints from. An upload line and a class line never co-occur, so at most one of
// the two appears under any given line.
export function AdminOrderDetail({ orderNumber }: { orderNumber: string }) {
  const t = useTranslations("AdminOrders");
  const tStatus = useTranslations("Orders.status");
  const tPayment = useTranslations("Orders.paymentStatus");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const money = (minor: number) => formatMoney(minor, { locale, numeralSystem });
  const dateTime = (iso: string) => formatDateTime(iso, { locale, numeralSystem });
  const errorMessage = useApiErrorMessage("AdminOrders.errors");

  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();
  const query = useQuery(adminOrderQuery(orderNumber, locale));

  const statusLabel = (value: string): string => (tStatus.has(value) ? tStatus(value) : value);
  const paymentStatusLabel = (value: string): string =>
    tPayment.has(value) ? tPayment(value) : value;
  const methodLabel = (value: string): string =>
    t.has(`paymentMethod.${value}`) ? t(`paymentMethod.${value}`) : value;

  // A timeline entry's headline. Almost always the status it moved to — except for a **proof
  // rejection**, which §8 records as a move *back* to a pre-proof status and therefore rendered as
  // "Payment confirmed": the opposite of what happened, on the one event the shop most needs to
  // see. `isProofRejection` is the one place that shape is named, shared with the correction panel.
  const eventLabel = (event: { from_status: string | null; to_status: string; actor: string }) =>
    isProofRejection(event) ? t("correction.rejectedEvent") : statusLabel(event.to_status);
  // A note written by a human is their own words and is shown as they typed them; a note written by
  // the system is a **machine key** (§13.1) — today only `virusscan.infected`, the phase-7 T7 flag
  // §9 asks for when a scan comes back positive — so it is worded from the message files, in the
  // reader's language, the same way an error code is. Dots become underscores because next-intl
  // reads a dot as nesting, exactly as `useApiErrorMessage` does.
  const eventNote = (note: string): string => {
    const key = `eventNote.${note.replace(/\./g, "_")}`;
    return t.has(key) ? t(key) : note;
  };

  // Seed the fresh detail into the cache and invalidate the queue so both re-read the new status.
  const onMutated = (fresh: AdminOrderDetailData) => {
    queryClient.setQueryData(adminOrderQuery(orderNumber, locale).queryKey, fresh);
    void queryClient.invalidateQueries({ queryKey: ["admin-orders"] });
    void queryClient.invalidateQueries({ queryKey: ["admin-order", orderNumber] });
    // Which message is worth sending depends on the order's state, so every mutation changes it.
    void queryClient.invalidateQueries({ queryKey: ["admin-order-messages", orderNumber] });
  };

  const [reference, setReference] = useState("");
  const [toStatus, setToStatus] = useState("");
  const [note, setNote] = useState("");
  // §10's courier number, collected on the shipping transition itself — see `transitionOrder`.
  const [waybill, setWaybill] = useState("");

  const verifyMutation = useMutation({
    mutationFn: () => verifyPayment(orderNumber, reference.trim() || null, locale, csrfToken ?? ""),
    onSuccess: onMutated,
  });

  const cashMutation = useMutation({
    mutationFn: () => recordCashPayment(orderNumber, locale, csrfToken ?? ""),
    onSuccess: onMutated,
  });

  const transitionMutation = useMutation({
    mutationFn: () =>
      transitionOrder(
        orderNumber,
        toStatus,
        note.trim() || null,
        // Only ever sent with the edge that accepts it; the server refuses it on any other.
        shipping ? waybill.trim() || null : null,
        locale,
        csrfToken ?? "",
      ),
    onSuccess: (fresh) => {
      onMutated(fresh);
      setToStatus("");
      setNote("");
      setWaybill("");
    },
  });

  if (query.isPending) {
    return <p className="p-6">{t("loading")}</p>;
  }
  if (query.isError) {
    return <p className="p-6 text-red-600">{errorMessage(query.error)}</p>;
  }

  const order = query.data;
  const canVerify =
    order.payment_method === "bank_transfer" && order.payment_status === "awaiting_verification";
  // The mandatory-note rule (§11) surfaces as a UX gate; the server remains the authority (422).
  const noteRequired = toStatus === "cancelled";
  // The waybill field appears only on the edge that takes one (§10). It stays **optional**: in-store
  // pickup ships nothing and a courier does not always issue a number, and the shipped message has
  // a variant that promises none.
  const shipping = toStatus === "shipped";
  const csrfReady = csrfToken !== null;
  // A cash order whose money has not arrived yet. `payment_status` is the authoritative column
  // (§3), so this reads it rather than inferring from the lifecycle — the point of T33 is that the
  // two are independent for a cash order.
  const canRecordCash =
    (order.payment_method === "cash_on_delivery" || order.payment_method === "cash_on_pickup") &&
    order.payment_status === "pending";

  const busy =
    verifyMutation.isPending || transitionMutation.isPending || cashMutation.isPending;
  const canTransition =
    csrfReady && !busy && toStatus !== "" && (!noteRequired || note.trim() !== "");
  // A terminal order (completed/cancelled/refunded) has no legal targets at all — show why rather
  // than an empty dropdown that looks broken.
  const isTerminal = order.allowed_transitions.length === 0;

  const totals: [string, number][] = [
    ["subtotal", order.subtotal],
    ["discount", -order.discount],
    ["tax", order.tax],
    ["shipping", order.shipping_total],
  ];

  return (
    <main className="space-y-8 p-6">
      <header className="space-y-2">
        <h1 className="text-2xl font-bold">{order.order_number}</h1>
        <div className="flex flex-wrap gap-2 text-sm">
          <span className="rounded bg-gray-100 px-2 py-1">
            {t("detail.status")}: {statusLabel(order.status)}
          </span>
          <span className="rounded bg-gray-100 px-2 py-1">
            {t("detail.paymentStatus")}: {paymentStatusLabel(order.payment_status)}
          </span>
          <span className="rounded bg-gray-100 px-2 py-1">
            {t("detail.method")}: {methodLabel(order.payment_method)}
          </span>
          {order.is_rush && (
            <span className="rounded border border-red-600 px-2 py-1 font-semibold text-red-700">
              {t("rushFlag")}
            </span>
          )}
        </div>
        <p className="text-sm text-gray-600">{dateTime(order.created_at)}</p>
      </header>

      <section className="space-y-1 text-sm">
        <h2 className="text-lg font-semibold">{t("detail.customer")}</h2>
        <p>{order.customer_name}</p>
        {order.customer_email && <p className="text-gray-600">{order.customer_email}</p>}
        <p className="text-gray-600">{order.customer_phone}</p>
        {order.customer_phone_alt && (
          <p className="text-gray-600">
            {t("detail.phoneAlt")}: {order.customer_phone_alt}
          </p>
        )}
        {order.shipping_method && (
          <p>
            {t("detail.shippingMethod")}: {order.shipping_method}
          </p>
        )}
        {order.waybill_number && (
          <p>
            {t("detail.waybill")}: {order.waybill_number}
          </p>
        )}
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">{t("detail.items")}</h2>
        <ul className="space-y-2">
          {order.items.map((item, index) => (
            <li key={index} className="space-y-3 border-b pb-2">
              <div className="flex justify-between gap-4">
                <span>
                  {item.product_name}
                  <span className="text-gray-600"> × {item.quantity}</span>
                </span>
                <span className="font-medium">{money(item.line_total)}</span>
              </div>
              {item.personalization && (
                <PersonalizationTable personalization={item.personalization} />
              )}
              {item.artwork && (
                <ArtworkPanel orderNumber={order.order_number} artwork={item.artwork} />
              )}
            </li>
          ))}
        </ul>
        <dl className="space-y-1">
          {totals.map(([key, value]) => (
            <div key={key} className="flex justify-between gap-4 text-sm">
              <dt className="text-gray-600">{t(`detail.${key}`)}</dt>
              <dd>{money(value)}</dd>
            </div>
          ))}
          <div className="flex justify-between gap-4 border-t pt-2 font-semibold">
            <dt>{t("detail.total")}</dt>
            <dd>{money(order.grand_total)}</dd>
          </div>
        </dl>
      </section>

      {order.payment && (
        <section className="space-y-1 text-sm">
          <h2 className="text-lg font-semibold">{t("payment.title")}</h2>
          <p>
            {t("payment.amount")}: {money(order.payment.amount)}
          </p>
          {order.payment.provider_reference && (
            <p>
              {t("payment.reference")}: {order.payment.provider_reference}
            </p>
          )}
          {/* A receipt is served signed and as an attachment (§13.5/§13.6, phase-7 T10): the URL
              carries a credential with a short deadline, minted per read, and the browser saves
              the file rather than opening it — so the label says "download", not "view". No
              `download` attribute: the API is a different origin, where it would be inert, and the
              header is what does the work. */}
          {order.payment.receipt_url && (
            <p>
              <a
                href={order.payment.receipt_url}
                target="_blank"
                rel="noreferrer"
                className="underline"
              >
                {t("payment.downloadReceipt")}
              </a>
            </p>
          )}
          {order.payment.verified_by && order.payment.verified_at && (
            <p className="text-gray-600">
              {t("payment.verifiedBy")}: {order.payment.verified_by} ·{" "}
              {dateTime(order.payment.verified_at)}
            </p>
          )}
        </section>
      )}

      {canVerify && (
        <section className="space-y-3 rounded border p-4">
          <h2 className="text-lg font-semibold">{t("actions.verifyPayment")}</h2>
          <label className="block space-y-1">
            <span className="text-sm font-medium">{t("actions.verifyReference")}</span>
            <input
              type="text"
              value={reference}
              onChange={(event) => setReference(event.target.value)}
              disabled={busy}
              className="block w-full max-w-md rounded border px-3 py-2"
            />
          </label>
          {verifyMutation.isError && (
            <p className="text-red-600" role="alert">
              {errorMessage(verifyMutation.error)}
            </p>
          )}
          <button
            type="button"
            onClick={() => verifyMutation.mutate()}
            disabled={!csrfReady || busy}
            className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
          >
            {t("actions.confirmVerify")}
          </button>
        </section>
      )}

      {/* §10 cash orders: the money arrives at handover, so this is a *payment* action and not a
          status one — the order stays wherever fulfilment left it (T33). Offered whenever the cash
          is still outstanding, including after the goods have gone out, which is exactly when a
          courier remits. */}
      {canRecordCash && (
        <section className="space-y-3 rounded border p-4">
          <h2 className="text-lg font-semibold">{t("actions.recordCash")}</h2>
          <p className="max-w-prose text-sm text-gray-600">{t("actions.recordCashHint")}</p>
          {cashMutation.isError && (
            <p className="text-red-600" role="alert">
              {errorMessage(cashMutation.error)}
            </p>
          )}
          <button
            type="button"
            onClick={() => cashMutation.mutate()}
            disabled={!csrfReady || busy}
            className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
          >
            {cashMutation.isPending ? t("actions.recordingCash") : t("actions.confirmCash")}
          </button>
        </section>
      )}

      <MessagePanel orderNumber={orderNumber} />

      {/* A correction and a proof send both change the order, and a send also changes which
          WhatsApp message is worth offering — so both take the same refresh as every other action. */}
      {order.is_configured && (
        <DesignCorrectionPanel order={order} csrfToken={csrfToken} onChanged={onMutated} />
      )}

      {order.is_configured && <ProductionPanel order={order} />}

      <section className="space-y-3 rounded border p-4">
        <h2 className="text-lg font-semibold">{t("actions.transition")}</h2>
        {isTerminal && <p className="text-sm text-gray-600">{t("actions.noTransitions")}</p>}
        {!isTerminal && (
          <>
            <label className="block space-y-1">
              <span className="text-sm font-medium">{t("actions.newStatus")}</span>
              <select
                value={toStatus}
                onChange={(event) => setToStatus(event.target.value)}
                disabled={busy}
                className="block w-full max-w-md rounded border px-3 py-2"
              >
                <option value="">{t("actions.chooseStatus")}</option>
                {order.allowed_transitions.map((value) => (
                  <option key={value} value={value}>
                    {statusLabel(value)}
                  </option>
                ))}
              </select>
            </label>
            {shipping && (
              <label className="block space-y-1">
                <span className="text-sm font-medium">{t("actions.waybill")}</span>
                <input
                  type="text"
                  dir="ltr"
                  maxLength={64}
                  value={waybill}
                  onChange={(event) => setWaybill(event.target.value)}
                  disabled={busy}
                  className="block w-full max-w-md rounded border px-3 py-2"
                />
                <span className="block text-xs text-gray-600">{t("actions.waybillHint")}</span>
              </label>
            )}
            {/* The status names read as records of something already done, and for this one that
                is backwards: choosing it is what renders the proof, mints the link and sends it.
                Said plainly here rather than renaming the §8 status, which the audit log, the
                customer's order page and the reports all share. */}
            {toStatus === "proof_sent" && (
              <p className="max-w-prose text-sm text-amber-700">{t("actions.proofSentHint")}</p>
            )}
            <label className="block space-y-1">
              <span className="text-sm font-medium">
                {noteRequired ? t("actions.transitionNoteRequired") : t("actions.transitionNote")}
              </span>
              <textarea
                value={note}
                onChange={(event) => setNote(event.target.value)}
                disabled={busy}
                className="block w-full max-w-md rounded border px-3 py-2"
              />
            </label>
            {transitionMutation.isError && (
              <p className="text-red-600" role="alert">
                {errorMessage(transitionMutation.error)}
              </p>
            )}
            <button
              type="button"
              onClick={() => transitionMutation.mutate()}
              disabled={!canTransition}
              className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
            >
              {t("actions.apply")}
            </button>
          </>
        )}
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">{t("detail.timeline")}</h2>
        <ol className="space-y-3">
          {order.events.map((event, index) => (
            <li key={index} className="border-s-2 ps-4">
              <p className="font-medium">{eventLabel(event)}</p>
              <p className="text-sm text-gray-600">{dateTime(event.created_at)}</p>
              {event.note && <p className="text-sm">{eventNote(event.note)}</p>}
            </li>
          ))}
        </ol>
      </section>
    </main>
  );
}
