"""Hosted card-gateway stub (SPEC §10).

§10 asks for a seam so a hosted card gateway can be added later "without touching order logic".
This provider is that seam: it is registered and selectable by ``PaymentMethod.card``, but inert —
every operation raises :class:`CardGatewayNotConfigured` because no gateway is wired in Phase 2.
When a real gateway lands, only this file changes; the registry and the checkout flow do not.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import PaymentMethod
from app.services.payments.base import (
    CardGatewayNotConfigured,
    PaymentContext,
    PaymentInitiation,
    PaymentProvider,
)

_NOT_CONFIGURED = "card payment gateway is not configured"


class CardStubProvider(PaymentProvider):
    method = PaymentMethod.card

    async def initiate(self, db: AsyncSession, ctx: PaymentContext) -> PaymentInitiation:
        raise CardGatewayNotConfigured(_NOT_CONFIGURED)

    async def verify(
        self,
        db: AsyncSession,
        ctx: PaymentContext,
        *,
        actor: str,
        reference: str | None = None,
    ) -> None:
        raise CardGatewayNotConfigured(_NOT_CONFIGURED)

    async def refund(self, db: AsyncSession, ctx: PaymentContext, *, actor: str) -> None:
        raise CardGatewayNotConfigured(_NOT_CONFIGURED)
