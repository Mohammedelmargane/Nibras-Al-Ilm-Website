// §8 proof state as the staff design-correction panel reads it (T37, T39).
//
// Two questions the panel answers from the order it is given, kept here as pure functions so they
// are tested off-DOM:
//
//  * **Is the customer's rejection still the open matter?** Only until the shop answers it. A
//    correction saved after the rejection, or a proof sent after it, does — and a banner still
//    saying "the customer rejected this proof" beside a corrected design reads as if the fix had
//    not landed.
//  * **Is there a corrected design the customer has not been sent?** Then sending it is the next
//    thing the shop does, and the button belongs beside the correction rather than in the status
//    dropdown at the bottom of the page.
//
// Both are read from server fields (`last_corrected_at`, `proof_sent_at`, `allowed_transitions`) and
// the §8 timeline — never from what this browser remembers clicking — so a reload shows the same.

// The §8 status a proof send moves the order to. Choosing it is what renders the proof and mints
// the customer's link (`admin_orders.transition_order`).
export const PROOF_SENT = "proof_sent";

export type ProofTimelineEvent = {
  from_status: string | null;
  to_status: string;
  actor: string;
  created_at: string;
};

export type ProofCorrectionView<E extends ProofTimelineEvent = ProofTimelineEvent> = {
  events: readonly E[];
  items: readonly { design: { last_corrected_at: string | null } | null }[];
  proof_sent_at: string | null;
  allowed_transitions: readonly string[];
};

// The event shape a rejection leaves behind: the customer sent the order back from `proof_sent` to a
// pre-proof state. Only `proof.reject` writes that edge with `actor: "customer"` — approval goes to
// `proof_approved`, and a staff withdrawal carries a staff id — so this names a rejection without a
// second copy of the §8 graph living in the browser.
export function isProofRejection(
  event: Pick<ProofTimelineEvent, "from_status" | "to_status" | "actor">,
): boolean {
  return (
    event.from_status === PROOF_SENT &&
    event.to_status !== "cancelled" &&
    event.to_status !== "proof_approved" &&
    event.actor === "customer"
  );
}

function instant(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  return Number.isNaN(ms) ? null : ms;
}

// The latest correction across the order's configured lines, as epoch milliseconds.
function lastCorrectedAt(order: Pick<ProofCorrectionView, "items">): number | null {
  const stamps = order.items
    .map((item) => instant(item.design?.last_corrected_at))
    .filter((ms): ms is number => ms !== null);
  return stamps.length > 0 ? Math.max(...stamps) : null;
}

// The customer's most recent rejection, while nothing the shop has done since answers it.
export function openRejection<E extends ProofTimelineEvent>(order: ProofCorrectionView<E>): E | null {
  const rejection = [...order.events].reverse().find(isProofRejection);
  if (rejection === undefined) return null;
  const rejectedAt = instant(rejection.created_at);
  if (rejectedAt === null) return rejection;

  const corrected = lastCorrectedAt(order);
  if (corrected !== null && corrected >= rejectedAt) return null;
  // `reject` leaves `proof_sent_at` on the proof that was refused, which is older than the
  // rejection; only a proof sent afterwards is newer.
  const sent = instant(order.proof_sent_at);
  if (sent !== null && sent >= rejectedAt) return null;
  return rejection;
}

// Whether a saved correction is waiting to be sent: newer than the last proof sent (or no proof is
// live — a correction made while one was out clears it), and the §8 graph allows the send from here.
export function canSendCorrectedProof(order: ProofCorrectionView): boolean {
  const corrected = lastCorrectedAt(order);
  if (corrected === null || !order.allowed_transitions.includes(PROOF_SENT)) return false;
  const sent = instant(order.proof_sent_at);
  return sent === null || sent < corrected;
}
