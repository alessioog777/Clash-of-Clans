"""Where the army routine may tap and swipe, in 1200x750 frames: code, not configuration.

The routine has a fixed list of buttons (``BUTTONS``), each tied to the screens on which
it exists, plus the green "Use" button of a cookbook card, which moves with the list and
is only ever tapped inside ``USE_AREA`` where a fresh frame shows it. Every point is
checked against ``FORBIDDEN`` before it is sent: the buttons that cost gems or gold or
change something else (Boost Army, Boost Heroes, Battle, Find a Match, Sign Up!, the trash
cans, the save icon, the siege and clan castle buttons). The attack button of the village
is the one of the scout layout.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from cocbot.errors import BotError
from cocbot.geometry import Point, Region, Size
from cocbot.state import Screen

SIZE = Size(1200, 750)


class ArmyError(BotError):
    """The army routine refused an input: wrong screen, forbidden point or budget used up."""

    exit_code = 3


@dataclass(frozen=True)
class ArmyButton:
    name: str
    screens: frozenset[Screen]
    tap: Point
    rect: Region


def _button(name: str, screen: Screen, tap: Point, rect: Region) -> ArmyButton:
    return ArmyButton(name, frozenset({screen}), tap, rect)


BUTTONS: Mapping[str, ArmyButton] = {
    # The green "Edit Army" button at the bottom left of the attack menu.
    "edit_army": _button("edit_army", Screen.ATTACK_MENU, Point(85, 712), Region(24, 692, 128, 46)),
    # The village right of the attack menu: a tap there closes the menu.
    "close_menu": _button(
        "close_menu", Screen.ATTACK_MENU, Point(1000, 520), Region(940, 470, 120, 100)
    ),
    "tab_my_army": _button(
        "tab_my_army", Screen.ARMY_EDITOR, Point(277, 132), Region(120, 112, 250, 40)
    ),
    "tab_cookbook": _button(
        "tab_cookbook", Screen.ARMY_EDITOR, Point(905, 132), Region(765, 112, 280, 40)
    ),
    # The red X of the editor: back to the attack menu.
    "close_x": _button("close_x", Screen.ARMY_EDITOR, Point(1106, 126), Region(1088, 108, 36, 36)),
}

# Never tapped, on any screen of the routine.
FORBIDDEN: Mapping[str, Region] = {
    "find_match": Region(45, 487, 253, 79),
    "sign_up": Region(358, 486, 252, 82),
    "boost_army": Region(788, 166, 140, 48),
    "boost_heroes": Region(938, 166, 142, 48),
    # "Battle" (editor) and "Attack!" (army window): both start a search.
    "battle": Region(905, 585, 220, 60),
    "save_army": Region(384, 114, 54, 38),
    "saved_menu": Region(688, 114, 54, 38),
    "trash_troops": Region(1090, 200, 30, 28),
    "trash_spells": Region(872, 350, 30, 28),
    "trash_siege": Region(1090, 350, 30, 28),
    "trash_cc": Region(872, 510, 30, 28),
    "siege_pick": Region(913, 538, 96, 44),
    "cc_request": Region(1020, 535, 100, 50),
    # My Army: the equipment of the hero columns and the hanger (skins) of a picked one.
    "hero_equipment": Region(78, 576, 330, 56),
    "hero_skin": Region(76, 480, 50, 46),
}

# The visible part of the scrolling list of the Cookbook (and Saved Recipes) tab.
LIST_VIEW = Region(80, 157, 1040, 498)
# Where a "Use" button may be tapped: the button column, below the tabs and above the
# band of the "Battle" button of the My Army tab.
USE_AREA = Region(1002, 157, 110, 428)
# The swipes of the list: down shows the cards below (as the user swiped: 600 ms).
SWIPE_DOWN = (Point(540, 600), Point(540, 300))
SWIPE_UP = (Point(540, 300), Point(540, 600))
SWIPE_MS = 600
# My Army: the three hero columns (a tap on one opens its "Select Hero" popover; tapped
# only between the level badge and the equipment), and the point that closes the popover:
# the empty floor of the clan castle row, no button.
HERO_COLUMNS = 3
HERO_COLUMN_AREA = Region(80, 300, 325, 240)
CLOSE_PICK = Point(700, 590)
# The army window below its tabs: every tap of the heroes lies in it.
PANEL = Region(70, 160, 1060, 490)


def hero_column_tap(column: int) -> Point:
    """The tap that opens the popover of hero column ``column`` (0: the leftmost)."""
    return Point(131 + 110 * column, 420)


def contains(region: Region, point: Point) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def inside(inner: Region, outer: Region) -> bool:
    return (
        outer.x <= inner.x
        and outer.y <= inner.y
        and inner.x + inner.w <= outer.x + outer.w
        and inner.y + inner.h <= outer.y + outer.h
    )


def check_point(name: str, point: Point) -> None:
    """Raise ``ArmyError`` when ``point`` lies on a forbidden button."""
    for what, region in FORBIDDEN.items():
        if contains(region, point):
            raise ArmyError(
                f"{name}: the tap ({point.x}, {point.y}) lies on the forbidden button {what!r}"
            )


def check_button(button: ArmyButton) -> None:
    if not contains(button.rect, button.tap):
        raise ArmyError(f"button {button.name!r}: its tap lies outside its rect")
    check_point(button.name, button.tap)


def check_hero(name: str, point: Point) -> None:
    """A tap of the heroes: inside the army window and on no forbidden button."""
    if not contains(PANEL, point):
        raise ArmyError(f"{name}: the tap ({point.x}, {point.y}) lies outside the army window")
    check_point(name, point)


def check_use(point: Point, card: Region) -> None:
    """A "Use" tap: inside ``USE_AREA``, inside its card and on no forbidden button."""
    if not contains(USE_AREA, point):
        raise ArmyError(f"use: the tap ({point.x}, {point.y}) lies outside the Use column")
    if not contains(card, point):
        raise ArmyError(f"use: the tap ({point.x}, {point.y}) lies outside its recipe card")
    check_point("use", point)
