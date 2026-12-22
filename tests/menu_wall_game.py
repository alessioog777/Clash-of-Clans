"""``MenuGame`` with the walls of the menu, rebuilt from committed crops (no names).

``tests/data/menu/wall_bar_e07.png`` is Region(236, 455, 330, 257) of ``captures/en``
e07: the banner "Wall (Level 10)" and the bar of the wall the row "Wall x 273" selected
(Info, Select Row, Upgrade More; 250 000 gold, 250 000 elixir, the blue wall ring).
Checked by eye: no player name.

The game: a tap on the name of a wall row (the last page, ``menu_e01_p5``) selects a
wall: the menu stays, shows the row selected (``menu_e07_wall_sel``) and the bar left of
it (``bar``: ``e07``, ``smudged`` with the gold label's "2" painted over in white so the
price is not read, ``other_price`` with it painted over by its "5" (550 000),
``no_ring`` with the ring button painted over). The beige gold or elixir "Upgrade" opens
the wall dialog of e08 (level 11, 250 000; elixir: ``upgrade_rig.elixir_dialog``, or
with ``real_elixir`` the live elixir dialog of 17.12., 750 000, under the title of e08).
The confirm pays (no builder is taken) and leads to ``after`` as in ``MenuGame``; the
menu X with a wall selected leaves the zoomed village with it selected. Any other tap on
the bar is a stray.
"""

from dataclasses import dataclass

import frames
import menu_frames as mf
import menu_game as mg
import numpy as np
import upgrade_rig as ur

from cocbot.geometry import Frame, Point
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_menu_points import MENU_X_POINT
from cocbot.upgrade_menu_vision import read_page

BAR_AT = Point(236, 455)
WALL_PAGES = ("menu_e01_p1", "menu_e01_p2", "menu_e01_p3", "menu_e01_p5")
# The tap points of the two beige buttons and the ring (e07).
GOLD_BUTTON, ELIXIR_BUTTON, RING = Point(296, 659), Point(403, 659), Point(507, 660)
WALL_PRICE = 250_000
# The gold label's first digit ("2") and its second ("5"), in the bar crop.
_TWO = (slice(166, 177), slice(27, 34))
_FIVE = (slice(166, 177), slice(34, 41))


def wall_bar(bar: str = "e07") -> np.ndarray:
    crop = frames.data("menu/wall_bar_e07.png").copy()
    if bar == "smudged":
        crop[_TWO] = 255
    elif bar == "other_price":
        crop[_TWO] = crop[_FIVE]
    elif bar == "no_ring":
        crop[150:257, 228:318] = crop[150:257, 0:90][:, :1]
    return crop


def wall_frame(panel: str = "menu_e07_wall_sel", bar: str = "e07") -> Frame:
    frame = mf.menu_frame(panel)
    frames.put(frame, wall_bar(bar), BAR_AT)
    return frame


@dataclass
class WallGame(mg.MenuGame):
    pages: tuple[str, ...] = WALL_PAGES
    bar: str = "e07"
    # What the row tap shows: the bar ("bar") or a screen never seen there ("unknown").
    on_row: str = "bar"
    pay: str | None = None
    badge: int | None = None
    real_elixir: bool = False

    def frame(self) -> Frame:
        if self.tapped == "wall" and self.state in ("wall_bar", "dialog"):
            if self.once:
                return self.once.pop(0)
            if self.state == "wall_bar":
                return self.stamp(wall_frame(bar=self.bar))
            if self.pay != "elixir":
                frame = ur.dialog()
            elif self.real_elixir:
                frame = ur.dialog(lower="dialog_lower_elixir")
            else:
                frame = ur.elixir_dialog()
            return self.stamp(frame)
        return super().frame()

    def tap(self, point: Point) -> None:
        if self.tapped != "wall" or self.state not in ("wall_bar", "dialog"):
            super().tap(point)
            return
        self.actions.append(("tap", point))
        if self.state == "wall_bar" and point in (GOLD_BUTTON, ELIXIR_BUTTON):
            self.state = "dialog"
            self.pay = "gold" if point == GOLD_BUTTON else "elixir"
        elif self.state == "wall_bar" and mg._near(point, MENU_X_POINT, 10):
            self.state, self.zoomed = "selected", True
        elif self.state == "dialog" and point == CONFIRM_POINT:
            self._wall_confirm()
        elif self.state == "dialog" and point == DIALOG_X_POINT:
            self.state = "wall_bar"
        else:
            self.strays.append(("tap", point))

    def _entry(self, point: Point) -> None:
        page = read_page(mf.menu_frame(self.pages[self.page]))
        assert page is not None
        rows = [row for row in page.rows if row.top + 10 <= point.y < row.top + 28]
        if len(rows) == 1 and rows[0].name_id == "wall":
            self.tapped, self.badge = "wall", rows[0].badge
            self.state = "wall_bar" if self.on_row == "bar" else "unknown"
        else:
            super()._entry(point)

    def _wall_confirm(self) -> None:
        if self.after == "stays":
            return
        if self.after != "unpaid":
            assert self.pay is not None
            setattr(self, self.pay, self._held(self.pay) - WALL_PRICE)
        if self.after == "village":
            self.state, self.zoomed = "selected", True
        elif self.after == "unknown":
            self.state = "unknown"
        else:
            self.state = "wall_bar"
