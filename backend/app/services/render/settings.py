"""Reading render configuration out of ``Setting`` rows (Rule 4).

The production pipeline's press-specific parameters — the sublimation bleed and correction table
(T7), the vinyl mirror flag and registration-mark geometry (T8) — are **data, not code**: a shop
recalibrates its press or swaps its cutter without a deploy. Each output family owns its own
profile dataclass; this module holds the mechanics they share, so the "a malformed row must not
take the production pipeline down" behaviour is written once.

Every reader here is **forgiving by design**: a missing or unparseable row falls back to the
caller's default rather than raising. That is deliberate and narrow — it applies only to
*calibration* values, where the default is the identity/no-op and an uncalibrated shop must still
get a correct artefact.
It is not the §13.1 posture for customer input, which is rejected loudly.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from sqlalchemy import select

from app.models.setting import Setting

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


async def load_setting_values(db: AsyncSession, keys: Iterable[str]) -> dict[str, str]:
    """Fetch the given ``Setting`` rows as a ``{key: value}`` map (absent keys simply missing)."""
    rows = await db.execute(select(Setting.key, Setting.value).where(Setting.key.in_(list(keys))))
    return dict(rows.all())


def to_float(raw: str | None, default: float) -> float:
    """Parse a Setting value as a float, falling back to ``default`` when absent or malformed."""
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def to_bool(raw: str | None, default: bool) -> bool:
    """Parse a Setting value as a boolean, falling back to ``default`` when absent or unrecognised.

    Accepts the spellings a human editing a row is likely to type; anything else is *not* silently
    read as false, since that would quietly change what the press produces.
    """
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in ("true", "1", "yes", "on"):
        return True
    if value in ("false", "0", "no", "off"):
        return False
    return default


def to_int(raw: str | None, default: int) -> int:
    """Parse a Setting value as an int, falling back to ``default`` when absent or malformed.

    Accepts the decimal spellings a human types into a row (``"2000"``, ``" 2000 "``, and the
    ``"2000.0"`` a spreadsheet export produces), truncating any fraction: every consumer of this
    is a count or a whole millimetre, and half a millimetre of vinyl is not a quantity the shop
    can measure.
    """
    if raw is None:
        return default
    try:
        return int(float(raw.strip()))
    except ValueError:
        return default
