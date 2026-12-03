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

import copy
import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import fabric
from app.core.storage import get_storage
from app.models.asset import UploadedAsset
from app.models.configurator import PrintMethod, StoleBase
from app.models.design import Design
from app.models.template import DesignTemplate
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


class TemplateNotFound(DesignError):
    """No template with the given id that a customer may load.

    A retired template answers exactly as a missing one does: it is shop content that is no longer
    offered, and there is nothing useful — or safe — in confirming that it once existed.
    """


async def with_live_image_sources(db: AsyncSession, canvas_json: dict) -> dict:
    """Return ``canvas_json`` with every image object's ``src`` re-minted from its asset (T10).

    ``assets/`` is a signed prefix (§13.5), and a saved canvas carries the ``src`` Fabric serialized
    when the customer placed the image — an address minted at that moment, whose signature is long
    gone by the time the design is resumed. Left alone it is a 403 and the design comes back missing
    its photograph. So the **read layer** replaces it: one query resolves every ``assetId`` on the
    canvas, and each image gets a URL signed now, from the row's ``storage_key``.

    **This tightens Rule 3 rather than bending it.** The ``src`` a client sends has never been
    dereferenced by either tier — the validator resolves ``assetId`` and the renderer reads bytes
    through ``storage_key`` (``app.core.fabric.asset_id``) — and now the ``src`` a client *receives*
    is one this server minted too. Nothing about what prints changes.

    A copy is returned and the stored column is untouched, so this is a rendering concern with no
    migration behind it: the persisted ``src`` stays exactly as inert as it always was. An object
    whose ``assetId`` resolves to nothing — swept, or another owner's — is left verbatim, because
    "this image is gone" is the design validator's finding to make at the next quote, not a
    thumbnail route's.
    """
    objects = fabric.canvas_objects(canvas_json)
    wanted = {
        reference
        for obj in objects
        if fabric.is_image(obj) and (reference := fabric.asset_id(obj)) is not None
    }
    if not wanted:
        return canvas_json

    rows = (
        (await db.execute(select(UploadedAsset).where(UploadedAsset.id.in_(wanted))))
        .scalars()
        .all()
    )
    keys = {row.id: row.storage_key for row in rows}
    if not keys:
        return canvas_json

    storage = get_storage()
    refreshed = copy.deepcopy(canvas_json)
    for obj in fabric.canvas_objects(refreshed):
        if not fabric.is_image(obj):
            continue
        key = keys.get(fabric.asset_id(obj))
        if key is not None:
            obj["src"] = storage.url_for(key)
    return refreshed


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
    brief: dict | None = None,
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
        # The guided flow's record of what the customer asked for (T43); ``None`` for a design drawn
        # in the editor. Written **with** the row rather than set on it afterwards: a second UPDATE
        # leaves the ``updated_at`` the trigger refreshes unloaded, and reading it back to serialise
        # the response is then a lazy load in async code (T38's `MissingGreenlet`).
        brief=brief,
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
    stole_base_id: int | None = None,
    method: PrintMethod | None = None,
    thumbnail_url: str | None = None,
) -> Design:
    """Autosave a design (§5.3, Q7): its canvas and the stole and method it is now on.

    Owner-scoped.

    Not re-validated — a draft may be legitimately mid-edit; the Rule-3 gate is cart-add / checkout,
    which is also where a stole that does not allow the chosen method is refused.

    **The stole and method are saved here, not only at create** (T40). The row exists before the
    customer has chosen anything — :func:`create_design_from_template` writes it the moment a
    template loads — and the cart and checkout read both off it. When this saved the canvas alone, a
    customer who loaded a sublimation template and switched to vinyl was sold sublimation. ``None``
    keeps the row's current value.

    The one check is that a named stole **exists**: the column is a foreign key, so a missing one
    would otherwise surface as an integrity error rather than a ``design.*`` code.

    Raises :class:`DesignNotFound`, or :class:`design_validation.DesignValidationError` with
    ``design.stole_not_found``.
    """
    design = await get_design(db, owner, design_id)
    if stole_base_id is not None and stole_base_id != design.stole_base_id:
        if await db.get(StoleBase, stole_base_id) is None:
            raise design_validation.DesignValidationError(design_validation.STOLE_NOT_FOUND)
        design.stole_base_id = stole_base_id
    if method is not None:
        design.method = method
    design.canvas_json = canvas_json
    if thumbnail_url is not None:
        design.thumbnail_url = thumbnail_url
    await db.flush()
    return design


async def create_design_from_template(
    db: AsyncSession,
    owner: DesignOwner,
    *,
    template_id: int,
) -> Design:
    """Start a design **from** a shop template (§5.7) — a server-side copy, validated like any save.

    §5.7 calls templates the fastest path to conversion, and this is the whole of that path: the
    customer names a template id, and everything else is read off the row. The canvas never
    round-trips through the client, so a template cannot be loaded "with modifications" that were
    never in it (Rule 3).

    It is deliberately :func:`create_design` underneath rather than a second insert. That is what
    makes the guarantees identical to an ordinary save: the stole must still be active, the method
    must still be in its ``allowed_methods``, and the full §13.1 re-validation runs — so a template
    that has gone stale (its stole retired, a vinyl colour it uses out of stock, a platen that
    shrank) is **rejected with the same specific ``design.*`` code a customer's own design would
    get**, never silently corrected. The copy is what is new here; nothing about validation is.

    The result is a **new row the customer owns**. The template is not referenced, only read, so
    editing or retiring it afterwards cannot reach into work already saved — which is also why
    there is no foreign key between the two tables.
    """
    template = await db.get(DesignTemplate, template_id)
    if template is None or not template.is_active:
        raise TemplateNotFound(str(template_id))

    return await create_design(
        db,
        owner,
        stole_base_id=template.stole_base_id,
        method=template.method,
        # Deep-copied: the new design and the template must not share a mutable JSONB value, or the
        # customer's first edit would rewrite the shop's template.
        canvas_json=copy.deepcopy(template.canvas_json),
        # The shop's preview, so a template-derived design has a picture before its first autosave
        # replaces it with the customer's own canvas. A URL, never bytes (§13.3).
        thumbnail_url=template.thumbnail_url,
    )
