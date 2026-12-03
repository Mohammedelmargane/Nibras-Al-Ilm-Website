"""Cash-on-pickup provider (SPEC §10).

In-store collection: no surcharge, no shipping. Payment is pending until the customer collects and
pays at the counter, when an admin marks it paid. All money is integer dirham (§2).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import PaymentMethod, PaymentStatus
from app.services.payments.base import (
    PaymentContext,
    PaymentInitiation,
    PaymentProvider,
    stamp_status,
)


class CashOnPickupProvider(PaymentProvider):
    method = PaymentMethod.cash_on_pickup

    async def initiate(self, db: AsyncSession, ctx: PaymentContext) -> PaymentInitiation:
        """Await collection; no surcharge is added for in-store pickup."""
        ctx.order.payment_status = PaymentStatus.pending
        return PaymentInitiation(status=PaymentStatus.pending)

    async def verify(
        self,
        db: AsyncSession,
        ctx: PaymentContext,
        *,
        actor: str,
        reference: str | None = None,
    ) -> None:
        """Cash paid at the counter: mark paid."""
        stamp_status(ctx, PaymentStatus.paid, actor=actor)

    async def refund(self, db: AsyncSession, ctx: PaymentContext, *, actor: str) -> None:
        stamp_status(ctx, PaymentStatus.refunded, actor=actor)
