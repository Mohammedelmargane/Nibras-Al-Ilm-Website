"""The shop's own configuration, made editable (SPEC §11 extension, T29).

`Setting` holds the operational configuration that is data rather than code (Rule 4) — the platen
ceiling, the weeding minimum, the surcharges, the bank details. Sixteen of those rows ship at zero
or blank **because only the shop can know them**, and until this module existed there was no way for
the shop to supply one: no route wrote a `Setting`, the admin dashboard had no settings page, and
the only writer in the repo was ``scripts/seed.py``. Five gap-register entries disposed of real
requirements with *"the shop sets a row"*, which the shop could not do.

**A blocklist, chosen deliberately over a whitelist** (product owner, 2026-09-12). Every row is
editable except those named in :data:`BLOCKED`. The trade-off was argued before it was taken: a
blocklist *fails open*, so a `Setting` added in future is editable unless someone remembers to
block it. That hole is closed at development time rather than left — ``test_admin_settings`` fails
when a seeded key is neither blocked nor given a type here, so a new row cannot arrive unexamined
even though the runtime rule stays "everything not blocked".

**What is blocked, and why each one.** Not a taste list — four specific hazards:

* **A money *definition*, not a money *amount*.** ``currency.minor_unit_scale`` is the divisor every
  price in the database is expressed in; editing it does not convert anything, it silently
  reinterprets every stored integer by a factor of a thousand. ``currency.code`` relabels prices
  without touching them.
* **Security allowlists and resource ceilings.** ``upload.accepted_types`` is §13.6's magic-byte
  allowlist; ``upload.max_bytes``, ``configurator.max_image_bytes`` and the three
  ``personalization.max_*`` rows are the limits that keep a request from exhausting the box
  (§13.4). ``reports.max_range_days`` bounds an expensive aggregation. None is a shop fact.
* **A retention policy.** ``assets.guest_retention_days`` decides when customer uploads are
  destroyed (§13.5). Shortening it by a typo deletes work.
* **A reference that must resolve.** ``production.document_font`` must name a real ``DesignFont``
  family or **every** proof and job sheet fails to render. A free-text box over a foreign key is a
  different feature (a picker), not this one.

**Typed, because the readers are forgiving.** ``render/settings`` parses these rows with
``to_int``/``to_float``/``to_bool``, each falling back to a default on anything unparseable — right
for a render path that must not crash, and wrong as the *only* check on a human's input, because the
shop would type `"0.8mm"`, see it accepted, and never learn the check it thought it had enabled is
still off. So every editable key declares a kind here and a write that does not parse is refused
with ``admin.setting_invalid`` (§13.1 — a specific code, never a silent correction).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.setting import Setting


class SettingKind(StrEnum):
    """How a value is parsed — and therefore which input the admin screen renders.

    Mirrors the readers in ``render/settings`` plus the three shapes they do not cover (a JSON
    object, an IANA zone name, a comma-separated day list).
    """

    integer = "integer"
    decimal = "decimal"
    boolean = "boolean"
    text = "text"
    json_object = "json_object"
    timezone = "timezone"
    csv_integers = "csv_integers"


class AdminSettingError(Exception):
    """Base for the three refusals this module raises."""


class SettingNotFound(AdminSettingError):
    """No such `Setting` row. Not created on write: the row set is the code's, not the shop's."""


class SettingBlocked(AdminSettingError):
    """The key is real but is not the shop's to edit — see :data:`BLOCKED`."""


class SettingInvalid(AdminSettingError):
    """The value does not parse as the key's declared kind."""


#: Keys no admin screen may write. See the module docstring for why each is here.
BLOCKED: frozenset[str] = frozenset(
    {
        # A money definition rather than an amount.
        "currency.code",
        "currency.minor_unit_scale",
        # §13.6 security allowlist and §13.4 resource ceilings.
        "upload.accepted_types",
        "upload.max_bytes",
        "configurator.max_image_bytes",
        "personalization.max_fields",
        "personalization.max_rows",
        "personalization.max_cell_length",
        "reports.max_range_days",
        # §13.5 retention policy — a typo destroys customer work.
        "assets.guest_retention_days",
        # A reference that must resolve or every §6 artefact fails to render.
        "production.document_font",
    }
)

#: The declared kind of every editable seeded key. A key absent from here is still **editable**
#: (the rule is a blocklist), and is treated as :attr:`SettingKind.text`; the classification test
#: is what stops that default being reached by accident.
KINDS: dict[str, SettingKind] = {
    # --- Money, in integer dirham (§2 — never a float) ---
    "pricing.method_surcharge.sublimation": SettingKind.integer,
    "pricing.method_surcharge.vinyl": SettingKind.integer,
    "pricing.personalization_fee": SettingKind.integer,
    "pricing.rush_fee": SettingKind.integer,
    "pricing.setup_fee": SettingKind.integer,
    "shipping.cod_max_total": SettingKind.integer,
    "shipping.cod_surcharge": SettingKind.integer,
    # A rate per mm², so genuinely fractional — the one money row that is not an integer.
    "pricing.printed_area_rate": SettingKind.decimal,
    "tax.rate_percent": SettingKind.decimal,
    # --- Physical dimensions the shop measures (§5.4, §6) ---
    "configurator.max_panel_width_mm": SettingKind.integer,
    "configurator.max_panel_height_mm": SettingKind.integer,
    "configurator.min_text_height_mm": SettingKind.decimal,
    "configurator.min_vinyl_stroke_mm": SettingKind.decimal,
    "production.sublimation.bleed_mm": SettingKind.integer,
    "production.vinyl.registration_mark_size_mm": SettingKind.integer,
    "production.vinyl.registration_mark_inset_mm": SettingKind.integer,
    # --- The §6 sublimation correction table ---
    "production.sublimation.correction.swatches": SettingKind.json_object,
    "production.sublimation.correction.r_gain": SettingKind.decimal,
    "production.sublimation.correction.g_gain": SettingKind.decimal,
    "production.sublimation.correction.b_gain": SettingKind.decimal,
    "production.sublimation.correction.r_offset": SettingKind.decimal,
    "production.sublimation.correction.g_offset": SettingKind.decimal,
    "production.sublimation.correction.b_offset": SettingKind.decimal,
    "production.vinyl.mirror_cut": SettingKind.boolean,
    # --- Inventory and alerting (§11) ---
    "inventory.low_stock_threshold": SettingKind.integer,
    "inventory.vinyl_low_stock_mm": SettingKind.integer,
    "inventory.vinyl_waste_margin_mm": SettingKind.integer,
    "notifications.low_stock_recipient": SettingKind.text,
    "notifications.whatsapp_country_code": SettingKind.text,
    "notifications.proof_reminder_hours": SettingKind.integer,
    # --- Configurator behaviour (§5) ---
    "configurator.max_vinyl_colors": SettingKind.integer,
    "configurator.min_image_dpi": SettingKind.integer,
    "configurator.warn_image_dpi": SettingKind.integer,
    "configurator.background_removal": SettingKind.boolean,
    "configurator.background_removal_threshold": SettingKind.integer,
    "configurator.method_disabled_reason.sublimation.ar": SettingKind.text,
    "configurator.method_disabled_reason.sublimation.en": SettingKind.text,
    "configurator.method_disabled_reason.vinyl.ar": SettingKind.text,
    "configurator.method_disabled_reason.vinyl.en": SettingKind.text,
    # --- §9 upload preflight (the thresholds, not the limits) ---
    "upload.expected_pages": SettingKind.integer,
    "upload.warn_dpi": SettingKind.integer,
    "upload.thumbnail_max_px": SettingKind.integer,
    # --- Reporting (§11) ---
    "reports.timezone": SettingKind.timezone,
    "reports.period_presets": SettingKind.csv_integers,
    "reports.default_period_days": SettingKind.integer,
    "reports.top_products_limit": SettingKind.integer,
    "reports.abandoned_after_days": SettingKind.integer,
    # --- Shop identity and payment details ---
    "shop.hours": SettingKind.text,
    "tax.vat_number": SettingKind.text,
    "payment.bank_transfer.bank_name": SettingKind.text,
    "payment.bank_transfer.account_name": SettingKind.text,
    "payment.bank_transfer.account_number": SettingKind.text,
    "payment.bank_transfer.iban": SettingKind.text,
}


@dataclass(frozen=True)
class EditableSetting:
    """One row as the admin screen sees it: what it is, what it holds, and how to edit it."""

    key: str
    value: str
    description: str | None
    kind: SettingKind
    #: False for a :data:`BLOCKED` row. Listed rather than hidden — the shop can see that the
    #: platform holds the value and that changing it is a developer's job, which is more useful
    #: than a row that appears not to exist.
    editable: bool


def kind_of(key: str) -> SettingKind:
    """The declared kind, defaulting to text for a key nobody has classified."""
    return KINDS.get(key, SettingKind.text)


def _normalise(kind: SettingKind, raw: str) -> str:
    """Parse ``raw`` as ``kind`` and return what should be **stored**.

    Returns the canonical spelling rather than the input, so ``" 15 "`` is stored as ``"15"`` and
    ``"TRUE"`` as ``"true"`` — the readers are case- and space-tolerant, but a row that disagrees
    with every other row about how a boolean is spelled is a trap for the next person reading it.

    Raises :class:`SettingInvalid` on anything that does not parse.
    """
    value = raw.strip()
    match kind:
        case SettingKind.integer:
            try:
                return str(int(value))
            except ValueError as exc:
                raise SettingInvalid(f"{value!r} is not a whole number") from exc
        case SettingKind.decimal:
            try:
                parsed = Decimal(value)
            except (InvalidOperation, ValueError) as exc:
                raise SettingInvalid(f"{value!r} is not a number") from exc
            if not parsed.is_finite():
                raise SettingInvalid(f"{value!r} is not a finite number")
            return str(parsed)
        case SettingKind.boolean:
            lowered = value.lower()
            # The spellings `render/settings.to_bool` accepts, narrowed to the two it writes back.
            if lowered in ("true", "1", "yes", "on"):
                return "true"
            if lowered in ("false", "0", "no", "off"):
                return "false"
            raise SettingInvalid(f"{value!r} is not true or false")
        case SettingKind.json_object:
            try:
                parsed_json = json.loads(value or "{}")
            except json.JSONDecodeError as exc:
                raise SettingInvalid(f"not valid JSON: {exc.msg}") from exc
            if not isinstance(parsed_json, dict):
                raise SettingInvalid("must be a JSON object")
            # Re-serialised, so a hand-typed map is stored in one shape whatever the spacing.
            return json.dumps(parsed_json, ensure_ascii=False, separators=(",", ":"))
        case SettingKind.timezone:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise SettingInvalid(f"{value!r} is not an IANA time zone") from exc
            return value
        case SettingKind.csv_integers:
            parts = [part.strip() for part in value.split(",") if part.strip()]
            if not parts:
                raise SettingInvalid("needs at least one number")
            try:
                numbers = [int(part) for part in parts]
            except ValueError as exc:
                raise SettingInvalid("must be whole numbers separated by commas") from exc
            if any(number <= 0 for number in numbers):
                raise SettingInvalid("every number must be positive")
            return ",".join(str(number) for number in numbers)
        case SettingKind.text:
            # Stored as typed, minus surrounding whitespace. Bilingual copy and an IBAN are both
            # "text"; neither has a shape this module is entitled to insist on.
            return value


async def list_settings(db: AsyncSession) -> list[EditableSetting]:
    """Every `Setting` row, in key order, each marked with its kind and whether it may be written.

    Blocked rows are **included**, so the screen can show the shop what the platform holds and say
    which values a developer owns — rather than presenting a partial table as if it were the whole
    configuration.
    """
    rows = (await db.scalars(select(Setting).order_by(Setting.key))).all()
    return [
        EditableSetting(
            key=row.key,
            value=row.value,
            description=row.description,
            kind=kind_of(row.key),
            editable=row.key not in BLOCKED,
        )
        for row in rows
    ]


async def update_setting(db: AsyncSession, key: str, value: str) -> EditableSetting:
    """Write one row after validating it against the key's declared kind.

    Raises :class:`SettingNotFound` for a key with no row — the set of keys belongs to the code
    that reads them, so this route never creates one; :class:`SettingBlocked` for a
    :data:`BLOCKED` key; :class:`SettingInvalid` when the value does not parse.

    Order matters: **blocked is checked before validity**, so a blocked key reports that it is
    blocked rather than leaking whether the value would have been acceptable.
    """
    row = await db.get(Setting, key)
    if row is None:
        raise SettingNotFound(key)
    if key in BLOCKED:
        raise SettingBlocked(key)
    row.value = _normalise(kind_of(key), value)
    await db.flush()
    return EditableSetting(
        key=row.key,
        value=row.value,
        description=row.description,
        kind=kind_of(row.key),
        editable=True,
    )
