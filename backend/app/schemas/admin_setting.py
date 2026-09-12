"""Admin settings wire shapes (SPEC §11 extension, T29)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.services.admin_settings import SettingKind


class SettingOut(BaseModel):
    """One `Setting` row as the admin screen reads it.

    ``kind`` is what lets the screen render a number field for a fee, a checkbox for
    ``mirror_cut`` and a textarea for a JSON map, instead of one text box for all sixty-three —
    and it is the server's answer rather than a pattern the client matches on the key name.

    ``editable`` is false for a blocked row (``services/admin_settings.BLOCKED``). Blocked rows are
    still returned: the shop seeing the value and being told a developer owns it is more useful than
    a row that appears not to exist.
    """

    key: str
    value: str
    #: Shipped with the code and overwritten by `make seed`, so it is documentation rather than
    #: shop content — read-only here.
    description: str | None = None
    kind: SettingKind
    editable: bool


class SettingListOut(BaseModel):
    settings: list[SettingOut]


class SettingUpdateRequest(BaseModel):
    """A new value for one row.

    Always a string, whatever the ``kind``: `Setting.value` is a text column and the service
    normalises on the way in, so the client is not asked to guess whether a fee travels as `25000`
    or `"25000"`. Length-capped to the column (`Text` is unbounded, but a 100 kB swatch map is not
    a configuration value).
    """

    value: str = Field(..., max_length=8192)
