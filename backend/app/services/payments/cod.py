"""Cash-on-delivery provider (SPEC §10).

Enforces the per-zone order cap (§10). The cap is resolved from the DB by the shipping service
(per-zone column, global Setting fallback, Q10) and handed in via :class:`PaymentContext`, so this
provider never hardcodes a limit or reads shipping tables directly (Rule 4). **No surcharge** is
added: paying on delivery costs the customer nothing extra (product owner, 2026-09-15 — a recorded
deviation from §10's "configurable per-zone surcharge"). All money is integer dirham (§2).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import PaymentMethod, PaymentStatus
from app.services.payments.base import (
    OrderCapExceeded,
    PaymentContext,
    PaymentInitiation,
    PaymentProvider,
    stamp_status,
)


class CashOnDeliveryProvider(PaymentProvider):
    method = PaymentMethod.cash_on_delivery

    async def initiate(self, db: AsyncSession, ctx: PaymentContext) -> PaymentInitiation:
        """Reject an order above the zone's cap, else await the cash at the door (§10)."""
        if ctx.cod_max_total is not None and ctx.order.grand_total > ctx.cod_max_total:
            raise OrderCapExceeded(
                f"grand_total {ctx.order.grand_total} exceeds COD cap {ctx.cod_max_total}"
            )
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
        """Cash collected on delivery: mark paid."""
        stamp_status(ctx, PaymentStatus.paid, actor=actor)

    async def refund(self, db: AsyncSession, ctx: PaymentContext, *, actor: str) -> None:
        stamp_status(ctx, PaymentStatus.refunded, actor=actor)
