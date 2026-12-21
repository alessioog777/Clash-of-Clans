"""An offline game for lab research, rebuilt from committed crops (no names).

``tests/data/research`` holds the panel strips (x 808..1199, all rows) of the English
captures of 21.12. (``captures/en/more``): ``panel_m01_builders`` (the builders tab,
"0/5", the lab tab "1/1"), ``panel_m02_lab`` (the lab tab "Army Upgrades": Bowler and
Lightning Spell suggested, Witch, Lava Hound, Earthquake Spell, Golem, Hog Rider, Minion
below "Other upgrades", Bat Spell cut) and ``panel_m03_forge`` (hero equipment). Checked
by eye: unit, building and equipment names only, no player or clan name.

``ResearchGame`` serves the frame of the state the game would be in:

- home: the zoomed-out village with the builder face (``menu_game``'s);
- menu: the panel of the tab shown (``tab``: builders, lab, forge; ``opens_on`` is the
  tab the menu opens on) with the HUD counters left of it; the lab's list is one page
  (a swipe does not move it); ``busy`` writes the builders tab's "0/5" over the lab's
  counter (a lab with no free slot);
- next: after the tap on a lab row's name, ``after_entry`` says what shows: a screen
  never seen (``unknown``, for good) or the lab tab as before (``nothing``);
- the menu's X on the builders tab: home.

The counters are stamped into the last pixel row (``menu_game.stamp``).
"""

from dataclasses import dataclass, field

import frames
import menu_frames as mf
import menu_game as mg
import numpy as np
import upgrade_rig as ur

from cocbot.geometry import Frame, Point
from cocbot.research_layout import BUILDERS_TAB_POINT, LAB_TAB_POINT
from cocbot.upgrade_menu_layout import PANEL
from cocbot.upgrade_menu_points import MENU_X_POINT, OPEN_POINT
from cocbot.upgrade_menu_tap import SWIPES

PANELS = {"builders": "panel_m01_builders", "lab": "panel_m02_lab", "forge": "panel_m03_forge"}
# The forge tab's face: never tapped.
FORGE_POINT = Point(1052, 700)
# The builders tab's counter and the lab tab's (``research_layout.LAB_COUNTER``).
BUILDERS_COUNTER = (slice(702, 732), slice(830, 882))
LAB_COUNTER = (slice(702, 732), slice(930, 982))
# The storages' capacities the routine is given.
CAPS = {"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000}
LIGHTNING_PRICE, QUAKE_PRICE = 3_150_000, 21_000


def panel(name: str) -> Frame:
    frame = np.zeros((750, 1200, 3), np.uint8)
    frame[:, PANEL.x :] = frames.data(f"research/{PANELS[name]}.png")
    return frame


def busy_lab(frame: Frame) -> Frame:
    """``frame`` with the builders tab's "0/5" written over the lab's counter."""
    frame[LAB_COUNTER] = frame[BUILDERS_COUNTER].copy()
    return frame


@dataclass
class ResearchGame:
    gold: int = mg.GOLD
    elixir: int = mg.ELIXIR
    dark: int = mg.DARK
    state: str = "home"
    tab: str = "builders"
    opens_on: str = "builders"
    busy: bool = False
    after_entry: str = "unknown"
    entered: str | None = None
    actions: list[tuple] = field(default_factory=list)
    strays: list[tuple] = field(default_factory=list)
    size = frames.SIZE

    def frame(self) -> Frame:
        if self.state == "home":
            frame = ur.home(gold=None)
            frames.put(frame, frames.data("menu/face_c1_village.png"), mf.FACE_AT)
        elif self.state == "menu":
            frame = panel(self.tab)
            frames.put(frame, frames.data("menu/hud_c1.png"), mf.HUD_AT)
            if self.busy:
                busy_lab(frame)
        else:  # "next": a screen never seen
            frame = ur.unknown()
        for name, value in (
            ("gold", self.gold),
            ("elixir", self.elixir),
            ("dark_elixir", self.dark),
        ):
            mg._write(frame, name, value)
        return frame

    def screenshot(self) -> Frame:
        self.actions.append(("screenshot",))
        return self.frame()

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.actions.append(("swipe", start, end, duration_ms))
        if self.state != "menu" or self.tab != "lab":
            self.strays.append(("swipe", start))
        elif (start, end) not in SWIPES[True] + SWIPES[False]:
            self.strays.append(("swipe", start))

    def wheel(self, point: Point, notches: int) -> None:
        self.actions.append(("wheel", point, notches))
        self.strays.append(("wheel", point))

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))
        if self.state == "home" and point == OPEN_POINT:
            self.state, self.tab = "menu", self.opens_on
        elif self.state == "menu" and _near(point, LAB_TAB_POINT, 12):
            self.tab = "lab"
        elif self.state == "menu" and _near(point, BUILDERS_TAB_POINT, 12):
            self.tab = "builders"
        elif self.state == "menu" and self.tab == "builders" and _near(point, MENU_X_POINT, 10):
            self.state = "home"
        elif self.state == "menu" and self.tab == "lab" and point.x == 940:
            self.entered = f"y{point.y}"
            if self.after_entry == "unknown":
                self.state = "next"
        else:
            self.strays.append(("tap", point))

    @property
    def taps(self) -> list[Point]:
        return [a[1] for a in self.actions if a[0] == "tap"]

    @property
    def inputs(self) -> list[tuple]:
        return [a for a in self.actions if a[0] in ("tap", "swipe", "wheel")]


def _near(point: Point, target: Point, slack: int) -> bool:
    return abs(point.x - target.x) <= slack and abs(point.y - target.y) <= slack
