"""Opening, reading and scrolling the panel behind the Build button of the night village."""

import logging

import cv2

from cocbot.geometry import Frame, Point, Region
from cocbot.night_hand import NightHand
from cocbot.night_layout import BUILD_BUTTON, TAB_BUILDERS, TAB_LAB, X_MENU
from cocbot.night_rows import NightRow, night_panel, read_night_page
from cocbot.night_vision import night_village_shown
from cocbot.state import Screen
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

BUILDERS, LAB = "builders", "lab"
TABS = {BUILDERS: ("tab_builders", TAB_BUILDERS), LAB: ("tab_lab", TAB_LAB)}
# The rows, without the bar at their right end.
LIST = Region(815, 55, 370, 595)
# Two looks at the list are the same below this mean difference.
SAME_LIST = 2.0
REST_S = 5.0
LOOK_S = 0.4
# About 30 rows, five to a swipe.
MAX_PAGES = 9


def _same(a: Frame, b: Frame) -> bool:
    return float(cv2.absdiff(LIST.crop(a), LIST.crop(b)).mean()) <= SAME_LIST


class NightMenu:
    def __init__(self, hand: NightHand) -> None:
        self.hand = hand

    def open(self, tab: str) -> None:
        """Show the list of ``tab``; ``NightEnd`` when it does not come up."""
        hand = self.hand
        if night_panel(hand.frame()) is None:
            hand.press("build", lambda frame: BUILD_BUTTON if night_village_shown(frame) else None)
            frame, shown = hand.wait(lambda frame: night_panel(frame) is not None)
            if not shown:
                hand.lost(frame, "the panel of the Build button did not open")
        if night_panel(hand.frame()) != tab:
            kind, at = TABS[tab]
            hand.press(kind, lambda frame: at if night_panel(frame) is not None else None)
            frame, shown = hand.wait(lambda frame: night_panel(frame) == tab)
            if not shown:
                hand.lost(frame, f"the list {tab} did not come up")

    def _rest(self) -> Frame:
        """The panel once two looks in a row show the same list."""
        hand = self.hand
        deadline = hand.clock() + REST_S
        last = hand.frame()
        while True:
            hand.sleep(LOOK_S)
            frame = hand.frame()
            if night_panel(frame) is None:
                hand.lost(frame, "the panel is not shown any more")
            if _same(last, frame) or hand.clock() >= deadline:
                return frame
            last = frame

    def _scroll(self, kind: str, before: Frame) -> Frame | None:
        """The list after one swipe; None when it did not move (its end)."""
        if self.hand.tapper.left(kind) <= 0:
            return None
        self.hand.tapper.swipe(kind)
        after = self._rest()
        return None if _same(before, after) else after

    def _top(self) -> Frame:
        frame = self._rest()
        for _ in range(MAX_PAGES):
            moved = self._scroll("list_up", frame)
            if moved is None:
                break
            frame = moved
        return frame

    def listing(self) -> list[NightRow]:
        """Every row of the list, from its top to its end, each once."""
        rows: dict[tuple[object, ...], NightRow] = {}
        frame: Frame | None = self._top()
        for _ in range(MAX_PAGES):
            for row in read_night_page(frame):
                rows.setdefault(row.key, row)
            frame = self._scroll("list_down", frame)
            if frame is None:
                break
        log.info(format_event("night_list", rows=len(rows)))
        return list(rows.values())

    def press_row(self, key: tuple[object, ...]) -> bool:
        """Tap the row that reads exactly as before; False when it is not found."""

        def find(frame: Frame) -> Point | None:
            if night_panel(frame) is None:
                return None
            hits = [row.tap for row in read_night_page(frame) if row.key == key]
            return hits[0] if len(hits) == 1 else None

        frame: Frame | None = self._top()
        for _ in range(MAX_PAGES):
            if find(frame) is not None:
                return self.hand.press("row", find) is not None
            frame = self._scroll("list_down", frame)
            if frame is None:
                return False
        return False

    def close(self) -> None:
        hand = self.hand
        if hand.screen(hand.frame()) is Screen.NIGHT_MENU:
            at = lambda frame: X_MENU if night_panel(frame) is not None else None  # noqa: E731
            hand.close("x_menu", at, Screen.NIGHT_VILLAGE)
