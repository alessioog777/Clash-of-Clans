"""Frames of the items feature built from real crops, and a fake game that walks through them.

The crops (``tests/data/items``) are cut from the English captures of 21.12. at their
place in the 1200x750 frame; none shows a player name. A frame is a dark canvas with the
crops of its screen pasted at their places. Village frames carry a marker pixel that the
fake classifier (``is_village``) looks at.
"""

from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from cocbot.geometry import Frame, Point, Region, Size
from cocbot.items_layout import (
    BACKPACK_BUTTON,
    BAG_X,
    BANNER_SEARCH,
    BOX_BUTTON,
    CONFIRM_AREA,
    CONFIRM_X,
    DIALOG_X,
    GRID,
    ITEM_NAMES,
    SELL_FORBIDDEN,
    SLOT_X,
    SLOT_Y,
    USE_AREA,
)
from cocbot.items_tap import inside

DATA = Path(__file__).parent / "data" / "items"
# Where each crop sits in the frame (top-left).
PLACES = {
    "hud": Point(880, 660),
    "bar": Point(425, 510),
    "bag": Point(40, 105),
    "title": Point(440, 114),
    "dialog_x": Point(878, 110),
    "buttons": Point(285, 520),
    "treat_use_button": Point(680, 522),
    # The live confirm dialogs ("Speed Up Builders?", "Boost Troops and Spells?") and the
    # potion's slot, count and timer after them.
    "confirm_builder_potion": Point(330, 212),
    "after_builder_potion": Point(380, 240),
    "after_power_potion": Point(80, 240),
    "after_hero_potion": Point(675, 240),
}
# The items of the two rows of the backpack crop, row by row.
GRID_ITEMS = (
    ("power_potion", "resource_potion", "builder_potion", "clock_tower_potion"),
    ("hero_potion", "research_potion", "super_potion"),
    ("builder_star_jar", "shovel_of_obstacles", "book_of_building", "rune_of_builder_elixir"),
    ("wall_ring", "hammer_of_building", "pet_potion"),
)
SLOTS = [
    name for row in (GRID_ITEMS[0] + GRID_ITEMS[1], GRID_ITEMS[2] + GRID_ITEMS[3]) for name in row
]
MARK = (5, 5)


@cache
def crop(name: str) -> np.ndarray:
    image = cv2.imread(str(DATA / f"{name}.png"))
    assert image is not None, name
    return image


def paste(frame: Frame, name: str, place: str | None = None, image=None) -> None:
    image = crop(name) if image is None else image
    at = PLACES[place or name]
    frame[at.y : at.y + image.shape[0], at.x : at.x + image.shape[1]] = image


def canvas(village: bool) -> Frame:
    frame = np.full((750, 1200, 3), 38, np.uint8)
    frame[::7, ::5] = (52, 60, 44)  # some texture: no region is flat
    if village:
        frame[MARK] = (7, 7, 7)
    return frame


def is_village(frame: Frame) -> bool:
    return tuple(int(v) for v in frame[MARK]) == (7, 7, 7)


def buttons_of(item: str) -> str:
    if item == "pet_potion":
        return "buttons_grey"
    return "buttons_use" if ITEM_NAMES[item].use else "buttons_sell_only"


def frame_of(state: str, buttons: str | None = None, speedup=None) -> Frame:
    """``village``, ``bar``, ``bag``, ``dialog:<item>``, ``confirm`` (a dialog no title
    template knows, with an X), ``speedup`` (the live confirm dialog, or ``speedup``
    pasted in its place), ``used`` (the backpack with the builder potion used),
    ``used:<item>`` (the same with that item used) or ``unknown`` (nothing known)."""
    if state == "unknown":
        return canvas(False)
    frame = canvas(state in ("village", "bar"))
    paste(frame, "hud")
    if state == "bar":
        paste(frame, "bar")
    if state in ("bag", "confirm", "speedup") or state.startswith(("dialog:", "used")):
        paste(frame, "bag")
    if state == "speedup":
        frame //= 2  # the game dims everything under the confirm dialog
        paste(frame, "confirm_builder_potion", image=speedup)
    if state.startswith("used"):
        used = state.split(":", 1)[1] if ":" in state else "builder_potion"
        paste(frame, f"after_{used}")
    if state.startswith("dialog:"):
        item = state.split(":", 1)[1]
        paste(frame, f"title_{item}", "title")
        paste(frame, "dialog_x")
        paste(frame, buttons or buttons_of(item), "buttons")
    if state == "treat":  # "Clan Castle Slice": no title a template knows, no "Sell"
        paste(frame, "dialog_x")
        paste(frame, "treat_use_button")
    if state == "confirm":
        paste(frame, "dialog_x")
    return frame


def slot_of(point: Point) -> str | None:
    for row, y in enumerate(SLOT_Y):
        for column, x in enumerate(SLOT_X):
            if abs(point.x - x) < 60 and abs(point.y - y) < 60:
                return SLOTS[row * len(SLOT_X) + column]
    return None


@dataclass
class FakeItemsGame:
    """A device whose screen follows the taps like the game would (as far as captured).

    ``after_use``: the state "Use" leads to (``bag``; ``speedup``, the confirm dialog of
    the live game; ``confirm``, ``unknown`` or the same dialog for cases never captured).
    ``opens``: the item dialog a slot really opens (a wrong title). ``after_treat``: the
    state after a treat's "Use".
    """

    state: str = "village"
    after_use: str = "bag"
    opens: dict[str, str] = field(default_factory=dict)
    after_treat: str = "bar"
    # The state "Use" in the window of a treat leads to.
    after_window: str = "bar"
    # The buttons every item dialog shows instead of its own (a dialog without "Use").
    buttons: str | None = None
    size: Size = Size(1200, 750)
    taps: list[Point] = field(default_factory=list)
    shots: int = 0

    # The state the confirm's blue button leads to, and the confirm dialog shown instead
    # of the live one (a gem-like button).
    after_confirm: str = "used"
    speedup: np.ndarray | None = None

    def screenshot(self) -> Frame:
        self.shots += 1
        return frame_of(self.state, self.buttons, self.speedup)

    def tap(self, point: Point) -> None:
        assert not inside(point, SELL_FORBIDDEN), "a tap on Sell"
        self.taps.append(point)
        state = self.state
        if state == "village" and inside(point, BACKPACK_BUTTON):
            self.state = "bag"
        elif state == "village" and inside(point, BOX_BUTTON):
            self.state = "bar"
        elif state == "bar" and inside(point, BOX_BUTTON):
            self.state = "village"
        elif state == "bar" and inside(point, BANNER_SEARCH):
            self.state = self.after_treat
        elif state == "treat" and inside(point, USE_AREA):
            self.state = self.after_window
        elif state == "bag" and inside(point, BAG_X):
            self.state = "village"
        elif state == "bag" and inside(point, GRID):
            item = slot_of(point)
            if item is not None:
                self.state = f"dialog:{self.opens.get(item, item)}"
        elif (state.startswith("dialog:") or state == "confirm") and inside(point, DIALOG_X):
            self.state = "bag"
        elif state == "speedup" and inside(point, CONFIRM_X):
            self.state = "bag"
        elif state == "speedup" and inside(point, CONFIRM_AREA):
            self.state = self.after_confirm
        elif state.startswith("used") and inside(point, BAG_X):
            self.state = "village"
        elif state.startswith("dialog:") and inside(point, USE_AREA):
            self.state = self.after_use if self.after_use != "same" else state

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        raise AssertionError("the items feature never swipes")

    def wheel(self, point: Point, notches: int) -> None:
        raise AssertionError("the items feature never turns the wheel")


def region_of(name: str) -> Region:
    image = crop(name)
    at = PLACES[name]
    return Region(at.x, at.y, image.shape[1], image.shape[0])
