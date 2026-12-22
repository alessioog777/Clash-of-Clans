"""The long list of live 22.12. (27 rows, the town hall in its middle), and an offline game.

``tests/data/menu/menu_long27_p1`` .. ``_p8`` are the panel strips (x 808..1199) of eight
pages taken with the bot's own swipes (``captures/en/more/20261222-1313*_pg1`` ..
``pg8``); pages 6, 7 and 8 are the end of the list. ``menu_touch89_elixir27`` is another
"Wall x 89" row at y 445 (21.12.). Checked by eye: no player name in any of them.

``LongGame``: the menu opens on page 1, a swipe moves one page. A wall row that is tapped
shows its page with a white border drawn around the row (as the game marks it) and a bar
of ``menu_live_walls``: badge 11 the level 10 bar without a ring button (250 000), badge
13 the level 12 bar with one (``rings``) or with it painted over. The confirm pays and the
same page is shown again (its counts are pixels and stay); a ring takes the row "Wall"
(badge 13, one wall) off the list: the rows above it move down.
"""

from dataclasses import dataclass, field

import frames
import menu_game as mg
import menu_live_walls as lw
import menu_rig as rig

from cocbot.geometry import Frame, Point
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_menu_points import MENU_X_POINT, RING_CONFIRM_POINT, RING_USE_POINT
from cocbot.upgrade_menu_vision import MenuRow, read_page

LONG = tuple(f"menu_long27_p{n}" for n in range(1, 9))
TOUCH = "menu_touch89_elixir27"
# The index of the first page at the end of the list.
END = 5
PRICE = 250_000


def rows_of(name: str) -> tuple[MenuRow, ...]:
    return read_page(rig.panel(name)).rows


def bordered(frame: Frame, row: MenuRow) -> Frame:
    """``frame`` with the white border of a selected row around ``row``."""
    top, bottom = row.top - 3, row.bottom + 3
    frame[top : top + 3, 812:1194] = 255
    frame[bottom - 2 : bottom + 1, 812:1194] = 255
    return frame


def without_the_top_wall(frame: Frame) -> Frame:
    """The end page once the one wall of its "Wall" row (262..319) is upgraded: the row is
    gone, the three rows above it lie one row lower, the Spring Trap of page 5 above."""
    out = frame.copy()
    out[122:324] = frame[57:259]
    out[55:122] = rig.panel(LONG[4])[169:236]
    return out


@dataclass
class LongGame(mg.MenuGame):
    pages: tuple[str, ...] = LONG
    gold: int = 14_000_000
    elixir: int = 13_693_126
    free: int = 1
    # Wall rings owned; and used.
    rings: int = 0
    used: int = 0
    row: MenuRow | None = None
    paid: list[int] = field(default_factory=list)

    def _panel(self) -> Frame:
        frame = rig.panel(self.pages[self.page])
        return without_the_top_wall(frame) if self.used and self.page >= END else frame

    def frame(self) -> Frame:
        if self.once or self.state in ("home", "selected"):
            return super().frame()
        if self.state == "menu":
            return self.stamp(self._panel())
        assert self.row is not None
        badge = self.row.badge
        if self.state == "bar":
            frame = bordered(self._panel(), self.row)
            crop = lw.crop("ring_bar" if badge == 13 else "th_bar").copy()
            if badge == 13 and not self.rings:
                crop[150:257, 228:318] = crop[150:257, 0:90][:, :1]
            frames.put(frame, crop, lw.BAR_AT)
        elif self.state == "use":
            frame = lw.panel("ring_use_panel")
            frames.put(frame, lw.crop("ring_use"), lw.USE_AT)
        else:
            frame = rig.panel(self.pages[self.page])
            frames.put(frame, lw.crop("ring_dlg" if badge == 13 else "th_dlg"), lw.DLG_AT)
        return self.stamp(frame)

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.actions.append(("swipe", start, end, duration_ms))
        if self.state != "menu":
            self.strays.append(("swipe", start))
        elif start.y > end.y:
            self.page = min(self.page + 1, len(self.pages) - 1)
        else:
            self.page = max(min(self.page, END) - 1, 0)

    def tap(self, point: Point) -> None:
        state, row = self.state, self.row
        if state == "home" or state == "selected":
            super().tap(point)
            return
        self.actions.append(("tap", point))
        if state in ("menu", "bar") and mg._near(point, MENU_X_POINT, 10):
            self.state, self.zoomed = ("selected", True) if self.tapped else ("home", False)
        elif state in ("menu", "bar") and point.x == 940:
            self._entry(point)
        elif state == "bar" and row.badge == 11 and point == lw.BARE_GOLD:
            self.state, self.pay = "dialog", "gold"
        elif state == "bar" and row.badge == 11 and point == lw.BARE_ELIXIR:
            self.state, self.pay = "dialog", "elixir"
        elif state == "bar" and row.badge == 13 and self.rings and point == lw.RING_BUTTON:
            self.state = "ring_dialog"
        elif state == "ring_dialog" and point == RING_CONFIRM_POINT:
            self.state = "use"
        elif state == "use" and point == RING_USE_POINT:
            self.rings, self.used, self.state = self.rings - 1, self.used + 1, "menu"
        elif state == "dialog" and point == CONFIRM_POINT:
            setattr(self, self.pay, getattr(self, self.pay) - PRICE)
            self.paid.append(PRICE)
            self.state = "menu"
        elif state == "dialog" and point == DIALOG_X_POINT:
            self.state = "bar"
        else:
            self.strays.append(("tap", point))

    def _entry(self, point: Point) -> None:
        rows = read_page(self._panel()).rows
        found = [row for row in rows if row.top + 10 <= point.y < row.top + 28]
        if len(found) == 1 and found[0].name_id == "wall" and found[0].badge in (11, 13):
            self.row, self.tapped, self.state = found[0], "wall", "bar"
        else:
            self.strays.append(("entry", found[0].name_id if found else point))
