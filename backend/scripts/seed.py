"""Seed script — a browsable Arabic-first demo shop (SPEC §16, task T7).

Populates the Phase-1 catalogue so the storefront (T9), admin UI (T10) and the T11
acceptance walkthrough have realistic data: a bilingual category tree, one product of every
``ProductType`` (``standard`` / ``upload`` / ``configurable``) with images, price tiers and
variants, an ``admin`` user, and the operational ``Setting`` rows.

Design notes / Hard Rules:
- **Money is integer minor units (dirham), never floats (§2).** Prices are declared in whole
  LYD here and converted with ``_dirham`` using ``settings.currency_minor_unit_scale`` — the
  single source of truth for the scale; no literal ``1000`` and no ``float`` arithmetic.
- **Business values are data, not code (Rule 4).** This file is where seed literals live; it
  writes them into ``Setting`` / catalogue rows. Application code reads the rows, never these
  constants. In particular it seeds ``inventory.low_stock_threshold`` — the exact key T5's
  ``services/catalogue.py`` reads to band variant availability.
- **Arabic is primary (Rule 5).** Every ``*_ar`` field is the real content; ``*_en`` is the
  secondary translation.
- **Image URLs are plain strings, never base64 (§13.3).** They point under
  ``settings.storage_local_base_url``; the demo assets need not exist for the data to be valid.
- No pricing math (Rule 2) — price-tier rows are stored data only.

Idempotent: parents are get-or-created by natural key (``slug`` / ``email`` / ``key``) and a
product's children (images, tiers, variants) are replaced wholesale, so ``make seed`` can be
run repeatedly without duplicating rows or tripping a unique constraint.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from app.core.artworktype import ALL_FORMATS as ALL_ARTWORK_FORMATS
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.panels import (
    CrossAlign,
    LinePolicy,
    PanelRole,
    TextAlign,
    TextOrientation,
)
from app.core.security import hash_password
from app.core.storage import get_storage
from app.core.svgclipart import sanitise_clip_art
from app.models.catalogue import (
    Category,
    PriceTier,
    Product,
    ProductImage,
    ProductType,
    ProductVariant,
)
from app.models.commerce import (
    Coupon,
    DiscountType,
    ShippingRate,
    ShippingRateType,
    ShippingZone,
)
from app.models.configurator import (
    ClipArt,
    DesignFont,
    PrintMethod,
    StoleBase,
    StoleColour,
    StolePanel,
    StoleStyle,
    VinylColor,
    VinylFinish,
)
from app.models.setting import Setting
from app.models.template import DesignTemplate
from app.models.user import User, UserRole
from app.services.stole_layout import layout_of_stole
from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

log = get_logger("seed")

# Admin credentials — overridable from the environment; the defaults are dev-only and are
# echoed on completion so an operator can log in immediately.
ADMIN_EMAIL = os.environ.get("SEED_ADMIN_EMAIL", "admin@nibras.ly")
ADMIN_PASSWORD = os.environ.get("SEED_ADMIN_PASSWORD", "changeme-admin")

_MEDIA = settings.storage_local_base_url.rstrip("/")


def _dirham(lyd: Decimal | int | str) -> int:
    """Convert a whole/decimal LYD amount to integer dirham (minor units).

    Uses ``settings.currency_minor_unit_scale`` — never a hardcoded scale — and stays in
    ``Decimal`` so no float ever touches a money value (§2).
    """
    return int(Decimal(lyd) * settings.currency_minor_unit_scale)


@dataclass
class SeedSummary:
    categories: int
    products: int
    variants: int
    images: int
    price_tiers: int
    settings: int
    shipping_zones: int
    shipping_rates: int
    coupons: int
    stoles: int
    vinyl_colors: int
    fonts: int
    clip_art: int
    templates: int
    admin_email: str


# --- Setting rows (operational config; Rule 4) -------------------------------------------
# Value is a string (the column is Text); consumers parse as needed.
_SETTINGS: list[tuple[str, str, str]] = [
    ("currency.code", settings.currency_code, "ISO currency code for displayed prices."),
    (
        "currency.minor_unit_scale",
        str(settings.currency_minor_unit_scale),
        "Minor units per major unit: 1 LYD = 1000 dirham. Prices are stored in dirham.",
    ),
    ("tax.rate_percent", "0", "Sales-tax rate as a percentage; Libya applies no general VAT."),
    ("tax.vat_number", "LY-000000000", "Registered tax identifier shown on invoices."),
    (
        "shop.hours",
        "السبت-الخميس 9ص-6م / Sat-Thu 9:00-18:00",
        "Human-readable opening hours (bilingual).",
    ),
    (
        "inventory.low_stock_threshold",
        "5",
        "At or below this stock_qty a variant is banded 'low_stock' (0 = only in/out).",
    ),
    (
        "shipping.cod_max_total",
        str(_dirham(2000)),
        "Global cash-on-delivery order cap (dirham); a zone's own value overrides it.",
    ),
    # Bank-transfer account details shown to the customer (Rule 4 — data, not code). Demo values;
    # the shop replaces these with its real account before going live.
    (
        "payment.bank_transfer.bank_name",
        "مصرف الجمهورية / Bank of Commerce & Development",
        "Bank name for customer bank transfers.",
    ),
    (
        "payment.bank_transfer.account_name",
        "نبراس العلم / Nibras Al-Ilm",
        "Account holder name for bank transfers.",
    ),
    (
        "payment.bank_transfer.account_number",
        "0011-2233-4455",
        "Account number for bank transfers.",
    ),
    (
        "payment.bank_transfer.iban",
        "LY83002001000000123456789",
        "IBAN for bank transfers.",
    ),
    # --- Configurator rule-engine config (Phase 3; Rule 4 — data, not code) ---------------
    # The §5.1 configurable cap on distinct vinyl colours per design; read by both the UI gate
    # and the T5 server validator (Q8). No hardcoded cap anywhere.
    (
        "configurator.max_vinyl_colors",
        "4",
        "Max distinct vinyl colours per design; a 5th is blocked (§5.1).",
    ),
    # Bilingual tooltip shown when a print method is absent from a stole's allowed_methods
    # (Q9 — §5.1 says "sourced from a disabled_reason on the record"; a method is not a stored
    # row, so the copy is data-driven Setting rows the shop can reword without a deploy).
    (
        "configurator.method_disabled_reason.sublimation.ar",
        "التسامي لا يعمل على الأقمشة الداكنة",
        "Tooltip (Arabic) when sublimation is absent from a stole's allowed methods.",
    ),
    (
        "configurator.method_disabled_reason.sublimation.en",
        "Sublimation does not work on dark fabrics",
        "Tooltip (English) when sublimation is absent from a stole's allowed methods.",
    ),
    (
        "configurator.method_disabled_reason.vinyl.ar",
        "الفينيل غير متاح لهذا الوشاح",
        "Tooltip (Arabic) when vinyl is absent from a stole's allowed methods.",
    ),
    (
        "configurator.method_disabled_reason.vinyl.en",
        "Vinyl is not available for this stole",
        "Tooltip (English) when vinyl is absent from a stole's allowed methods.",
    ),
    # Configured-stole pricing rates (Q4 — Phase-3 formula = base + method_surcharge +
    # press_pass_cost). Rates live as Setting rows (dirham); the T5 PricingService reads them.
    (
        "pricing.method_surcharge.sublimation",
        str(_dirham(10)),
        "Per-design surcharge for the sublimation method (dirham); a T5 pricing input (§4).",
    ),
    (
        "pricing.method_surcharge.vinyl",
        str(_dirham(5)),
        "Per-design surcharge for the vinyl method (dirham); a T5 pricing input (§4).",
    ),
    (
        "pricing.setup_fee",
        str(_dirham(0)),
        "Flat per-configured-order setup fee (dirham); a T5 pricing input (§4).",
    ),
    # §4's `personalization_fee` (phase-6 Q4, built in T6): a flat per-unit charge on a line
    # carrying a personalisation set — the work of deriving, validating, rendering and filing N
    # distinct designs rather than pressing one design N times. **Demo data**, like the method
    # surcharges above: a row the shop edits, not a number the platform decides. Unlike
    # `printed_area_rate` it ships non-zero, because the unit is a whole fee per stole rather than
    # a rate per mm² — a wrong guess here is off by dirham, not by orders of magnitude.
    (
        "pricing.personalization_fee",
        str(_dirham(5)),
        "§4/§7 per-unit personalisation fee (dirham), charged on every line carrying a "
        "personalisation set and itemised as its own breakdown component. 0 = the shop does not "
        "charge for it.",
    ),
    # §4's `rush_fee(if requested)`, the last term of the formula (audited 2026-09-11). Ships at 0
    # for the same reason `printed_area_rate` does: what a rush job is worth — and what turnaround
    # the shop is promising in exchange — is a policy only the shop holds, and a default here would
    # be a price the platform invented. At 0 the checkout toggle costs nothing and itemises nothing.
    (
        "pricing.rush_fee",
        "0",
        "§4 rush_fee: flat charge added to each configured line's total when the cart asks for "
        "rush turnaround (dirham). Ships at 0 = the shop does not sell rush.",
    ),
    (
        "pricing.printed_area_rate",
        "0",
        "§4 printed_area_cost: dirham per mm² of measured ink/vinyl coverage. Ships at 0 (area "
        "pricing off) because coverage pricing is a shop decision, not a default we can invent. "
        "Accepts a decimal string, e.g. '0.05'; the product is rounded once, banker's rounding.",
    ),
    # --- §5.4 manufacturing minimums (Phase-4 Q6, built in Phase-5 T2; Rule 4) --------------
    # Both ship at 0, meaning the check is off. What is too small to press legibly, or too thin to
    # weed without tearing, is measured on the shop's own press, vinyl and cutter — picking a number
    # here would be a hardcoded manufacturing rule, which is what Rule 4 exists to prevent. Set them
    # after a test press; the validator then rejects below-threshold designs at quote and checkout
    # with `design.text_too_small` / `design.vinyl_stroke_too_thin`.
    (
        "configurator.min_text_height_mm",
        "0",
        "§5.4 minimum text height in mm (effective font size). 0 disables the check; set it from a "
        "physical test press — below this, pressed text is not legible.",
    ),
    (
        "configurator.min_vinyl_stroke_mm",
        "0",
        "§5.4 minimum vinyl stroke width in mm. 0 disables the check; set it from what the shop's "
        "cutter and weeding can actually handle — thinner vinyl tears when weeded.",
    ),
    # --- §5.4 the press bed a panel must fit inside (phase-7 T13/D24; Rule 4) ---------------
    # A panel *is* the platen limit of one pressing, so a panel bigger than the press is a print
    # area the shop cannot run — a design placed against it validates happily and then cannot be
    # manufactured. Both ship at 0 (off) for the same reason as the two minimums above: how big the
    # press bed is, is a fact about the shop's own machine. Measure it, set them, and the admin
    # style API rejects oversized panels with `admin.panel_exceeds_platen`.
    (
        "configurator.max_panel_width_mm",
        "0",
        "§5.4 maximum width in mm of one stole panel — the shop's press bed. 0 disables the check; "
        "set it from the physical platen. Enforced when a style's geometry is written (§11).",
    ),
    (
        "configurator.max_panel_height_mm",
        "0",
        "§5.4 maximum height in mm of one stole panel — the shop's press bed. 0 disables the "
        "check; set it from the physical platen. Enforced when a style's geometry is written.",
    ),
    # --- §7 bulk personalisation (Phase-6 T1; Rule 4) --------------------------------------
    # How many distinct personalised fields one master design may declare. §7 puts the realistic
    # range at "typically a name field, sometimes a department or year"; 5 leaves a school room for
    # more without letting a master turn into a spreadsheet. A shop policy number, hence a row.
    (
        "personalization.max_fields",
        "5",
        "§7 maximum distinct personalised fields in one master design (e.g. name, department, "
        "year). Above this the validator rejects with `design.too_many_fields`.",
    ),
    # How many graduates one roster may carry (phase-6 Q8). The §15 acceptance needs 60 and a
    # graduating class is rarely past 200; each row costs a shaping pass now and a derived design,
    # a render and an artefact set at checkout, so this is the number that keeps a class order a
    # bounded amount of work. The one to revisit if a university ever orders as a single set.
    (
        "personalization.max_rows",
        "200",
        "§7 maximum rows in one personalisation set. A larger table is refused with "
        "`personalization.too_many_rows`, and an import is refused at the cap while reading "
        "rather than parsed and truncated.",
    ),
    # The per-cell character bound. **Not** a fit rule — whether a name fits its panel is measured
    # with harfbuzz per row — this is the abuse/memory bound, and a 200-plus-character cell is a
    # mis-parsed file (a paragraph landing in one cell), not a long name. Refused, never truncated:
    # truncating would press a cut-off name onto a stole.
    (
        "personalization.max_cell_length",
        "200",
        "§7 maximum characters in one personalisation cell. Longer refuses the row with "
        "`personalization.cell_too_long` (or the whole file, naming the cell, on import).",
    ),
    # --- §5.7 customer image upload (Phase-5 T9; Rule 4) -----------------------------------
    # Note the contrast with the two rows above, which ship at 0 = check off. These do NOT: SPEC
    # §5.7 states both numbers ("minimum 150 DPI at placed size; warn below 300"), so they ship at
    # the spec's values and a missing row falls back to them rather than disabling the check. They
    # are Setting rows so the shop can recalibrate for a different press or paper, not because the
    # platform has no opinion. Below the floor is a BLOCK, not a warning (phase-5 Q7) — a stole
    # printed at 100 DPI is a reprint, and §5.4's "it must be impossible to submit" applies to
    # resolution as much as to text height. Re-checked at the PLACED size, so scaling an image up
    # in the editor re-triggers it.
    (
        "configurator.min_image_dpi",
        "150",
        "§5.7 minimum effective DPI of a customer image at its placed size. Below this the design "
        "is rejected outright; raise it only with a press test behind the number.",
    ),
    (
        "configurator.warn_image_dpi",
        "300",
        "§5.7 DPI below which a customer image prints with a quality warning (but still prints).",
    ),
    (
        "configurator.max_image_bytes",
        str(10 * 1024 * 1024),
        "Max accepted size of one customer image upload, in bytes (§13.6 'max size configurable'). "
        "A resource bound, not a manufacturing limit — raise it when customers bring bigger files.",
    ),
    # §5.7 "offer background removal", as phase-5 Q8 settled it: a plain white-background threshold,
    # NOT a model (model-based removal is Phase 7, once photo uploads are shown to be real demand).
    # Ships OFF: the method is lossy and its limits are real — it eats white *inside* a mark as
    # happily as white around it — so a shop turns it on once it has seen what its own customers
    # upload. That is a capability decision, which is why it is a row and not a constant.
    (
        "configurator.background_removal",
        "false",
        "§5.7 background removal: offer the white-background threshold tool in the configurator. "
        "Off by default; the removal is lossy and works only on marks on a plain white field.",
    ),
    (
        "configurator.background_removal_threshold",
        "240",
        "Channel level (0-255) at or above which a pixel counts as background. 240 leaves room for "
        "JPEG ringing and scanner haze around a logo without eating light-grey artwork.",
    ),
    # --- §9 upload orders (Phase-7 T2; Rule 4) ---------------------------------------------
    # THE list of artwork formats the shop accepts, as JSON. Phase-7's plan names this "the trap":
    # §9's seven formats hardcoded in a Python tuple beside a TypeScript array is precisely the
    # drift Rule 4 exists to prevent, so there is one server-side source and both tiers read it
    # (the storefront through GET /meta). A shop that cannot process EPS drops it here, no deploy.
    #
    # Seven §9 names, SIX codes: **AI is PDF** (phase-7 D8). A modern .ai file *is* a PDF with a
    # private Illustrator block, so it sniffs as `pdf` and is merely labelled "ai" for the operator;
    # it is not separately switchable, and removing "pdf" removes both. A name here with no
    # predicate in `core/artworktype` is ignored — this row narrows the list, it cannot widen it.
    (
        "upload.accepted_types",
        json.dumps(list(ALL_ARTWORK_FORMATS)),
        "§9 artwork formats accepted on an upload order, as a JSON array of format codes "
        "(pdf/eps/png/jpg/svg/tiff). AI is accepted as PDF and is not a separate entry. Narrows "
        "only: an unknown name is ignored, and an empty or unparseable value means all of them.",
    ),
    (
        "upload.max_bytes",
        str(50 * 1024 * 1024),
        "Max accepted size of one uploaded artwork file, in bytes (§9 'max size configurable', "
        "default 50 MB). Authoritative over the UPLOAD_MAX_BYTES config fallback.",
    ),
    # --- §9 preflight thresholds (Phase-7 T3; Rule 4) --------------------------------------
    # §9 names the DPI check but no number, so this one is the shop's rather than the spec's. 300
    # is the print trade's standard and is the same figure §5.7 already warns at for a placed
    # configurator image, which keeps both DPI conversations in the product using one number.
    # Below it the customer gets a warning naming the actual and the required figure — never a
    # block: §9 is explicit that preflight results are advisory and only an unreadable file is
    # refused.
    (
        "upload.warn_dpi",
        "300",
        "§9 preflight warns when artwork resolves below this DPI at the ordered size. A warning, "
        "never a block — only a corrupt or unreadable file is refused.",
    ),
    # §9's "page count versus expected". One artwork on one sheet unless the shop sells something
    # else; a shop printing a folded programme sets 4 and the warning follows it with no deploy.
    (
        "upload.expected_pages",
        "1",
        "How many pages an upload order expects (§9 'page count versus expected'). A file with a "
        "different count warns; it is never refused.",
    ),
    # The longest edge of the §9 admin preview. A screen affordance, so this is a resource choice
    # rather than a manufacturing one — but still a row, because what an operator needs to see on a
    # press-floor monitor is not a thing to redeploy for. NOTE: PDF and EPS get no preview at all
    # (phase-7 D11) — rasterising them needs Ghostscript/poppler/pdfium and none is installed.
    (
        "upload.thumbnail_max_px",
        "1024",
        "Longest edge in pixels of the §9 preflight preview stored for the admin view. PDF and EPS "
        "produce no preview (no rasterizer — phase-7 D11).",
    ),
    # --- Sublimation output calibration (Phase 4 T7; §6, Rule 4 — data, not code) ----------
    # Every value below ships as an IDENTITY default, so the transfer is correct-by-construction
    # before anyone calibrates. §6 requires the correction table to be calibrated against a
    # physical test print: print a swatch chart on the real press/paper/stole, measure what each
    # colour actually prints as, then record it here — either as an exact swatch mapping or as a
    # per-channel gain/offset curve. Until then these rows mean "no correction measured yet".
    (
        "production.sublimation.bleed_mm",
        "3",
        "Bleed added to every edge of the sublimation PDF, in mm (§6 specifies 3).",
    ),
    (
        "production.sublimation.correction.swatches",
        "{}",
        (
            "Sublimation correction: JSON map of design hex -> hex that prints correctly, from a "
            "physical test print (§6). Consulted before the per-channel curve. {} = uncalibrated."
        ),
    ),
    # --- Vinyl cut output (Phase 4 T8; §6, Rule 4 — cutter parameters, not code) -----------
    (
        "production.vinyl.mirror_cut",
        "true",
        (
            "Mirror vinyl cut files on X. True for heat-transfer vinyl, which is cut in mirror "
            "image and pressed face-down; set false for adhesive vinyl applied face-up (§6)."
        ),
    ),
    (
        "production.vinyl.registration_mark_size_mm",
        "6",
        "Size of each corner registration mark on a vinyl cut file, in mm (§6 multi-layer align).",
    ),
    (
        "production.vinyl.registration_mark_inset_mm",
        "5",
        "Inset of each registration mark from the sheet edges, in mm (§6).",
    ),
    # The font the §6 proof + job sheet are labelled in. Must cover Arabic and Latin (the seeded
    # Cairo/Amiri/Tajawal do; Roboto is Latin-only), so the documents stay bilingual (Rule 5).
    (
        "production.document_font",
        "Cairo",
        "DesignFont family the proof + job sheet labels are set in; must cover Arabic (§6/§12).",
    ),
    # --- Proof gate + inventory movement (Phase 4 T11; §8/§11, Rule 4) --------------------
    # §10's click-to-send WhatsApp links (T35). The shop's country calling code, digits only —
    # `customer_phone` is free text and `wa.me` needs full international digits, so this is what
    # turns "0912345678" into a link that opens the right chat. Libya is 218 (Rule 4: the shop's
    # country is a fact about the shop, and the settings screen edits it).
    (
        "notifications.whatsapp_country_code",
        "218",
        "Country calling code used to build click-to-send WhatsApp links from a customer's phone "
        "number (digits only; Libya is 218).",
    ),
    (
        "notifications.proof_reminder_hours",
        "24",
        "Hours a proof may sit unapproved before the §8 reminder is sent to the customer.",
    ),
    (
        "inventory.vinyl_waste_margin_mm",
        "20",
        (
            "Extra roll length counted per colour beyond the design's own extent, in mm (§11/Q7). "
            "An estimate — calibrate against real offcuts; the stole count is exact, this is not."
        ),
    ),
    # --- §11 low-stock alerting (Phase-7 T15; Q16/D25) -------------------------------------
    # The vinyl half of §11's "low-stock alerts". The stole half reuses
    # `inventory.low_stock_threshold` above — a stole is a countable item, so the row that already
    # bands a variant "low_stock" means exactly the same thing here. A roll is measured in length,
    # and millimetres are not a count, so the length gets its own row.
    #
    # 2 m is a starting number, not a platform rule: what "low" means is however much warning the
    # shop's supplier needs, which is why it is a row (Rule 4). 0 does NOT switch the alert off — it
    # narrows it to "tell me when the roll is empty", which is still worth knowing.
    (
        "inventory.vinyl_low_stock_mm",
        "2000",
        (
            "§11 low-stock alert: remaining roll length in mm at or below which a vinyl colour is "
            "low. Set it from the supplier's lead time; 0 alerts only when the roll is empty."
        ),
    ),
    # Where the §11 alert is sent (Q16/D25). WhatsApp is §10's primary channel in this market, and
    # the recipient is shop data, never a number in code.
    #
    # Ships **EMPTY**, unlike the demo bank details above: those are shown to a customer who can see
    # they are wrong, whereas a made-up number here would dispatch real messages to whoever owns it.
    # Empty means no message is sent — the dashboard banner, which is derived from current stock and
    # needs no recipient, still shows.
    (
        "notifications.low_stock_recipient",
        "",
        (
            "WhatsApp number the §11 low-stock alert is sent to (international format, e.g. "
            "218911234567). Empty = no message; the admin dashboard banner still shows."
        ),
    ),
    # --- §13.5 asset retention (Phase-7 T11; Q13/D22) --------------------------------------
    # The one number in the retention sweep that is the shop's rather than the platform's. Only
    # *unreferenced* guest uploads are ever counted against it — an asset held by a design, a cart
    # line or an order is never swept at any age.
    (
        "assets.guest_retention_days",
        "30",
        (
            "Days an unreferenced guest upload is kept before the §13.5 sweep deletes it and its "
            "bytes. 0 switches the sweep off. An asset referenced by a design, a cart line or an "
            "order is never swept, whatever this says."
        ),
    ),
    # --- §11 reporting (Phase-7 T17) -------------------------------------------------------
    # Six rows behind the reporting dashboard. None of them is a platform constant: what a period
    # is, how far back the shop looks, and when a saved design counts as given up on are the
    # shop's answers, not ours (Rule 4).
    (
        "reports.period_presets",
        "7,30,90,365",
        (
            "Comma-separated day counts the §11 report period selector offers. One source for "
            "both tiers — never a TypeScript array beside this row."
        ),
    ),
    (
        "reports.default_period_days",
        "30",
        "Window the §11 reports cover when the caller names no date range, in days.",
    ),
    (
        "reports.max_range_days",
        "366",
        (
            "Widest §11 report window that may be requested, in days; wider is refused with "
            "admin.report_range_too_long. The guard against aggregating the whole history."
        ),
    ),
    (
        "reports.top_products_limit",
        "10",
        "How many rows §11's 'top products' returns, across catalogue products and stole pairs.",
    ),
    (
        "reports.abandoned_after_days",
        "7",
        (
            "Days a saved design may sit untouched — never carted, never ordered — before §11 "
            "counts it as an abandoned configurator session (Q8)."
        ),
    ),
    # The one place in the codebase where a date is not UTC, and deliberately: a revenue report is
    # read in calendar days, and UTC buckets file every sale before 02:00 local under the previous
    # day. An unresolvable zone name falls back to UTC and the response says so.
    (
        "reports.timezone",
        "Africa/Tripoli",
        (
            "IANA zone the §11 reports measure calendar days in (revenue buckets and the "
            "from/to bounds). Unrecognised names fall back to UTC."
        ),
    ),
]
# Per-channel sublimation correction curve applied to any colour absent from the swatch map:
# channel = clamp(gain * channel + offset). Identity (gain 1.0, offset 0) until calibrated (§6).
for _channel in ("r", "g", "b"):
    _SETTINGS.append(
        (
            f"production.sublimation.correction.{_channel}_gain",
            "1.0",
            f"Sublimation correction: {_channel.upper()} channel gain; 1.0 = uncalibrated (§6).",
        )
    )
    _SETTINGS.append(
        (
            f"production.sublimation.correction.{_channel}_offset",
            "0",
            f"Sublimation correction: {_channel.upper()} channel offset; 0 = uncalibrated (§6).",
        )
    )


async def _upsert_setting(
    db: AsyncSession, key: str, value: str, description: str, *, keep_values: bool = False
) -> None:
    """Write one `Setting`. With ``keep_values``, an existing row keeps the value it holds.

    **Why the option exists.** This function's plain behaviour — assign both columns every run — is
    what lets ``make seed`` *repair* a row and, more importantly, **add a key introduced by new
    code to an existing database**: four keys are missing from any database seeded before T25 for
    exactly that reason, and `docs/LAUNCH_SETTINGS.md` tells the shop to run the seed to materialise
    them. The same assignment is what would then discard a measured platen ceiling or a colour
    calibration — the one way to lose a calibration that cost a test print (T28).

    So the default is unchanged (a demo reset is still a reset, and every test fixture that re-seeds
    to a known state keeps working), and ``--keep-settings`` makes the materialising run safe: a
    missing key is created at its default, an existing one keeps its value, and the **description is
    refreshed either way** because that is documentation shipped with the code rather than shop
    content.
    """
    row = await db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value, description=description))
        return
    if not keep_values:
        row.value = value
    row.description = description


async def _get_or_create_category(
    db: AsyncSession,
    *,
    slug: str,
    name_ar: str,
    name_en: str,
    sort_order: int,
    parent: Category | None,
) -> Category:
    row = await db.scalar(select(Category).where(Category.slug == slug))
    if row is None:
        row = Category(slug=slug)
        db.add(row)
    row.name_ar = name_ar
    row.name_en = name_en
    row.sort_order = sort_order
    row.parent_id = parent.id if parent else None
    await db.flush()
    return row


async def _get_or_create_product(
    db: AsyncSession,
    *,
    slug: str,
    category: Category,
    type_: ProductType,
    name_ar: str,
    name_en: str,
    description_ar: str,
    description_en: str,
    base_price_lyd: Decimal | int,
) -> Product:
    row = await db.scalar(select(Product).where(Product.slug == slug))
    if row is None:
        row = Product(slug=slug)
        db.add(row)
    row.category_id = category.id
    row.type = type_
    row.name_ar = name_ar
    row.name_en = name_en
    row.description_ar = description_ar
    row.description_en = description_en
    row.base_price = _dirham(base_price_lyd)
    row.is_active = True
    row.meta_title_ar = name_ar
    row.meta_title_en = name_en
    row.meta_description_ar = description_ar
    row.meta_description_en = description_en
    await db.flush()
    return row


async def _replace_images(
    db: AsyncSession, product: Product, images: list[tuple[str, str, str]]
) -> int:
    """Replace a product's images. ``images`` = (filename, alt_ar, alt_en)."""
    await db.execute(delete(ProductImage).where(ProductImage.product_id == product.id))
    for sort_order, (filename, alt_ar, alt_en) in enumerate(images):
        db.add(
            ProductImage(
                product_id=product.id,
                url=f"{_MEDIA}/seed/{filename}",
                alt_ar=alt_ar,
                alt_en=alt_en,
                sort_order=sort_order,
            )
        )
    return len(images)


async def _replace_tiers(
    db: AsyncSession, product: Product, tiers: list[tuple[int, int | None, Decimal | int]]
) -> int:
    """Replace a product's price-tier ladder. ``tiers`` = (min_qty, max_qty, unit_price_lyd).

    The caller supplies a coherent, non-overlapping ladder with only the final tier
    open-ended (max_qty=None) — the same shape T6's admin validator enforces.
    """
    await db.execute(delete(PriceTier).where(PriceTier.product_id == product.id))
    for min_qty, max_qty, unit_price_lyd in tiers:
        db.add(
            PriceTier(
                product_id=product.id,
                min_qty=min_qty,
                max_qty=max_qty,
                unit_price=_dirham(unit_price_lyd),
            )
        )
    return len(tiers)


async def _replace_variants(
    db: AsyncSession,
    product: Product,
    variants: list[tuple[str, dict, Decimal | int, int]],
) -> int:
    """Replace a product's variants. ``variants`` = (sku, attributes, price_delta_lyd, stock)."""
    await db.execute(delete(ProductVariant).where(ProductVariant.product_id == product.id))
    for sku, attributes, price_delta_lyd, stock_qty in variants:
        db.add(
            ProductVariant(
                product_id=product.id,
                sku=sku,
                attributes=attributes,
                price_delta=_dirham(price_delta_lyd),
                stock_qty=stock_qty,
            )
        )
    return len(variants)


async def _upsert_admin(db: AsyncSession) -> None:
    row = await db.scalar(select(User).where(User.email == ADMIN_EMAIL))
    if row is None:
        row = User(email=ADMIN_EMAIL)
        db.add(row)
    row.full_name = "مدير المتجر"
    row.phone = "+218000000000"
    row.is_active = True
    row.password_hash = hash_password(ADMIN_PASSWORD)
    row.role = UserRole.admin
    await db.flush()


#: **The delivery fee for each city, in LYD — edit this list to change them** (T42, 2026-09-16).
#:
#: Every fee below is a **PLACEHOLDER**, not the shop's price. Change a number here and run
#: ``make seed-shipping``, which rewrites only these rows and leaves orders, products, stock and
#: settings alone — or change a fee live in Admin → Shipping. Each entry is
#: ``(code, Arabic name, English name, fee in LYD)``. The code is the row's stable key: rename a
#: city here and it is updated, not added twice. These are seed rows, not a price in code
#: (Rule 4) — checkout only ever reads the database.
DELIVERY_CITIES: list[tuple[str, str, str, int]] = [
    ("tripoli", "طرابلس", "Tripoli", 15),
    ("benghazi", "بنغازي", "Benghazi", 40),
    ("misrata", "مصراتة", "Misrata", 30),
    ("zawiya", "الزاوية", "Zawiya", 20),
    ("zliten", "زليتن", "Zliten", 25),
    ("khoms", "الخمس", "Khoms", 25),
    ("sabratha", "صبراتة", "Sabratha", 20),
    ("zuwara", "زوارة", "Zuwara", 25),
    ("gharyan", "غريان", "Gharyan", 25),
    ("tarhuna", "ترهونة", "Tarhuna", 25),
    ("bani-walid", "بني وليد", "Bani Walid", 30),
    ("sirte", "سرت", "Sirte", 35),
    ("ajdabiya", "أجدابيا", "Ajdabiya", 40),
    ("bayda", "البيضاء", "Bayda", 45),
    ("marj", "المرج", "Marj", 45),
    ("derna", "درنة", "Derna", 50),
    ("tobruk", "طبرق", "Tobruk", 50),
    ("sabha", "سبها", "Sabha", 50),
    ("ubari", "أوباري", "Ubari", 55),
    ("murzuq", "مرزق", "Murzuq", 55),
    ("ghat", "غات", "Ghat", 60),
    ("hun", "هون", "Hun", 45),
    ("kufra", "الكفرة", "Kufra", 60),
    ("nalut", "نالوت", "Nalut", 35),
    ("yefren", "يفرن", "Yefren", 30),
]

#: The fee for a city **not** in the list above — the customer picks "Other city" and types
#: its name. A placeholder, like the list.
OTHER_CITY_FEE_LYD = 50

#: The zones that are not cities: "any other city" (the default zone, Q9) and in-store pickup, which
#: answers to no name so it is never mistaken for a city.
OTHER_CITY_ZONE_CODE = "national"
PICKUP_ZONE_CODE = "store-pickup"


async def _replace_shipping(db: AsyncSession) -> tuple[int, int]:
    """Replace the delivery cities, "any other city" and in-store pickup; return ``(zones, rates)``.

    One zone per city in :data:`DELIVERY_CITIES`, answering to both of its names and carrying one
    flat rate — its fee (T42). The default zone is "any other city". In-store pickup is a zone
    of its own with no names, so the city list never offers it. Idempotent like the product
    children: each zone is deleted by its natural ``code`` (its rates cascade) and re-inserted. A
    city added in Admin → Shipping has its own code and is left alone. Money is dirham via
    ``_dirham``.
    """
    # (code, name_ar, name_en, regions, is_default, rate_type, fee_lyd)
    zones: list[tuple[str, str, str, list[str], bool, ShippingRateType, int]] = [
        (code, name_ar, name_en, [name_ar, name_en], False, ShippingRateType.flat, fee_lyd)
        for code, name_ar, name_en, fee_lyd in DELIVERY_CITIES
    ]
    zones.append(
        (
            OTHER_CITY_ZONE_CODE,
            "مدينة أخرى",
            "Other city",
            [],
            True,
            ShippingRateType.flat,
            OTHER_CITY_FEE_LYD,
        )
    )
    zones.append(
        (
            PICKUP_ZONE_CODE,
            "الاستلام من المتجر",
            "In-store pickup",
            [],
            False,
            ShippingRateType.pickup,
            0,
        )
    )

    for code, name_ar, name_en, regions, is_default, rate_type, fee_lyd in zones:
        existing = await db.scalar(select(ShippingZone).where(ShippingZone.code == code))
        if existing is not None:
            await db.delete(existing)
            await db.flush()
        zone = ShippingZone(
            code=code,
            name_ar=name_ar,
            name_en=name_en,
            regions=regions,
            is_default=is_default,
            is_active=True,
        )
        db.add(zone)
        await db.flush()
        db.add(
            ShippingRate(
                shipping_zone_id=zone.id,
                # A rate is named after its zone: the checkout lists a city's fee under the city.
                name_ar=name_ar,
                name_en=name_en,
                rate_type=rate_type,
                price=_dirham(fee_lyd),
                sort_order=0,
            )
        )

    # One rate per zone.
    return len(zones), len(zones)


async def _upsert_coupon(db: AsyncSession) -> int:
    """Get-or-create one demo coupon (by ``code``); return the coupon count. Idempotent."""
    code = "WELCOME10"
    row = await db.scalar(select(Coupon).where(Coupon.code == code))
    if row is None:
        row = Coupon(code=code)
        db.add(row)
    row.discount_type = DiscountType.percent
    row.value = 10  # whole-integer percent (Q6)
    row.min_order_total = None
    row.is_active = True
    await db.flush()
    return 1


# --- Configurator inventory (Phase 3, T3) -----------------------------------------------
# These rows are the data behind the §5.1 rule engine (Rule 4): the methods a stole allows,
# the vinyl colours in stock, the fonts on offer. The public read API (api/configurator.py)
# exposes them; adding a stole colour here changes the UI with no code deploy (§15).
#
# Idempotency: the T1 tables have no DB-unique natural key except DesignFont.family_name, so
# stole/vinyl rows are get-or-created by name_en (stable within this demo set — the same
# get-or-create-by-natural-key pattern as categories-by-slug). Money is dirham via _dirham.


# The three cuts of stole the shop sells (SPEC §5.4 as amended 2026-08-28). Panel dimensions are
# the shop's real platens; the behaviours come from `core/panels`, which is why a side strip and the
# back yoke lay text out differently without any consumer deciding that for itself.
#
# The back panel is the one that could not be expressed before styles: 450 x 450 against the sides'
# 250 x 1600, horizontal rather than along the length, centred, and **wrapping on purpose**.
SIDE_PANEL_MM = (250, 1600)
BACK_PANEL_MM = (450, 450)
PANEL_GAP_MM = 40


def _side(role: PanelRole) -> dict:
    return {
        "role": role.value,
        "print_area_width_mm": SIDE_PANEL_MM[0],
        "print_area_height_mm": SIDE_PANEL_MM[1],
        "orientation": TextOrientation.along_length.value,
        "line_policy": LinePolicy.single_line_autofit.value,
        "default_align": TextAlign.start.value,
    }


def _back() -> dict:
    return {
        "role": PanelRole.back.value,
        "print_area_width_mm": BACK_PANEL_MM[0],
        "print_area_height_mm": BACK_PANEL_MM[1],
        "orientation": TextOrientation.horizontal.value,
        "line_policy": LinePolicy.multi_line_wrap.value,
        "default_align": TextAlign.center.value,
    }


STYLES: list[dict] = [
    {
        "code": "STANDARD",
        "name_ar": "قياسي",
        "name_en": "Standard",
        "panels": [_side(PanelRole.left), _side(PanelRole.right)],
    },
    {
        "code": "THREE_PLACE",
        "name_ar": "ثلاثة مواضع",
        "name_en": "Three Place",
        "panels": [_side(PanelRole.left), _side(PanelRole.right), _back()],
    },
    {
        "code": "AMERICAN",
        "name_ar": "أمريكي",
        "name_en": "American",
        "panels": [_side(PanelRole.band)],
    },
]


async def _upsert_style(db: AsyncSession, spec: dict) -> StoleStyle:
    """Get-or-create a style by its ``code``, replacing its panel set.

    Panels are rewritten rather than merged: the panel list *is* the style's geometry, so a seed
    re-run must converge on exactly what is declared above rather than accumulating stale rows.
    """
    row = await db.scalar(select(StoleStyle).where(StoleStyle.code == spec["code"]))
    if row is None:
        row = StoleStyle(code=spec["code"])
        db.add(row)
    row.name_ar = spec["name_ar"]
    row.name_en = spec["name_en"]
    row.panel_gap_mm = PANEL_GAP_MM
    # TOP: the back yoke sits high on the garment, so top-aligning it shows where the text lands.
    row.cross_align = CrossAlign.top.value
    row.is_active = True
    row.panels = [
        StolePanel(position=position, **panel) for position, panel in enumerate(spec["panels"])
    ]
    await db.flush()
    return row


async def _upsert_colour(
    db: AsyncSession,
    *,
    name_ar: str,
    name_en: str,
    hex_: str,
    fabric_type: str,
    allowed_methods: list[str],
) -> StoleColour:
    """Get-or-create a fabric colour by ``name_en`` — cut-independent (§5.1)."""
    row = await db.scalar(select(StoleColour).where(StoleColour.name_en == name_en))
    if row is None:
        row = StoleColour(name_en=name_en)
        db.add(row)
    row.name_ar = name_ar
    row.hex = hex_
    row.fabric_type = fabric_type
    row.allowed_methods = allowed_methods
    row.is_active = True
    await db.flush()
    return row


async def _upsert_stole(
    db: AsyncSession,
    *,
    colour: StoleColour,
    style: StoleStyle,
    base_price_lyd: Decimal | int,
    stock_qty: int,
) -> None:
    """Get-or-create one cell of the style x colour matrix — a purchasable stole, at its price."""
    row = await db.scalar(
        select(StoleBase).where(
            StoleBase.stole_colour_id == colour.id, StoleBase.stole_style_id == style.id
        )
    )
    if row is None:
        row = StoleBase(stole_colour_id=colour.id, stole_style_id=style.id)
        db.add(row)
    row.base_price = _dirham(base_price_lyd)
    row.stock_qty = stock_qty
    row.is_active = True
    await db.flush()


async def _upsert_vinyl(
    db: AsyncSession,
    *,
    name_ar: str,
    name_en: str,
    hex_: str,
    finish: VinylFinish,
    price_per_press_lyd: Decimal | int,
    stock_length_mm: int,
) -> None:
    row = await db.scalar(select(VinylColor).where(VinylColor.name_en == name_en))
    if row is None:
        row = VinylColor(name_en=name_en)
        db.add(row)
    row.name_ar = name_ar
    row.hex = hex_
    row.finish = finish
    row.price_per_press = _dirham(price_per_press_lyd)
    row.stock_length_mm = stock_length_mm
    row.is_active = True
    await db.flush()


async def _upsert_font(
    db: AsyncSession,
    *,
    family_name: str,
    supports_arabic: bool,
    file_path: str,
    storage_key: str,
    google_font_name: str | None,
    file_sha256: str | None,
) -> None:
    row = await db.scalar(select(DesignFont).where(DesignFont.family_name == family_name))
    if row is None:
        row = DesignFont(family_name=family_name)
        db.add(row)
    row.supports_arabic = supports_arabic
    row.file_path = file_path
    row.storage_key = storage_key
    row.google_font_name = google_font_name
    # The sha256 of the pinned binary (§5.8 item 6 / ADR-001): the frontend bundle and the
    # server must shape from the *same* bytes, so the identity of a font is its hash. T7 ships
    # the binaries under frontend/public/fonts/; this is the hash of each shipped .woff2.
    row.file_sha256 = file_sha256
    row.is_active = True
    await db.flush()


async def _seed_configurator(db: AsyncSession, *, tier_product: Product) -> tuple[int, int, int]:
    """Seed the configurator inventory; return ``(offerings, vinyl_colors, fonts)``. Idempotent.

    An "offering" is one cell of the style x colour matrix — a purchasable stole. Four colours in
    three cuts, less the one pair the shop does not sell, is 11.

    ``tier_product`` is the catalogue product whose ``PriceTier`` ladder tiers a configured line's
    quantity (phase-6 Q2). The ladder is read as the *shape* of the break rather than as an
    absolute price (T6), so its 120 / 105 / 90 LYD bands mean "15 LYD off at ten, 30 at fifty" and
    a cut's own prices — including Maroon's 10 LYD colour premium below — survive being tiered.

    Only the **STANDARD** cut is wired to it, and that is a shop decision, not a technical one: a
    three-place stole is three pressings and a band is one, so how steeply each cut's volume
    discount should fall is a different question per cut. The other two are left unset — no tiers,
    which is the pre-T6 behaviour — and the shop gives a cut its own ladder by giving it its own
    product.
    """
    # ≥3 colours incl. a dark one whose allowed_methods excludes sublimation (the §15 / §5.1
    # acceptance scenario — sublimation "does not work on dark fabrics").
    # (name_ar, name_en, hex, fabric_type, allowed_methods, base_price_lyd, stock_qty)
    # (name_ar, name_en, hex, fabric, allowed_methods, stock) — the fabric facts, cut-independent.
    colours: list[tuple[str, str, str, str, list[str], int]] = [
        ("أسود", "Black", "#111111", "polyester", ["vinyl"], 50),
        ("أبيض", "White", "#FFFFFF", "polyester", ["sublimation", "vinyl"], 60),
        ("أزرق ملكي", "Royal Blue", "#1D3B8B", "polyester", ["sublimation", "vinyl"], 40),
        ("عنابي", "Maroon", "#7B1E3B", "polyester", ["sublimation", "vinyl"], 25),
    ]
    styles = {spec["code"]: await _upsert_style(db, spec) for spec in STYLES}
    styles["STANDARD"].product_id = tier_product.id
    await db.flush()

    # The **style x colour matrix** (product owner, 2026-08-28): one row per pair the shop sells,
    # each at its own price. A pair absent from this table is a pair that cannot be picked, quoted
    # or designed on — availability needs no flag, only the presence of a row.
    #
    # **These prices are demo data.** A three-place stole is three pressings and a band is one, so
    # they cannot cost the same; the real numbers are the shop's and are set through the admin API.
    # Maroon is deliberately not offered as a band, so the matrix has a hole in it and the picker's
    # availability handling is exercised by the seeded catalogue rather than only by tests.
    price_by_style_lyd: dict[str, Decimal | int] = {
        "AMERICAN": 100,
        "STANDARD": 120,
        "THREE_PLACE": 150,
    }
    unavailable = {("Maroon", "AMERICAN")}

    offerings = 0
    for name_ar, name_en, hex_, fabric, methods, stock in colours:
        colour = await _upsert_colour(
            db,
            name_ar=name_ar,
            name_en=name_en,
            hex_=hex_,
            fabric_type=fabric,
            allowed_methods=methods,
        )
        for code, style in styles.items():
            if (name_en, code) in unavailable:
                continue
            # Maroon carries a 10 LYD premium in every cut it is offered in — a colour-and-cut
            # price, which is the point of hanging price on the pair.
            premium = 10 if name_en == "Maroon" else 0
            await _upsert_stole(
                db,
                colour=colour,
                style=style,
                base_price_lyd=price_by_style_lyd[code] + premium,
                stock_qty=stock,
            )
            offerings += 1

    # Several vinyl colours incl. at least one out-of-stock (stock_length_mm=0 → greyed swatch).
    # (name_ar, name_en, hex, finish, price_per_press_lyd, stock_length_mm)
    vinyls: list[tuple[str, str, str, VinylFinish, Decimal | int, int]] = [
        ("أبيض", "White", "#FFFFFF", VinylFinish.standard, 5, 25_000),
        ("أسود", "Black", "#111111", VinylFinish.standard, 5, 30_000),
        ("ذهبي", "Gold", "#C9A227", VinylFinish.metallic, 7, 12_000),
        ("أحمر", "Red", "#C0392B", VinylFinish.standard, 5, 8_000),
        ("فضي", "Silver", "#AAB2BD", VinylFinish.metallic, 7, 0),  # out of stock
    ]
    for name_ar, name_en, hex_, finish, press_lyd, stock_mm in vinyls:
        await _upsert_vinyl(
            db,
            name_ar=name_ar,
            name_en=name_en,
            hex_=hex_,
            finish=finish,
            price_per_press_lyd=press_lyd,
            stock_length_mm=stock_mm,
        )

    # Fonts: Arabic-supporting families (the §5.7 filter) + one Latin-only. The pinned .woff2
    # binaries ship under frontend/public/fonts/ and, byte-identical, under RENDER_FONTS_DIR — the
    # same bytes both tiers shape from (§5.8 item 6 / ADR-001).
    # (family_name, supports_arabic, google_font_name)
    fonts: list[tuple[str, bool, str]] = [
        ("Cairo", True, "Cairo"),
        ("Amiri", True, "Amiri"),
        ("Tajawal", True, "Tajawal"),
        ("Roboto", False, "Roboto"),
    ]
    # sha256 of each shipped frontend/public/fonts/<family>.woff2 — a font's two-tier identity
    # (§5.8 item 6 / ADR-001). Regenerating a binary means re-recording its hash here.
    file_hashes = {
        "Cairo": "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5",
        "Amiri": "8f4a9e621ca328439dfe83e25ac9016f7e5b56a497512fd83da14b82f5401747",
        "Tajawal": "16d0f64bf7276f9d1dabe6a37ab7f01dcad1e931fb1db8406cb140f17499af9e",
        "Roboto": "e899ddffc224cb5db4f6c31eb9e3f08adf691a02c0284d2ccad853cce619d138",
    }
    # The seeded families are written **into storage**, not merely pointed at (phase-7 T12, Q18):
    # storage is where the render/measure tier resolves a design font from, so a seeded family that
    # existed only as a local file would resolve on this host and nowhere else. Writing them here is
    # what makes the two paths agree — and what makes a shop-uploaded font and a seeded one resolve
    # by exactly the same mechanism.
    storage = get_storage()
    bundle = Path(settings.render_fonts_dir)
    for family_name, supports_arabic, google in fonts:
        binary = bundle / f"{family_name.lower()}.woff2"
        data = binary.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != file_hashes[family_name]:
            # §5.8-6 checked rather than assumed: the shipped binary must be the one whose hash the
            # rows record, or the two tiers are already shaping from different bytes.
            raise RuntimeError(
                f"{binary} does not match the pinned hash for {family_name}: "
                f"expected {file_hashes[family_name]}, got {digest}"
            )
        key = f"fonts/{family_name.lower()}.woff2"
        await _upsert_font(
            db,
            family_name=family_name,
            supports_arabic=supports_arabic,
            # The URL the editor fetches comes from the save itself rather than a hand-built
            # literal, so the address and the key can never drift apart.
            file_path=storage.save(key, data, content_type="font/woff2"),
            storage_key=key,
            google_font_name=google,
            file_sha256=digest,
        )

    return offerings, len(vinyls), len(fonts)


# --- Clip art (Phase 5, T3) --------------------------------------------------------------
# A starter set of graduation-appropriate marks (§5.7). Each is authored as a minimal SVG
# document and pushed through the *same* sanitiser the admin upload uses, so a seeded row and
# an uploaded row are byte-identical in shape: closed contours, millimetres, bounding box at
# the origin, longest side 100 mm (see app/core/svgclipart). Nothing here is a business rule —
# adding a mark is a row, whether it arrives from this file or from the admin UI (Rule 4).
#
# The artwork is deliberately simple, single-outline geometry: these are placeholders the shop
# replaces with its own marks, and simple paths keep the seed readable and reviewable.
_CLIP_ART: list[tuple[str, str, str, str]] = [
    (
        "قبعة التخرج",
        "Mortarboard",
        "graduation",
        '<path d="M0 30 L60 4 L120 30 L60 56 Z"/>'
        '<path d="M24 40 L24 66 C24 78 96 78 96 66 L96 40 L60 56 Z"/>',
    ),
    (
        "شرابة",
        "Tassel",
        "graduation",
        '<path d="M8 0 L14 0 L14 40 L8 40 Z"/><path d="M0 40 L22 40 L18 72 C18 78 4 78 4 72 Z"/>',
    ),
    (
        "نجمة",
        "Star",
        "shapes",
        '<path d="M50 0 L61 34 L97 34 L68 56 L79 90 L50 69 L21 90 L32 56 L3 34 L39 34 Z"/>',
    ),
    (
        "غصن الغار",
        "Laurel Sprig",
        "graduation",
        '<path d="M40 90 C10 70 6 34 30 2 C46 30 50 62 40 90 Z"/>'
        '<path d="M44 90 C74 70 78 34 54 2 C38 30 34 62 44 90 Z"/>',
    ),
    (
        "شهادة",
        "Diploma Scroll",
        "graduation",
        '<path d="M6 10 C6 2 26 2 26 10 L26 62 C26 70 6 70 6 62 Z"/>'
        '<path d="M26 6 L104 6 L104 66 L26 66 Z"/>',
    ),
]


async def _upsert_clip_art(
    db: AsyncSession,
    *,
    name_ar: str,
    name_en: str,
    category: str,
    body: str,
) -> None:
    """Sanitise + normalise the mark, then get-or-create its row by ``name_en``."""
    artwork = sanitise_clip_art(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 96">{body}</svg>'.encode()
    )
    row = await db.scalar(select(ClipArt).where(ClipArt.name_en == name_en))
    if row is None:
        row = ClipArt(name_en=name_en)
        db.add(row)
    row.name_ar = name_ar
    row.category = category
    row.svg_path = artwork.path_d
    row.view_width_mm = artwork.view_width_mm
    row.view_height_mm = artwork.view_height_mm
    row.content_sha256 = artwork.content_sha256
    row.is_active = True
    await db.flush()


async def _seed_clip_art(db: AsyncSession) -> int:
    """Seed the starter clip-art library; return the row count. Idempotent."""
    for name_ar, name_en, category, body in _CLIP_ART:
        await _upsert_clip_art(db, name_ar=name_ar, name_en=name_en, category=category, body=body)
    return len(_CLIP_ART)


# --- Design templates (Phase 5, T11) -----------------------------------------------------
# Pre-built stole designs a customer can load and edit (§5.7 — "the fastest path to conversion").
#
# **Placed from the platen, not from constants.** Each template names a stole by its (colour, cut)
# pair and the text is positioned against that stole's own `StolePanel` rows via
# `stole_layout.layout_of_stole`, so a shop that re-measures its platens gets templates that still
# sit inside them. A template with coordinates baked in here would silently drift off the print
# area the first time a panel changed size.
#
# **These are demo rows, and they look like it.** Real template artwork — and the thumbnails the
# picker would rather show than a named tile — is a shop deliverable; `thumbnail_url` stays null
# until then, and the picker falls back to the name rather than to a fake preview.

# The seeded font every template draws with (a `DesignFont` row — the family is looked up by name
# on both tiers, §5.8 item 6). Arabic-capable, because the Arabic line is the point.
_TEMPLATE_FONT = "Cairo"
# Fraction of a panel's width kept clear on every side. A margin, not a rule: the enforced limit is
# the panel itself (§5.4), and the validator measures the real ink against it.
_TEMPLATE_INSET = 0.08
# Fabric's default line height, near enough to place a turned box by. Approximate on purpose: the
# editor re-fits and re-clamps every object it loads, so this only has to look deliberate.
_TEMPLATE_LINE_HEIGHT = 1.16
# Lettering size, by which way the panel's text runs.
#
# **A side strip is sized against its length, not its width.** These were 26 mm, chosen back when a
# template's text was laid out horizontally across a 250 mm strip — bounded by the cross axis, and
# shrunk further by SINGLE_LINE_AUTOFIT to avoid a wrap. At the editor's display scale that came out
# around 10 px in the top 3% of the canvas, so the demo templates looked empty. Turned along the
# strip the run is 1600 mm, and the size that reads as stole lettering rather than a caption is the
# one the editor itself starts new text at (`DEFAULT_FONT_SIZE_MM`).
_TEMPLATE_FONT_SIZE_MM = {
    TextOrientation.along_length: 50,
    # The yoke wraps on purpose (§5.4), so this is sized to break "جامعة طرابلس" across two lines
    # on a 450 mm panel rather than to fit it on one.
    TextOrientation.horizontal: 45,
}

# (name_ar, name_en, colour_en, style_code, method, category, sort_order, fill_hex, lines-by-role)
# `fill` on a vinyl template must be a stocked `VinylColor` hex, or the design it produces cannot be
# cut — White is seeded above, in stock.
_TEMPLATES: list[dict] = [
    {
        "name_ar": "تخرج كلاسيكي",
        "name_en": "Classic Graduation",
        "colour_en": "White",
        "style_code": "STANDARD",
        "method": PrintMethod.sublimation,
        "category": "graduation",
        "sort_order": 0,
        "fill": "#111111",
        "lines": {
            PanelRole.left.value: "خريج 2026",
            PanelRole.right.value: "Class of 2026",
        },
    },
    {
        "name_ar": "خط عربي",
        "name_en": "Arabic Script",
        "colour_en": "Black",
        "style_code": "STANDARD",
        "method": PrintMethod.vinyl,
        "category": "graduation",
        "sort_order": 1,
        "fill": "#FFFFFF",
        "lines": {
            PanelRole.left.value: "كلية الهندسة",
            PanelRole.right.value: "دفعة 2026",
        },
    },
    {
        "name_ar": "ثلاث جهات",
        "name_en": "Three Place",
        "colour_en": "White",
        "style_code": "THREE_PLACE",
        "method": PrintMethod.sublimation,
        "category": "graduation",
        "sort_order": 2,
        "fill": "#1D3B8B",
        "lines": {
            PanelRole.left.value: "خريج 2026",
            PanelRole.right.value: "Class of 2026",
            PanelRole.back.value: "جامعة طرابلس",
        },
    },
]


def _template_object(panel, text: str, *, fill: str, font_size_mm: int) -> dict:
    """One text object placed inside ``panel``, in the canvas mm space the editor uses (§5.4).

    The text is laid out with the panel's own default alignment and **turned the way the panel
    says it runs**, so a side strip reads down its length from the start edge and the back yoke is
    horizontal and centred — the same behaviour the editor applies when the customer types there,
    because both read the row.

    The width here is provisional: it is the run the panel offers, and the editor hugs the box to
    its content and re-clamps it on load (``applyLoadedDesign``). What has to be right is the
    angle, the size and the anchor.
    """
    inset = round(panel.width_mm * _TEMPLATE_INSET)
    # Fabric's own alignment vocabulary; `TextAlign.start` on a panel means the left edge of the
    # box in this top-left local space (the renderer mirrors Fabric here — render/scene).
    align = "center" if panel.default_align is TextAlign.center else "left"

    if panel.orientation is TextOrientation.horizontal:
        return {
            "type": "textbox",
            "text": text,
            "fontFamily": _TEMPLATE_FONT,
            "fontSize": font_size_mm,
            "fill": fill,
            "textAlign": align,
            "angle": 0,
            "left": panel.left_mm + inset,
            "top": panel.top_mm + inset,
            "width": panel.width_mm - 2 * inset,
        }

    # A side print: turned 90 degrees and running down the strip, which is what `ALONG_LENGTH`
    # means (see `TextOrientation` above) and what makes the panel's *height* the run it has to
    # fit. Fabric rotates about the box's top-left corner, so at 90 degrees the box extends
    # **downward and to the left** of (left, top) — hence the anchor sits to the start side of the
    # strip's centre line by half the line's cross-axis, which centres the run across the width.
    cross = font_size_mm * _TEMPLATE_LINE_HEIGHT
    return {
        "type": "textbox",
        "text": text,
        "fontFamily": _TEMPLATE_FONT,
        "fontSize": font_size_mm,
        "fill": fill,
        "textAlign": align,
        "angle": 90,
        "left": round(panel.left_mm + (panel.width_mm + cross) / 2),
        "top": panel.top_mm + inset,
        "width": panel.height_mm - 2 * inset,
    }


async def _upsert_template(db: AsyncSession, spec: dict) -> bool:
    """Get-or-create one template by ``name_en``; return whether the stole it needs exists.

    A pair the shop does not sell (the seeded matrix has a hole in it) simply produces no template
    rather than a row pointing at nothing — the same "availability is the presence of a cell" rule
    the picker follows.
    """
    stole = await db.scalar(
        select(StoleBase)
        .join(StoleBase.colour)
        .join(StoleBase.style)
        .where(
            StoleColour.name_en == spec["colour_en"],
            StoleStyle.code == spec["style_code"],
        )
    )
    if stole is None:
        return False

    objects = []
    for panel in layout_of_stole(stole):
        text = spec["lines"].get(panel.role.value)
        if text is None:
            continue
        objects.append(
            _template_object(
                panel,
                text,
                fill=spec["fill"],
                font_size_mm=_TEMPLATE_FONT_SIZE_MM[panel.orientation],
            )
        )

    row = await db.scalar(select(DesignTemplate).where(DesignTemplate.name_en == spec["name_en"]))
    if row is None:
        row = DesignTemplate(name_en=spec["name_en"])
        db.add(row)
    row.name_ar = spec["name_ar"]
    row.stole_base_id = stole.id
    row.method = spec["method"]
    row.canvas_json = {"version": "6.0.0", "objects": objects}
    row.thumbnail_url = None
    row.category = spec["category"]
    row.sort_order = spec["sort_order"]
    row.is_active = True
    await db.flush()
    return True


async def _seed_templates(db: AsyncSession) -> int:
    """Seed the starter template library; return the row count. Idempotent."""
    return sum([await _upsert_template(db, spec) for spec in _TEMPLATES])


async def seed_all(db: AsyncSession, *, keep_settings: bool = False) -> SeedSummary:
    """Populate the demo catalogue. Idempotent; runs in the caller's transaction.

    ``keep_settings`` leaves an existing `Setting` row's **value** alone while still creating any
    key the database is missing — the shape a configured shop needs when new code introduces a row
    (see :func:`_upsert_setting`). Everything else this function writes is demo catalogue data and
    is overwritten regardless; the CLI's real-data guard, not this flag, is what protects a live
    shop's prices and stock.
    """
    # --- Settings ------------------------------------------------------------------------
    for key, value, description in _SETTINGS:
        await _upsert_setting(db, key, value, description, keep_values=keep_settings)

    # --- Admin user ----------------------------------------------------------------------
    await _upsert_admin(db)

    # --- Category tree -------------------------------------------------------------------
    stoles = await _get_or_create_category(
        db,
        slug="graduation-stoles",
        name_ar="أوشحة التخرج",
        name_en="Graduation Stoles",
        sort_order=0,
        parent=None,
    )
    stoles_configurable = await _get_or_create_category(
        db,
        slug="configurable-stoles",
        name_ar="أوشحة قابلة للتصميم",
        name_en="Customisable Stoles",
        sort_order=0,
        parent=stoles,
    )
    stoles_ready = await _get_or_create_category(
        db,
        slug="ready-made-stoles",
        name_ar="أوشحة جاهزة",
        name_en="Ready-made Stoles",
        sort_order=1,
        parent=stoles,
    )
    printing = await _get_or_create_category(
        db,
        slug="custom-printing",
        name_ar="طباعة حسب الطلب",
        name_en="Custom Printing",
        sort_order=1,
        parent=None,
    )
    accessories = await _get_or_create_category(
        db,
        slug="accessories",
        name_ar="إكسسوارات",
        name_en="Accessories",
        sort_order=2,
        parent=None,
    )

    # --- Products (one of each ProductType) ---------------------------------------------
    n_variants = n_images = n_tiers = 0

    # configurable — designed in the browser (Phase 3); a display base_price hint only.
    configurable = await _get_or_create_product(
        db,
        slug="custom-graduation-stole",
        category=stoles_configurable,
        type_=ProductType.configurable,
        name_ar="وشاح تخرج قابل للتصميم",
        name_en="Custom Graduation Stole",
        description_ar="صمّم وشاح تخرجك بالكامل: اختر اللون، أضف الاسم والشعار بالخط العربي.",
        description_en="Design your own graduation stole: pick a colour, add a name and logo.",
        base_price_lyd=120,
    )
    n_images += await _replace_images(
        db,
        configurable,
        [("custom-stole-front.webp", "وشاح تخرج قابل للتصميم", "Custom graduation stole")],
    )
    n_tiers += await _replace_tiers(
        db,
        configurable,
        [(1, 9, 120), (10, 49, 105), (50, None, 90)],
    )

    # upload — customer supplies finished artwork.
    upload = await _get_or_create_product(
        db,
        slug="print-your-design",
        category=printing,
        type_=ProductType.upload,
        name_ar="طباعة تصميم جاهز",
        name_en="Print Your Design",
        description_ar="ارفع تصميمك الجاهز (PDF أو PNG) واختر الكمية وسنطبعه على الوشاح.",
        description_en="Upload your finished artwork (PDF or PNG), choose a quantity, we print it.",
        base_price_lyd=95,
    )
    n_images += await _replace_images(
        db,
        upload,
        [("upload-order.webp", "طباعة تصميم جاهز", "Print your uploaded design")],
    )
    # Sizes, so the upload product is priceable through the same path as every other product
    # (phase-7 D3 / Q3): `_resolve_unit_base` reads the tier ladder above and adds the variant's
    # `price_delta`, exactly as it does for the ready-made stole. No second pricing mechanism.
    # Stock is nominal — a print service is made to order, so nothing decrements an upload line
    # and (since T5) nothing gates one against it either: `cart.STOCK_EXEMPT_TYPES`.
    # `width_mm`/`height_mm` are what §9's "effective DPI **at the ordered size**" is measured
    # against (phase-7 T3/D12). They live here, on the variant that names the size, because that is
    # what they are a property of — a Rule-4 `if sku == "PRINT-UPLOAD-A4": 210, 297` in the
    # preflight service would be exactly the hardcoded rule the rule forbids. `attributes` is
    # already free-form JSONB serialised straight to the storefront, so `schemas/catalogue` needed
    # no change and T6's widget reads the same numbers the DPI check uses, with nothing to drift.
    # ISO 216 dimensions: a physical paper standard, not a shop rule.
    n_variants += await _replace_variants(
        db,
        upload,
        [
            (
                "PRINT-UPLOAD-A4",
                {"size_ar": "مقاس A4", "size_en": "A4", "width_mm": 210, "height_mm": 297},
                0,
                999,
            ),
            (
                "PRINT-UPLOAD-A3",
                {"size_ar": "مقاس A3", "size_en": "A3", "width_mm": 297, "height_mm": 420},
                25,
                999,
            ),
            (
                "PRINT-UPLOAD-A2",
                {"size_ar": "مقاس A2", "size_en": "A2", "width_mm": 420, "height_mm": 594},
                60,
                999,
            ),
        ],
    )
    n_tiers += await _replace_tiers(
        db,
        upload,
        [(1, 19, 95), (20, None, 80)],
    )

    # standard #1 — ready-made stole with colour variants spanning in/low/out of stock.
    ready_stole = await _get_or_create_product(
        db,
        slug="classic-graduation-stole",
        category=stoles_ready,
        type_=ProductType.standard,
        name_ar="وشاح تخرج كلاسيكي",
        name_en="Classic Graduation Stole",
        description_ar="وشاح تخرج جاهز بخامة ساتان فاخرة، متوفر بعدة ألوان.",
        description_en="A ready-made satin graduation stole, available in several colours.",
        base_price_lyd=75,
    )
    n_images += await _replace_images(
        db,
        ready_stole,
        [
            ("classic-stole-navy.webp", "وشاح كلاسيكي كحلي", "Classic stole, navy"),
            ("classic-stole-gold.webp", "وشاح كلاسيكي ذهبي", "Classic stole, gold"),
        ],
    )
    n_variants += await _replace_variants(
        db,
        ready_stole,
        [
            ("STOLE-CLS-NAVY", {"color_ar": "كحلي", "color_en": "Navy"}, 0, 40),
            ("STOLE-CLS-GOLD", {"color_ar": "ذهبي", "color_en": "Gold"}, 5, 3),
            ("STOLE-CLS-MAROON", {"color_ar": "عنابي", "color_en": "Maroon"}, 0, 0),
        ],
    )
    n_tiers += await _replace_tiers(
        db,
        ready_stole,
        [(1, 9, 75), (10, 49, 68), (50, None, 60)],
    )

    # standard #2 — accessory, single variant.
    cap = await _get_or_create_product(
        db,
        slug="graduation-cap",
        category=accessories,
        type_=ProductType.standard,
        name_ar="قبعة تخرج",
        name_en="Graduation Cap",
        description_ar="قبعة تخرج كلاسيكية مع شرابة قابلة للتبديل.",
        description_en="A classic graduation cap with a movable tassel.",
        base_price_lyd=45,
    )
    n_images += await _replace_images(
        db,
        cap,
        [("graduation-cap.webp", "قبعة تخرج", "Graduation cap")],
    )
    n_variants += await _replace_variants(
        db,
        cap,
        [("CAP-STD-BLACK", {"color_ar": "أسود", "color_en": "Black"}, 0, 60)],
    )

    # --- Shipping zones/rates + a demo coupon (T5) ---------------------------------------
    n_zones, n_rates = await _replace_shipping(db)
    n_coupons = await _upsert_coupon(db)

    # --- Configurator inventory (T3) -----------------------------------------------------
    # The configurable product is also the tier source for the STANDARD cut (phase-6 Q2): its
    # ladder, seeded above and unread until T6, is what gives a class order its volume break.
    n_stoles, n_vinyl, n_fonts = await _seed_configurator(db, tier_product=configurable)
    n_clip_art = await _seed_clip_art(db)
    n_templates = await _seed_templates(db)

    await db.flush()

    return SeedSummary(
        categories=5,
        products=4,
        variants=n_variants,
        images=n_images,
        price_tiers=n_tiers,
        settings=len(_SETTINGS),
        shipping_zones=n_zones,
        shipping_rates=n_rates,
        coupons=n_coupons,
        stoles=n_stoles,
        vinyl_colors=n_vinyl,
        fonts=n_fonts,
        clip_art=n_clip_art,
        templates=n_templates,
        admin_email=ADMIN_EMAIL,
    )


def _database_name(url: str) -> str:
    """The database name from a SQLAlchemy URL (empty string if none)."""
    return make_url(url).database or ""


def _resolve_target_url(args_url: str | None) -> str:
    """Resolve the seed target — which must be **explicit**.

    Precedence: ``--database-url`` then ``SEED_DATABASE_URL``. There is deliberately **no**
    fallback to the app's runtime ``DATABASE_URL``: a bare ``python scripts/seed.py`` must never
    silently write to whatever database the app happens to be configured for. Absent both,
    refuse.
    """
    url = args_url or os.environ.get("SEED_DATABASE_URL")
    if not url:
        print(
            "seed: no target database. Pass --database-url ... or set SEED_DATABASE_URL.\n"
            "Refusing to fall back to the application's DATABASE_URL implicitly.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return url


def _confirm_target(url: str, *, assume_yes: bool) -> None:
    """Guard against seeding an unexpected database.

    ``*_dev``, ``*_test`` and ``*_scratch`` are the known throwaway targets and pass without
    prompting. Any other name (a staging/prod-looking database) requires explicit confirmation:
    ``--yes``, or typing the database name at an interactive prompt. Non-interactive without
    ``--yes`` refuses rather than guess.
    """
    name = _database_name(url)
    if name.endswith(("_dev", "_test", "_scratch")) or assume_yes:
        return
    if not sys.stdin.isatty():
        print(
            f"seed: refusing to seed database {name!r} (does not end in '_dev'/'_test'/'_scratch') "
            f"non-interactively. Re-run with --yes to override.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    reply = input(
        f"About to seed database {name!r}, which is not a '_dev'/'_test'/'_scratch' database.\n"
        f"Type the database name to confirm: "
    )
    if reply.strip() != name:
        print("seed: confirmation did not match; aborting.", file=sys.stderr)
        raise SystemExit(1)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed the Nibras Al-Ilm demo catalogue.")
    parser.add_argument(
        "--database-url",
        help=(
            "Explicit target database URL (or set SEED_DATABASE_URL). Required — the script never "
            "falls back to the app's DATABASE_URL."
        ),
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip confirmation when the target does not end in '_dev'/'_test'.",
    )
    parser.add_argument(
        "--keep-settings",
        action="store_true",
        help=(
            "Create Setting rows the database is missing but leave existing values alone — the "
            "safe way to pick up keys a new release added on a configured shop."
        ),
    )
    parser.add_argument(
        "--only-shipping",
        action="store_true",
        help=(
            "Replace only the delivery cities, their fees and in-store pickup (DELIVERY_CITIES). "
            "Safe on a shop with orders: an order froze its shipping at checkout."
        ),
    )
    parser.add_argument(
        "--over-real-data",
        action="store_true",
        help=(
            "Seed even though the database holds orders or saved designs. Resets prices, stock, "
            "product copy and the admin password. Separate from --yes on purpose."
        ),
    )
    return parser.parse_args(argv)


#: Tables whose presence means a real shop has used this database. Orders are the decisive one —
#: nothing writes an `order` row but a completed checkout — and designs catch a shop that has been
#: configured and demonstrated but has not sold yet.
_REAL_DATA_PROBES: tuple[tuple[str, str, str], ...] = (
    ('"order"', "order", "orders"),
    ("design", "saved design", "saved designs"),
)


async def _assert_not_real_data(db: AsyncSession, *, over_real_data: bool) -> None:
    """Refuse to seed a database that has been used, whatever it is called.

    **The hole this closes.** :func:`_confirm_target` guards on the database *name*, and a name is
    a proxy for "throwaway" that a real deployment breaks: ``.env.example`` ships
    ``DATABASE_URL=…/nibras_dev``, so the database on the shop's own VPS is very plausibly called
    ``nibras_dev`` — and ``_dev`` passes the name guard **silently**. `make seed` would then
    overwrite far more than the settings T28 was worried about: every stole and vinyl **price**,
    `stock_qty` and `stock_length_mm` (the live §11 inventory), the product names and descriptions
    the shop edited through the admin CRUD, the demo coupon, **and the admin password**, which is
    reset to the seed default.

    RUNBOOK line 372 already says *"only for a demo shop, never over real data"*. This makes the
    script enforce its own documented rule instead of trusting a comment, and it is content-based,
    so it holds whatever the database is named.

    ``--over-real-data`` overrides it, deliberately separate from ``--yes``: confirming *which*
    database you meant and accepting that it contains a real shop's data are two different
    statements, and one should not silently grant the other.
    """
    if over_real_data:
        return
    found: list[str] = []
    for table, singular, plural in _REAL_DATA_PROBES:
        # The table names are fixed literals in this module, never input.
        count = await db.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608
        if count:
            found.append(f"{count} {singular if count == 1 else plural}")
    if not found:
        return
    print(
        "seed: refusing to seed a database that holds real data "
        f"({', '.join(found)}).\n"
        "  Seeding would reset every stole and vinyl price, the stock levels the §11 inventory\n"
        "  tracks, the product copy edited in the admin UI, and the admin password.\n"
        "  To add Setting keys a new release introduced without touching the shop's values, use\n"
        "    make seed SEED_ARGS=--keep-settings\n"
        "  which still refuses here. To seed anyway and accept the loss, pass --over-real-data.",
        file=sys.stderr,
    )
    raise SystemExit(1)


async def _seed(
    url: str, *, keep_settings: bool, over_real_data: bool, only_shipping: bool = False
) -> None:
    """Seed ``url`` in its own engine (not the app's module-level engine bound to settings)."""
    seed_engine = create_async_engine(url)
    session_factory = async_sessionmaker(seed_engine, class_=AsyncSession, expire_on_commit=False)
    if only_shipping:
        # No real-data guard: replacing the delivery table touches no order, product, stock or
        # setting, and a placed order froze its shipping method and cost at checkout (§3).
        try:
            async with session_factory() as db:
                n_zones, n_rates = await _replace_shipping(db)
                await db.commit()
        finally:
            await seed_engine.dispose()
        print(
            f"Delivery cities replaced on database {_database_name(url)!r}: "
            f"{n_zones} zones, {n_rates} rates."
        )
        return
    try:
        async with session_factory() as db:
            await _assert_not_real_data(db, over_real_data=over_real_data)
            summary = await seed_all(db, keep_settings=keep_settings)
            await db.commit()
    finally:
        await seed_engine.dispose()

    log.info(
        "seed.complete",
        database=_database_name(url),
        categories=summary.categories,
        products=summary.products,
        variants=summary.variants,
        images=summary.images,
        price_tiers=summary.price_tiers,
        settings=summary.settings,
        shipping_zones=summary.shipping_zones,
        shipping_rates=summary.shipping_rates,
        coupons=summary.coupons,
        stoles=summary.stoles,
        vinyl_colors=summary.vinyl_colors,
        fonts=summary.fonts,
        clip_art=summary.clip_art,
        templates=summary.templates,
    )
    # Printed (not logged) so the reminder text never routes through the redacting logger.
    print(
        f"Seed complete on database {_database_name(url)!r}. Admin login: {summary.admin_email} "
        f"(password from SEED_ADMIN_PASSWORD, dev default 'changeme-admin')."
    )


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    configure_logging(settings.log_level)
    url = _resolve_target_url(args.database_url)
    _confirm_target(url, assume_yes=args.yes)
    asyncio.run(
        _seed(
            url,
            keep_settings=args.keep_settings,
            over_real_data=args.over_real_data,
            only_shipping=args.only_shipping,
        )
    )


if __name__ == "__main__":
    main()
