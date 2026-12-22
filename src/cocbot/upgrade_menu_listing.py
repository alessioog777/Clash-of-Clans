"""The whole builder menu from its pages: an ordered merge with a proof of its end. Pure.

The list is read page by page, swiping up between pages. Consecutive pages overlap: the
last full rows of one page are the first full rows of the next. ``union_pages`` merges
them by the longest such overlap of row signatures (kind, name, count, badge, price,
resource), so two rows that look alike but differ in their badge ("Cannon x 6" level 15
and "Cannon" level 14) stay two rows.

A field read on one page and not on the other (a badge, a price, a resource: FREE under
the moving sheen of a "New" row) does not refuse the overlap when nothing else can join
the pages: the rows are then the same if every field read on both pages agrees, at least
one row agrees in every field, and every row moved by the same distance (``OFFSET_SLACK``).
A page that was skipped shares no such run of rows, so it is still a gap. The merged row
keeps whichever read says more.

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

from cocbot.upgrade_menu_layout import LIST_TOP, Resource, RowKind
from cocbot.upgrade_menu_vision import SUGGESTED, MenuPage, MenuRow

COMPLETE = "complete"
NO_PAGES = "no pages"
GAP = "gap"  # two consecutive pages share no row: a page was skipped
NEVER_MOVED = "never moved"
NO_END_PROOF = "no end proof"  # no page that did not move after the last move
NO_TOWN_HALL = "no town hall at the end"
NOT_AT_TOP = "first page not at the top"
REASONS = (COMPLETE, NO_PAGES, GAP, NEVER_MOVED, NO_END_PROOF, NO_TOWN_HALL, NOT_AT_TOP)
# The strip of the panel above the first row at the top of the list: a cut box at
# 55..62 on every captured top (e01 p1, e02, e04, e11, 163455 p1, p1_busy2), its bottom
# within STRIP_SLACK of 62. It scrolls with the list: moved up by a few px it is shorter
# or gone, so it proves that nothing lies hidden above the first row.
TOP_STRIP_BOTTOM = 62
STRIP_SLACK = 1
# The dark rows between the strip and the first box: 2 on every captured top with the
# header or the queen first. A busy row cut to 8 px with the header below it leaves 0 or
# 1, so a header keeps exactly 2. A busy row first leaves 1 or 2 (the cannon's row at 64
# live on 18.12.); a cut busy row taken for the strip leaves a busy gap (9 and more).
STRIP_GAP = 2
STRIP_GAP_BUSY = (1, 2)
# The most rows of upgrades in progress above the header (one per builder).
MAX_BUSY = 5
# A busy row is 34 px high (65..98, 110..143 on p1_busy2).
BUSY_HEIGHT = (32, 36)
# The dark rows between two busy rows: 11 on p1_busy2.
BUSY_GAP = (9, 13)
# The dark rows between the last busy row and the header: 1 on e01, 0 on p1_busy2. A box
# missing from the stack leaves 34 and more.
HEADER_GAP = (0, 3)
# Two pages that share rows moved every shared row by one distance: 101 or 102 px on the
# short swipe of 19.12. (the list scrolls by fractions of a pixel).
OFFSET_SLACK = 2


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
    """Whether ``page`` is the top of the list: the top strip where it lies on the top
    (a list moved up by even a few px has it shorter or not at all, and a busy row may
    then lie hidden above), then at most MAX_BUSY full busy rows of a busy row's height,
    then the header "Suggested upgrades", each box at its gap below the one before (a
    row that was not read as a box leaves a gap of a whole row: never the top)."""
    if not page:
        return False
    strip = page[0]
    if not (
        strip.partial
        and strip.kind is not RowKind.HEADER
        and strip.top == LIST_TOP
        and abs(strip.bottom - TOP_STRIP_BOTTOM) <= STRIP_SLACK
    ):
        return False
    above, busy = strip.bottom, 0
    for row in page[1:]:
        gap = row.top - above - 1
        above = row.bottom
        if row.kind is RowKind.HEADER:
            low, high = HEADER_GAP if busy else (STRIP_GAP, STRIP_GAP)
            return low <= gap <= high and row.name_id == SUGGESTED
        low, high = BUSY_GAP if busy else STRIP_GAP_BUSY
        height = row.bottom - row.top + 1
        if row.partial or not row.in_progress or not low <= gap <= high:
            return False
        if not BUSY_HEIGHT[0] <= height <= BUSY_HEIGHT[1]:
            return False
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


def _unread(row: MenuRow) -> int:
    return (row.badge is None) + (row.price is None) + (row.resource is Resource.UNKNOWN)


def _alike(a: MenuRow, b: MenuRow) -> bool:
    """Every field read on both rows agrees (an unread badge, price or resource is open)."""
    if (a.kind, a.name_id, a.count, a.in_progress) != (b.kind, b.name_id, b.count, b.in_progress):
        return False
    if a.badge is not None and b.badge is not None and a.badge != b.badge:
        return False
    if a.price is not None and b.price is not None and a.price != b.price:
        return False
    known = Resource.UNKNOWN not in (a.resource, b.resource)
    return not (known and a.resource is not b.resource)


def _anchor(a: MenuRow, b: MenuRow) -> bool:
    """Equal in every field, with the badge or the price read on both pages: two
    rows with both unread prove nothing when a name and count repeat."""
    return a.signature() == b.signature() and (a.badge is not None or a.price is not None)


def same_row(a: MenuRow, b: MenuRow) -> bool:
    """``a`` and ``b`` may be one row read at two places: ``_alike``, with the badge or
    the price read on both and equal (the rule of the loose join, for one pair), or
    FREE read on both (a free "New" row has neither). A row the union filled from
    another page then still finds itself on the way back."""
    if not _alike(a, b):
        return False
    if a.resource is Resource.FREE and b.resource is Resource.FREE:
        return True
    return (a.badge is not None and a.badge == b.badge) or (
        a.price is not None and a.price == b.price
    )


def _loose_overlap(previous: list[MenuRow], page: list[MenuRow]) -> int:
    """The longest k whose rows are ``_alike`` pairwise, one pair an ``_anchor``,
    every pair moved by one distance (see the module); 0 when there is none."""
    for k in range(min(len(previous), len(page)), 0, -1):
        pairs = list(zip(previous[-k:], page[:k], strict=True))
        if not all(_alike(a, b) for a, b in pairs):
            continue
        if not any(_anchor(a, b) for a, b in pairs):
            continue
        moves = [a.top - b.top for a, b in pairs]
        if max(moves) - min(moves) <= OFFSET_SLACK:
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
            k = _loose_overlap(previous, page)
            if k == 0:
                return MenuListing(tuple(merged), False, GAP, moved)
            start = len(merged) - k
            for i, row in enumerate(page[:k]):
                if _unread(row) < _unread(merged[start + i]):
                    merged[start + i] = row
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
    """Two reads of one page: the same full rows at the same places (±2 px), each read
    alike also in what decides a purchase (busy, locked, the town hall's level)."""
    rows_a, rows_b = full_rows(a.rows), full_rows(b.rows)
    return len(rows_a) == len(rows_b) and all(
        _read(x) == _read(y) and abs(x.top - y.top) <= 2
        for x, y in zip(rows_a, rows_b, strict=True)
    )


def _read(row: MenuRow) -> tuple[object, ...]:
    return (*row.signature(), row.busy, row.locked, row.th_level)
