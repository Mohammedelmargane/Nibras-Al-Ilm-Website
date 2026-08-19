"""Payment provider + registry tests (SPEC §10, §13.3, §13.6).

Service-level coverage against the throwaway ``nibras_test`` DB (rolled back per test): the
registry returns the right provider per method; bank transfer surfaces account details from
Setting rows (Rule 4), stores a receipt as a URL — never base64 (§13.3) — validated by magic
bytes (§13.6), and verify/refund transition ``Order.payment_status``; COD applies the surcharge
and rejects an over-cap order; pickup is surcharge-free; the card stub is present but inert (§10).
Money is written directly in dirham (integer minor units, §2).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from app.core.storage import LocalStorageBackend
from app.models.order import Order, PaymentMethod, PaymentStatus
from app.models.payment import Payment
from app.models.setting import Setting
from app.services.payments import (
    BankTransferProvider,
    CardGatewayNotConfigured,
    CardStubProvider,
    CashOnDeliveryProvider,
    CashOnPickupProvider,
    OrderCapExceeded,
    PaymentContext,
    ReceiptTooLarge,
    UnsupportedReceiptType,
    get_payment_provider,
)
from app.services.payments import bank_transfer as bank_transfer_module
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.db

# A minimal but real PNG magic-byte header — enough for the content sniffer (§13.6).
_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

# Money in dirham (minor units).
COD_SURCHARGE = 5_000
COD_CAP = 2_000_000


def _files_under(root: Path, pattern: str = "*") -> list[Path]:
    """Sync filesystem scan (kept out of the async test bodies for ASYNC240)."""
    return [p for p in root.rglob(pattern) if p.is_file()]


async def _make_order(
    db: AsyncSession, *, method: PaymentMethod, grand_total: int = 0
) -> tuple[Order, Payment]:
    order = Order(
        order_number=f"NB-2026-{uuid.uuid4().hex[:6]}",
        customer_name="اختبار",
        customer_phone="0910000000",
        payment_method=method,
        grand_total=grand_total,
    )
    db.add(order)
    await db.flush()
    payment = Payment(order_id=order.id, method=method, amount=grand_total)
    db.add(payment)
    await db.flush()
    return order, payment


async def _seed_bank_settings(db: AsyncSession) -> None:
    db.add_all(
        [
            Setting(key="payment.bank_transfer.bank_name", value="مصرف / Demo Bank"),
            Setting(key="payment.bank_transfer.account_name", value="نبراس العلم"),
            Setting(key="payment.bank_transfer.account_number", value="0011-2233"),
            Setting(key="payment.bank_transfer.iban", value="LY83002001000000123456789"),
        ]
    )
    await db.flush()


# --- Registry ----------------------------------------------------------------------------


async def test_registry_returns_provider_per_method() -> None:
    expected = {
        PaymentMethod.bank_transfer: BankTransferProvider,
        PaymentMethod.cash_on_delivery: CashOnDeliveryProvider,
        PaymentMethod.cash_on_pickup: CashOnPickupProvider,
        PaymentMethod.card: CardStubProvider,
    }
    for method, cls in expected.items():
        provider = get_payment_provider(method)
        assert isinstance(provider, cls)
        assert provider.method == method


# --- Bank transfer -----------------------------------------------------------------------


async def test_bank_transfer_initiate_returns_account_details(db_session: AsyncSession) -> None:
    await _seed_bank_settings(db_session)
    order, payment = await _make_order(db_session, method=PaymentMethod.bank_transfer)
    provider = get_payment_provider(PaymentMethod.bank_transfer)

    result = await provider.initiate(db_session, PaymentContext(order=order, payment=payment))

    # Account details come from Setting rows (Rule 4), and the order awaits admin verification.
    assert result.status == PaymentStatus.awaiting_verification
    assert order.payment_status == PaymentStatus.awaiting_verification
    assert result.instructions["bank_name"] == "مصرف / Demo Bank"
    assert result.instructions["account_number"] == "0011-2233"
    assert set(result.instructions) == {"bank_name", "account_name", "account_number", "iban"}


async def test_bank_transfer_initiate_omits_missing_details(db_session: AsyncSession) -> None:
    # With no Setting rows the instructions are empty rather than carrying placeholder literals.
    order, payment = await _make_order(db_session, method=PaymentMethod.bank_transfer)
    provider = get_payment_provider(PaymentMethod.bank_transfer)
    result = await provider.initiate(db_session, PaymentContext(order=order, payment=payment))
    assert result.instructions == {}


async def test_bank_transfer_receipt_persists_url_not_base64(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    _order, payment = await _make_order(db_session, method=PaymentMethod.bank_transfer)
    storage = LocalStorageBackend(str(tmp_path), "http://test/media")

    url = BankTransferProvider.save_receipt(storage, payment, data=_PNG_BYTES)

    # Only the URL is persisted — never base64 or the bytes (§13.3).
    assert url == payment.receipt_url
    assert url.startswith("http://test/media/")
    assert "base64" not in url and "data:" not in url
    # The bytes actually landed in storage under the temp root.
    assert _files_under(tmp_path, "*.png"), "receipt not written to storage"


async def test_bank_transfer_receipt_rejects_non_image(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    _order, payment = await _make_order(db_session, method=PaymentMethod.bank_transfer)
    storage = LocalStorageBackend(str(tmp_path), "http://test/media")

    with pytest.raises(UnsupportedReceiptType):
        BankTransferProvider.save_receipt(storage, payment, data=b"this is not an image")

    assert payment.receipt_url is None
    assert not _files_under(tmp_path), "rejected receipt must not touch storage"


async def test_bank_transfer_receipt_rejects_oversize(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bank_transfer_module, "_MAX_RECEIPT_BYTES", 4)
    _order, payment = await _make_order(db_session, method=PaymentMethod.bank_transfer)
    storage = LocalStorageBackend(str(tmp_path), "http://test/media")

    with pytest.raises(ReceiptTooLarge):
        BankTransferProvider.save_receipt(storage, payment, data=_PNG_BYTES)
    assert payment.receipt_url is None


async def test_bank_transfer_verify_and_refund_transition_status(
    db_session: AsyncSession,
) -> None:
    order, payment = await _make_order(db_session, method=PaymentMethod.bank_transfer)
    provider = get_payment_provider(PaymentMethod.bank_transfer)
    ctx = PaymentContext(order=order, payment=payment)

    await provider.verify(db_session, ctx, actor="admin-1", reference="TXN-9")
    assert order.payment_status == PaymentStatus.paid
    assert payment.verified_by == "admin-1"
    assert payment.verified_at is not None
    assert payment.provider_reference == "TXN-9"

    await provider.refund(db_session, ctx, actor="admin-1")
    assert order.payment_status == PaymentStatus.refunded


# --- Cash on delivery --------------------------------------------------------------------


async def test_cod_initiate_applies_surcharge_under_cap(db_session: AsyncSession) -> None:
    order, payment = await _make_order(
        db_session, method=PaymentMethod.cash_on_delivery, grand_total=1_000_000
    )
    provider = get_payment_provider(PaymentMethod.cash_on_delivery)

    result = await provider.initiate(
        db_session,
        PaymentContext(
            order=order, payment=payment, cod_surcharge=COD_SURCHARGE, cod_max_total=COD_CAP
        ),
    )
    assert result.status == PaymentStatus.pending
    assert order.payment_status == PaymentStatus.pending
    assert payment.surcharge == COD_SURCHARGE


async def test_cod_initiate_rejects_over_cap(db_session: AsyncSession) -> None:
    order, payment = await _make_order(
        db_session, method=PaymentMethod.cash_on_delivery, grand_total=3_000_000
    )
    provider = get_payment_provider(PaymentMethod.cash_on_delivery)

    with pytest.raises(OrderCapExceeded):
        await provider.initiate(
            db_session,
            PaymentContext(
                order=order, payment=payment, cod_surcharge=COD_SURCHARGE, cod_max_total=COD_CAP
            ),
        )


async def test_cod_initiate_allows_when_no_cap(db_session: AsyncSession) -> None:
    order, payment = await _make_order(
        db_session, method=PaymentMethod.cash_on_delivery, grand_total=9_000_000
    )
    provider = get_payment_provider(PaymentMethod.cash_on_delivery)
    result = await provider.initiate(
        db_session,
        PaymentContext(
            order=order, payment=payment, cod_surcharge=COD_SURCHARGE, cod_max_total=None
        ),
    )
    assert result.status == PaymentStatus.pending
    assert payment.surcharge == COD_SURCHARGE


# --- Cash on pickup ----------------------------------------------------------------------


async def test_pickup_initiate_is_surcharge_free(db_session: AsyncSession) -> None:
    order, payment = await _make_order(db_session, method=PaymentMethod.cash_on_pickup)
    provider = get_payment_provider(PaymentMethod.cash_on_pickup)
    result = await provider.initiate(db_session, PaymentContext(order=order, payment=payment))
    assert result.status == PaymentStatus.pending
    assert order.payment_status == PaymentStatus.pending
    assert payment.surcharge == 0


# --- Card stub ---------------------------------------------------------------------------


async def test_card_stub_is_present_but_inert(db_session: AsyncSession) -> None:
    order, payment = await _make_order(db_session, method=PaymentMethod.card)
    provider = get_payment_provider(PaymentMethod.card)
    with pytest.raises(CardGatewayNotConfigured):
        await provider.initiate(db_session, PaymentContext(order=order, payment=payment))
