import { describe, expect, it } from "vitest";

import {
  canSendCorrectedProof,
  isProofRejection,
  openRejection,
  type ProofCorrectionView,
} from "./proof-correction";

type Event = {
  from_status: string | null;
  to_status: string;
  actor: string;
  created_at: string;
  note: string | null;
};

const STAFF = "d15b6925-c70a-4758-8992-88e7bf8a8a2c";

const placed: Event = {
  from_status: "draft",
  to_status: "awaiting_payment",
  actor: "customer",
  created_at: "2026-09-13T21:29:30Z",
  note: null,
};
const proofSent: Event = {
  from_status: "awaiting_payment",
  to_status: "proof_sent",
  actor: STAFF,
  created_at: "2026-09-13T21:37:47Z",
  note: null,
};
const rejected: Event = {
  from_status: "proof_sent",
  to_status: "awaiting_payment",
  actor: "customer",
  created_at: "2026-09-13T21:38:49Z",
  note: "the year is wrong",
};

// The order exactly as a rejection leaves it: proof sent, refused, nothing done since.
function order(overrides: Partial<ProofCorrectionView<Event>> = {}): ProofCorrectionView<Event> {
  return {
    events: [placed, proofSent, rejected],
    items: [{ design: { last_corrected_at: null } }],
    proof_sent_at: proofSent.created_at,
    allowed_transitions: ["cancelled", "proof_sent", "refunded"],
    ...overrides,
  };
}

describe("isProofRejection", () => {
  it("names the customer sending a proof back", () => {
    expect(isProofRejection(rejected)).toBe(true);
  });

  it("does not name an approval, a cancellation or a staff withdrawal", () => {
    expect(isProofRejection({ ...rejected, to_status: "proof_approved" })).toBe(false);
    expect(isProofRejection({ ...rejected, to_status: "cancelled" })).toBe(false);
    expect(isProofRejection({ ...rejected, actor: STAFF })).toBe(false);
  });
});

describe("openRejection", () => {
  it("shows the rejection, with the customer's note, while nothing has answered it", () => {
    expect(openRejection(order())?.note).toBe("the year is wrong");
  });

  it("is gone once the shop saves a correction after it", () => {
    const corrected = order({ items: [{ design: { last_corrected_at: "2026-09-13T21:39:09Z" } }] });
    expect(openRejection(corrected)).toBeNull();
  });

  it("stays when the only correction predates the rejection", () => {
    // Corrected, sent, and then refused again: the second refusal is still unanswered.
    const earlier = order({ items: [{ design: { last_corrected_at: "2026-09-13T21:30:00Z" } }] });
    expect(openRejection(earlier)).not.toBeNull();
  });

  it("is gone once a proof has been sent after it", () => {
    const resent = order({
      events: [placed, proofSent, rejected, { ...proofSent, created_at: "2026-09-13T21:45:00Z" }],
      proof_sent_at: "2026-09-13T21:45:00Z",
    });
    expect(openRejection(resent)).toBeNull();
  });

  it("is null on an order that was never rejected", () => {
    expect(openRejection(order({ events: [placed, proofSent] }))).toBeNull();
  });
});

describe("canSendCorrectedProof", () => {
  it("is false before any correction has been saved", () => {
    expect(canSendCorrectedProof(order())).toBe(false);
  });

  it("is true for a correction newer than the last proof sent", () => {
    const corrected = order({ items: [{ design: { last_corrected_at: "2026-09-13T21:39:09Z" } }] });
    expect(canSendCorrectedProof(corrected)).toBe(true);
  });

  it("is false once the corrected proof has been sent", () => {
    const sent = order({
      items: [{ design: { last_corrected_at: "2026-09-13T21:39:09Z" } }],
      proof_sent_at: "2026-09-13T21:40:00Z",
      allowed_transitions: ["payment_confirmed", "cancelled"],
    });
    expect(canSendCorrectedProof(sent)).toBe(false);
  });

  it("is true when the correction killed a live proof, which clears proof_sent_at", () => {
    const killed = order({
      items: [{ design: { last_corrected_at: "2026-09-13T21:39:09Z" } }],
      proof_sent_at: null,
    });
    expect(canSendCorrectedProof(killed)).toBe(true);
  });

  it("is false where the §8 graph does not allow a send", () => {
    const blocked = order({
      items: [{ design: { last_corrected_at: "2026-09-13T21:39:09Z" } }],
      allowed_transitions: ["cancelled"],
    });
    expect(canSendCorrectedProof(blocked)).toBe(false);
  });
});
