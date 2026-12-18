"""The whole builder menu from its pages: an ordered merge with a proof of its end. Pure.

The list is read page by page, swiping up between pages. Consecutive pages overlap: the
last full rows of one page are the first full rows of the next. ``union_pages`` merges
them by the longest such overlap of row signatures (kind, name, count, badge, price,
resource), so two rows that look alike but differ in their badge ("Cannon x 6" level 15
and "Cannon" level 14) stay two rows.

The listing is complete only when the end is proven: the list moved at least once, then
a swipe did not move it (a page equal to the one before), and its last full row is the
town hall (on TH12/TH13 the list ends with it), and the first page is proven to be the
top of the list (``at_top``): the rows of upgrades in progress there (one per busy
builder, p1_busy2: the cannon and the queen) tell which hero is busy, so a pass that
began further down would miss them. Anything else is incomplete with a reason; a caller
then must not act as if it knew every row.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from cocbot.upgrade_menu_layout import LIST_TOP, RowKind
from cocbot.upgrade_menu_vision import SUGGESTED, MenuPage, MenuRow

COMPLETE = "complete"
NO_PAGES = "no pages"
GAP = "gap"  # two consecutive pages share no row: a page was skipped
NEVER_MOVED = "never moved"
NO_END_PROOF = "no end proof"  # no page that did not move after the last move
NO_TOWN_HALL = "no town hall at the end"
NOT_AT_TOP = "first page not at the top"
REASONS = (COMPLETE, NO_PAGES, GAP, NEVER_MOVED, NO_END_PROOF, NO_TOWN_HALL, NOT_AT_TOP)
# The strip of the panel above the first row at the top of the list (55..62 on e01 p1,
# e02, e04, e11): a cut box no higher than this, right at the list's top.
TOP_STRIP = 12
# The most rows of upgrades in progress above the header (one per builder).
MAX_BUSY = 5
# The dark rows between two boxes of the top: 2 on e01 (strip, queen, header), 11 between
# the two busy rows of p1_busy2. A box missing from the stack leaves 34 and more.
STACK_GAP = 14


@dataclass(frozen=True)
class MenuListing:
    rows: tuple[MenuRow, ...]
    complete: bool
    reason: str
    # Whether any page moved against the one before it.
    moved: bool = False


def full_rows(page: Sequence[MenuRow]) -> list[MenuRow]:
    """The rows of a page that count: not cut by an edge, not a section header."""
    return [row for row in page if not row.partial and row.kind is not RowKind.HEADER]


def at_top(page: Sequence[MenuRow]) -> bool:
    """Whether ``page`` is the top of the list: at most the top strip, then at most
    MAX_BUSY full rows of upgrades in progress, then the header "Suggested upgrades",
    each box at most STACK_GAP pixel rows below the one before (a row that was not read
    as a box leaves a gap of a whole row: such a stack is never the top)."""
    above = LIST_TOP - 1
    busy = 0
    for index, row in enumerate(page):
        if row.top - above - 1 > STACK_GAP:
            return False
        above = row.bottom
        if row.kind is RowKind.HEADER:
            return row.name_id == SUGGESTED
        if row.partial:
            if index or row.top != LIST_TOP or row.bottom - row.top + 1 > TOP_STRIP:
                return False
        elif not row.in_progress:
            return False
        else:
            busy += 1
            if busy > MAX_BUSY:
                return False
    return False


def _overlap(previous: list[MenuRow], page: list[MenuRow]) -> int:
    """The longest k with the last k rows of ``previous`` equal to the first k of ``page``."""
    for k in range(min(len(previous), len(page)), 0, -1):
        tail = [row.signature() for row in previous[-k:]]
        if tail == [row.signature() for row in page[:k]]:
            return k
    return 0


def union_pages(pages: Sequence[Sequence[MenuRow]]) -> MenuListing:
    """Merge the pages of one pass from the top of the list to its end (see the module)."""
    rows_of = [full_rows(page) for page in pages]
    if not rows_of or not rows_of[0]:
        return MenuListing((), False, NO_PAGES)
    merged = list(rows_of[0])
    moved = False
    still_after_move = False
    for previous, page in zip(rows_of, rows_of[1:], strict=False):
        if [row.signature() for row in page] == [row.signature() for row in previous]:
            if moved:
                still_after_move = True
            continue
        k = _overlap(previous, page)
        if k == 0:
            return MenuListing(tuple(merged), False, GAP, moved)
        moved = True
        still_after_move = False
        merged.extend(page[k:])
    if not moved:
        return MenuListing(tuple(merged), False, NEVER_MOVED, moved)
    if not still_after_move:
        return MenuListing(tuple(merged), False, NO_END_PROOF, moved)
    if merged[-1].kind is not RowKind.TOWN_HALL:
        return MenuListing(tuple(merged), False, NO_TOWN_HALL, moved)
    if not at_top(pages[0]):
        return MenuListing(tuple(merged), False, NOT_AT_TOP, moved)
    return MenuListing(tuple(merged), True, COMPLETE, moved)


def same_page(a: MenuPage, b: MenuPage) -> bool:
    """Two reads of one page: the same full rows at the same places (±2 px)."""
    rows_a, rows_b = full_rows(a.rows), full_rows(b.rows)
    return len(rows_a) == len(rows_b) and all(
        x.signature() == y.signature() and abs(x.top - y.top) <= 2
        for x, y in zip(rows_a, rows_b, strict=True)
    )
