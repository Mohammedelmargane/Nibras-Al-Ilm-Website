"""Upload-order wire contract for the ``/uploads`` routes (SPEC §9, §12, §13).

§9's upload order starts with a file, and this is what the server says back about it: what the file
turned out to be (from its **magic bytes**, never its name — §13.6), the size it was judged at, one
finding per check, and whether the customer has acknowledged the warnings yet.

**Three things are deliberately absent.**

* The **bytes**, in any form (§13.3). A preview exists for the admin queue and is stored, not
  returned.
* The **stored URL and storage key**. An §9 artwork object lives under the non-public ``artwork/``
  prefix (§13.5) — a customer's finished print file is not something a browser fetches by URL, and
  a key is an internal handle no client has a use for. ``UploadedAssetOut`` withholds its key for
  the same reason.
* Any **verdict**. §9's results are warnings, not blocks — the only refusal is a file that will not
  open, and that never becomes a row at all. The client renders each finding from the ``Preflight``
  message bag and asks the customer to accept the ones that warn.

``findings`` always carries **one entry per check**, including the checks a format cannot answer,
which say ``not_checked`` and why (D11). A report that silently omitted what it could not inspect
would read as a clean bill of health.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class OrderedSizeOut(BaseModel):
    """The millimetres a §9 preflight was measured against.

    A two-field shape, not a free-form ``dict``: `services/preflight` and `services/checkout` both
    build exactly ``{"width_mm": …, "height_mm": …}``, and the frontend has always mirrored it as
    those two floats. Typing it here is what makes the two statements one statement — a ``dict``
    told the client nothing and could be changed without the client hearing about it (phase-7 T20).
    """

    width_mm: float
    height_mm: float


class PreflightFindingOut(BaseModel):
    """One §9 check's answer: its message key, its severity, and the numbers to interpolate.

    ``code`` is a machine key the client localizes (``Preflight.<check>.<severity>``), never a
    sentence — the wording lives in the message files in both locales (§12, D13). ``detail`` carries
    whatever that wording needs: the measured DPI, the sheet size, the fonts that are missing.
    """

    code: str
    severity: str
    detail: dict = Field(default_factory=dict)


class ArtworkAssetOut(BaseModel):
    """One uploaded §9 artwork file as its owner sees it.

    ``checked_at_size`` is the ordered size the findings were computed against, in millimetres, or
    ``None`` when the customer has not chosen a size yet — §9's headline check is stated *"at the
    ordered size"*, so a file alone cannot answer it (D12). Asking again with a variant recomputes
    every finding against that variant's dimensions.

    ``acknowledged_warnings``/``acknowledged_at`` are §9's record of what the customer accepted,
    written when the file was added to a cart (D10). ``None`` means it never has been.
    """

    id: uuid.UUID
    original_filename: str
    # The sniffed format code and the label a human reads — they differ only for AI, which is a PDF
    # carrying its own name (D8).
    format: str
    label: str
    mime: str
    size_bytes: int
    checked_at_size: OrderedSizeOut | None = None
    findings: list[PreflightFindingOut] = Field(default_factory=list)
    acknowledged_warnings: list[str] | None = None
    acknowledged_at: datetime | None = None
    # `pending` until the §9 scan answers. It gates staff access, never this customer's checkout
    # (D14), so it is reported rather than acted on here.
    virus_scan_status: str
    created_at: datetime
