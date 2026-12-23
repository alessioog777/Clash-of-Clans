"""An offline game of a whole row of walls bought at once, from the real frames of 22.12.

Crops of ``captures/en/more/20261222-*`` (checked by eye: no name in any of them), all in
``tests/data/menu``:

- ``walls/row_sel_bar``: Region(236, 455, 330, 257) of 153841 wsel, the bar of one wall
  ("Info", "Select Row", "Upgrade More", 250 000 gold, 250 000 elixir), a wizard tower in
  front of its banner; ``walls/row_sel_panel``: its list (x 808..1199), "Wall x 89" selected;
- ``walls/row_row_bar``: Region(236, 505, 330, 165) of 153854 wrow, the bar of the row of 14
  ("Rotate Row", 3 500 000 gold, 3 500 000 elixir);
- ``walls/row_dlg_gold35`` and ``_gold40``: Region(328, 203, 545, 340) of 153913 wbuy and
  154101 w5, "Upgrade Walls ... for 3500000 Gold?" and "... 4000000 Gold?";
- ``menu_row_jump_top``: the list (x 808..1199) of 153930 wdone, right after "Okay": it
  jumped to its top.

COMPOSED, never captured: the dialog for elixir (``elixir_dialog``: the word "Elixir" of
another window in the same font put in the place of "Gold").

``RowGame`` is ``LongGame`` with that bar for the "Wall x 89" row. ``jump``: what brings the
list to its top: a row ("row", live 22.12.), any wall ("any").
"""

from dataclasses import dataclass

import cv2
import frames
import menu_game as mg
import menu_live_walls as lw
import menu_long_game as long
import numpy as np

from cocbot.geometry import Frame, Point
from cocbot.upgrade_menu_points import ROW_CANCEL_POINT, ROW_OKAY_POINT
from cocbot.vision import TEMPLATES_DIR

JUMP = "menu_row_jump_top"
ROW_BAR_AT, ROW_DLG_AT = Point(236, 505), Point(328, 203)
SELECT_ROW, ROTATE_ROW, UPGRADE_MORE = Point(402, 561), Point(294, 608), Point(508, 561)
ROW_GOLD, ROW_ELIXIR = Point(403, 624), Point(509, 624)
TOTAL, WALLS = 3_500_000, 14


def elixir_dialog() -> Frame:
    """COMPOSED: "3500000 Gold?" of the real dialog turned into "3500000 Elixir?"."""
    out = lw.crop("row_dlg_gold35").copy()
    word = cv2.imread(str(TEMPLATES_DIR / "menu" / "row_word_elixir.png"), cv2.IMREAD_GRAYSCALE)
    line = slice(350 - ROW_DLG_AT.y, 366 - ROW_DLG_AT.y)
    x = 675 - ROW_DLG_AT.x
    mark = out[line, x + 42 : x + 53].copy()
    paper = out[300 - ROW_DLG_AT.y, 400 - ROW_DLG_AT.x].copy()
    out[line, x : x + 70] = paper
    ink = word.astype(np.float32)[:, :, None] / 255
    out[line, x : x + word.shape[1]] = (paper * (1 - ink) + 45.0 * ink).astype(np.uint8)
    out[line, x + word.shape[1] + 2 : x + word.shape[1] + 13] = mark
    return out


def one_wall_frame() -> Frame:
    frame = lw.panel("row_sel_panel")
    frames.put(frame, lw.crop("row_sel_bar"), lw.BAR_AT)
    return frame


def row_frame() -> Frame:
    frame = lw.panel("row_sel_panel")
    frames.put(frame, lw.crop("row_row_bar"), ROW_BAR_AT)
    return frame


def dialog_frame(crop: Frame) -> Frame:
    frame = lw.panel("ring_use_panel")
    frames.put(frame, crop, ROW_DLG_AT)
    return frame


@dataclass
class RowGame(long.LongGame):
    jump: str = "row"
    # The bar of the selected row; the dialog (None: the one that belongs to the button).
    row_bar: Frame | None = None
    dialog: Frame | None = None
    # What "Okay" takes; whether a tap on the list leads from the row back to one wall.
    takes: int = TOTAL
    leads_back: bool = True
    # The tap on the other wall row brings the list to its top (live 23.12.).
    jump_back: bool = False
    select_row: bool = True

    def frame(self) -> Frame:
        if self.once or self.state not in ("bar", "row", "dialog", "row_dialog"):
            return super().frame()
        assert self.row is not None
        if self.state == "dialog":
            frame = self._panel()
            frames.put(frame, lw.crop("th_dlg" if self.pay == "gold" else "w10_dlg"), lw.DLG_AT)
            return self.stamp(frame)
        if self.state == "row_dialog":
            asked = lw.crop("row_dlg_gold35") if self.pay == "gold" else elixir_dialog()
            return self.stamp(dialog_frame(asked if self.dialog is None else self.dialog))
        if self.state == "bar" and self.row.badge != 11:
            return super().frame()
        frame = long.bordered(self._panel(), self.row)
        if self.state == "bar":
            crop = lw.crop("row_sel_bar").copy()
            if not self.select_row:
                crop[74:150, 120:212] = crop[100, 212]
            frames.put(frame, crop, lw.BAR_AT)
        else:
            crop = lw.crop("row_row_bar") if self.row_bar is None else self.row_bar
            frames.put(frame, crop, ROW_BAR_AT)
        return self.stamp(frame)

    def tap(self, point: Point) -> None:
        state = self.state
        if state == "dialog":
            super().tap(point)
            if self.state == "menu" and self.jump == "any":
                self._to_top()
            return
        own = {
            "bar": {SELECT_ROW: "row"} if self.row is not None and self.row.badge == 11 else {},
            "row": {ROW_GOLD: "row_dialog", ROW_ELIXIR: "row_dialog"},
            "row_dialog": {ROW_CANCEL_POINT: "row", ROW_OKAY_POINT: "menu"},
        }.get(state, {})
        hit = next((p for p in own if mg._near(point, p, 4)), None)
        if hit is not None:
            self.actions.append(("tap", point))
            self.state = own[hit]
            if state == "row":
                self.pay = "gold" if hit == ROW_GOLD else "elixir"
            elif hit == ROW_OKAY_POINT:
                setattr(self, self.pay, getattr(self, self.pay) - self.takes)
                self.paid.append(self.takes)
                if self.jump:
                    self._to_top()
        elif state == "row" and point.x == 940:
            self.actions.append(("tap", point))
            if self.leads_back:
                self._entry(point)
                if self.jump_back and self.row is not None and self.row.badge != 11:
                    # The capture of the jump shows no bar: no wall is selected any more.
                    self.state, self.row = "menu", None
                    self._to_top()
        elif state == "row" and mg._near(point, mg.MENU_X_POINT, 10):
            self.state = "bar"
            super().tap(point)
        elif state in ("row", "row_dialog"):
            self.actions.append(("tap", point))
            self.strays.append(("tap", point))
        else:
            super().tap(point)

    def _entry(self, point: Point) -> None:
        rows = long.read_page(self._panel()).rows
        found = [row for row in rows if row.top + 10 <= point.y < row.top + 28]
        if len(found) == 1 and found[0].name_id == "wall" and found[0].badge == 12:
            self.row, self.tapped, self.state = found[0], "wall", "bar"
        else:
            super()._entry(point)

    def _to_top(self) -> None:
        self.pages, self.page = (JUMP, *long.LONG[1:]), 0

    def tapped_near(self, spot: Point) -> int:
        return sum(1 for t in self.taps if mg._near(t, spot, 30) and t.x < 808)
