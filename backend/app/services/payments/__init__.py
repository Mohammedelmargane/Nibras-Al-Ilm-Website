"""Payment providers package + registry (SPEC §10).

A single :func:`get_payment_provider` maps a :class:`~app.models.order.PaymentMethod` to the
provider that handles it, so the checkout (T8) and admin verify (T10) select a provider by the
order's method without knowing the concrete classes. Adding a real card gateway later is a
one-line registry change (swap the stub) — order logic is untouched (§10).
"""

from __future__ import annotations

from app.models.order import PaymentMethod
from app.services.payments.bank_transfer import BankTransferProvider
from app.services.payments.base import (
    CardGatewayNotConfigured,
    InvalidPaymentState,
    OrderCapExceeded,
    PaymentContext,
    PaymentError,
    PaymentInitiation,
    PaymentProvider,
    ReceiptTooLarge,
    UnsupportedReceiptType,
)
from app.services.payments.card_stub import CardStubProvider
from app.services.payments.cod import CashOnDeliveryProvider
from app.services.payments.pickup import CashOnPickupProvider

# One singleton per method — providers are stateless (they act on the passed-in context).
_REGISTRY: dict[PaymentMethod, PaymentProvider] = {
    provider.method: provider
    for provider in (
        BankTransferProvider(),
        CashOnDeliveryProvider(),
        CashOnPickupProvider(),
        CardStubProvider(),
    )
}


def get_payment_provider(method: PaymentMethod) -> PaymentProvider:
    """Return the provider handling ``method`` (§10). Raises ``KeyError`` for an unknown method."""
    return _REGISTRY[method]


__all__ = [
    "BankTransferProvider",
    "CardGatewayNotConfigured",
    "CardStubProvider",
    "CashOnDeliveryProvider",
    "CashOnPickupProvider",
    "InvalidPaymentState",
    "OrderCapExceeded",
    "PaymentContext",
    "PaymentError",
    "PaymentInitiation",
    "PaymentProvider",
    "ReceiptTooLarge",
    "UnsupportedReceiptType",
    "get_payment_provider",
]
