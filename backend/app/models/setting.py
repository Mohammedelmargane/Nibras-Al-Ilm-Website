"""Setting — a key/value store (SPEC §3 "Commerce support").

Holds operational configuration that is data, not code: tax rate, VAT number, shop hours,
the currency minor-unit scale, etc. Rows are seeded in T7. No business values are hardcoded
in the model itself (Rule 4).
"""

from __future__ import annotations

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.base import TimestampMixin


class Setting(TimestampMixin, Base):
    __tablename__ = "setting"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(String(512), nullable=True)
