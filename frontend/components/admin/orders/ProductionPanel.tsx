"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { recordProofApproval, type AdminOrderDetail } from "../../../lib/api/admin-orders";
import {
  PRODUCTION_FILE_KINDS,
  downloadProductionFile,
  downloadProductionZip,
  enqueueProductionFiles,
  isJobPending,
  productionFileObjectUrl,
  type ProductionFile,
} from "../../../lib/api/production";
import { adminProductionFilesQuery } from "../../../lib/api/queries";
import { formatDateTime, numeralSystemForLocale } from "../../../lib/format/numerals";
import { useApiErrorMessage } from "../../../lib/hooks/useApiErrorMessage";
import { useAuth } from "../../../lib/hooks/useAuth";
import type { Locale } from "../../../i18n/routing";

// The §11 production half of the staff order detail: the rendered proof, the state of the §8 gate,
// one-click generation, and the ZIP download. Rendered only for a configured order — a catalogue
// line has nothing to manufacture, so the whole panel is absent rather than empty.
//
// **The gate is the point (§8).** "No production files are generated and no material is consumed
// until the customer has explicitly approved a rendered proof." This UI disables generation until
// `proof_approved_at` is set, but that is courtesy, not enforcement: the same 409 comes back from
// the endpoint and again from the worker service, because approval can be revoked while a job sits
// on the queue. Both paths resolve to the same message, so the button and the server never disagree.
//
// Every artefact is a **server-rendered** file at true physical dimensions (Rule 1) — the panel
// shows what the press will cut and never draws a preview of its own. §13.5 keeps those files off
// any public address, so nothing here is an `<a href>` to storage: each one is fetched with the
// staff session and handed to the browser as an object URL. Kind labels come from message files
// keyed on the machine value; the vinyl swatch is the DB's own hex (Rule 4). Logical Tailwind only.
//
// **Phase-6 T15: the list is grouped the way the ZIP is** (§7 item 6). T8 taught the renderer to
// emit one artefact set per graduate, and a sixty-name order arrived here as a flat list where
// "Vinyl cut file" appeared sixty times with nothing distinguishing the rows. Now the order-level
// documents — the proof, the job sheet and the master index, rendered once for the whole set
// (Q15) — come first, then one group per graduate headed by the folder the archive files them
// under. The heading is the server's own `unit_folder`, not composed here, so the panel and the
// downloaded ZIP name a graduate's directory identically. A single-garment order has exactly one
// group and reads as it did before.
export function ProductionPanel({ order }: { order: AdminOrderDetail }) {
  const t = useTranslations("AdminOrders.production");
  const locale = useLocale() as Locale;
  const numeralSystem = numeralSystemForLocale(locale);
  const dateTime = (iso: string) => formatDateTime(iso, { locale, numeralSystem });
  const errorMessage = useApiErrorMessage("AdminOrders.errors");

  const { csrfToken } = useAuth();
  const queryClient = useQueryClient();

  // The id of the generation this session started, replayed to the list endpoint so it can report
  // the job's status. The server keeps no job bookkeeping, so an id it has forgotten simply
  // reports null — which reads as "settled" and stops the polling.
  const [jobId, setJobId] = useState<string | null>(null);
  const files = useQuery(adminProductionFilesQuery(order.order_number, jobId));

  const generateMutation = useMutation({
    mutationFn: () => enqueueProductionFiles(order.order_number, csrfToken ?? ""),
    onSuccess: (job) => {
      setJobId(job.job_id);
      void queryClient.invalidateQueries({ queryKey: ["admin-production-files"] });
    },
  });

  // §8's second door (T32). The note is the attestation, so the button stays disabled until there
  // is one; the server enforces the same minimum and is the authority.
  const [approvalNote, setApprovalNote] = useState("");
  const [copied, setCopied] = useState(false);
  const approvalMutation = useMutation({
    mutationFn: () =>
      recordProofApproval(order.order_number, approvalNote.trim(), locale, csrfToken ?? ""),
    onSuccess: () => {
      setApprovalNote("");
      // The order itself changed status, so the detail query is what has to re-read — the gate is
      // computed from `proof_approved_at` on the order, not from the production-file list.
      void queryClient.invalidateQueries({ queryKey: ["admin-order"] });
      void queryClient.invalidateQueries({ queryKey: ["admin-orders"] });
    },
  });

  const zipMutation = useMutation({ mutationFn: () => downloadProductionZip(order.order_number) });
  const fileMutation = useMutation({
    mutationFn: (fileId: number) => downloadProductionFile(order.order_number, fileId),
  });

  const gateOpen = order.proof_approved_at !== null;
  const jobStatus = files.data?.job_status ?? null;
  const working = isJobPending(jobStatus) || generateMutation.isPending;
  const rows = files.data?.files ?? [];
  const proof = rows.find((row) => row.kind === "proof") ?? null;

  // Artefacts in a stable, human order (proof first, then the press-floor files), with any future
  // kind the backend grows falling in at the end rather than vanishing from the list.
  const kindRank = (row: ProductionFile) => {
    const index = PRODUCTION_FILE_KINDS.indexOf(row.kind as (typeof PRODUCTION_FILE_KINDS)[number]);
    return index === -1 ? PRODUCTION_FILE_KINDS.length : index;
  };
  const ordered = [...rows].sort((a, b) => kindRank(a) - kindRank(b) || a.id - b.id);

  // Grouped by unit, in the order the ZIP's folders list: the order-level documents first
  // (`unit_index === null`), then each graduate. The unit index is the sort key rather than the
  // folder string, because the folder is a name and 10 sorts before 9 as text.
  // `folder` distinguishes the two kinds of heading: a graduate's group is headed by a directory
  // name (rendered as a path), the order-level group by a localized label (rendered as prose).
  const groups: { key: string; heading: string; folder: boolean; files: ProductionFile[] }[] = [];
  const byUnit = new Map<number, ProductionFile[]>();
  const orderLevel: ProductionFile[] = [];
  for (const row of ordered) {
    if (row.unit_index === null) {
      orderLevel.push(row);
      continue;
    }
    const existing = byUnit.get(row.unit_index);
    if (existing) existing.push(row);
    else byUnit.set(row.unit_index, [row]);
  }
  const personalized = byUnit.size > 0;
  if (orderLevel.length > 0) {
    // On a single-garment order there is only this group, and naming it "Whole order" would be
    // labelling the one thing there is — so the heading appears only when there is a set to
    // distinguish it from.
    groups.push({
      key: "order",
      heading: personalized ? t("orderLevel") : "",
      folder: false,
      files: orderLevel,
    });
  }
  for (const unitIndex of [...byUnit.keys()].sort((a, b) => a - b)) {
    const files = byUnit.get(unitIndex) as ProductionFile[];
    groups.push({
      key: `unit-${unitIndex}`,
      // The folder the archive files this graduate under; every row of a group carries the same
      // one, so the first is the group's name.
      heading: files[0].unit_folder ?? "",
      folder: true,
      files,
    });
  }

  // The proof preview, fetched with credentials into an object URL. Keyed on the proof row's id so
  // a re-proof swaps the preview, and revoked on the way out — the file list polls while a job
  // runs, and a preview that never revoked would leak a PDF per poll.
  const proofId = proof?.id ?? null;
  const [proofPreview, setProofPreview] = useState<string | null>(null);
  useEffect(() => {
    if (proofId === null) {
      setProofPreview(null);
      return;
    }
    let url: string | null = null;
    let cancelled = false;
    void productionFileObjectUrl(order.order_number, proofId).then(
      (objectUrl) => {
        if (cancelled) {
          URL.revokeObjectURL(objectUrl);
          return;
        }
        url = objectUrl;
        setProofPreview(objectUrl);
      },
      // A failed preview is not an error banner: the download button below is the reliable route
      // to the same bytes, and it reports its own failure through the shared message path.
      () => setProofPreview(null),
    );
    return () => {
      cancelled = true;
      if (url !== null) URL.revokeObjectURL(url);
      setProofPreview(null);
    };
  }, [order.order_number, proofId]);

  const kindLabel = (kind: string): string => (t.has(`kind.${kind}`) ? t(`kind.${kind}`) : kind);
  const jobLabel = (value: string): string => (t.has(`job.${value}`) ? t(`job.${value}`) : value);

  return (
    <section className="space-y-6 rounded border p-4">
      <h2 className="text-lg font-semibold">{t("title")}</h2>

      {/* The §8 gate, stated as timestamps so staff can see *why* generation is unavailable. */}
      <div className="space-y-1 text-sm">
        {order.proof_sent_at === null ? (
          <p className="text-gray-600">{t("gate.notSent")}</p>
        ) : (
          <p>
            {t("gate.sentAt")}: {dateTime(order.proof_sent_at)}
          </p>
        )}
        {gateOpen ? (
          <p className="font-medium text-green-700">
            {t("gate.approvedAt")}: {dateTime(order.proof_approved_at as string)}
          </p>
        ) : (
          <p className="font-medium text-amber-700">{t("gate.awaitingApproval")}</p>
        )}
      </div>

      {/* The two ways the gate opens, in the order they should be preferred.
          
          **The customer's own click is the better approval** — it is the only one that is
          unforgeable, which is the whole point of §8's gate. So the link comes first, and exists
          because the platform's own WhatsApp delivery is still a stub: without it the link the
          customer needs reaches them by no route at all.
          
          **Recording an approval they gave elsewhere is the fallback**, for a customer who will
          not click a link. It demands a note saying how they approved, because that note is the
          difference between a gate with a signature on it and one anyone may open. */}
      {!gateOpen && order.proof_url !== null && (
        <div className="space-y-3 rounded border border-dashed p-3">
          <div className="space-y-1">
            <h3 className="font-medium">{t("approval.sendTitle")}</h3>
            <p className="text-sm text-gray-600">{t("approval.sendHint")}</p>
            <div className="flex flex-wrap items-center gap-2">
              <input
                readOnly
                dir="ltr"
                value={order.proof_url}
                onFocus={(event) => event.currentTarget.select()}
                aria-label={t("approval.linkLabel")}
                className="min-w-0 flex-1 rounded border px-2 py-1 font-mono text-xs"
              />
              <button
                type="button"
                onClick={() => {
                  void navigator.clipboard
                    .writeText(order.proof_url as string)
                    .then(() => setCopied(true))
                    .catch(() => setCopied(false));
                }}
                className="rounded border px-3 py-1 text-sm"
              >
                {copied ? t("approval.copied") : t("approval.copy")}
              </button>
            </div>
          </div>

          <div className="space-y-1 border-t pt-3">
            <h3 className="font-medium">{t("approval.recordTitle")}</h3>
            <p className="text-sm text-gray-600">{t("approval.recordHint")}</p>
            <label className="block">
              <span className="mb-1 block text-sm">{t("approval.noteLabel")}</span>
              <input
                type="text"
                value={approvalNote}
                maxLength={2000}
                onChange={(event) => setApprovalNote(event.target.value)}
                placeholder={t("approval.notePlaceholder")}
                className="w-full rounded border px-2 py-1 text-sm"
              />
            </label>
            <button
              type="button"
              onClick={() => approvalMutation.mutate()}
              disabled={approvalNote.trim().length < 3 || approvalMutation.isPending || working}
              className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
            >
              {approvalMutation.isPending ? t("approval.recording") : t("approval.record")}
            </button>
            {approvalMutation.isError && (
              <p className="text-sm text-red-600" role="alert">
                {errorMessage(approvalMutation.error)}
              </p>
            )}
          </div>
        </div>
      )}

      {/* The rendered proof (§11). The download is the reliable route to the file; the embed below
          is a convenience — mobile browsers handle inline PDFs unevenly, and the object URL only
          exists once the fetch has landed. */}
      <div className="space-y-2">
        <h3 className="font-medium">{t("proofTitle")}</h3>
        {proof === null ? (
          <p className="text-sm text-gray-600">{t("proofPending")}</p>
        ) : (
          <>
            <button
              type="button"
              onClick={() => fileMutation.mutate(proof.id)}
              disabled={fileMutation.isPending}
              className="underline disabled:opacity-40"
            >
              {t("openProof")}
            </button>
            {proofPreview !== null && (
              <iframe
                src={proofPreview}
                title={t("proofTitle")}
                className="h-96 w-full rounded border"
              />
            )}
          </>
        )}
      </div>

      {/* Generation (§6/§11). Blocked until the customer has approved (§8). */}
      <div className="space-y-2">
        {!gateOpen && <p className="text-sm text-amber-700">{t("generateBlocked")}</p>}
        {generateMutation.isError && (
          <p className="text-red-600" role="alert">
            {errorMessage(generateMutation.error)}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={() => generateMutation.mutate()}
            disabled={!gateOpen || csrfToken === null || working}
            className="rounded bg-black px-4 py-2 text-white disabled:opacity-40"
          >
            {t("generate")}
          </button>
          {jobStatus !== null && (
            <span className="text-sm text-gray-600">
              {t("jobStatus")}: {jobLabel(jobStatus)}
            </span>
          )}
        </div>
      </div>

      {/* The stored artefacts + the one-click ZIP (§11). */}
      <div className="space-y-3">
        <h3 className="font-medium">{t("filesTitle")}</h3>
        {files.isError && (
          <p className="text-red-600" role="alert">
            {errorMessage(files.error)}
          </p>
        )}
        {ordered.length === 0 ? (
          <p className="text-sm text-gray-600">{working ? t("generating") : t("noFiles")}</p>
        ) : (
          <>
            {personalized && <p className="text-sm text-gray-600">{t("unitsTitle")}</p>}
            <div className="space-y-4">
              {groups.map((group) => (
                <div key={group.key} className="space-y-2">
                  {group.heading !== "" &&
                    (group.folder ? (
                      /* `dir="ltr"` + monospace: a directory name read against the extracted
                         archive, so it must render the way a file listing does. */
                      <h4 dir="ltr" className="font-mono text-xs text-gray-600">
                        {group.heading}
                      </h4>
                    ) : (
                      <h4 className="text-xs font-medium text-gray-600">{group.heading}</h4>
                    ))}
                  <ul className="space-y-2">
                    {group.files.map((row) => (
                      <li
                        key={row.id}
                        className="flex flex-wrap items-center gap-3 border-b pb-2 text-sm"
                      >
                        <span className="font-medium">{kindLabel(row.kind)}</span>
                        {row.color_hex !== null && (
                          <span className="flex items-center gap-2">
                            <span
                              aria-hidden="true"
                              className="inline-block h-4 w-4 rounded border"
                              style={{ backgroundColor: row.color_hex }}
                            />
                            <span className="text-gray-600">{row.color_hex}</span>
                          </span>
                        )}
                        <span className="text-gray-600">{dateTime(row.generated_at)}</span>
                        <button
                          type="button"
                          onClick={() => fileMutation.mutate(row.id)}
                          disabled={fileMutation.isPending}
                          className="ms-auto underline disabled:opacity-40"
                        >
                          {t("openFile")}
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
            {fileMutation.isError && (
              <p className="text-red-600" role="alert">
                {errorMessage(fileMutation.error)}
              </p>
            )}
            {zipMutation.isError && (
              <p className="text-red-600" role="alert">
                {errorMessage(zipMutation.error)}
              </p>
            )}
            <button
              type="button"
              onClick={() => zipMutation.mutate()}
              disabled={zipMutation.isPending}
              className="rounded border px-4 py-2 disabled:opacity-40"
            >
              {t("downloadZip")}
            </button>
          </>
        )}
      </div>
    </section>
  );
}
