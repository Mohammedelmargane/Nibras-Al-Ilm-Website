"""Declarative base and the metadata anchor for Alembic.

This holds only the SQLAlchemy declarative ``Base``; concrete ORM models arrive in T3 and
register themselves against ``Base.metadata``. ``target_metadata`` is what Alembic's
``env.py`` autogenerates against.
"""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Common declarative base for all ORM models."""


target_metadata = Base.metadata
