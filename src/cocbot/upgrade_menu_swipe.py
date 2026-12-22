"""Where a page swipe of the builder menu may be sent (``upgrade_menu_tap.MenuTapper.page``).

A swipe's start, end and whole path keep SWIPE_MARGIN off every row that is not plain
(``untouchable``: new, unknown, busy, locked, selected, cut, with a gem, the town hall).
A page is swiped on the first of the fixed paths (``SWIPES``) that does. When none does,
``free_path`` looks for a span of the name column that lies on plain rows only (rows and
headers read on this page, a gap of at most ROW_GAP_MAX between two of them) and keeps
off every untouchable row: the longest one, at most SWIPE_SPAN_MAX long, is swiped when
it is at least SWIPE_SPAN_MIN long. Live 22.12.: a blue "New" row (Squad Barracks) at
333..390 between an unknown row above and below crossed every fixed path, and the list
was never read; the plain rows 399..547 (Archer Tower, header, Minion Prince) below it
move the list by about 148 px. A shorter swipe moves the list less: the pages still
overlap by at least one row, which ``upgrade_menu_listing.union_pages`` joins.
"""

from collections.abc import Sequence

from cocbot.geometry import Point
from cocbot.upgrade_menu_layout import LIST_BOTTOM, LIST_TOP, RowKind
from cocbot.upgrade_menu_points import (
    ENTRY_MARGIN,
    NAME_COLUMN,
    SWIPE_BACK,
    SWIPE_BACK_BOTTOM,
    SWIPE_BACK_HIGH,
    SWIPE_BACK_LOW,
    SWIPE_BACK_SHORT,
    SWIPE_FORWARD,
    SWIPE_FORWARD_BOTTOM,
    SWIPE_FORWARD_HIGH,
    SWIPE_FORWARD_LOW,
    SWIPE_FORWARD_SHORT,
    SWIPE_MARGIN,
    SWIPE_X,
)
from cocbot.upgrade_menu_vision import MenuRow

# The paths of a page swipe, in the order they are tried (``upgrade_menu_points``).
SWIPES = {
    True: (
        SWIPE_FORWARD,
        SWIPE_FORWARD_HIGH,
        SWIPE_FORWARD_LOW,
        SWIPE_FORWARD_BOTTOM,
        SWIPE_FORWARD_SHORT,
    ),
    False: (SWIPE_BACK, SWIPE_BACK_HIGH, SWIPE_BACK_LOW, SWIPE_BACK_BOTTOM, SWIPE_BACK_SHORT),
}
# A free span is swiped only when it is this long (the short path of 19.12. was 108 px
# and moved the list by 101 px); a longer one is cut to the length of the fixed path.
SWIPE_SPAN_MIN = 100
SWIPE_SPAN_MAX = 260
# Two plain rows this close (the gap between two rows is 8 px, a header touches its
# rows) count as one stretch: a wider gap may hide a row that was not read as a box.
ROW_GAP_MAX = 10


def untouchable(row: MenuRow) -> str:
    """Why a swipe must keep off ``row`` ("" for a plain row or a section header)."""
    if row.kind is RowKind.HEADER:
        return ""
    checks = (
        (row.partial, "cut"),
        (row.kind is RowKind.UNKNOWN, "unknown"),
        (row.kind is RowKind.NEW, "new"),
        (row.kind is RowKind.TOWN_HALL, "the town hall"),
        (row.selected, "selected"),
        (row.has_gem, "gem"),
        (row.busy is not False, "not proven idle"),
        (row.locked is not False, "not proven unlocked"),
    )
    return next((why for bad, why in checks if bad), "")


def swipe_problem(start: Point, end: Point, rows: Sequence[MenuRow]) -> str:
    """Why this swipe must not be sent over these rows ("" when start, end and the path
    between them keep off every row that is not plain)."""
    if start.x != end.x or not NAME_COLUMN[0] <= start.x < NAME_COLUMN[1]:
        return "the swipe leaves the name column"
    low, high = sorted((start.y, end.y))
    if low < LIST_TOP + ENTRY_MARGIN or high > LIST_BOTTOM - ENTRY_MARGIN:
        return "the swipe reaches an edge of the list"
    for row in rows:
        why = untouchable(row)
        if why and row.top - SWIPE_MARGIN <= high and low <= row.bottom + SWIPE_MARGIN:
            return f"the swipe crosses a row that is {why} at y {row.top}..{row.bottom}"
    return ""


def _mark(free: list[bool], low: int, high: int, value: bool) -> None:
    for y in range(max(low, 0), min(high, len(free) - 1) + 1):
        free[y] = value


def _free(rows: Sequence[MenuRow]) -> list[bool]:
    """Per y of the frame: whether a free span may pass it (on a plain row or between two
    plain rows close together, inside the list's margins, off every untouchable row)."""
    free = [False] * (LIST_BOTTOM + 1)
    plain = sorted((r for r in rows if not untouchable(r)), key=lambda r: r.top)
    for index, row in enumerate(plain):
        above = plain[index - 1].bottom if index else None
        close = above is not None and row.top - above - 1 <= ROW_GAP_MAX
        _mark(free, above if close and above is not None else row.top, row.bottom, True)
    _mark(free, 0, LIST_TOP + ENTRY_MARGIN - 1, False)
    _mark(free, LIST_BOTTOM - ENTRY_MARGIN + 1, LIST_BOTTOM, False)
    for row in rows:
        if untouchable(row):
            _mark(free, row.top - SWIPE_MARGIN, row.bottom + SWIPE_MARGIN, False)
    return free


def free_path(rows: Sequence[MenuRow], *, forward: bool) -> tuple[Point, Point] | None:
    """The swipe over the longest free span of this page (None when no span is
    SWIPE_SPAN_MIN long); ``forward`` swipes up (further down the list)."""
    free = _free(rows)
    best: tuple[int, int] | None = None
    start = None
    for y, ok in enumerate([*free, False]):
        if ok and start is None:
            start = y
        elif not ok and start is not None:
            if best is None or y - 1 - start > best[1] - best[0]:
                best = (start, y - 1)
            start = None
    if best is None or best[1] - best[0] < SWIPE_SPAN_MIN:
        return None
    low, high = best[0], min(best[1], best[0] + SWIPE_SPAN_MAX)
    if forward:
        return Point(SWIPE_X, high), Point(SWIPE_X, low)
    return Point(SWIPE_X, low), Point(SWIPE_X, high)


def span_problem(start: Point, end: Point, rows: Sequence[MenuRow]) -> str:
    """Why a free span's swipe must not be sent over these rows: ``swipe_problem``, and
    every y of its path on the plain rows of this page."""
    why = swipe_problem(start, end, rows)
    if why:
        return why
    free = _free(rows)
    low, high = sorted((start.y, end.y))
    if not all(free[low : high + 1]):
        return "the swipe leaves the plain rows"
    return ""
