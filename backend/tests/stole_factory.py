"""Shared builders for stole styles in tests (SPEC §5.4, ``app.core.panels``).

A ``StoleBase`` no longer carries its own dimensions — its geometry is its :class:`StoleStyle`'s
panels — so every test that needs a stole needs a style first. These builders keep that one line
long, and keep the three real cuts of stole in one place so a test asserts against the shop's
actual geometry rather than a number someone typed into a fixture.
"""

from __future__ import annotations

from app.core.panels import LinePolicy, PanelRole, TextAlign, TextOrientation
from app.models.configurator import StoleColour, StolePanel, StoleStyle

# The shop's platens (mirrors scripts/seed.py).
SIDE_W_MM, SIDE_H_MM = 250, 1600
BACK_W_MM, BACK_H_MM = 450, 450
GAP_MM = 40

# Where the second panel of a standard stole starts, and the third of a three-place one — the
# numbers a bounds test has to place ink against.
SECOND_PANEL_LEFT_MM = SIDE_W_MM + GAP_MM
THIRD_PANEL_LEFT_MM = 2 * (SIDE_W_MM + GAP_MM)


def side_panel(role: PanelRole, position: int, width: int = SIDE_W_MM, height: int = SIDE_H_MM):
    """A tall strip: text along its length, one line, aligned to the start."""
    return StolePanel(
        position=position,
        role=role.value,
        print_area_width_mm=width,
        print_area_height_mm=height,
        orientation=TextOrientation.along_length.value,
        line_policy=LinePolicy.single_line_autofit.value,
        default_align=TextAlign.start.value,
    )


def back_panel(position: int = 2):
    """The yoke: wide, short, horizontal, centred, and wrapping on purpose."""
    return StolePanel(
        position=position,
        role=PanelRole.back.value,
        print_area_width_mm=BACK_W_MM,
        print_area_height_mm=BACK_H_MM,
        orientation=TextOrientation.horizontal.value,
        line_policy=LinePolicy.multi_line_wrap.value,
        default_align=TextAlign.center.value,
    )


def uniform_style(
    code: str = "STANDARD",
    *,
    panel_count: int = 2,
    width: int = SIDE_W_MM,
    height: int = SIDE_H_MM,
    gap_mm: int = GAP_MM,
) -> StoleStyle:
    """``panel_count`` identical side panels — the pre-style geometry, as a style."""
    roles = (
        [PanelRole.band]
        if panel_count == 1
        else [PanelRole.left, PanelRole.right, PanelRole.back][:panel_count]
    )
    return StoleStyle(
        code=code,
        name_ar=code,
        name_en=code,
        panel_gap_mm=gap_mm,
        cross_align="TOP",
        is_active=True,
        panels=[side_panel(role, position, width, height) for position, role in enumerate(roles)],
    )


def three_place_style(code: str = "THREE_PLACE") -> StoleStyle:
    """Two side panels plus the 450 x 450 back — the style per-panel geometry exists for."""
    return StoleStyle(
        code=code,
        name_ar=code,
        name_en=code,
        panel_gap_mm=GAP_MM,
        cross_align="TOP",
        is_active=True,
        panels=[
            side_panel(PanelRole.left, 0),
            side_panel(PanelRole.right, 1),
            back_panel(2),
        ],
    )


def american_style(code: str = "AMERICAN") -> StoleStyle:
    """A single band, the same platen as a side panel."""
    return uniform_style(code, panel_count=1)


def colour(
    name_en: str = "Test",
    *,
    hex_: str = "#111111",
    allowed_methods: list[str] | None = None,
    is_active: bool = True,
) -> StoleColour:
    """A fabric colour — the other dimension of the style x colour matrix (§5.1)."""
    return StoleColour(
        name_ar=name_en,
        name_en=name_en,
        hex=hex_,
        fabric_type="polyester",
        allowed_methods=(
            allowed_methods if allowed_methods is not None else ["sublimation", "vinyl"]
        ),
        is_active=is_active,
    )
