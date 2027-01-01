"""The screens around the builder menu, read from one frame. Pure: no input, no state.

- the resource counters of the HUD in both layouts (the menu moves them 396 px left), and
  the builders "F/T" (the village's strip, the menu's builders tab);
- the builder face that opens the menu;
- the red X of the open menu;
- the "Upgrade Locked" popup of the town hall and its X;
- the placement of a new building: the red X and the green check over it.

Each locator answers with the centre of the button it found, or None. A match needs the
correlation and a small pixel difference (a dimmed or covered copy fails).
"""

from dataclasses import dataclass, replace

import numpy as np

from cocbot import scaled
from cocbot.builder_count import read_builder_strip, read_builders_tab
from cocbot.geometry import Frame, Point, Region
from cocbot.state import Screen
from cocbot.upgrade_menu_points import (
    FACE_AREA,
    FACE_BOX,
    FACE_TEMPLATE,
    GOBLIN_TEMPLATE,
    LOCATE_MAX_DIFF,
    LOCATE_MIN_SCORE,
    MENU_COUNTER_DX,
    MENU_X_AREA,
    MENU_X_TEMPLATE,
    NOTICE_NO_AREA,
    NOTICE_NO_TEMPLATE,
    PLACE_AREA,
    PLACE_CANCEL_TEMPLATE,
    PLACE_CONFIRM_TEMPLATE,
    PLACE_GREEN_MIN_SHARE,
    PLACE_PAIR_DX,
    PLACE_PAIR_TOLERANCE,
    TH_BLOCKED_TITLE_AREA,
    TH_BLOCKED_TITLE_TEMPLATE,
    TH_BLOCKED_X_AREA,
    TH_BLOCKED_X_TEMPLATE,
    WIDE_FACE_MIN_SCORE,
)
from cocbot.upgrade_vision import template
from cocbot.village import CounterLayout, read_resources
from cocbot.vision import difference, match_in_region


@dataclass(frozen=True)
class Located:
    """A template found in a frame: its box and the box's centre."""

    box: Region

    @property
    def centre(self) -> Point:
        return Point(self.box.x + self.box.w // 2, self.box.y + self.box.h // 2)


@dataclass(frozen=True)
class Placement:
    """The two buttons of a building being placed. ``confirm`` is None when the check is
    not the lit green one (an invalid spot shows it grey or red) or not beside the X."""

    cancel: Point
    confirm: Point | None


def locate(
    frame: Frame,
    name: str,
    area: Region,
    min_score: float | None = None,
    max_diff: float | None = None,
) -> Located | None:
    """The best match of template ``name`` inside ``area``, or None below either limit
    (default: LOCATE_MIN_SCORE and LOCATE_MAX_DIFF)."""
    min_score = LOCATE_MIN_SCORE if min_score is None else min_score
    max_diff = LOCATE_MAX_DIFF if max_diff is None else max_diff
    tpl = template(name)
    match = match_in_region(frame, tpl, area)
    if match.score < min_score:
        return None
    height, width = tpl.image.shape[:2]
    loc = match.location
    if difference(frame, tpl, match) > max_diff:
        return None
    return Located(Region(loc.x, loc.y, width, height))


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


# -- the HUD -----------------------------------------------------------------------------


def menu_counter_layout(layout: CounterLayout) -> CounterLayout:
    """The village counter layout moved to where the open menu shows the counters."""

    def moved(region: Region) -> Region:
        return Region(region.x + MENU_COUNTER_DX, region.y, region.w, region.h)

    specs = tuple(
        replace(spec, region=moved(spec.region), icon_probe=moved(spec.icon_probe))
        for spec in layout.specs
    )
    return replace(layout, specs=specs)


def read_hud(frame: Frame, layout: CounterLayout, screen: Screen) -> dict[str, int | None]:
    """One read of the counters in the layout of ``screen`` (``layout`` is the village's):
    the village's on VILLAGE and PLACEMENT, the moved ones on BUILDER_MENU. Any other
    screen reads nothing (every value None)."""
    if screen in (Screen.VILLAGE, Screen.PLACEMENT):
        return read_resources(frame, layout)
    if screen is Screen.BUILDER_MENU:
        return read_resources(frame, menu_counter_layout(layout))
    return {spec.name: None for spec in layout.specs}


def read_builders(frame: Frame, screen: Screen) -> tuple[int, int] | None:
    """The builders "F/T" in the layout of ``screen``: the strip above "Bauen" on VILLAGE
    and PLACEMENT, the builders tab on BUILDER_MENU; None elsewhere or when unsure."""
    if screen in (Screen.VILLAGE, Screen.PLACEMENT):
        return read_builder_strip(frame)
    if screen is Screen.BUILDER_MENU:
        return read_builders_tab(frame)
    return None


# -- the buttons -------------------------------------------------------------------------


def builder_face(frame: Frame) -> Point | None:
    """The centre of the builder face above "5/5" (the menu's open point), or None."""
    least = WIDE_FACE_MIN_SCORE if scaled.wide() else None
    found = locate(frame, FACE_TEMPLATE, FACE_AREA, min_score=least)
    found = found or locate(frame, GOBLIN_TEMPLATE, FACE_AREA, min_score=least)
    if found is None or not _inside(found.centre, FACE_BOX):
        return None
    return found.centre


def menu_x(frame: Frame) -> Point | None:
    """The centre of the open menu's red X, or None."""
    found = locate(frame, MENU_X_TEMPLATE, MENU_X_AREA)
    return None if found is None else found.centre


def placement_x(frame: Frame) -> Point | None:
    """The red X of a building being placed."""
    placement = find_placement(frame)
    return None if placement is None else placement.cancel


def th_blocked_x(frame: Frame) -> Point | None:
    """The centre of the X of "Upgrade Locked", or None when the title or the
    X is not found lit."""
    if locate(frame, TH_BLOCKED_TITLE_TEMPLATE, TH_BLOCKED_TITLE_AREA) is None:
        return None
    found = locate(frame, TH_BLOCKED_X_TEMPLATE, TH_BLOCKED_X_AREA)
    return None if found is None else found.centre


def not_now(frame: Frame) -> Point | None:
    """The centre of "Not now" of the question for notifications, or None."""
    found = locate(frame, NOTICE_NO_TEMPLATE, NOTICE_NO_AREA)
    return None if found is None else found.centre


def _green_share(frame: Frame, box: Region) -> float:
    pixels = box.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    # The lit check is lime (median 66, 245, 183 BGR): 0.67 of its box, white tick aside.
    return float(((green >= 120) & (green >= red + 15) & (green >= blue + 60)).mean())


def find_placement(frame: Frame) -> Placement | None:
    """The red X of a building being placed and, beside it, the lit green check."""
    cancel = locate(frame, PLACE_CANCEL_TEMPLATE, PLACE_AREA)
    if cancel is None:
        return None
    tpl = template(PLACE_CONFIRM_TEMPLATE)
    height, width = tpl.image.shape[:2]
    slack = PLACE_PAIR_TOLERANCE
    area = Region(
        cancel.box.x + PLACE_PAIR_DX - slack,
        cancel.box.y - slack,
        width + 2 * slack,
        height + 2 * slack,
    )
    if area.x < 0 or area.y < 0 or area.x + area.w > frame.shape[1]:
        return Placement(cancel.centre, None)
    if area.y + area.h > frame.shape[0]:
        return Placement(cancel.centre, None)
    confirm = locate(frame, PLACE_CONFIRM_TEMPLATE, area)
    if confirm is None or _green_share(frame, confirm.box) < PLACE_GREEN_MIN_SHARE:
        return Placement(cancel.centre, None)
    return Placement(cancel.centre, confirm.centre)
