"""The light shimmer over the blue "New" rows (live, 18.12.): one page read alike on every
look, and a box the shimmer joined never tapped or swiped over.

``menu_burst_0`` .. ``menu_burst_9`` are the panel strips (x 808..1199) of the ten frames
``captures/en/burst/*_top_burst_00001..10.png``, taken 0.4 s apart of the menu's top
page standing still (the cannon and the queen busy, then Squad Barracks and Crafting
Station "New"). Before, frames 3 and 6 read 238..307 or 238..367 as one unknown box, and
two looks in a row rarely agreed. Checked by eye: no player name in any of them.
"""

import itertools

import menu_rig as rig
import numpy as np
import pytest
from test_upgrade_menu_busy import BUSY2_ROWS

from cocbot.geometry import Point
from cocbot.upgrade_menu_layout import SEPARATOR_X, RowKind
from cocbot.upgrade_menu_listing import at_top, same_page
from cocbot.upgrade_menu_rows import _split_sheen
from cocbot.upgrade_menu_tap import entry_problem, swipe_problem, untouchable
from cocbot.upgrade_menu_vision import MenuPage, read_page

BURST = [f"menu_burst_{index}" for index in range(10)]
# The two "New" rows: Squad Barracks' top 244, Crafting Station's 309 or 310.
SQUAD_TOP, CRAFTING_TOPS = 244, (309, 310)


def burst_page(name: str) -> MenuPage:
    page = read_page(rig.panel(name))
    assert page is not None
    return page


@pytest.mark.parametrize("name", BURST)
def test_every_frame_of_the_burst_reads_the_whole_top_page(name):
    page = burst_page(name)
    assert [rig.as_expected(row) for row in page.rows] == BUSY2_ROWS
    squad, crafting = page.rows[5], page.rows[6]
    assert squad.top == SQUAD_TOP and crafting.top in CRAFTING_TOPS
    assert at_top(page.rows)


def test_every_two_frames_of_the_burst_are_the_same_page():
    pages = [burst_page(name) for name in BURST]
    assert all(same_page(a, b) for a, b in itertools.combinations(pages, 2))


def lit_borders(name: str, rows: tuple[int, ...]) -> np.ndarray:
    """The burst frame with the shimmer over the whole width of these border rows."""
    frame = rig.panel(name)
    frame[list(rows), SEPARATOR_X[0] : SEPARATOR_X[1]] = 120
    return frame


@pytest.mark.parametrize(
    ("rows", "box"),
    [((243, 302, 303), (238, 307)), ((243, 302, 303, 308, 309), (238, 367))],
)
def test_a_box_the_shimmer_joined_everywhere_stays_unknown_and_untouched(rows, box):
    page = read_page(lit_borders("menu_burst_0", rows))
    assert page is not None
    joined = next(row for row in page.rows if row.top == box[0])
    assert joined.bottom == box[1]
    assert joined.kind is RowKind.UNKNOWN and joined.partial and joined.name_id is None
    assert untouchable(joined) and entry_problem(joined)
    # No swipe may cross it, and no other row hides in it.
    middle = (joined.top + joined.bottom) // 2
    why = swipe_problem(Point(950, middle - 20), Point(950, middle + 20), page.rows)
    assert why.endswith(f"cut at y {joined.top}..{joined.bottom}")
    assert not any(row.kind is RowKind.NEW for row in page.rows if box[0] <= row.top <= box[1])


def test_a_box_that_does_not_split_into_whole_rows_and_gaps_stays_whole():
    sheen = np.zeros(750)
    # A dark row inside the town hall's tall box (5 and 85 px) or a 70 px box split into
    # 30 and 39 px: neither is a row and a gap, so nothing is split.
    sheen[[550, 130]] = 1.0
    assert _split_sheen([(545, 635), (100, 169)], sheen) == [(545, 635), (100, 169)]
    # A box of a row's height is kept, even with a dark row in it.
    sheen[[302, 303]] = 1.0
    assert _split_sheen([(244, 307)], sheen) == [(244, 307)]
    # The shimmer's box: a gap, a row and a gap.
    sheen[[243]] = 1.0
    assert _split_sheen([(238, 307)], sheen) == [(238, 242), (244, 301), (304, 307)]
