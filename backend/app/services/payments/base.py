"""Payment provider interface (SPEC §10).

Every payment method is a :class:`PaymentProvider` with ``initiate()``, ``verify()`` and
``refund()`` — the three verbs §10 mandates, so a hosted card gateway can be added later without
touching order logic. Providers are **web-agnostic** (no ``Request``/``HTTPException``), like every
other service here: they mutate the domain objects and raise domain errors; the eventual HTTP
surface (T8 checkout / T10 admin verify / T12 UI) maps those errors to status codes.

The authoritative payment status is ``Order.payment_status`` (§3); providers transition it. The
:class:`~app.models.payment.Payment` row is a metadata sidecar (Q5) — surcharge, receipt URL,
provider reference, verifier. All money is integer minor units (dirham, §2).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order, PaymentMethod, PaymentStatus
from app.models.payment import Payment


class PaymentError(Exception):
    """Base class for payment domain errors."""


class OrderCapExceeded(PaymentError):
    """The order total is above the cash-on-delivery cap for its zone (§10)."""


class UnsupportedReceiptType(PaymentError):
    """An uploaded bank-transfer receipt is not a supported image (§13.6) → HTTP 415."""


class ReceiptTooLarge(PaymentError):
    """An uploaded bank-transfer receipt exceeds the size limit → HTTP 413."""


class CardGatewayNotConfigured(PaymentError):
    """The card method is a stub with no live gateway wired (§10)."""


class InvalidPaymentState(PaymentError):
    """A transition (verify/refund) was requested from an incompatible payment state."""


@dataclass(slots=True)
class PaymentContext:
    """Everything a provider needs to act on a payment, bundled to keep signatures uniform.

    Passing the already-loaded ``order`` + ``payment`` avoids an async relationship lazy-load
    (``MissingGreenlet``). COD terms are resolved by the shipping service (per-zone value with a
    global Setting fallback, Q10) and handed in, so the COD provider stays decoupled from
    shipping internals.
    """

    order: Order
    payment: Payment
    cod_surcharge: int = 0
    cod_max_total: int | None = None


@dataclass(slots=True)
class PaymentInitiation:
    """The result of ``initiate()``: the new payment status plus any display instructions.

    ``instructions`` carries data-driven values only (e.g. bank account details read from
    Setting rows, Rule 4) — never user-facing labels, which live in message files (Rule 5).
    """

    status: PaymentStatus
    instructions: dict[str, str] = field(default_factory=dict)


def stamp_status(ctx: PaymentContext, status: PaymentStatus, *, actor: str) -> None:
    """Transition ``order.payment_status`` and record who/when on the sidecar.

    The shared terminal transition for ``verify`` (→ ``paid``) and ``refund`` (→ ``refunded``)
    across the three real providers, so the bookkeeping lives in one place.
    """
    ctx.order.payment_status = status
    ctx.payment.verified_by = actor
    ctx.payment.verified_at = datetime.now(UTC)


class PaymentProvider(ABC):
    """Interface every payment method implements (§10)."""

    #: The method this provider handles; the registry keys on it.
    method: PaymentMethod

    @abstractmethod
    async def initiate(self, db: AsyncSession, ctx: PaymentContext) -> PaymentInitiation:
        """Begin collection: set ``order.payment_status`` and any sidecar fields; return display
        instructions. Raises a :class:`PaymentError` when the method cannot be initiated."""

    @abstractmethod
    async def verify(
        self,
        db: AsyncSession,
        ctx: PaymentContext,
        *,
        actor: str,
        reference: str | None = None,
    ) -> None:
        """Mark the payment received (→ ``paid``) and record who/when on the sidecar."""

    @abstractmethod
    async def refund(self, db: AsyncSession, ctx: PaymentContext, *, actor: str) -> None:
        """Reverse a payment (→ ``refunded``)."""
