"""Bank transfer provider (SPEC §10, §13.3, §13.6).

The dominant method in this market: the customer sees the shop's account details, transfers the
money out of band, uploads a **receipt** as proof, and an admin marks it verified. §10 asks for a
polished first-class flow, so the account details are real data-driven values (read from
``payment.bank_transfer.*`` Setting rows — Rule 4, not hardcoded), and the receipt is validated by
magic bytes (§13.6) and stored via the :class:`StorageBackend` abstraction as a **URL only** —
never base64 (§13.3).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.imagetype import sniff_image
from app.core.storage import StorageBackend
from app.models.order import PaymentMethod, PaymentStatus
from app.models.payment import Payment
from app.models.setting import Setting
from app.services.payments.base import (
    PaymentContext,
    PaymentInitiation,
    PaymentProvider,
    ReceiptTooLarge,
    UnsupportedReceiptType,
    stamp_status,
)

# Bank account detail Setting keys (Rule 4). Mapped to instruction keys the frontend labels.
_BANK_DETAIL_SETTINGS: tuple[tuple[str, str], ...] = (
    ("payment.bank_transfer.bank_name", "bank_name"),
    ("payment.bank_transfer.account_name", "account_name"),
    ("payment.bank_transfer.account_number", "account_number"),
    ("payment.bank_transfer.iban", "iban"),
)

# Receipt uploads are proof-of-transfer images, not archives.
_MAX_RECEIPT_BYTES = 10 * 1024 * 1024


class BankTransferProvider(PaymentProvider):
    method = PaymentMethod.bank_transfer

    async def initiate(self, db: AsyncSession, ctx: PaymentContext) -> PaymentInitiation:
        """Surface the shop's account details and await a receipt + admin verification."""
        instructions = await self._account_details(db)
        ctx.order.payment_status = PaymentStatus.awaiting_verification
        return PaymentInitiation(
            status=PaymentStatus.awaiting_verification,
            instructions=instructions,
        )

    async def verify(
        self,
        db: AsyncSession,
        ctx: PaymentContext,
        *,
        actor: str,
        reference: str | None = None,
    ) -> None:
        """Admin confirms the transfer landed: mark paid and stamp the verifier."""
        stamp_status(ctx, PaymentStatus.paid, actor=actor)
        if reference is not None:
            ctx.payment.provider_reference = reference

    async def refund(self, db: AsyncSession, ctx: PaymentContext, *, actor: str) -> None:
        stamp_status(ctx, PaymentStatus.refunded, actor=actor)

    @staticmethod
    def save_receipt(storage: StorageBackend, payment: Payment, *, data: bytes) -> str:
        """Validate + store a receipt image and record its URL on the payment (§13.3/§13.6).

        Returns the persisted URL. Raises :class:`ReceiptTooLarge` / :class:`UnsupportedReceiptType`
        (the router maps them to 413 / 415). Only the URL is persisted — never the bytes/base64.
        """
        if len(data) > _MAX_RECEIPT_BYTES:
            raise ReceiptTooLarge(f"{len(data)} bytes")
        sniffed = sniff_image(data)
        if sniffed is None:
            # Validated by content, never by a client-supplied extension (§13.6).
            raise UnsupportedReceiptType("not a supported image")
        content_type, extension = sniffed

        key = f"receipts/{payment.order_id}/{uuid.uuid4().hex}.{extension}"
        url = storage.save(key, data, content_type=content_type)
        payment.receipt_url = url
        return url

    @staticmethod
    async def _account_details(db: AsyncSession) -> dict[str, str]:
        """Read the ``payment.bank_transfer.*`` Setting rows into instruction fields (Rule 4)."""
        keys = [key for key, _ in _BANK_DETAIL_SETTINGS]
        rows = dict(
            (
                await db.execute(select(Setting.key, Setting.value).where(Setting.key.in_(keys)))
            ).all()
        )
        return {field_name: rows[key] for key, field_name in _BANK_DETAIL_SETTINGS if rows.get(key)}
