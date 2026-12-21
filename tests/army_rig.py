"""Frames of the army editor and a small model of the game for the army routine's tests.

The frames are pasted from committed crops of the English game (``tests/data/army``: the
tab bar with its X, the dimmed "Edit Army" button, the title and button columns of three
pages of the cookbook list and one of the saved recipes, and the heroes of the My Army tab
in four states) over a dull texture. While the "Select Hero" popover is open the window
below it is dimmed to half, as the game does.

``ArmyGame`` is a ``Device``: village, attack menu and editor follow its taps and swipes,
time passes on a ``FakeClock``. A tap that hits no button of the shown screen is kept in
``stray``; the tests assert that it stays empty and that no tap lies on a forbidden button.
"""

from dataclasses import dataclass, field
from functools import cache

import cv2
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
HEROES_AT = Point(76, 160)
# The heroes: the Queen upgrading, the King instead; "pick_*": the popover open over them.
HERO_STATES = ("busy", "pick_busy", "pick_king", "king")
WINDOW = Region(68, 98, 1068, 560)
# The popover of the first column (b06/b07), and the King tile with its box.
POPOVER = Region(200, 165, 378, 250)
KING_TILE = Region(216, 304, 72, 92)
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
def editor_frame(tab: str, page: str | None = None, seed: int = 0, heroes: str = "king") -> Frame:
    """The army editor on ``tab``; ``page`` fills the list (Cookbook / Saved Recipes),
    ``heroes`` the heroes of My Army."""
    frame = frames.texture(seed + 500)
    frames.put(frame, frames.data(f"army/header_{tab}_{HEADERS[tab]}.png"), HEADER_AT)
    frames.put(frame, frames.data("army/edit_army_dim_a02.png"), EDIT_AT)
    if tab == "my_army":
        if heroes.startswith("pick_"):
            window = WINDOW.crop(frame)
            window[:] = window // 2
        frames.put(frame, frames.data(f"army/heroes_{heroes}.png"), HEROES_AT)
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
    """``after_use``: what the game shows after "Use" ("my_army", "cookbook": the editor
    on that tab; "unknown": a frame nobody knows; "attack_menu"). ``heroes``: the heroes
    of My Army after "Use" (``HERO_STATES``); ``no_king``: the King of the popover is grey.
    """

    clock: FakeClock
    pages: tuple[str, ...] = ("top", "cook1", "end")
    after_use: str = "my_army"
    heroes_after_use: str = "king"
    no_king: bool = False
    heroes: str = "king"
    screen: str = "village"
    tab: str = "my_army"
    page: int = 0
    size: Size = frames.SIZE
    taps: list[Point] = field(default_factory=list)
    hero_taps: list[str] = field(default_factory=list)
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
        if self.tab == "my_army" and self.no_king and self.heroes == "pick_busy":
            return grey_king_frame()
        return editor_frame(self.tab, page, heroes=self.heroes)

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
        if self.tab == "my_army" and self.heroes != "king":
            hit = self._hero_hit(point)
            if hit is not None:
                self.hero_taps.append(hit)
                return hit
            if self.heroes.startswith("pick_"):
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

    def _hero_hit(self, point: Point) -> str | None:
        if self.heroes == "busy" and contains(Region(80, 230, 103, 345), point):
            self.heroes = "pick_busy"
            return "column"
        if not self.heroes.startswith("pick_"):
            return None
        if contains(POPOVER, point):
            if self.heroes == "pick_busy" and not self.no_king and contains(KING_TILE, point):
                self.heroes = "pick_king"
                return "king"
            return None
        # A tap outside the popover closes it and does nothing else.
        self.heroes = "king" if self.heroes == "pick_king" else "busy"
        return "close"

    def _after_use(self) -> None:
        self.heroes = self.heroes_after_use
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


@cache
def grey_king_frame() -> Frame:
    """The popover with the King's tile in grey: no idle hero is offered."""
    frame = editor_frame("my_army", heroes="pick_busy").copy()
    tile = KING_TILE.crop(frame)
    grey = cv2.cvtColor(cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    tile[:] = grey
    frame.setflags(write=False)
    return frame


def classifier():
    return shipped_classifier()
