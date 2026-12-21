"""The only path from lab research to ``device.tap`` and ``device.swipe`` inside the menu.

The builder menu is opened and closed by ``upgrade_menu_tap.MenuTapper`` (the builder
face, the menu's X) and ``upgrade_menu_home.MenuHome``; everything on the other tabs goes
through ``ResearchTapper``. It takes no coordinate from its caller: it is named a target
(the lab tab, the builders tab, a page of the lab's list, the entry of a row with a
signature) and finds the point itself. Every input passes the same gates as the menu's:

1. ``KINDS``: the bands each kind's point must lie in; ``check_lab_point`` refuses any
   other point (``UpgradeError``): nothing left of the panel, never the forge or the
   locked tab, the filter, the title, the price and icon columns (a tab kind may lie in
   the tab strip, nothing else may).
2. Frame A is taken and checked (the panel open and lit, the right tab shown, the
   target found); frame B is taken right before the send and checked again.
3. Rows: an entry is tapped only on a row whose name the whitelist read, proven idle,
   without a gem, fully visible with a margin to both list edges (``entry_problem``),
   on its name. A swipe's start, end and path keep off every row that is cut, selected,
   with a gem or not proven idle; a row of an unknown unit with the idle layout is
   plain enough to swipe over (it is never tapped).
4. The budget of the kind and of the call (``LAB_BUDGETS``, ``LAB_MAX_INPUTS``) and the
   limiter (one input per target every ``KEY_INTERVAL_S``).
5. The research dialog's red X (``research_x``, ``DIALOG_X_POINT``): only on frames A and
   B that show it (``research_dialog.x_shown``), before or after the confirm. The confirm
   itself is ``MenuTapper.confirm`` (once per call); nothing else of a dialog is tapped
   here, least of all its "Finish Now" with gems.
"""

import logging
from collections.abc import Callable, Mapping, Sequence

from cocbot.device import Device, sends_input
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame, Point, Region
from cocbot.handlers import TapLimiter
from cocbot.research_dialog import x_shown
from cocbot.research_layout import (
    BUILDERS,
    BUILDERS_TAB_BOX,
    BUILDERS_TAB_POINT,
    FORGE_AND_LOCKED,
    LAB,
    LAB_TAB_BOX,
    LAB_TAB_POINT,
    LIST_BAND,
    TAB_NAMES,
    TAB_SLACK,
)
from cocbot.research_vision import ResearchPage, read_research_page, shown_tab
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_layout import CONFIRM_AREA, DIALOG_FORBIDDEN, DIALOG_X_POINT, FRAME
from cocbot.upgrade_menu_layout import LIST_BOTTOM, LIST_TOP, PANEL, RowKind
from cocbot.upgrade_menu_points import (
    ENTRY_MARGIN,
    NAME_COLUMN,
    PANEL_FORBIDDEN,
    SWIPE_MARGIN,
    SWIPE_MS,
)
from cocbot.upgrade_menu_tap import ROW_SAME_PX, SWIPES, entry_point, entry_problem, point_on_rows
from cocbot.upgrade_menu_vision import MenuRow
from cocbot.upgrade_tap import KEY_INTERVAL_S, TOO_SOON, Outcome, TapRecord
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.research")


def _around(point: Point, box: Region) -> Region:
    x0 = max(point.x - TAB_SLACK, box.x)
    y0 = max(point.y - TAB_SLACK, box.y)
    x1 = min(point.x + TAB_SLACK + 1, box.x + box.w)
    y1 = min(point.y + TAB_SLACK + 1, box.y + box.h)
    return Region(x0, y0, x1 - x0, y1 - y0)


KINDS: Mapping[str, Region] = {
    "lab_tab": _around(LAB_TAB_POINT, LAB_TAB_BOX),
    "builders_tab": _around(BUILDERS_TAB_POINT, BUILDERS_TAB_BOX),
    "lab_page": LIST_BAND,
    "lab_entry": LIST_BAND,
    "research_x": Region(DIALOG_X_POINT.x - TAB_SLACK, DIALOG_X_POINT.y - TAB_SLACK, 25, 25),
}
TAB_KINDS = ("lab_tab", "builders_tab")
# The tabs this tapper may tap: the kind and the point of each. The forge is not one.
TAB_TARGETS: Mapping[int, tuple[str, Point]] = {
    BUILDERS: ("builders_tab", BUILDERS_TAB_POINT),
    LAB: ("lab_tab", LAB_TAB_POINT),
}
# Inputs of each kind one call may send, and of all kinds together. Code, not config.
LAB_BUDGETS: Mapping[str, int] = {
    "lab_tab": 1,
    "builders_tab": 2,
    # Eight pages to read the list to its end, four back to the chosen row.
    "lab_page": 12,
    "lab_entry": 1,
    "research_x": 1,
}
LAB_MAX_INPUTS = 17


def _inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def check_lab_point(kind: str, p: Point) -> Point:
    """``p`` when an input of ``kind`` may go there; else ``UpgradeError``."""
    band = KINDS.get(kind)
    if band is None:
        raise UpgradeError(f"the lab tapper has no input kind {kind!r}")
    where = f"{kind}: point ({p.x}, {p.y})"
    if (
        type(p.x) is not int
        or type(p.y) is not int
        or not _inside(p, Region(0, 0, FRAME.width, FRAME.height))
    ):
        raise UpgradeError(f"{where} is outside the {FRAME} frame")
    if not _inside(p, band):
        raise UpgradeError(f"{where} is outside the band of {kind}")
    if p.x < PANEL.x:
        raise UpgradeError(f"{where} lies left of the panel while the menu is open")
    areas = {"forge_and_locked": FORGE_AND_LOCKED, **PANEL_FORBIDDEN}
    if kind in TAB_KINDS:
        del areas["tabs"]
    if kind == "research_x":
        # The dialog covers the panel (its X lies over the panel's title and price
        # column): only the dialog's own buttons are kept off.
        areas = {**DIALOG_FORBIDDEN, "confirm": CONFIRM_AREA}
    for area, region in areas.items():
        if _inside(p, region):
            raise UpgradeError(f"{where} lies in the forbidden area {area}")
    return p


def lab_untouchable(row: MenuRow) -> str:
    """Why a swipe must keep off ``row`` ("" for a plain row or a section header)."""
    if row.kind is RowKind.HEADER:
        return ""
    checks = (
        (row.partial, "cut"),
        (row.selected, "selected"),
        (row.has_gem, "gem"),
        (row.busy is not False, "not proven idle"),
        (row.locked is not False, "not proven unlocked"),
    )
    return next((why for bad, why in checks if bad), "")


def lab_swipe_problem(start: Point, end: Point, rows: Sequence[MenuRow]) -> str:
    """Why this swipe must not be sent over these rows ("" when it may)."""
    if start.x != end.x or not NAME_COLUMN[0] <= start.x < NAME_COLUMN[1]:
        return "the swipe leaves the name column"
    low, high = sorted((start.y, end.y))
    if low < LIST_TOP + ENTRY_MARGIN or high > LIST_BOTTOM - ENTRY_MARGIN:
        return "the swipe reaches an edge of the list"
    for row in rows:
        why = lab_untouchable(row)
        if why and row.top - SWIPE_MARGIN <= high and low <= row.bottom + SWIPE_MARGIN:
            return f"the swipe crosses a row that is {why} at y {row.top}..{row.bottom}"
    return ""


class ResearchTapper:
    """One instance per call; ``taps`` is everything it sent, in order."""

    def __init__(
        self, device: Device, classifier: ScreenClassifier, clock: Callable[[], float]
    ) -> None:
        self._device = device
        self._classifier = classifier
        self._clock = clock
        self._limiter = TapLimiter(KEY_INTERVAL_S)
        self._used: dict[str, int] = {}
        self.taps: list[TapRecord] = []

    def shot(self) -> Frame:
        return self._device.screenshot()

    def screen(self, frame: Frame) -> Screen:
        return self._classifier.classify(frame).screen

    def remaining(self, kind: str) -> int:
        return LAB_BUDGETS[kind] - self._used.get(kind, 0)

    def _send(self, kind: str, target: str, point: Point, end: Point | None = None) -> Outcome:
        point = check_lab_point(kind, point)
        if end is not None:
            end = check_lab_point(kind, end)
        if self._used.get(kind, 0) >= LAB_BUDGETS[kind]:
            raise UpgradeError(f"the budget of this call for {kind!r} is used up")
        if len(self.taps) >= LAB_MAX_INPUTS:
            raise UpgradeError(f"this call has sent its {LAB_MAX_INPUTS} lab inputs")
        now = self._clock()
        if not self._limiter.allow(f"{kind}:{target}", now):
            log.info(format_event("lab_tap_withheld", kind=kind, why=TOO_SOON))
            return Outcome(False, TOO_SOON, withheld=True)
        self._used[kind] = self._used.get(kind, 0) + 1
        if end is None:
            self._device.tap(point)
        else:
            self._device.swipe(point, end, SWIPE_MS)
        self.taps.append(TapRecord(kind, target, point, Screen.BUILDER_MENU, now))
        verb = "tap" if end is None else "swipe"
        event = f"lab_{verb}" if sends_input(self._device) else f"lab_would_{verb}"
        log.info(format_event(event, kind=kind, target=target, x=point.x, y=point.y))
        return Outcome(True)

    @staticmethod
    def _withheld(kind: str, why: str) -> Outcome:
        log.info(format_event("lab_tap_withheld", kind=kind, why=why))
        return Outcome(False, f"frame B: {why}", withheld=True)

    def _twice(self, kind: str, check: Callable[[Frame], str]) -> str:
        """ "" when ``check`` passes on frames A and B; else why not (B: logged)."""
        for index in range(2):
            why = check(self.shot())
            if why:
                if index:
                    self._withheld(kind, why)
                    return f"frame B: {why}"
                return why
        return ""

    # -- the tabs --------------------------------------------------------------------

    def tab(self, index: int) -> Outcome:
        """Tap the builders or the lab tab while the panel shows another tab."""
        kind, point = TAB_TARGETS[index]
        check_lab_point(kind, point)

        def check(frame: Frame) -> str:
            shown = shown_tab(frame)
            if shown is None:
                return "the menu's panel is not open and lit"
            if shown == index:
                return f"the {TAB_NAMES[index]} tab is shown already"
            return ""

        why = self._twice(kind, check)
        if why:
            return Outcome(False, why, withheld=why.startswith("frame B"))
        return self._send(kind, TAB_NAMES[index], point)

    # -- the lab's list --------------------------------------------------------------

    def _page(self, frame: Frame) -> tuple[ResearchPage | None, str]:
        page = read_research_page(frame)
        return (page, "") if page is not None else (None, "the lab tab is not open and lit")

    def page(self, *, forward: bool) -> Outcome:
        """Swipe the lab's list one page on the first path of ``SWIPES`` that keeps off
        every row not plain, on frames A and B."""
        paths = SWIPES[forward]
        path: tuple[Point, Point] | None = None
        for index in range(2):
            page, why = self._page(self.shot())
            if page is not None:
                if path is None:
                    problems = [lab_swipe_problem(*p, page.rows) for p in paths]
                    path = next((p for p, w in zip(paths, problems, strict=True) if not w), None)
                    why = "" if path is not None else problems[0]
                else:
                    why = lab_swipe_problem(*path, page.rows)
            if why:
                return Outcome(False, why) if index == 0 else self._withheld("lab_page", why)
        assert path is not None
        return self._send("lab_page", "forward" if forward else "back", *path)

    def _entry(self, signature: tuple[object, ...]) -> tuple[MenuRow | None, str]:
        page, why = self._page(self.shot())
        if page is None:
            return None, why
        rows = [row for row in page.rows if not row.partial and row.signature() == signature]
        if len(rows) != 1:
            return None, f"{len(rows)} rows show the signature"
        row = rows[0]
        if row.kind is not RowKind.BUILDING or row.name_id is None:
            return None, "the row's unit is not read"
        why = entry_problem(row) or point_on_rows(entry_point(row), page.rows, row)
        return (row, "") if not why else (None, why)

    def entry(self, signature: tuple[object, ...]) -> Outcome:
        """Tap the name of the one row with ``signature`` (``MenuRow.signature``)."""
        first, why = self._entry(signature)
        if first is None:
            return Outcome(False, why)
        second, why = self._entry(signature)
        if second is None:
            return self._withheld("lab_entry", why)
        if abs(second.top - first.top) > ROW_SAME_PX:
            return self._withheld("lab_entry", "the row moved")
        target = f"{second.name_id}:{second.badge}:{second.price}"
        return self._send("lab_entry", target, entry_point(second))

    # -- the research dialog ---------------------------------------------------------

    def close_dialog(self) -> Outcome:
        """Tap the red X of the research dialog (asking or upgrading) on frames A and B."""
        check_lab_point("research_x", DIALOG_X_POINT)
        why = self._twice("research_x", lambda f: "" if x_shown(f) else "no dialog X is shown")
        if why:
            return Outcome(False, why, withheld=why.startswith("frame B"))
        return self._send("research_x", "dialog_x", DIALOG_X_POINT)
