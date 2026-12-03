"""ORM models package.

Importing this package registers every model on ``Base.metadata``. It is the single import
point used by ``migrations/env.py`` (so autogenerate/upgrade sees all tables) and by any
code that needs the model classes.
"""

from __future__ import annotations

from app.models.asset import UploadedAsset, VirusScanStatus
from app.models.cart import Cart, CartItem
from app.models.catalogue import (
    Category,
    PriceTier,
    Product,
    ProductImage,
    ProductType,
    ProductVariant,
)
from app.models.commerce import (
    Coupon,
    DiscountType,
    ShippingRate,
    ShippingRateType,
    ShippingZone,
)
from app.models.configurator import (
    ClipArt,
    DesignFont,
    PrintMethod,
    StoleBase,
    StoleColour,
    StolePanel,
    StoleStyle,
    VinylColor,
    VinylFinish,
)
from app.models.design import Design
from app.models.order import (
    Order,
    OrderEvent,
    OrderItem,
    OrderItemDesignRevision,
    OrderNumberCounter,
    OrderStatus,
    PaymentMethod,
    PaymentStatus,
)
from app.models.payment import Payment
from app.models.personalization import (
    EntrySource,
    PersonalizationEntry,
    PersonalizationSet,
)
from app.models.production import ProductionFile, ProductionFileKind
from app.models.setting import Setting
from app.models.template import DesignTemplate
from app.models.user import Address, User, UserRole

__all__ = [
    "Address",
    "Cart",
    "CartItem",
    "Category",
    "ClipArt",
    "Coupon",
    "Design",
    "DesignFont",
    "DesignTemplate",
    "DiscountType",
    "EntrySource",
    "Order",
    "OrderEvent",
    "OrderItem",
    "OrderItemDesignRevision",
    "OrderNumberCounter",
    "OrderStatus",
    "Payment",
    "PaymentMethod",
    "PaymentStatus",
    "PersonalizationEntry",
    "PersonalizationSet",
    "PriceTier",
    "PrintMethod",
    "Product",
    "ProductionFile",
    "ProductionFileKind",
    "ProductImage",
    "ProductType",
    "ProductVariant",
    "ShippingRate",
    "ShippingRateType",
    "ShippingZone",
    "Setting",
    "StoleBase",
    "StoleColour",
    "StoleStyle",
    "StolePanel",
    "UploadedAsset",
    "User",
    "UserRole",
    "VinylColor",
    "VinylFinish",
    "VirusScanStatus",
]
