"""Design wire contract for the ``/designs`` routes (SPEC §3, §5.3, §13).

A ``Design`` is a **first-class row** enabling save/resume/share (§3). The create request carries
the same three columns the T5 validator + PricingService consume (``stole_base_id`` + ``method`` +
``canvas_json``) so a saved design re-prices through the identical design path; autosave (§5.3, Q7)
carries the canvas and, since T40, the stole and method the design is currently on.
``canvas_json`` is ``canvas.toJSON()`` — a re-editing record, **never a print file** (Rule 1).

Thumbnails arrive as an optional ``data:`` URL (the browser's ``canvas.toDataURL()`` output); the
router decodes + stores the bytes and persists **only the URL** — base64 is never stored in the DB
or returned in a response (§13.3). ``DesignOut`` therefore exposes ``thumbnail_url``, never bytes.

The second half of this module is the **uploaded-asset** contract (§5.7, T9): the customer images a
design will reference. It lives here rather than in a module of its own because an asset exists only
to be placed in a design — the two are read together by the same editor screen. Uploads arrive as
multipart, not JSON, so there is no request model: see ``api/assets`` for the ``UploadFile`` param.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.models.configurator import PrintMethod

# The verdict vocabulary lives next to the code that assigns it (``services/assets``), which
# owns no schemas — so this import is one-way and stays that way. Declaring it here rather
# than repeating three string literals is what puts the closed set into the OpenAPI schema,
# where the T20 contract check can hold the client's `z.enum(["ok", "warn", "fail"])` to it.
from app.services.assets import DpiStatus

# Cap the accepted data-URL string so a huge body can't exhaust memory before the router's decoded
# size guard runs (§13.6). ~2.8 MiB of base64 ≈ ~2 MiB decoded, matching _MAX_THUMBNAIL_BYTES.
_MAX_THUMBNAIL_DATA_URL = 3 * 1024 * 1024


class DesignCreateRequest(BaseModel):
    """Create a design: the stole it is built on, its print method, and the canvas state.

    Validated server-side by the T5 design validator before the row is written (Rule 3) — the
    stole must exist and be active, the method must be in its ``allowed_methods``, and any objects
    already on the canvas must satisfy the §5.8 / bounds rules.
    """

    stole_base_id: int = Field(..., ge=1)
    method: PrintMethod
    canvas_json: dict = Field(default_factory=dict)
    thumbnail_data_url: str | None = Field(default=None, max_length=_MAX_THUMBNAIL_DATA_URL)


class DesignFromTemplateRequest(BaseModel):
    """Start a design from a shop template (§5.7).

    The id is the **entire** payload: the stole, the method and the canvas are read off the
    ``DesignTemplate`` row and copied server-side, so a customer cannot load a template "with
    modifications" that were never in it (Rule 3). The copy is then re-validated exactly like any
    other save — a stale template is rejected with a specific ``design.*`` code (§13.1).
    """

    template_id: int = Field(..., ge=1)


class DesignUpdateRequest(BaseModel):
    """Autosave a design (§5.3, Q7): its canvas, optionally a new thumbnail, and the stole and
    method it is currently on. A draft may be mid-edit, so this is **not** re-validated; the Rule-3
    gate is cart-add / checkout (§13.1).

    ``stole_base_id`` and ``method`` exist because the row is created before the customer has chosen
    anything — a template writes it the moment it loads — and the cart and checkout read both off
    the row. Canvas-only, a customer who loaded a sublimation template and switched to vinyl was
    sold sublimation (T40). Optional so a client that omits them keeps the row's current values; the
    one check made here is that a named stole exists, since the column is a foreign key.
    """

    stole_base_id: int | None = Field(default=None, ge=1)
    method: PrintMethod | None = None
    canvas_json: dict = Field(default_factory=dict)
    thumbnail_data_url: str | None = Field(default=None, max_length=_MAX_THUMBNAIL_DATA_URL)


class DesignOut(BaseModel):
    """A saved design: identity, its configuration, the re-editing canvas, and the share token.

    ``thumbnail_url`` is a **stored URL, never base64** (§13.3). ``share_token`` is the resume/share
    credential — the owner can build a shareable link with it (the self-service form is Phase 6).
    """

    id: uuid.UUID
    stole_base_id: int
    method: str
    canvas_json: dict
    thumbnail_url: str | None
    share_token: str
    created_at: datetime
    updated_at: datetime


# --- Uploaded assets (§5.7 customer image upload, T9) ------------------------------------------


class UploadedAssetOut(BaseModel):
    """A stored customer image: what it is, where it lives, and the §5.7 preflight record.

    ``stored_url`` is a **stored URL, never base64** (§13.3), like ``DesignOut.thumbnail_url``. The
    ``StorageBackend`` key is deliberately **not** exposed — it is an internal handle, and the
    public address is the only thing a client has any use for.

    ``preflight_result`` is the upload-time record, not a verdict: §5.7's rule is stated at *placed*
    size, so the pass/warn/fail answer comes from ``GET /assets/{id}/dpi-report`` (and again from
    the T10 validator on every quote). See ``services/assets.build_preflight``.
    """

    id: uuid.UUID
    original_filename: str
    stored_url: str
    mime: str
    size_bytes: int
    preflight_result: dict
    virus_scan_status: str
    created_at: datetime


class DpiReportOut(BaseModel):
    """The §5.7 DPI verdict for one asset at one placed size.

    ``status`` is ``fail`` below ``min_dpi`` (a **block** — phase-5 Q7: printing a photograph below
    150 DPI on a stole is a reprint), ``warn`` below ``warn_dpi``, else ``ok``. ``effective_dpi`` is
    the lower of the two axes — a placement is only as sharp as its worst one.
    """

    status: DpiStatus
    effective_dpi: float
    dpi_x: float
    dpi_y: float
    placed_width_mm: float
    placed_height_mm: float
    min_dpi: float
    warn_dpi: float
