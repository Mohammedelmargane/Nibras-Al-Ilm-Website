"""ORM models package.

Importing this package registers every model on ``Base.metadata``. It is the single import
point used by ``migrations/env.py`` (so autogenerate/upgrade sees all tables) and by any
code that needs the model classes.
"""

from __future__ import annotations

from app.models.catalogue import (
    Category,
    PriceTier,
    Product,
    ProductImage,
    ProductType,
    ProductVariant,
)
from app.models.setting import Setting
from app.models.user import Address, User, UserRole

__all__ = [
    "Address",
    "Category",
    "PriceTier",
    "Product",
    "ProductImage",
    "ProductType",
    "ProductVariant",
    "Setting",
    "User",
    "UserRole",
]
