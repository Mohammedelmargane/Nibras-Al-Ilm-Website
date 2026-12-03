"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { approveProof, rejectProof, type Proof } from "../../lib/api/proof";
import { proofQuery } from "../../lib/api/queries";
import { formatDateTime, formatNumber, numeralSystemForLocale } from "../../lib/format/numerals";
import { useApiErrorMessage } from "../../lib/hooks/useApiErrorMessage";
import type { Locale } from "../../i18n/routing";

// The §8 proof-approval gate as the customer meets it: "Proof approval happens via a tokenised link
// requiring no login."
//
// **This page authenticates nobody.** There is no session query, no CSRF token and no account — the
// token in the URL is the entire credential, like a `Design.share_token`. Everything else follows
// from that: the payload carries only what is needed to review a proof (never contact or payment
// details), and a dead token is reported with the server's flat not-found message. The server
// deliberately refuses to distinguish "unknown" from "superseded" from "already used" so the
// endpoint cannot be used as an oracle for guessing tokens — so this page must not explain the
// difference either, however much friendlier that would read.
//
// What the customer approves is the **server-rendered** proof (Rule 1) — the same pipeline that
// produces the print files, which is exactly why approving it settles reprint disputes. The page
// links to that PDF and never redraws the design in the browser.
export function ProofApproval({ token }: { token: string }) {
  const t = useTranslations("Proof");
  const tMethod = useTranslations("Configurator.method");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const errorMessage = useApiErrorMessage("Proof.errors");

  const queryClient = useQueryClient();
  const query = useQuery(proofQuery(token));

  const [note, setNote] = useState("");
  const [rejecting, setRejecting] = useState(false);

  // The mutations answer with the fresh proof, so seed it straight into the cache — a refetch would
  // race the transition the customer just made.
  const onSettled = (fresh: Proof) => {
    queryClient.setQueryData(proofQuery(token).queryKey, fresh);
  };

  const approveMutation = useMutation({
    mutationFn: () => approveProof(token),
    onSuccess: onSettled,
  });
  const rejectMutation = useMutation({
    mutationFn: () => rejectProof(token, note.trim()),
    onSuccess: onSettled,
  });

  if (query.isPending) {
    return <p>{t("loading")}</p>;
  }
  // Every failure here — an unknown token, a superseded one, a cleared one — is the same message.
  if (query.isError) {
    return (
      <p className="text-red-600" role="alert">
        {errorMessage(query.error)}
      </p>
    );
  }

  const proof = query.data;
  const busy = approveMutation.isPending || rejectMutation.isPending;
  const methodLabel = (value: string): string =>
    tMethod.has(value) ? tMethod(value) : value;
  const stoleName = locale === "ar" ? proof.stole_name_ar : proof.stole_name_en;

  return (
    <section className="mx-auto max-w-3xl space-y-8">
      <header className="space-y-2">
        <h1 className="text-2xl font-bold">{t("title")}</h1>
        <p className="text-gray-600">{t("intro")}</p>
        <p className="font-medium">
          {t("orderNumber")}: {proof.order_number}
        </p>
      </header>

      {/* What is being manufactured. Names and the swatch come from the frozen snapshot's own DB
          values (Rule 4); the method label is the shared configurator key. */}
      <dl className="space-y-1 text-sm">
        {stoleName && (
          <div className="flex flex-wrap items-center gap-2">
            <dt className="text-gray-600">{t("stole")}:</dt>
            <dd className="flex items-center gap-2">
              {proof.stole_hex && (
                <span
                  aria-hidden="true"
                  className="inline-block h-4 w-4 rounded-full border"
                  style={{ backgroundColor: proof.stole_hex }}
                />
              )}
              {stoleName}
            </dd>
          </div>
        )}
        {proof.method && (
          <div className="flex gap-2">
            <dt className="text-gray-600">{t("method")}:</dt>
            <dd>{methodLabel(proof.method)}</dd>
          </div>
        )}
        <div className="flex gap-2">
          <dt className="text-gray-600">{t("quantity")}:</dt>
          <dd>{formatNumber(proof.quantity, { locale, numeralSystem })}</dd>
        </div>
      </dl>

      {/* The proof itself. The link is the dependable route — inline PDF rendering is uneven on
          phones, and this page is mostly opened from a WhatsApp message on one. */}
      <div className="space-y-2">
        {proof.proof_url === null ? (
          <p className="text-gray-600">{t("proofPending")}</p>
        ) : (
          <>
            <a href={proof.proof_url} target="_blank" rel="noreferrer" className="underline">
              {t("openProof")}
            </a>
            <iframe
              src={proof.proof_url}
              title={t("title")}
              className="h-[32rem] w-full rounded border"
            />
          </>
        )}
      </div>

      {proof.is_pending ? (
        <div className="space-y-4 rounded border p-4">
          <p>{t("prompt")}</p>
          {(approveMutation.isError || rejectMutation.isError) && (
            <p className="text-red-600" role="alert">
              {errorMessage(approveMutation.error ?? rejectMutation.error)}
            </p>
          )}

          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              onClick={() => approveMutation.mutate()}
              disabled={busy}
              className="rounded bg-black px-6 py-3 text-white disabled:opacity-40"
            >
              {t("approve")}
            </button>
            <button
              type="button"
              onClick={() => setRejecting((open) => !open)}
              disabled={busy}
              className="rounded border px-6 py-3 disabled:opacity-40"
            >
              {t("requestChange")}
            </button>
          </div>

          {rejecting && (
            <div className="space-y-3">
              <label className="block space-y-1">
                {/* Required here though the API accepts a null note: "please change something" with
                    no reason is unusable to the shop. A UX gate — the server stays the authority,
                    exactly like the mandatory cancellation note on the admin side. */}
                <span className="text-sm font-medium">{t("changeNote")}</span>
                <textarea
                  value={note}
                  onChange={(event) => setNote(event.target.value)}
                  disabled={busy}
                  rows={4}
                  className="block w-full rounded border px-3 py-2"
                />
              </label>
              <button
                type="button"
                onClick={() => rejectMutation.mutate()}
                disabled={busy || note.trim() === ""}
                className="rounded bg-black px-6 py-3 text-white disabled:opacity-40"
              >
                {t("submitChange")}
              </button>
            </div>
          )}
        </div>
      ) : (
        // Settled: the token has done its job. A rejected proof's token is cleared server-side, so
        // in practice this branch is the approved case — but it reads off the payload, not a guess.
        <div className="space-y-1 rounded border p-4">
          <p className="font-medium">
            {proof.proof_approved_at === null ? t("changeRequested") : t("approved")}
          </p>
          {proof.proof_approved_at !== null && (
            <p className="text-sm text-gray-600">
              {formatDateTime(proof.proof_approved_at, { locale, numeralSystem })}
            </p>
          )}
          <p className="text-sm text-gray-600">{t("nextSteps")}</p>
        </div>
      )}
    </section>
  );
}
