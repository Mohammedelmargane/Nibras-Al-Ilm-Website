"""Model metadata assertions (SPEC §2, §3, §12).

These are DB-free: they inspect ``Base.metadata`` and the mapped classes, so they run
without Postgres. The real ``upgrade head`` / ``downgrade base`` round-trip is a manual
verification step (see the T3 plan / BUILD_STATE). What we assert here are the invariants
that are cheap to regress: the Phase-1 table set, money columns as integers, UUID PKs on
customer-facing rows, bilingual column pairs, and the constrained product ``type``.
"""

from __future__ import annotations

import app.models  # noqa: F401  (register tables on Base.metadata)
import sqlalchemy as sa
from app.db.base import Base
from app.models import (
    Address,
    Cart,
    CartItem,
    Category,
    Coupon,
    Order,
    OrderEvent,
    OrderItem,
    Payment,
    PriceTier,
    Product,
    ProductImage,
    ProductVariant,
    ShippingRate,
    ShippingZone,
    User,
)
from app.models.catalogue import ProductType
from app.models.commerce import DiscountType, ShippingRateType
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
from app.models.design import Design
from app.models.order import OrderStatus, PaymentMethod, PaymentStatus
from app.models.personalization import EntrySource, PersonalizationEntry, PersonalizationSet
from app.models.production import ProductionFile, ProductionFileKind
from sqlalchemy.dialects import postgresql

PHASE_1_TABLES = {
    "category",
    "product",
    "product_variant",
    "product_image",
    "price_tier",
    "user",
    "address",
    "setting",
}

# Phase-2 T1 additive subset (SPEC §3 Cart/CartItem/Coupon/ShippingZone/ShippingRate).
PHASE_2_T1_TABLES = {
    "cart",
    "cart_item",
    "coupon",
    "shipping_zone",
    "shipping_rate",
}

# Phase-2 T2 additive subset (SPEC §3 Order/OrderItem/OrderEvent).
PHASE_2_T2_TABLES = {
    "order",
    "order_item",
    "order_event",
}

# Phase-2 T6 additive subset (SPEC §3 Q5 Payment sidecar).
PHASE_2_T6_TABLES = {
    "payment",
}

# Phase-2 T8 additive subset (Q8 per-year order-number counter).
PHASE_2_T8_TABLES = {
    "order_number_counter",
}

# Phase-3 T1 additive subset (SPEC §3 configurator inventory: StoleBase/VinylColor/DesignFont).
# ClipArt is the fourth member of that §3 group and was left to Phase 5 (below); no design table
# (T2) — that task is inventory only.
PHASE_3_T1_TABLES = {
    "stole_base",
    "vinyl_color",
    "design_font",
}

# A stole's geometry became a **style** — a named set of panels, each with its own dimensions and
# text behaviour (2026-08-28, SPEC §5.4 as amended). The platen columns left `stole_base` for
# `stole_panel`, because a three-place stole's 450 x 450 back is not its 250 x 1600 side.
STOLE_STYLE_TABLES = {
    "stole_style",
    "stole_panel",
    # Style and colour became two dimensions of one product (2026-08-28): `stole_base` is now the
    # style x colour matrix, one row per pair the shop sells, and the fabric facts live here.
    "stole_colour",
}

# Phase-3 T2 additive subset (SPEC §3 Design — the customer-facing configurator record).
PHASE_3_T2_TABLES = {
    "design",
}

# Phase-4 T2 additive subset (SPEC §3 ProductionFile — rendered manufacturing artefacts).
PHASE_4_T2_TABLES = {
    "production_file",
}

# Phase-5 T3 additive subset (SPEC §3 ClipArt — the last of the §3 configurator-inventory group).
PHASE_5_T3_TABLES = {
    "clip_art",
}

# Phase-5 T9 additive subset (SPEC §3 UploadedAsset — the §5.7 customer image upload). Phase 7's
# preflight and ClamAV work builds on this same row rather than a second table (phase-5 Q11).
PHASE_5_T9_TABLES = {
    "uploaded_asset",
}

# Phase-5 T11 additive subset. **Not in SPEC §3** — a deliberate deviation (phase-5 Q9), recorded in
# BUILD_STATE alongside `payment` and `order_number_counter`: §5.7 requires templates and §11 lists
# them in the configurator inventory, but §3 names no table for them, and flagging `Design` rows
# would put shop content in the customer-designs table.
PHASE_5_T11_TABLES = {
    "design_template",
}

# Phase-6 T2 additive subset. SPEC §3 names `PersonalizationSet` only through
# `CartItem.personalization_set_id`; §7 items 4/5 are what the two tables realise — one class order
# and its rows. Not a deviation: the column has pointed at this table since Phase 2.
PHASE_6_T2_TABLES = {
    "personalization_set",
    "personalization_entry",
}


# T37's audit table. §3 names no revision table, and could not: a placed order's design was
# immutable until T37 let staff correct the artwork after a proof rejection. The row keeps what the
# artwork said **before** each correction, which is the half `order_event` cannot carry and the half
# a dispute over pressed material actually asks about. Logged as a §3 deviation in BUILD_STATE.
T37_TABLES = {
    "order_item_design_revision",
}


def test_table_set_exact() -> None:
    # Exactly the Phase-1 subset plus the additive tables through T37 — no placeholders.
    assert set(Base.metadata.tables) == (
        PHASE_1_TABLES
        | PHASE_2_T1_TABLES
        | PHASE_2_T2_TABLES
        | PHASE_2_T6_TABLES
        | PHASE_2_T8_TABLES
        | PHASE_3_T1_TABLES
        | PHASE_3_T2_TABLES
        | PHASE_4_T2_TABLES
        | PHASE_5_T3_TABLES
        | PHASE_5_T9_TABLES
        | PHASE_5_T11_TABLES
        | PHASE_6_T2_TABLES
        | STOLE_STYLE_TABLES
        | T37_TABLES
    )


def test_money_columns_are_integers() -> None:
    # Money is integer minor units (dirham) — never Float/Numeric (SPEC §2).
    money_columns = [
        Product.__table__.c.base_price,
        ProductVariant.__table__.c.price_delta,
        PriceTier.__table__.c.unit_price,
        CartItem.__table__.c.unit_price,
        CartItem.__table__.c.line_total,
        Coupon.__table__.c.value,
        Coupon.__table__.c.min_order_total,
        ShippingZone.__table__.c.cod_surcharge,
        ShippingZone.__table__.c.cod_max_total,
        ShippingRate.__table__.c.price,
        ShippingRate.__table__.c.free_above_threshold,
        Order.__table__.c.subtotal,
        Order.__table__.c.shipping_total,
        Order.__table__.c.tax,
        Order.__table__.c.discount,
        Order.__table__.c.grand_total,
        OrderItem.__table__.c.unit_price,
        OrderItem.__table__.c.line_total,
        Payment.__table__.c.amount,
        Payment.__table__.c.surcharge,
        StoleBase.__table__.c.base_price,
        VinylColor.__table__.c.price_per_press,
    ]
    for column in money_columns:
        assert isinstance(column.type, sa.Integer), column
        assert not isinstance(column.type, (sa.Float, sa.Numeric)), column


def test_customer_facing_pks_are_uuid() -> None:
    # Cart/CartItem, Order/OrderItem, Design are customer-facing rows → UUID PKs (CONVENTIONS §3).
    for model in (User, Address, Cart, CartItem, Order, OrderItem, Design):
        pk = model.__table__.c.id
        assert isinstance(pk.type, sa.Uuid), model
        assert pk.primary_key


def test_catalogue_pks_are_integer() -> None:
    for model in (Category, Product, ProductVariant, ProductImage, PriceTier):
        assert isinstance(model.__table__.c.id.type, sa.Integer), model


def test_commerce_rule_table_pks_are_integer() -> None:
    # Admin-configured rule/lookup tables → integer PKs, like the catalogue tables.
    for model in (Coupon, ShippingZone, ShippingRate):
        assert isinstance(model.__table__.c.id.type, sa.Integer), model


def test_order_event_pk_is_integer() -> None:
    # Append-only audit log, always reached via its parent order → integer PK.
    assert isinstance(OrderEvent.__table__.c.id.type, sa.Integer)


def test_order_item_snapshot_columns_are_jsonb() -> None:
    # Orders freeze snapshots and never dereference live catalogue (SPEC §3).
    for column in (
        OrderItem.__table__.c.product_snapshot,
        OrderItem.__table__.c.design_json,
        OrderItem.__table__.c.price_breakdown,
    ):
        assert isinstance(column.type, postgresql.JSONB), column
    assert Order.__table__.c.shipping_address.type.__class__ is postgresql.JSONB


def test_order_number_is_unique() -> None:
    assert Order.__table__.c.order_number.unique


def test_payment_is_one_per_order_with_uuid_pk() -> None:
    # Metadata sidecar (Q5): UUID PK (customer-facing money row) and a unique order_id so an
    # order has at most one payment record.
    assert isinstance(Payment.__table__.c.id.type, sa.Uuid)
    assert Payment.__table__.c.id.primary_key
    assert Payment.__table__.c.order_id.unique


def test_order_item_quantity_constraint_present() -> None:
    constraint_names = {
        c.name for c in OrderItem.__table__.constraints if isinstance(c, sa.CheckConstraint)
    }
    assert "ck_order_item_quantity_positive" in constraint_names


def test_order_status_and_payment_enums_are_constrained_non_native() -> None:
    columns = (
        (Order.__table__.c.status, {s.value for s in OrderStatus}),
        (Order.__table__.c.payment_method, {m.value for m in PaymentMethod}),
        (Order.__table__.c.payment_status, {s.value for s in PaymentStatus}),
        (OrderEvent.__table__.c.to_status, {s.value for s in OrderStatus}),
        (OrderEvent.__table__.c.from_status, {s.value for s in OrderStatus}),
    )
    for column, values in columns:
        assert isinstance(column.type, sa.Enum), column
        assert column.type.native_enum is False, column
        assert column.type.create_constraint is True, column
        assert set(column.type.enums) == values, column


def test_order_status_covers_full_section8_machine() -> None:
    # The whole §8 lifecycle stays in the enum (Q3); standard orders just skip some states.
    assert {s.value for s in OrderStatus} == {
        "draft",
        "awaiting_payment",
        "payment_confirmed",
        "proof_sent",
        "proof_approved",
        "in_production",
        "quality_check",
        "ready_for_pickup",
        "shipped",
        "completed",
        "cancelled",
        "refunded",
    }


def test_cart_item_variant_xor_design_constraint_present() -> None:
    # The variant/design XOR and positive-quantity guards exist at the DB level (SPEC §3).
    constraint_names = {
        c.name for c in CartItem.__table__.constraints if isinstance(c, sa.CheckConstraint)
    }
    assert "ck_cart_item_variant_xor_design" in constraint_names
    assert "ck_cart_item_quantity_positive" in constraint_names


def test_cart_owner_constraint_present() -> None:
    # A cart must belong to a user or a guest session (§13, Q12).
    constraint_names = {
        c.name for c in Cart.__table__.constraints if isinstance(c, sa.CheckConstraint)
    }
    assert "ck_cart_owner_present" in constraint_names


def test_discount_and_rate_types_are_constrained_non_native_enums() -> None:
    discount_col = Coupon.__table__.c.discount_type
    rate_col = ShippingRate.__table__.c.rate_type
    for column, values in (
        (discount_col, {t.value for t in DiscountType}),
        (rate_col, {t.value for t in ShippingRateType}),
    ):
        assert isinstance(column.type, sa.Enum), column
        assert column.type.native_enum is False, column
        assert column.type.create_constraint is True, column
        assert set(column.type.enums) == values, column


def test_shipping_bilingual_column_pairs_present() -> None:
    # Zone + rate names are user-facing → bilingual at the DB level (SPEC §12).
    assert {"name_ar", "name_en"} <= set(ShippingZone.__table__.c.keys())
    assert {"name_ar", "name_en"} <= set(ShippingRate.__table__.c.keys())


def test_bilingual_column_pairs_present() -> None:
    # Bilingual at the DB level (SPEC §12).
    assert {"name_ar", "name_en"} <= set(Category.__table__.c.keys())
    assert {"name_ar", "name_en", "description_ar", "description_en"} <= set(
        Product.__table__.c.keys()
    )
    assert {"alt_ar", "alt_en"} <= set(ProductImage.__table__.c.keys())


def test_product_type_is_constrained_non_native_enum() -> None:
    type_column = Product.__table__.c.type
    assert isinstance(type_column.type, sa.Enum)
    # VARCHAR + CHECK, not a native PG type (keeps downgrade clean).
    assert type_column.type.native_enum is False
    assert type_column.type.create_constraint is True
    assert set(type_column.type.enums) == {t.value for t in ProductType}


def test_configurator_inventory_pks_are_integer() -> None:
    # Admin-configured inventory/lookup tables → integer PKs, like the catalogue tables (§3).
    for model in (StoleBase, VinylColor, DesignFont, ClipArt):
        assert isinstance(model.__table__.c.id.type, sa.Integer), model


def test_vinyl_finish_is_constrained_non_native_enum() -> None:
    finish_col = VinylColor.__table__.c.finish
    assert isinstance(finish_col.type, sa.Enum)
    assert finish_col.type.native_enum is False
    assert finish_col.type.create_constraint is True
    assert set(finish_col.type.enums) == {f.value for f in VinylFinish}


def test_configurator_bilingual_column_pairs_present() -> None:
    # Fabric-colour, style and vinyl-colour names are user-facing → bilingual at the DB level
    # (§12). A `stole_base` row carries no name of its own: it is a (colour, style) pair, and both
    # halves name themselves.
    assert {"name_ar", "name_en"} <= set(StoleColour.__table__.c.keys())
    assert {"name_ar", "name_en"} <= set(StoleStyle.__table__.c.keys())
    assert {"name_ar", "name_en"} <= set(VinylColor.__table__.c.keys())
    assert {"name_ar", "name_en"} <= set(ClipArt.__table__.c.keys())
    # A font family name is an identifier, not translated content → no bilingual pair.
    assert not ({"name_ar", "name_en"} & set(DesignFont.__table__.c.keys()))


def test_design_font_has_hash_and_arabic_flag() -> None:
    # The §5.8-item-6 / ADR-001 binary hash + the supports_arabic filter (§5.7).
    columns = set(DesignFont.__table__.c.keys())
    assert {"file_sha256", "supports_arabic", "family_name", "file_path"} <= columns
    assert DesignFont.__table__.c.family_name.unique


def test_stole_print_area_columns_are_integer_mm() -> None:
    # Physical platen limits are integer millimetres (§5.4) and live on the **panel** now: a style
    # whose panels differ in size (the 450 x 450 back against a 250 x 1600 side) cannot be one
    # width and one height on the stole row.
    for column in (
        StolePanel.__table__.c.print_area_width_mm,
        StolePanel.__table__.c.print_area_height_mm,
    ):
        assert isinstance(column.type, sa.Integer), column
    # A stole names both dimensions; the geometry hangs off the style and the fabric facts off the
    # colour, so the row itself is just the pair and its price.
    assert {"stole_style_id", "stole_colour_id"} <= set(StoleBase.__table__.c.keys())
    assert "allowed_methods" in StoleColour.__table__.c.keys()
    assert isinstance(StoleColour.__table__.c.allowed_methods.type, postgresql.JSONB)


def test_clip_art_stores_geometry_in_integer_mm() -> None:
    # A mark's own extent is integer millimetres (§5.4), like the platen limits above — the schema
    # stays float-free — and `svg_path` is TEXT because it holds the normalised path `d` string
    # itself (§3's column name, read as geometry rather than a file path: phase-5 T3), which is
    # why the design tier can resolve a mark with a column read instead of a storage fetch.
    for column in (
        ClipArt.__table__.c.view_width_mm,
        ClipArt.__table__.c.view_height_mm,
    ):
        assert isinstance(column.type, sa.Integer), column
    assert isinstance(ClipArt.__table__.c.svg_path.type, sa.Text)
    # The artwork's identity, the role DesignFont.file_sha256 plays for a font binary.
    assert isinstance(ClipArt.__table__.c.content_sha256.type, sa.String)
    # The T5 picker filters on category, so it is indexed.
    assert ClipArt.__table__.c.category.index


def test_cart_item_design_id_has_foreign_key() -> None:
    # Phase-3 T2 wires the FK the Phase-2 bare column left dormant (SPEC §3).
    fks = CartItem.__table__.c.design_id.foreign_keys
    assert fks, "cart_item.design_id must now carry a foreign key"
    assert any(fk.column.table.name == "design" for fk in fks)


def test_cart_item_personalization_set_id_has_foreign_key() -> None:
    # Phase-6 T2 wires the second dormant Phase-2 column (SPEC §3, §7 item 5). CASCADE: a
    # personalised line's identity is its set — its quantity is the row count (Q5) — so a line
    # whose set is gone is unfulfillable and goes with it, like design_id above.
    column = CartItem.__table__.c.personalization_set_id
    fks = list(column.foreign_keys)
    assert fks, "cart_item.personalization_set_id must now carry a foreign key"
    assert any(fk.column.table.name == "personalization_set" for fk in fks)
    assert all(fk.ondelete == "CASCADE" for fk in fks)
    assert column.nullable, "an ordinary line carries no set"
    assert column.index


def test_cart_item_xor_is_between_variant_and_design_only() -> None:
    # A personalised line carries the **master** design *and* the set, so the §3 XOR is untouched
    # by Phase 6 — it names only the two columns it always named.
    check = next(
        c
        for c in CartItem.__table__.constraints
        if getattr(c, "name", None) == "ck_cart_item_variant_xor_design"
    )
    assert "personalization_set_id" not in str(check.sqltext)


def test_design_method_is_constrained_non_native_enum() -> None:
    # Structural print method (Q10): VARCHAR + CHECK, not a native PG type (clean downgrade).
    method_col = Design.__table__.c.method
    assert isinstance(method_col.type, sa.Enum)
    assert method_col.type.native_enum is False
    assert method_col.type.create_constraint is True
    assert set(method_col.type.enums) == {m.value for m in PrintMethod}


def test_design_ownership_and_share_token() -> None:
    # A design references its stole (RESTRICT FK); the share/resume credential is unique (§3, Q6).
    stole_fks = Design.__table__.c.stole_base_id.foreign_keys
    assert any(fk.column.table.name == "stole_base" for fk in stole_fks)
    assert Design.__table__.c.share_token.unique
    # Guest ownership mirrors the guest cart — a session_id column, no bilingual/content fields.
    assert "session_id" in Design.__table__.c.keys()


def test_personalization_pks_are_uuid() -> None:
    # A set and its rows are customer-facing (the class link is a public capability) → UUID PKs,
    # like Design/Cart/Order (CONVENTIONS §3).
    for model in (PersonalizationSet, PersonalizationEntry):
        assert isinstance(model.__table__.c.id.type, postgresql.UUID), model
        assert model.__table__.c.id.primary_key, model


def test_personalization_set_ownership_and_own_share_token() -> None:
    # The master edge is RESTRICT: a set is meaningless without the design it derives from, and
    # the master outlives it (the same edge design.stole_base_id has).
    master_fks = list(PersonalizationSet.__table__.c.master_design_id.foreign_keys)
    assert any(fk.column.table.name == "design" for fk in master_fks)
    assert all(fk.ondelete == "RESTRICT" for fk in master_fks)
    assert not PersonalizationSet.__table__.c.master_design_id.nullable

    # The guest-owner pair Design and Cart already use. SET NULL on the account, so deleting a
    # user does not erase their set — which is also why there is no owner-present CHECK here.
    user_fks = list(PersonalizationSet.__table__.c.user_id.foreign_keys)
    assert all(fk.ondelete == "SET NULL" for fk in user_fks)
    assert "session_id" in PersonalizationSet.__table__.c.keys()
    assert not any(
        getattr(c, "name", "") == "ck_personalization_set_owner_present"
        for c in PersonalizationSet.__table__.constraints
    )

    # The class link is the set's own credential, never the master's (phase-6 Q11): a design token
    # opens the editor, this one opens a name form.
    assert PersonalizationSet.__table__.c.share_token.unique
    assert not PersonalizationSet.__table__.c.share_token.nullable
    assert PersonalizationSet.__table__.c.share_token is not Design.__table__.c.share_token
    # The gate T9's public form checks; open from creation.
    assert not PersonalizationSet.__table__.c.entries_open.nullable


def test_personalization_set_has_no_quantity_column() -> None:
    # Rule 2 / phase-6 Q5: a personalised line's quantity IS its row count, derived server-side.
    # A stored copy could disagree with the table, and there is no correct reading of that state.
    assert "quantity" not in PersonalizationSet.__table__.c.keys()


def test_personalization_entry_row_identity_and_values() -> None:
    # One row per graduate, its place in the table unique — §7 item 6's zero-padded production
    # folder index is derived from it (Q14), so two rows must never claim the same place.
    assert any(
        getattr(c, "name", None) == "uq_personalization_entry_set_row"
        and [col.name for col in c.columns] == ["set_id", "row_index"]
        for c in PersonalizationEntry.__table__.constraints
    )
    # Field key -> the graduate's value. JSONB, like OrderItem's snapshot columns. Named
    # `field_values` because SQLAlchemy's ColumnCollection already has a `.values()` method, so a
    # column called `values` cannot be reached as `table.c.values` at all.
    assert isinstance(PersonalizationEntry.__table__.c.field_values.type, postgresql.JSONB)
    assert not PersonalizationEntry.__table__.c.field_values.nullable
    assert "values" not in PersonalizationEntry.__table__.c.keys()

    set_fks = list(PersonalizationEntry.__table__.c.set_id.foreign_keys)
    assert any(fk.column.table.name == "personalization_set" for fk in set_fks)
    assert all(fk.ondelete == "CASCADE" for fk in set_fks)

    # The derived design is materialised at checkout (Q6) — null until then, and SET NULL rather
    # than CASCADE so losing it never deletes the graduate's row out of the roster.
    design_fks = list(PersonalizationEntry.__table__.c.design_id.foreign_keys)
    assert any(fk.column.table.name == "design" for fk in design_fks)
    assert all(fk.ondelete == "SET NULL" for fk in design_fks)
    assert PersonalizationEntry.__table__.c.design_id.nullable


def test_entry_source_is_constrained_non_native_enum_by_value() -> None:
    # Structural non-native enum (VARCHAR + CHECK), like design.method / production_file.kind.
    source_col = PersonalizationEntry.__table__.c.source
    assert isinstance(source_col.type, sa.Enum)
    assert source_col.type.native_enum is False
    assert source_col.type.create_constraint is True
    # The CHECK carries the enum **values**, not the member names — `import` is a Python keyword,
    # so the member is `import_`, and without values_callable SQLAlchemy would persist that name.
    assert set(source_col.type.enums) == {"import", "inline", "self_service"}
    assert set(source_col.type.enums) == {m.value for m in EntrySource}
    assert EntrySource.import_.value == "import"


def test_production_file_pk_is_integer() -> None:
    # Internal, staff-facing artefact row always reached via its parent order_item → integer PK,
    # like OrderEvent (§3).
    assert isinstance(ProductionFile.__table__.c.id.type, sa.Integer)
    assert ProductionFile.__table__.c.id.primary_key


def test_production_file_references_order_item() -> None:
    # Files hang off the frozen snapshot (Rule 3), never a live design; file_url is a stored URL.
    fks = ProductionFile.__table__.c.order_item_id.foreign_keys
    assert any(fk.column.table.name == "order_item" for fk in fks)
    assert "file_url" in ProductionFile.__table__.c.keys()


def test_production_file_kind_is_constrained_non_native_enum() -> None:
    # Structural artefact kind (VARCHAR + CHECK, clean downgrade) covering all six families.
    kind_col = ProductionFile.__table__.c.kind
    assert isinstance(kind_col.type, sa.Enum)
    assert kind_col.type.native_enum is False
    assert kind_col.type.create_constraint is True
    assert set(kind_col.type.enums) == {k.value for k in ProductionFileKind}
    assert set(kind_col.type.enums) == {
        "sublimation_transfer",
        "vinyl_cut",
        "weeding_guide",
        "proof",
        "job_sheet",
        "master_index",
    }


def test_production_file_color_hex_nullable_and_generated_at() -> None:
    # color_hex only set on per-colour vinyl cut files; generated_at is the §3 timestamp.
    assert ProductionFile.__table__.c.color_hex.nullable
    assert "generated_at" in ProductionFile.__table__.c.keys()


def test_production_file_unit_columns_are_nullable() -> None:
    # §7 item 6: set on a per-graduate artefact, null on the order-level documents (phase-6 Q15).
    assert ProductionFile.__table__.c.unit_index.nullable
    assert ProductionFile.__table__.c.unit_label.nullable


def test_order_proof_fields_present_and_token_unique() -> None:
    # The §8 proof-approval gate (Q3): a unique tokenised no-login credential + the two timestamps.
    assert Order.__table__.c.proof_token.unique
    assert {"proof_token", "proof_sent_at", "proof_approved_at"} <= set(Order.__table__.c.keys())
    # T11 adds the reminder stamp: §8 asks for *a* 24h reminder, so the sweep must know it already
    # chased this proof rather than re-sending on every scheduler tick.
    assert "proof_reminder_sent_at" in Order.__table__.c.keys()
    assert Order.__table__.c.proof_reminder_sent_at.nullable
