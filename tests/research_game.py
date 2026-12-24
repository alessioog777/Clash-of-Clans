"""An offline game for lab research, rebuilt from committed crops (no names).

``tests/data/research`` holds the panel strips (x 808..1199, all rows) of the English
captures of 21.12. (``captures/en/more``): ``panel_m01_builders`` (the builders tab,
"0/5", the lab tab "1/1"), ``panel_m02_lab`` (the lab tab "Army Upgrades": Bowler and
Lightning Spell suggested, Witch, Lava Hound, Earthquake Spell, Golem, Hog Rider, Minion
below "Other upgrades", Bat Spell cut) and ``panel_m03_forge`` (hero equipment). Checked
by eye: unit, building and equipment names only, no player or clan name.
``panel_m04_lab_busy`` is the same strip of the live capture of 22.12.
(``captures/en/lab/20261222-024036-427_labtab.png``): the lab tab with the lab busy, its
counter "0/1", "Lightning Spell 3d 21h" in progress on top, Bowler and Invisibility Spell
suggested, Witch .. Minion below (checked by eye: no player or clan name).

``ResearchGame`` serves the frame of the state the game would be in:

- home: the zoomed-out village with the builder face (``menu_game``'s);
- menu: the panel of the tab shown (``tab``: builders, lab, forge; ``opens_on`` is the
  tab the menu opens on) with the HUD counters left of it; the lab's list is one page
  (a swipe does not move it); ``busy`` writes the builders tab's "0/5" over the lab's
  counter (a lab with no free slot); ``real_busy`` shows the live busy lab: its lab tab
  is ``panel_m04_lab_busy``, the other tabs carry its real "0/1";
- next: after the tap on a lab row's name, ``after_entry`` says what shows: a screen
  never seen (``unknown``, for good), the lab tab as before (``nothing``), the research
  dialog asking "Upgrade Lightning Spell to Level 9?" (``dialog``: r02's title and lower
  part, ``title_r02`` / ``dialog_lower_r02``) or that dialog already upgrading with
  "Finish Now 753" and a gem where the confirm is (``upgrading``: r03's crops);
- dialog: the green confirm of the asking dialog does what ``on_confirm`` says: ``pay``
  (the elixir drops by the price, the lab gets busy, the dialog turns into r03) or
  ``stay`` (nothing changes); ``mismatch`` shows the confirm's price without its leading
  "3" (150 000). A tap on "Finish Now" (r03's green button) spends gems: recorded in
  ``gems`` and ``strays``. The dialog's X goes back to the lab tab;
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
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_menu_layout import PANEL
from cocbot.upgrade_menu_points import MENU_X_POINT, OPEN_POINT
from cocbot.upgrade_menu_tap import SWIPES

PANELS = {
    "builders": "panel_m01_builders",
    "lab": "panel_m02_lab",
    "forge": "panel_m03_forge",
    "lab_busy": "panel_m04_lab_busy",
    # Live 24.12.: the lab works, the Goblin Researcher (for a gem) is free: "1/2".
    "lab_goblin": "panel_m05_lab_goblin",
}
# The forge tab's face: never tapped.
FORGE_POINT = Point(1052, 700)
# The builders tab's counter and the lab tab's (``research_layout.LAB_COUNTER``).
BUILDERS_COUNTER = (slice(702, 732), slice(830, 882))
LAB_COUNTER = (slice(702, 732), slice(930, 982))
# The storages' capacities the routine is given.
CAPS = {"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 300_000}
LIGHTNING_PRICE, QUAKE_PRICE = 3_150_000, 21_000
# r02 / r03 at 1200x750: the title band and the dialog's lower part, and its red X.
TITLE_AT, LOWER_AT, X_AT = Point(60, 28), Point(555, 505), Point(1083, 30)
# The leading "3" of r02's green price (x 788..800): painted with the button's green.
PRICE_THREE = (slice(636, 666), slice(782, 806))


def dialog(state: str, *, mismatch: bool = False) -> Frame:
    """The research dialog over the village: ``ask`` (r02) or ``upgrading`` (r03)."""
    name = {"ask": "r02", "upgrading": "r03"}[state]
    frame = frames.village_frame(0)
    frame[20:110, 1000:1200] = (60, 60, 60)
    frames.put(frame, frames.data(f"research/title_{name}.png"), TITLE_AT)
    frames.put(frame, frames.template("upgrade/dialog_close_x.png"), X_AT)
    frames.put(frame, frames.data(f"research/dialog_lower_{name}.png"), LOWER_AT)
    if mismatch:
        frame[PRICE_THREE] = frame[PRICE_THREE[0], 778:779]
    return frame


def panel(name: str) -> Frame:
    frame = np.zeros((750, 1200, 3), np.uint8)
    frame[:, PANEL.x :] = frames.data(f"research/{PANELS[name]}.png")
    return frame


def busy_lab(frame: Frame) -> Frame:
    """``frame`` with the builders tab's "0/5" written over the lab's counter."""
    frame[LAB_COUNTER] = frame[BUILDERS_COUNTER].copy()
    return frame


def real_busy_lab(frame: Frame) -> Frame:
    """``frame`` with the live busy lab's real "0/1" (``panel_m04_lab_busy``) on its tab."""
    frame[LAB_COUNTER] = panel("lab_busy")[LAB_COUNTER]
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
    real_busy: bool = False
    after_entry: str = "unknown"
    on_confirm: str = "pay"
    mismatch: bool = False
    dialog: str = "ask"
    entered: str | None = None
    gems: int = 0
    actions: list[tuple] = field(default_factory=list)
    strays: list[tuple] = field(default_factory=list)
    size = frames.SIZE

    def frame(self) -> Frame:
        if self.state == "home":
            frame = ur.home(gold=None)
            frames.put(frame, frames.data("menu/face_c1_village.png"), mf.FACE_AT)
        elif self.state == "menu":
            real_lab = self.real_busy and self.tab == "lab"
            frame = panel("lab_busy" if real_lab else self.tab)
            frames.put(frame, frames.data("menu/hud_c1.png"), mf.HUD_AT)
            if self.busy:
                busy_lab(frame)
            elif self.real_busy and not real_lab:
                real_busy_lab(frame)
        elif self.state == "dialog":
            frame = dialog(self.dialog, mismatch=self.mismatch)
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
            elif self.after_entry in ("dialog", "upgrading"):
                self.state = "dialog"
                self.dialog = "ask" if self.after_entry == "dialog" else "upgrading"
        elif self.state == "dialog" and point == CONFIRM_POINT and self.dialog == "upgrading":
            self.gems += 1
            self.strays.append(("gems", point))
        elif self.state == "dialog" and point == CONFIRM_POINT:
            if self.on_confirm == "pay":
                self.elixir -= LIGHTNING_PRICE
                self.busy, self.dialog = True, "upgrading"
        elif self.state == "dialog" and point == DIALOG_X_POINT:
            self.state, self.tab = "menu", "lab"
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
