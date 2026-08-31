"""Shared builders for a §7 class roster in tests (Phase-6 T5/T7).

A personalised cart line needs more setup than any other line in the project: a stole *style* with a
panel the name will sit on, a real ``DesignFont`` (the fit verdicts shape the name with harfbuzz, so
an invented font is not enough), the personalisation ``Setting`` rows, a master design carrying a
marked field, and a roster of names measured against that panel. Keeping it here means the cart and
checkout suites assert against the same geometry ``tests/test_personalization_api.py`` does, rather
than against numbers someone typed into two fixtures — the same job ``tests/stole_factory.py`` does
for stoles.

The stole is the three-place cut and the field sits on the **back yoke**: 450 x 450 mm of platen at
40 mm type, where a graduate's given name fits and their full patronymic does not.
"""

from __future__ import annotations

from app.models.configurator import DesignFont
from app.models.setting import Setting
from httpx import AsyncClient

# The seeded Cairo binary's sha256 (assets/fonts/cairo.woff2). The validator and the verdicts both
# resolve and hash-verify the real font, so every fit number below is the shop's own metric.
CAIRO_SHA256 = "2c034de537bd2a24d1c78706680a9f879a50de61c5ec37fb95d3f7bc31b670a5"

# The back yoke of the three-place style: x 580…1030, y 0…450 (two 250 mm sides + two 40 mm gaps).
YOKE_LEFT = 600.0

# Names that fit the yoke at 40 mm, and names that do not. Measured, not guessed — the boundary sits
# a little above twenty characters for this face at this size.
FITS = ("سارة", "أحمد الفيتوري", "سارة المبروك", "فاطمة الزهراء بن عيسى")
OVERFLOWS = (
    "عبد الرحمن بن محمد الشريف",
    "عبد الرحمن بن محمد بن عبد الله الطرابلسي",
    "فاطمة الزهراء بنت عبد السلام المبروك الطرابلسية",
)


def cairo_font() -> DesignFont:
    """The one font a personalised design is set in — the real seeded binary, hash and all."""
    return DesignFont(
        family_name="Cairo",
        supports_arabic=True,
        file_path="fonts/cairo.woff2",
        file_sha256=CAIRO_SHA256,
    )


def personalization_settings(*, min_text_height_mm: str = "0") -> list[Setting]:
    """The Rule-4 rows the roster reads.

    ``configurator.min_text_height_mm`` defaults to ``"0"`` — *the hard tier is off* — which makes
    every overflow phase-6 Q9's **first** tier: a shrink warning the representative may accept, so
    the order still stands. Raise it to turn the long names into row errors that block checkout.
    """
    return [
        Setting(key="personalization.max_fields", value="5"),
        Setting(key="personalization.max_rows", value="200"),
        Setting(key="personalization.max_cell_length", value="200"),
        Setting(key="configurator.min_text_height_mm", value=min_text_height_mm),
    ]


def name_field(**over: object) -> dict:
    """A ``name`` field on the back yoke: horizontal, 40 mm, right-aligned Arabic."""
    obj: dict = {
        "type": "textbox",
        "text": "اسم الخريج",
        "fontFamily": "Cairo",
        "fontSize": 40,
        "fill": "#ffffff",
        "left": YOKE_LEFT,
        "top": 200,
        "angle": 0,
        "direction": "rtl",
        "textAlign": "right",
        "width": 200,
        "personalizationField": "name",
    }
    obj.update(over)
    return obj


def canvas(*objects: dict) -> dict:
    return {"version": "6.9.1", "objects": list(objects or (name_field(),))}


def rows(*names: str) -> list[dict]:
    return [{"values": {"name": name}} for name in names]


def sixty_names() -> list[str]:
    """Fifty-seven names that fit the yoke and three that do not — the §15 acceptance's table."""
    fitting = [FITS[index % len(FITS)] for index in range(57)]
    return fitting + list(OVERFLOWS)


async def create_master(
    client: AsyncClient,
    headers: dict[str, str],
    stole_base_id: int,
    *,
    canvas_json: dict | None = None,
    method: str = "sublimation",
) -> dict:
    """The master design, through the real save route so Rule 3 runs on the way in."""
    resp = await client.post(
        "/designs",
        json={
            "stole_base_id": stole_base_id,
            "method": method,
            "canvas_json": canvas_json if canvas_json is not None else canvas(),
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def create_set(client: AsyncClient, headers: dict[str, str], master_design_id: str) -> dict:
    resp = await client.post(
        "/personalization-sets", json={"master_design_id": master_design_id}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def put_rows(
    client: AsyncClient, headers: dict[str, str], set_id: str, names: list[str]
) -> dict:
    resp = await client.put(
        f"/personalization-sets/{set_id}/rows",
        json={"source": "inline", "rows": rows(*names)},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def roster(
    client: AsyncClient,
    headers: dict[str, str],
    stole_base_id: int,
    names: list[str],
    *,
    canvas_json: dict | None = None,
) -> dict:
    """A master with a ``name`` field plus a filled table — the whole §7 setup in one call."""
    master = await create_master(client, headers, stole_base_id, canvas_json=canvas_json)
    created = await create_set(client, headers, master["id"])
    table = await put_rows(client, headers, created["id"], names)
    return {"master": master, "set": created, "table": table}
