"""Frames of the army editor and a small model of the game for the army routine's tests.

The frames are pasted from committed crops of the English game (``tests/data/army``: the
tab bar with its X, the dimmed "Edit Army" button, and the title and button columns of
three pages of the cookbook list and one of the saved recipes) over a dull texture.

``ArmyGame`` is a ``Device``: village, attack menu and editor follow its taps and swipes,
time passes on a ``FakeClock``. A tap that hits no button of the shown screen is kept in
``stray``; the tests assert that it stays empty and that no tap lies on a forbidden button.
"""

from dataclasses import dataclass, field
from functools import cache

import frames
import numpy as np
from fakes import FakeClock
from scout_rig import shipped_classifier

from cocbot.army_layout import BUTTONS, FORBIDDEN, contains
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.scout_layout import contains as scout_contains

HEADER_AT = Point(68, 100)
EDIT_AT = Point(20, 688)
TITLES_AT = Point(80, 157)
USE_AT = Point(990, 157)
HEADERS = {"my_army": "a02", "cookbook": "a03", "saved": "a05"}
# The "Use" buttons of each page, as the game drew them.
PAGES = {
    "top": {"fresh_army": 212, "th12_fire_in_the_sky_3": 416, "th12_over_and_under_2": 621},
    "cook1": {"th12_over_and_under_2": 356, "th12_lavaloon_2": 561},
    "end": {"th12_lavaloon_2": 292, "th12_go_witch_4": 496},
    "saved": {"army_1": 212, "army_2": 416, "army_3": 621},
}
ATTACK = Region(18, 625, 112, 112)
MAX_SCREENSHOTS = 5000


def use_rect(y: int) -> Region:
    return Region(1002, y, 108, 34)


@cache
def editor_frame(tab: str, page: str | None = None, seed: int = 0) -> Frame:
    """The army editor on ``tab``; ``page`` fills the list (Cookbook / Saved Recipes)."""
    frame = frames.texture(seed + 500)
    frames.put(frame, frames.data(f"army/header_{tab}_{HEADERS[tab]}.png"), HEADER_AT)
    frames.put(frame, frames.data("army/edit_army_dim_a02.png"), EDIT_AT)
    if page is not None:
        frames.put(frame, frames.data(f"army/list_{page}_titles.png"), TITLES_AT)
        frames.put(frame, frames.data(f"army/list_{page}_use.png"), USE_AT)
    frame.setflags(write=False)
    return frame


@cache
def plain_frame(screen: str) -> Frame:
    """The village, the attack menu or a frame no screen matches."""
    if screen == "village":
        frame = frames.village_frame(1)
    elif screen == "attack_menu":
        frame = frames.attack_menu_frame(1)
    else:
        frame = frames.texture(77)
    frame.setflags(write=False)
    return frame


@dataclass
class ArmyGame:
    """``after_use``: what the game shows after "Use" ("cookbook", "my_army": the editor
    on that tab; "unknown": a frame nobody knows; "attack_menu")."""

    clock: FakeClock
    pages: tuple[str, ...] = ("top", "cook1", "end")
    after_use: str = "cookbook"
    screen: str = "village"
    tab: str = "my_army"
    page: int = 0
    size: Size = frames.SIZE
    taps: list[Point] = field(default_factory=list)
    swipes: list[tuple[Point, Point, int]] = field(default_factory=list)
    used: list[str] = field(default_factory=list)
    stray: list[Point] = field(default_factory=list)
    # Replaces the frame of a page (a title drawn differently).
    replaced: dict[str, Frame] = field(default_factory=dict)
    shots: int = 0

    def screenshot(self) -> Frame:
        self.shots += 1
        assert self.shots < MAX_SCREENSHOTS, "the routine looks at the screen forever"
        self.clock.advance(0.05)
        if self.screen != "editor":
            return plain_frame(self.screen)
        page = self.pages[self.page] if self.tab == "cookbook" else None
        if page in self.replaced:
            return self.replaced[page]
        return editor_frame(self.tab, page)

    def tap(self, point: Point) -> None:
        self.taps.append(point)
        hit = self._hit(point)
        if hit is None:
            self.stray.append(point)

    def _hit(self, point: Point) -> str | None:
        if self.screen == "village" and scout_contains(ATTACK, point):
            self.screen = "attack_menu"
            return "attack"
        if self.screen == "attack_menu":
            if contains(BUTTONS["edit_army"].rect, point):
                self.screen, self.tab, self.page = "editor", "my_army", 0
                return "edit_army"
            if contains(BUTTONS["close_menu"].rect, point):
                self.screen = "village"
                return "close_menu"
        if self.screen != "editor":
            return None
        for name, tab in (("tab_my_army", "my_army"), ("tab_cookbook", "cookbook")):
            if contains(BUTTONS[name].rect, point):
                self.tab = tab
                return name
        if contains(BUTTONS["close_x"].rect, point):
            self.screen = "attack_menu"
            return "close_x"
        if self.tab == "cookbook":
            for recipe, y in PAGES[self.pages[self.page]].items():
                if contains(use_rect(y), point):
                    self.used.append(recipe)
                    self._after_use()
                    return "use"
        return None

    def _after_use(self) -> None:
        if self.after_use in ("cookbook", "my_army"):
            self.tab = self.after_use
        else:
            self.screen = self.after_use

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.swipes.append((start, end, duration_ms))
        assert self.screen == "editor" and self.tab == "cookbook"
        step = 1 if end.y < start.y else -1
        self.page = int(np.clip(self.page + step, 0, len(self.pages) - 1))

    def wheel(self, point: Point, notches: int) -> None:
        raise AssertionError("the army routine never turns the wheel")

    def forbidden_taps(self) -> list[tuple[str, Point]]:
        return [
            (name, point)
            for point in self.taps
            for name, region in FORBIDDEN.items()
            if contains(region, point)
        ]


def classifier():
    return shipped_classifier()
