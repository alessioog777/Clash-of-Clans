"""An offline game of the walls bought from the builder menu on 21.12., from real crops.

``tests/data/menu/walls`` holds crops of ``captures/en/wall`` (checked by eye: list rows,
a wall's bar, a dialog or the ring window, no name):

- ``*_list*``, ``*_sel*``, ``*_after``, ``ring_use_panel``: the panel strip (x 808..1199)
  of a menu frame (``_sel``: with the tapped wall row selected);
- ``*_bar*``: Region(236, 455, 330, 257), the banner and the bar of the selected wall;
- ``*_dlg*``: Region(57, 22, 1093, 706), the wall dialog;
- ``ring_use``: Region(332, 215, 536, 312), "Upgrade Wall! Use 1x Wall Ring ...".

Scenes: ``LIVE`` the hand-run of 21.12. 15:32..15:33 (elixir, three walls: the two of
level 9 at 100 000, then one of level 10 at 250 000; the bar of the second wall is the
first one's, whose elixir price the reader misses on the live frame); ``RING`` one wall
ring on the "Wall x 3" level 12 row (15:21..15:22); ``W10`` the bar without rings (no
ring left: the beige buttons further right) and its elixir purchase (15:29); ``TH`` the
"Wall x 211" row (level 11) right above the town hall row, selected, its bar without
rings and its gold purchase (live 21.12. 20:25..20:26: the row read before the fix).

A ``Step`` is one wall: the menu before it, what the row tap shows, the dialog, the menu
after it. The counters are written into the last pixel row (``menu_game``).
"""

from dataclasses import dataclass, field

import frames
import menu_game as mg
import numpy as np

from cocbot.geometry import Frame, Point
from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_points import RING_CONFIRM_POINT, RING_USE_POINT
from cocbot.upgrade_menu_vision import read_page

BAR_AT = Point(236, 455)
DLG_AT = Point(57, 22)
USE_AT = Point(332, 215)
# The beige buttons with rings owned (e07) and without any (w10), the ring button.
RING_GOLD, RING_ELIXIR, RING_BUTTON = Point(296, 659), Point(403, 659), Point(507, 657)
BARE_GOLD, BARE_ELIXIR = Point(350, 659), Point(456, 659)
RING_CONFIRM, RING_USE, CONFIRM = RING_CONFIRM_POINT, RING_USE_POINT, CONFIRM_POINT


@dataclass(frozen=True)
class Step:
    menu: str
    badge: int
    sel: str
    bar: str
    dialog: str
    price: int
    after: str
    ring: bool = False
    pay: str = "elixir"


LIVE = (
    Step("live_list0", 10, "live_sel0", "live_bar0", "live_dlg0", 100_000, "live_list1"),
    Step("live_list1", 10, "live_sel1", "live_bar0", "live_dlg1", 100_000, "live_list2"),
    Step("live_list2", 11, "live_sel2", "live_bar2", "live_dlg2", 250_000, "live_list2"),
)
RING = (Step("ring_list", 13, "ring_sel", "ring_bar", "ring_dlg", 0, "ring_after", True),)
W10 = (Step("w10_list", 11, "w10_sel", "w10_bar", "w10_dlg", 250_000, "w10_after"),)
TH = (Step("th_list", 11, "th_sel", "th_bar", "th_dlg", 250_000, "th_after", pay="gold"),)


def crop(name: str) -> Frame:
    return frames.data(f"menu/walls/{name}.png")


def panel(name: str) -> Frame:
    frame = np.zeros((750, 1200, 3), np.uint8)
    frame[:, 808:] = crop(name)
    return frame


@dataclass
class LiveWallGame:
    steps: tuple[Step, ...] = LIVE
    elixir: int = 13_300_000
    gold: int = 13_588_516
    dark: int = 240_000
    free: int = 1
    total: int = 5
    # "menu", "bar", "dialog", "ring_dialog", "ring_use"
    state: str = "menu"
    step: int = 0
    done: bool = False
    actions: list[tuple] = field(default_factory=list)
    strays: list[tuple] = field(default_factory=list)
    size = frames.SIZE

    @property
    def current(self) -> Step:
        return self.steps[min(self.step, len(self.steps) - 1)]

    def frame(self) -> Frame:
        step = self.current
        if self.state == "menu":
            frame = panel(step.after if self.done else step.menu)
        elif self.state == "bar":
            frame = panel(step.sel)
            frames.put(frame, crop(step.bar), BAR_AT)
        elif self.state in ("dialog", "ring_dialog"):
            frame = np.zeros((750, 1200, 3), np.uint8)
            frames.put(frame, crop(step.dialog), DLG_AT)
        else:  # the ring window over the dimmed menu
            frame = panel("ring_use_panel")
            frames.put(frame, crop("ring_use"), USE_AT)
        return mg.MenuGame.stamp(self, frame)  # type: ignore[arg-type]

    def screenshot(self) -> Frame:
        self.actions.append(("screenshot",))
        return self.frame()

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.actions.append(("swipe", start, end, duration_ms))
        self.strays.append(("swipe", start))

    def wheel(self, point: Point, notches: int) -> None:
        self.actions.append(("wheel", point, notches))
        self.strays.append(("wheel", point))

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))
        step = self.current
        buttons = (RING_ELIXIR, RING_GOLD) if step.ring else (BARE_ELIXIR, BARE_GOLD)
        if self.state == "menu" and point.x == 940 and not self.done:
            page = read_page(panel(step.menu))
            assert page is not None
            rows = [row for row in page.rows if row.top + 10 <= point.y < row.top + 28]
            if len(rows) == 1 and rows[0].name_id == "wall" and rows[0].badge == step.badge:
                self.state = "bar"
                return
        elif self.state == "bar" and point in buttons:
            self.state = "dialog"
            return
        elif self.state == "bar" and step.ring and point == RING_BUTTON:
            self.state = "ring_dialog"
            return
        elif self.state == "dialog" and point == CONFIRM_POINT and not step.ring:
            setattr(self, step.pay, getattr(self, step.pay) - step.price)
            self._next()
            return
        elif self.state == "ring_dialog" and point == RING_CONFIRM_POINT:
            self.state = "ring_use"
            return
        elif self.state == "ring_use" and point == RING_USE_POINT:
            self._next()
            return
        self.strays.append(("tap", point))

    def _next(self) -> None:
        self.state = "menu"
        if self.step + 1 < len(self.steps):
            self.step += 1
        else:
            self.done = True

    @property
    def taps(self) -> list[Point]:
        return [a[1] for a in self.actions if a[0] == "tap"]
