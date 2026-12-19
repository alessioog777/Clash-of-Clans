"""An offline game for the builder-menu routine, rebuilt from committed crops (no names).

``MenuGame`` serves the frame of the state the game would be in and changes state on the
inputs the game would react to, as recorded on 16./17.12. and in English on 18.12.:

- home: the zoomed-out village (``upgrade_rig.home``) with the builder face above "5/5";
- menu: the panel of one page (``menu_rig``) with the HUD counters left of it; a swipe
  moves one page, the end of the list does not move;
- dialog: the dialog of the row whose name was tapped (the Barbarian King of e05, the
  archer tower of e03; another row opens nothing);
- after the confirm (``after``): the menu (``menu``), the zoomed-in village with the
  building selected (``village``), a screen never seen (``unknown``, for ``unknown_looks``
  frames, then the menu), the dialog again with nothing paid (``stays``), or the menu with
  nothing paid (``unpaid``);
- the menu's X: the village, zoomed in with the building selected when an entry was
  tapped; the wheel out shows it zoomed out (``upgrade_rig.selected``); the grass point
  deselects it.

The counters and the builders are written into the last pixel row (``stamp``) and read
back by ``read_hud`` / ``read_builders``: the routine is given those readers.
"""

from dataclasses import dataclass, field

import frames
import menu_frames as mf
import numpy as np
import upgrade_rig as ur

from cocbot.geometry import Frame, Point
from cocbot.state import Screen
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_menu_points import MENU_X_POINT, OPEN_POINT
from cocbot.upgrade_menu_tap import SWIPES
from cocbot.upgrade_menu_vision import read_page

PAGES = ("menu_e01_p1", "menu_e01_p2", "menu_e01_p3", "menu_e01_p5")  # p4: 7 px above p5
_MARK = (1, 2, 3)
_COLUMN = {"gold": 0, "elixir": 4, "dark_elixir": 8, "builders": 12}
# The dialog each tapped row opens: (lower crop, title crop, resource, price).
DIALOGS = {
    "barbarian_king": ("dialog_lower_e05", "title_e05", "dark_elixir", 29_000),
    "archer_tower": ("dialog_lower_e03", "title_e03", "gold", 650_000),
}
GOLD, ELIXIR, DARK = 13_500_000, 13_500_000, 240_000
CAPACITY = 14_000_000


def _write(frame: Frame, name: str, value: int) -> None:
    x = _COLUMN[name]
    frame[749, x] = _MARK
    frame[749, x + 1 : x + 4] = np.frombuffer(value.to_bytes(9, "big"), np.uint8).reshape(3, 3)


def _read(frame: Frame, name: str) -> int | None:
    x = _COLUMN[name]
    if tuple(int(v) for v in frame[749, x]) != _MARK:
        return None
    return int.from_bytes(bytes(frame[749, x + 1 : x + 4].reshape(9).tolist()), "big")


def read_hud(frame: Frame, screen: Screen) -> dict[str, int | None]:
    return {name: _read(frame, name) for name in ("gold", "elixir", "dark_elixir")}


def read_builders(frame: Frame, screen: Screen) -> tuple[int, int] | None:
    value = _read(frame, "builders")
    return None if value is None else divmod(value, 10)


@dataclass
class MenuGame:
    gold: int = GOLD
    elixir: int = ELIXIR
    dark: int = DARK
    free: int = 5
    total: int = 5
    state: str = "home"
    page: int = 0
    pages: tuple[str, ...] = PAGES
    # What the game shows after the confirm (see the module).
    after: str = "menu"
    unknown_looks: int = 3
    # The row whose dialog is open or whose building is selected.
    tapped: str | None = None
    zoomed: bool = False
    once: list[Frame] = field(default_factory=list)
    actions: list[tuple] = field(default_factory=list)
    strays: list[tuple] = field(default_factory=list)
    size = frames.SIZE

    def stamp(self, frame: Frame, builders: bool = True) -> Frame:
        for name, value in (
            ("gold", self.gold),
            ("elixir", self.elixir),
            ("dark_elixir", self.dark),
        ):
            _write(frame, name, value)
        if builders:
            _write(frame, "builders", self.free * 10 + self.total)
        return frame

    def frame(self) -> Frame:
        if self.once:
            return self.once.pop(0)
        if self.state == "home":
            frame = ur.home(gold=None)
            frames.put(frame, frames.data("menu/face_c1_village.png"), mf.FACE_AT)
        elif self.state == "menu":
            frame = mf.menu_frame(self.pages[self.page])
        elif self.state == "dialog":
            assert self.tapped is not None
            lower, title, _, _ = DIALOGS[self.tapped]
            frame = ur.dialog(lower=lower, title=title)
        elif self.state == "unknown":
            self.unknown_looks -= 1
            if self.unknown_looks <= 0:
                self.state = "menu"
            frame = ur.unknown()
        else:  # "selected": a building selected on the village
            frame = ur.selected() if not self.zoomed else ur.zoomed(3, gold=None)
            if self.zoomed:
                frames.put(frame, frames.data("upgrade/bar_s5x10.png"), Point(280, 515))
        return self.stamp(frame)

    def screenshot(self) -> Frame:
        self.actions.append(("screenshot",))
        return self.frame()

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.actions.append(("swipe", start, end, duration_ms))
        if self.state != "menu":
            self.strays.append(("swipe", start))
        elif (start, end) in SWIPES[True]:
            self.page = min(self.page + 1, len(self.pages) - 1)
        elif (start, end) in SWIPES[False]:
            self.page = max(self.page - 1, 0)

    def wheel(self, point: Point, notches: int) -> None:
        self.actions.append(("wheel", point, notches))
        if self.state == "selected" and notches < 0:
            self.zoomed = False

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))
        if self.state == "home" and point == OPEN_POINT:
            self.state, self.page = "menu", 0
        elif self.state == "menu" and point.x == 940:
            self._entry(point)
        elif self.state == "menu" and _near(point, MENU_X_POINT, 10):
            self.state = "selected" if self.tapped else "home"
            self.zoomed = self.tapped is not None
        elif self.state == "dialog" and point == CONFIRM_POINT:
            self._confirm()
        elif self.state == "dialog" and point == DIALOG_X_POINT:
            self.state = "menu"
        elif self.state == "selected" and not self.zoomed and _near(point, _grass(), 1):
            self.state, self.tapped = "home", None
        else:
            self.strays.append(("tap", point))

    def _entry(self, point: Point) -> None:
        page = read_page(mf.menu_frame(self.pages[self.page]))
        assert page is not None
        rows = [row for row in page.rows if row.top + 10 <= point.y < row.top + 28]
        if len(rows) == 1 and rows[0].name_id in DIALOGS:
            self.state, self.tapped = "dialog", rows[0].name_id
        else:
            self.strays.append(("entry", point))

    def _confirm(self) -> None:
        assert self.tapped is not None
        _, _, resource, price = DIALOGS[self.tapped]
        if self.after == "stays":
            return
        if self.after != "unpaid":
            setattr(
                self, {"dark_elixir": "dark"}.get(resource, resource), self._held(resource) - price
            )
            self.free -= 1
        self.state = {"village": "selected", "unknown": "unknown"}.get(self.after, "menu")
        self.zoomed = self.after == "village"

    def _held(self, resource: str) -> int:
        return {"gold": self.gold, "elixir": self.elixir, "dark_elixir": self.dark}[resource]

    @property
    def taps(self) -> list[Point]:
        return [a[1] for a in self.actions if a[0] == "tap"]

    @property
    def inputs(self) -> list[tuple]:
        return [a for a in self.actions if a[0] in ("tap", "swipe", "wheel")]


def _grass() -> Point:
    return ur.at("zo2", ur.DESELECT_POINT)


def _near(point: Point, target: Point, slack: int) -> bool:
    return abs(point.x - target.x) <= slack and abs(point.y - target.y) <= slack
