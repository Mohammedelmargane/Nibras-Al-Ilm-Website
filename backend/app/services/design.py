"""Design service — save / resume / share of configurator designs (SPEC §3, §5.3, §13).

A ``Design`` is a first-class row (§3): saving it is what makes "reload the page and add it to the
cart" work (§15). It belongs to a registered ``user_id`` **or** a guest ``session_id`` (the Redis
session id, exactly like the guest ``Cart`` — Q6); it resumes within the owning session by id and,
from anywhere, by the opaque ``share_token`` credential.

**Rule 3.** :func:`create_design` re-validates the payload against the DB through the shared T5
``design_validation.validate_design`` before the row is written — the stole exists and is active,
the method is allowed, fonts/colours are real and in stock, objects are in bounds, the §5.8 Arabic
constraints hold. Autosave (:func:`update_design`) persists a possibly mid-edit draft and is **not**
re-validated; the authoritative gate is cart-add / checkout (§13.1). The router owns HTTP, thumbnail
storage and rate-limiting; this layer never touches ``Request``/``HTTPException``.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.configurator import PrintMethod
from app.models.design import Design
from app.services import assets as asset_service
from app.services import design_validation

# Byte length of the URL-safe share token before base64 expansion (~43 chars, well under the
# ``Design.share_token`` VARCHAR(64)). Opaque + unguessable — the resume/share credential (§3).
_SHARE_TOKEN_BYTES = 32


@dataclass(frozen=True)
class DesignOwner:
    """Who a design belongs to: a registered user **or** a guest session (never neither)."""

    user_id: uuid.UUID | None
    session_id: str | None


class DesignError(Exception):
    """Base class for design domain errors."""


class DesignNotFound(DesignError):
    """No design with the given id/token that this owner may access."""


def _owns(owner: DesignOwner, design: Design) -> bool:
    """Whether ``owner`` may resume ``design`` by id (its user, or a matching guest session)."""
    if owner.user_id is not None:
        return design.user_id == owner.user_id
    return design.user_id is None and design.session_id == owner.session_id


async def create_design(
    db: AsyncSession,
    owner: DesignOwner,
    *,
    stole_base_id: int,
    method: PrintMethod,
    canvas_json: dict,
    thumbnail_url: str | None = None,
) -> Design:
    """Validate (Rule 3) then persist a new design; return it with a fresh ``share_token``.

    Raises :class:`design_validation.DesignValidationError` (the router maps its ``code`` to 422)
    when the payload fails server-side validation — never a silent correction (§13.1).
    """
    await design_validation.validate_design(
        db,
        stole_base_id=stole_base_id,
        method=method,
        canvas_json=canvas_json,
        # A design's owner is also the owner an image object's `assetId` is checked against (§5.7,
        # Phase-5 T10): you may only place an image you uploaded. The two owner types are siblings
        # rather than one shared type (see `AssetOwner`), so the pair is re-stated, not passed on.
        asset_owner=asset_service.AssetOwner(user_id=owner.user_id, session_id=owner.session_id),
    )

    design = Design(
        user_id=owner.user_id,
        session_id=None if owner.user_id is not None else owner.session_id,
        stole_base_id=stole_base_id,
        method=method,
        canvas_json=canvas_json,
        thumbnail_url=thumbnail_url,
        share_token=secrets.token_urlsafe(_SHARE_TOKEN_BYTES),
    )
    db.add(design)
    await db.flush()
    return design


async def get_design(db: AsyncSession, owner: DesignOwner, design_id: uuid.UUID) -> Design:
    """Load a design the owner may resume by id, or raise :class:`DesignNotFound`.

    A design this owner does not own returns the same ``DesignNotFound`` as a missing one — never
    reveal another owner's design exists.
    """
    design = await db.get(Design, design_id)
    if design is None or not _owns(owner, design):
        raise DesignNotFound(str(design_id))
    return design


async def get_design_by_token(db: AsyncSession, share_token: str) -> Design:
    """Resume a design by its ``share_token`` credential (any session, §3), or raise."""
    design = await db.scalar(select(Design).where(Design.share_token == share_token))
    if design is None:
        raise DesignNotFound(share_token)
    return design


async def update_design(
    db: AsyncSession,
    owner: DesignOwner,
    design_id: uuid.UUID,
    *,
    canvas_json: dict,
    thumbnail_url: str | None = None,
) -> Design:
    """Autosave a design's canvas (§5.3, Q7); optionally replace its thumbnail. Owner-scoped.

    Not re-validated — a draft may be legitimately mid-edit; the Rule-3 gate is cart-add / checkout.
    """
    design = await get_design(db, owner, design_id)
    design.canvas_json = canvas_json
    if thumbnail_url is not None:
        design.thumbnail_url = thumbnail_url
    await db.flush()
    return design
