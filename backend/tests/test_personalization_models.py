"""Relational behaviour of the §7 class roster (Phase-6 T2, SPEC §3/§7).

The metadata assertions live in ``test_models.py`` and are DB-free; these run against the real
``nibras_test`` database (rolled back per test), because what T2 has to be right about is what
Postgres does at the edges: a set cannot exist without its master, deleting a set takes its rows and
nothing else, and a cart line may carry a master **and** a set without breaking the §3 XOR.

No API, no service — those are T5's. This file is the schema's own acceptance.
"""

from __future__ import annotations

import uuid

import pytest
from app.models.cart import Cart, CartItem
from app.models.configurator import PrintMethod, StoleBase
from app.models.design import Design
from app.models.personalization import EntrySource, PersonalizationEntry, PersonalizationSet
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.stole_factory import colour, uniform_style

pytestmark = pytest.mark.db

_SESSION_ID = "sess-personalization-t2"


async def _stole(db: AsyncSession) -> int:
    style = uniform_style()
    fabric = colour("Navy")
    db.add_all([style, fabric])
    await db.flush()
    stole = StoleBase(
        colour=fabric,
        stole_style_id=style.id,
        base_price=120_000,
        stock_qty=10,
        is_active=True,
    )
    db.add(stole)
    await db.flush()
    return stole.id


async def _design(db: AsyncSession, stole_base_id: int, token: str) -> Design:
    """A design row. The master and each derived unit are the same shape (§7 item 4)."""
    design = Design(
        session_id=_SESSION_ID,
        stole_base_id=stole_base_id,
        method=PrintMethod.sublimation,
        canvas_json={"objects": []},
        share_token=token,
    )
    db.add(design)
    await db.flush()
    return design


async def _set(db: AsyncSession, master: Design, token: str = "class-token") -> PersonalizationSet:
    personalization_set = PersonalizationSet(
        master_design_id=master.id,
        session_id=_SESSION_ID,
        share_token=token,
    )
    db.add(personalization_set)
    await db.flush()
    return personalization_set


def _entry(
    set_id: uuid.UUID,
    row_index: int,
    name: str,
    *,
    source: EntrySource = EntrySource.inline,
    design_id: uuid.UUID | None = None,
) -> PersonalizationEntry:
    return PersonalizationEntry(
        set_id=set_id,
        row_index=row_index,
        field_values={"name": name},
        source=source,
        design_id=design_id,
    )


async def test_set_requires_an_existing_master_design(db_session: AsyncSession) -> None:
    """A set is meaningless without the design it derives from — the FK says so (§7 item 1).

    T5 turns this into a 404; here it is the database refusing outright, which is what makes the
    404 the only reachable outcome rather than the polite one.
    """
    db_session.add(
        PersonalizationSet(
            master_design_id=uuid.uuid4(),  # no such design
            session_id=_SESSION_ID,
            share_token="orphan-token",
        )
    )
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_master_design_cannot_be_deleted_while_a_set_derives_from_it(
    db_session: AsyncSession,
) -> None:
    """RESTRICT, like ``design.stole_base_id``: the master outlives the set, never the reverse."""
    stole_base_id = await _stole(db_session)
    master = await _design(db_session, stole_base_id, "master-restrict")
    await _set(db_session, master, token="restrict-token")

    with pytest.raises(IntegrityError):
        await db_session.execute(text("DELETE FROM design WHERE id = :id"), {"id": master.id})


async def test_deleting_a_set_removes_its_rows_and_leaves_the_designs_alone(
    db_session: AsyncSession,
) -> None:
    """CASCADE on the rows; the master and any derived design are untouched (§7 items 4/5)."""
    stole_base_id = await _stole(db_session)
    master = await _design(db_session, stole_base_id, "master-cascade")
    derived = await _design(db_session, stole_base_id, "derived-cascade")
    personalization_set = await _set(db_session, master, token="cascade-token")
    db_session.add_all(
        [
            _entry(personalization_set.id, 0, "سارة المبروك", design_id=derived.id),
            _entry(personalization_set.id, 1, "أحمد علي"),
        ]
    )
    await db_session.flush()

    await db_session.execute(
        text("DELETE FROM personalization_set WHERE id = :id"), {"id": personalization_set.id}
    )
    await db_session.flush()
    db_session.expunge_all()

    remaining = await db_session.scalars(select(PersonalizationEntry))
    assert list(remaining) == []
    # Both designs survive: one is still the customer's editable master, the other a frozen unit.
    surviving = await db_session.scalars(select(Design.id))
    assert {master.id, derived.id} <= set(surviving)


async def test_deleting_a_derived_design_keeps_the_row_and_nulls_the_link(
    db_session: AsyncSession,
) -> None:
    """SET NULL (phase-6 Q6): the graduate's name must never vanish with the design derived from it.

    ``design_id`` is null until checkout materialises the unit; losing that unit puts the row back
    where it started rather than deleting someone out of the class.
    """
    stole_base_id = await _stole(db_session)
    master = await _design(db_session, stole_base_id, "master-setnull")
    derived = await _design(db_session, stole_base_id, "derived-setnull")
    personalization_set = await _set(db_session, master, token="setnull-token")
    entry = _entry(personalization_set.id, 0, "سارة المبروك", design_id=derived.id)
    db_session.add(entry)
    await db_session.flush()

    await db_session.execute(text("DELETE FROM design WHERE id = :id"), {"id": derived.id})
    await db_session.flush()
    await db_session.refresh(entry)

    assert entry.design_id is None
    assert entry.field_values == {"name": "سارة المبروك"}


async def test_row_index_is_unique_within_a_set_but_not_across_sets(
    db_session: AsyncSession,
) -> None:
    """Row 1 is row 1 of *this* class — §7 item 6's folder index is derived from it (Q14)."""
    stole_base_id = await _stole(db_session)
    master = await _design(db_session, stole_base_id, "master-rowindex")
    first = await _set(db_session, master, token="rowindex-a")
    second = await _set(db_session, master, token="rowindex-b")

    db_session.add_all([_entry(first.id, 0, "أول"), _entry(second.id, 0, "ثانٍ")])
    await db_session.flush()  # same index, different sets — fine

    db_session.add(_entry(first.id, 0, "مكرر"))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_share_token_is_unique_across_sets(db_session: AsyncSession) -> None:
    """The class link is a capability (Q11); two sets sharing one would open the wrong roster."""
    stole_base_id = await _stole(db_session)
    master = await _design(db_session, stole_base_id, "master-token")
    await _set(db_session, master, token="duplicate-class-token")
    with pytest.raises(IntegrityError):
        await _set(db_session, master, token="duplicate-class-token")


async def test_entry_source_round_trips_the_import_value_not_the_member_name(
    db_session: AsyncSession,
) -> None:
    """``import`` is a Python keyword, so the member is ``import_`` — the column stores the word.

    Without ``values_callable`` SQLAlchemy would persist the member *name*, which the CHECK
    constraint would then reject; this asserts the stored string, read back as raw SQL.
    """
    stole_base_id = await _stole(db_session)
    master = await _design(db_session, stole_base_id, "master-source")
    personalization_set = await _set(db_session, master, token="source-token")
    db_session.add(_entry(personalization_set.id, 0, "سارة", source=EntrySource.import_))
    await db_session.flush()

    stored = await db_session.scalar(
        text("SELECT source FROM personalization_entry WHERE set_id = :id"),
        {"id": personalization_set.id},
    )
    assert stored == "import"


async def test_entries_open_defaults_to_true(db_session: AsyncSession) -> None:
    """The class link works from creation; the representative closes entries when the roster is
    complete (decided 2026-08-30). Asserted through the server default, not the Python one."""
    stole_base_id = await _stole(db_session)
    master = await _design(db_session, stole_base_id, "master-open")
    personalization_set = await _set(db_session, master, token="open-token")
    stored = await db_session.scalar(
        text("SELECT entries_open FROM personalization_set WHERE id = :id"),
        {"id": personalization_set.id},
    )
    assert stored is True


async def test_cart_line_carries_master_and_set_without_breaking_the_xor(
    db_session: AsyncSession,
) -> None:
    """§7 item 5's line: ``design_id`` = the master, ``personalization_set_id`` = the roster.

    ``ck_cart_item_variant_xor_design`` is between *variant* and *design*, so a personalised line
    satisfies it exactly as a plain design line does — the constraint needed no change in Phase 6.
    """
    stole_base_id = await _stole(db_session)
    master = await _design(db_session, stole_base_id, "master-cart")
    personalization_set = await _set(db_session, master, token="cart-token")
    cart = Cart(session_id=_SESSION_ID)
    db_session.add(cart)
    await db_session.flush()

    item = CartItem(
        cart_id=cart.id,
        design_id=master.id,
        personalization_set_id=personalization_set.id,
        quantity=1,
    )
    db_session.add(item)
    await db_session.flush()
    assert item.id is not None


async def test_deleting_a_set_removes_the_cart_line_that_sold_it(
    db_session: AsyncSession,
) -> None:
    """CASCADE (decided 2026-08-30): a personalised line's quantity IS its row count (Q5), so a
    line whose roster is gone is unfulfillable — it goes with it rather than silently becoming a
    one-stole line of the master (Rule 2)."""
    stole_base_id = await _stole(db_session)
    master = await _design(db_session, stole_base_id, "master-cartcascade")
    personalization_set = await _set(db_session, master, token="cartcascade-token")
    cart = Cart(session_id=_SESSION_ID)
    db_session.add(cart)
    await db_session.flush()
    db_session.add(
        CartItem(
            cart_id=cart.id,
            design_id=master.id,
            personalization_set_id=personalization_set.id,
            quantity=1,
        )
    )
    await db_session.flush()

    await db_session.execute(
        text("DELETE FROM personalization_set WHERE id = :id"), {"id": personalization_set.id}
    )
    await db_session.flush()
    db_session.expunge_all()

    lines = await db_session.scalars(select(CartItem).where(CartItem.cart_id == cart.id))
    assert list(lines) == []
