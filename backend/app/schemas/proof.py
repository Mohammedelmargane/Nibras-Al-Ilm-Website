"""Customer proof-approval wire contract (SPEC §8, §12).

What the tokenised, no-login page shows and sends back. Deliberately thin: the token holder is an
unauthenticated caller who proved nothing but possession of the link, so the payload carries what is
needed to *review a proof* — the order number, what was ordered, and the rendered proof — and none
of the customer's contact details or payment data.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ProofOut(BaseModel):
    """The proof under review, for the §8 approval page."""

    order_number: str
    status: str
    # The rendered T9 proof PDF; None only if it has not been rendered yet (a re-proof in flight).
    proof_url: str | None = None
    proof_sent_at: datetime | None = None
    proof_approved_at: datetime | None = None
    # Whether this token can still act — false once approved or rejected.
    is_pending: bool = True
    quantity: int = 0
    method: str | None = None
    stole_name_ar: str | None = None
    stole_name_en: str | None = None
    stole_hex: str | None = None


class ProofRejectRequest(BaseModel):
    """The customer's reason for asking for a change (§8/Q9) — optional but strongly encouraged."""

    note: str | None = Field(default=None, max_length=2000)
