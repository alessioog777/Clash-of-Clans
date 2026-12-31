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

One row of such a run may have its name unread on one of the two pages (``_same_place``;
live 22.12.: "Wall x 89", its count not read at one place of the scroll). The list is
rigid, so it is the same row when its badge, price and resource are read alike on both
pages, it has the same height, at least MIN_ANCHORS other rows of the run are an ``_anchor``,
the rest are ``_alike``, and all moved by one distance. (The rest: live 31.12. the red price
of "Spiky Tower x 2" was read on one page only, beside "Squad Barracks" without its name.)
The merged row is the one with the name; a name unread on both pages stays unread.

The listing is complete only when the end is proven: the list moved at least once, then
a swipe did not move it (a page equal to the one before) and its last full row is the
town hall with empty room below it (``_town_hall_ends``). With enough gold the game sorts
rows below the town hall (live 22.12.: walls and modules of the Crafting Station), so one
swallowed swipe with the town hall as the last full row proves nothing by itself: a row
cut below it is no end, and where the page does not show the room, END_STILLS swipes in a
row must have left every row at its place. So must they for a list that has the town hall
further up, with no row below the last full one (``_nothing_below``). A list of the last town
hall has none: ``upgrade_menu_flow`` proves its end by ``seen_to_end`` and a swipe back.

And the first page is proven to be the top of the list (``at_top``): the rows of upgrades
in progress there (one per busy builder, p1_busy2: the cannon and the queen) tell which
hero is busy, so a pass that began further down would miss them. Anything else is
incomplete with a reason; a caller then must not act as if it knew every row.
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
# The most rows of upgrades in progress above the header: one per builder, six of them (live
# 28.12.: with all six busy the top was not known as the top), and two of an event.
MAX_BUSY = 8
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
# The rows read alike in every field that must surround one row whose name is unread.
MIN_ANCHORS = 3
# Without empty room seen below the town hall: the swipes in a row that did not move the list
# (one alone may have been swallowed), every row within SAME_PLACE_PX of where it was.
END_STILLS = 2
SAME_PLACE_PX = 1
# Below the last row of the list only the panel's edge follows, 2 px below it (652, 655 live
# 22.12.); the next row would begin 7 px or more below.
END_STRIP_GAP = 3
# A locked last row is 3 px lower than the others (595..649, then 655, live 28.12.: the
# Firecracker Tower), its lock not always read.
LOW_ROW = 55
LOW_STRIP_GAP = 6
# A row below the town hall begins 8 or 9 px under it (live 22.12., pages 3 and 4). At the
# end of a list that ends with it the panel's edge follows 15 or 16 px below (628, 644 on
# 14 captures of 18. and 21.12.): that far down without a row, there is none.
TOWN_HALL_ROOM = 14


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


def _same_place(a: MenuRow, b: MenuRow) -> bool:
    """Exactly one of ``a`` and ``b`` has no name, and all else that identifies them was
    read on both and is equal: one row, if the rows around them say so (see the module)."""
    if (a.name_id is None) == (b.name_id is None) or a.in_progress or b.in_progress:
        return False
    nameless = a if a.name_id is None else b
    if nameless.kind is not RowKind.UNKNOWN or a.partial or b.partial:
        return False
    if None in (a.badge, a.price) or Resource.UNKNOWN in (a.resource, b.resource):
        return False
    read_alike = (a.badge, a.price, a.resource, a.sale) == (b.badge, b.price, b.resource, b.sale)
    return read_alike and abs((a.bottom - a.top) - (b.bottom - b.top)) <= OFFSET_SLACK


def _joins(pairs: list[tuple[MenuRow, MenuRow]]) -> bool:
    """Whether the rows of ``pairs`` are the same rows by what was read of them: all
    ``_alike`` with one ``_anchor``, or one ``_same_place`` beside MIN_ANCHORS anchors."""
    strange = [(a, b) for a, b in pairs if not _alike(a, b)]
    anchors = sum(_anchor(a, b) for a, b in pairs)
    if not strange:
        return anchors >= 1
    return len(strange) == 1 and _same_place(*strange[0]) and anchors >= MIN_ANCHORS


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
    """The longest k whose rows are the same pairwise (``_joins``), every pair moved by
    one distance (see the module); 0 when there is none."""
    for k in range(min(len(previous), len(page)), 0, -1):
        pairs = list(zip(previous[-k:], page[:k], strict=True))
        if not _joins(pairs):
            continue
        moves = [a.top - b.top for a, b in pairs]
        if max(moves) - min(moves) <= OFFSET_SLACK:
            return k
    return 0


def _low(row: MenuRow) -> bool:
    return row.bottom - row.top <= LOW_ROW


def _nothing_below(page: Sequence[MenuRow]) -> bool:
    """Whether ``page`` shows no row, not even a cut one, below its last full row."""
    rows = full_rows(page)
    room = LOW_STRIP_GAP if rows and _low(rows[-1]) else END_STRIP_GAP
    return bool(rows) and all(row.top - rows[-1].bottom <= room for row in page)


def _town_hall_ends(page: Sequence[MenuRow], stills: int) -> bool:
    """Whether the list ends with the town hall, the last full row of ``page``, after a page
    that did not move: the first box below it lies past where a next row would begin. A box
    nearer than that is a cut row; with none, or only the panel's edge right below it, a
    row may be hidden: then only END_STILLS still pages prove the end."""
    last = full_rows(page)[-1]
    gap = min((row.top - last.bottom for row in page if row.top > last.bottom), default=0)
    return gap >= TOWN_HALL_ROOM or (gap <= END_STRIP_GAP and stills >= END_STILLS)


def _stood_still(previous: list[MenuRow], page: list[MenuRow]) -> bool:
    return len(previous) == len(page) and all(
        abs(a.top - b.top) <= SAME_PLACE_PX for a, b in zip(previous, page, strict=True)
    )


def moved_between(a: MenuPage, b: MenuPage) -> bool:
    """Whether the list lies at another place on ``b``, whatever was read of its rows."""
    return not _stood_still(full_rows(a.rows), full_rows(b.rows))


def still_pages(pages: Sequence[MenuPage]) -> int:
    """How many pages at the end of ``pages`` show the same as the one before them."""
    count = 0
    for a, b in zip(reversed(pages[:-1]), reversed(pages), strict=False):
        if not same_page(a, b):
            break
        count += 1
    return count


def seen_to_end(pages: Sequence[MenuPage]) -> bool:
    """Whether ``pages``, the last of which stood still, look like a list seen from its top
    to its end, with or without a town hall row: it moved, no page was skipped and nothing
    lies below the last row. Swipes swallowed on a page whose last row just fits look the
    same (page 2 of 22.12.): only a list that then moves back up is at its end."""
    return (
        at_top(pages[0].rows)
        and moved_between(pages[0], pages[-1])
        and _nothing_below(pages[-1].rows)
        and union_pages([page.rows for page in pages]).reason != GAP
    )


def union_pages(pages: Sequence[Sequence[MenuRow]]) -> MenuListing:
    """Merge the pages of one pass from the top of the list to its end (see the module)."""
    rows_of = [full_rows(page) for page in pages]
    if not rows_of or not rows_of[0]:
        return MenuListing((), False, NO_PAGES)
    merged = list(rows_of[0])
    moved = False
    still_after_move = False
    stills = 0
    for previous, page in zip(rows_of, rows_of[1:], strict=False):
        if [row.signature() for row in page] == [row.signature() for row in previous]:
            if moved:
                still_after_move = True
                stills = stills + 1 if _stood_still(previous, page) else 0
            continue
        k = _overlap(previous, page)
        if k == 0:
            k = _loose_overlap(previous, page)
            if k == 0:
                return MenuListing(tuple(merged), False, GAP, moved)
            start = len(merged) - k
            for i, row in enumerate(page[:k]):
                if (row.name_id is None, _unread(row)) < (
                    merged[start + i].name_id is None,
                    _unread(merged[start + i]),
                ):
                    merged[start + i] = row
            if moved and k == len(previous) and _stood_still(previous, page):
                # Nothing moved, one page read a row better: a still page all the same.
                still_after_move, stills = True, stills + 1
                continue
        moved = True
        still_after_move, stills = False, 0
        merged.extend(page[k:])
    if not moved:
        return MenuListing(tuple(merged), False, NEVER_MOVED, moved)
    if not still_after_move:
        return MenuListing(tuple(merged), False, NO_END_PROOF, moved)
    if merged[-1].kind is RowKind.TOWN_HALL:
        if not _town_hall_ends(pages[-1], stills):
            return MenuListing(tuple(merged), False, NO_END_PROOF, moved)
    else:
        if not any(row.kind is RowKind.TOWN_HALL for row in merged):
            return MenuListing(tuple(merged), False, NO_TOWN_HALL, moved)
        if stills < END_STILLS or not _nothing_below(pages[-1]):
            return MenuListing(tuple(merged), False, NO_END_PROOF, moved)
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
