"""The three windows of a wall ring spent from the builder menu (live 21.12.). Pure.

A wall selected from the menu shows the blue ring button on its bar while rings are
owned (``captures/en/wall`` 151956 wall12_bar, rings/r0..r16 bar). Spending one:

1. the ring button (``ring_button``: the ring icon ``menu/wall_bar_ring.png`` on the blue
   button right of the two beige ones, on the bar of the expected wall);
2. the wall dialog "Upgrade Wall to Level N?" with the blue "Confirm Wall Ring" in the
   place of the green confirm (152011, r*_dlg; ``ring_dialog_problem``): the wall title
   at the row's badge, "None" as the time, the label ``menu/ring_confirm_en.png``, no
   green confirm, no blue button in the hammer's slot, no gem, no "Town Hall required";
3. "Upgrade Wall! Use 1x Wall Ring to upgrade this Wall?" with the blue "1 [ring]"
   (152023, r*_use; ``ring_use_point``): its text and its button, no gem.

Every template was cut from those frames (UI only, no name) and matches every r0..r16
frame of its kind at 0.94 and more; the other windows stay below 0.73.
"""

import cv2

from cocbot.geometry import Frame, Point, Region
from cocbot.upgrade_dialog import WALL_SPEC, _time_ok
from cocbot.upgrade_dialog_title import read_title
from cocbot.upgrade_layout import CONFIRM_AREA, DIALOG_FORBIDDEN, DIALOG_GEM_AREA, HALL_HINT_BOX
from cocbot.upgrade_menu_points import RING_CONFIRM_POINT, RING_USE_POINT
from cocbot.upgrade_menu_wall import MENU_BAR_ROW, WallBar, bar_problem, read_wall_bar
from cocbot.upgrade_vision import (
    GEM_LIMIT,
    MAX_BLUE_SHARE,
    MIN_GREEN_SHARE,
    MIN_HINT_RED_SHARE,
    blue_share,
    gem_anywhere,
    green_share,
    red_share,
    template,
    wall_title,
)
from cocbot.vision import match_in_region

RING_ICON = "menu/wall_bar_ring.png"
RING_LABEL = "menu/ring_confirm_en.png"
USE_TEXT = "menu/ring_use_text_en.png"
USE_BUTTON = "menu/ring_use_button.png"
MIN_SCORE = 0.85
MAX_DIFF = 15.0
# The ring icon's top-left lies this far from the button's tap point (486, 642 -> 507, 657).
ICON_TO_TAP = Point(21, 15)
# Where each template lies on the frames of 21.12. (top-left), and how far it may move.
LABEL_AT = Point(772, 650)
USE_TEXT_AT = Point(404, 342)
USE_BUTTON_AT = Point(540, 428)
SLACK = 6
# The small window of "Upgrade Wall!" (no gem may be anywhere in it).
USE_WINDOW = Region(332, 215, 536, 312)


def _match(frame: Frame, name: str, region: Region) -> Point | None:
    """Top-left of ``name`` in ``region`` when it matches well; else None."""
    tpl = template(name)
    found = match_in_region(frame, tpl, region)
    if found.score < MIN_SCORE:
        return None
    height, width = tpl.image.shape[:2]
    at = found.location
    patch = frame[at.y : at.y + height, at.x : at.x + width]
    if patch.shape[:2] != (height, width):
        return None
    return at if float(cv2.absdiff(patch, tpl.image).mean()) <= MAX_DIFF else None


def _near(frame: Frame, name: str, at: Point) -> Point | None:
    height, width = template(name).image.shape[:2]
    box = Region(at.x - SLACK, at.y - SLACK, width + 2 * SLACK, height + 2 * SLACK)
    return _match(frame, name, box)


def ring_button(frame: Frame, bar: WallBar | None = None) -> Point | None:
    """The tap point of the ring button of the bar on ``frame``; None when there is none
    (no ring owned) or it is not right of the two beige buttons."""
    bar = bar or read_wall_bar(frame)
    if not bar.ring or bar.gem:
        return None
    icon = _match(frame, RING_ICON, MENU_BAR_ROW)
    if icon is None:
        return None
    point = Point(icon.x + ICON_TO_TAP.x, icon.y + ICON_TO_TAP.y)
    if any(button.centre.x >= icon.x for button in bar.buttons):
        return None
    return point


def ring_bar_problem(frame: Frame, *, level: int, price: int) -> str:
    """Why ``frame`` does not show the bar of a wall at ``level`` (its beige buttons at
    ``price``) with the ring button ("" when it does)."""
    bar = read_wall_bar(frame)
    why = bar_problem(bar, level=level, resource="gold", price=price)
    if why:
        return why
    return "" if ring_button(frame, bar) is not None else "no_ring"


def ring_dialog_problem(frame: Frame, level: int) -> str:
    """Why ``frame`` is not the wall dialog to ``level`` that confirms with a wall ring
    ("" when it is)."""
    if not wall_title(frame):
        return "title"
    if read_title(frame).level != level:
        return "level"
    if not _time_ok(frame, WALL_SPEC):
        return "time"
    if _near(frame, RING_LABEL, LABEL_AT) is None:
        return "ring_label"
    if green_share(frame, CONFIRM_AREA) >= MIN_GREEN_SHARE:
        return "green_confirm"
    if blue_share(frame, DIALOG_FORBIDDEN["blue_confirm"]) >= MAX_BLUE_SHARE:
        return "blue_slot"
    if gem_anywhere(frame, DIALOG_GEM_AREA) >= GEM_LIMIT:
        return "gem"
    if red_share(frame, HALL_HINT_BOX) >= MIN_HINT_RED_SHARE:
        return "hall_required"
    return ""


def ring_confirm_point(frame: Frame, level: int) -> Point | None:
    return None if ring_dialog_problem(frame, level) else RING_CONFIRM_POINT


def ring_use_problem(frame: Frame) -> str:
    """Why ``frame`` is not "Use 1x Wall Ring to upgrade this Wall?" ("" when it is)."""
    if _near(frame, USE_TEXT, USE_TEXT_AT) is None:
        return "use_text"
    if _near(frame, USE_BUTTON, USE_BUTTON_AT) is None:
        return "use_button"
    if gem_anywhere(frame, USE_WINDOW) >= GEM_LIMIT:
        return "gem"
    return ""


def ring_use_point(frame: Frame) -> Point | None:
    return None if ring_use_problem(frame) else RING_USE_POINT
