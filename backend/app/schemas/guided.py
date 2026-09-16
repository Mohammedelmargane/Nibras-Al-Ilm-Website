"""Guided-order wire contract — ``POST /designs/from-brief`` (SPEC §5 extension, T43).

The stepped alternative to the configurator: the customer says what goes on each side of the stole
and the server lays it out (``services/guided``). The request is the customer's *answers*, never
geometry — no coordinates, no sizes, nothing the client could get wrong or forge. What comes back is
an ordinary :class:`~app.schemas.design.DesignOut`, because a guided order is a design order from
that point on.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field, field_validator

from app.models.configurator import PrintMethod


class GuidedSideRequest(BaseModel):
    """What the customer wants on one side of the stole.

    ``panel_index`` is the side's position in the style's own panel list, as
    ``GET /configurator/stoles`` returns it — the client names a side the shop defined rather than
    inventing one. ``fill`` is the ink colour: a vinyl swatch's hex, or the colour picked for
    sublimation; the validator holds it to the §5.1 palette rules either way (Rule 3).
    """

    panel_index: int = Field(..., ge=0, le=15)
    text: str = Field(..., min_length=1, max_length=200)
    font_family: str = Field(..., min_length=1, max_length=128)
    fill: str = Field(..., pattern=r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
    #: Whether this side carries the graduate's name — one name per stole, filled in from a class
    #: list (§7). At most one side may be marked.
    personalise: bool = False

    @field_validator("text", "font_family")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class GuidedOrderRequest(BaseModel):
    """A stole ordered by answering questions: the stole, the method, and each side's text."""

    stole_base_id: int = Field(..., ge=1)
    method: PrintMethod
    sides: list[GuidedSideRequest] = Field(..., min_length=1, max_length=16)
    #: Anything the customer wants the designer to know ("the university logo above the name").
    note: str | None = Field(default=None, max_length=1000)
    #: A logo or sketch already uploaded (§5.7 assets). Kept as a **reference for the shop**, not
    #: placed on the canvas: vinyl cannot print a raster at all, and an image nobody positioned is
    #: not ink anyone should be charged for.
    reference_asset_id: uuid.UUID | None = None
