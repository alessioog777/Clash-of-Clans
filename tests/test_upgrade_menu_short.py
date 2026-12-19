"""One short swipe of the top page with four busy rows (live 19.12. run 30): the list
moved by the short path's 108 px, the two pages share six rows, and yet the pass ended
on "list gap". The King's badge "41" was not read on the second page: a bright speck of
his icon (161) at the badge area's bottom left corner was taken for a digit cut by the
area's edge, so the row's signature (badge None) matched no row of the first page.

``menu_short_0`` / ``_1`` are the panel strips (x 808..1199) of the hand-made repeat of
that swipe, ``captures/en/swipe/*sw_before.png`` and ``*sw_after1.png`` (950,604 ->
950,496 in 300 ms). Checked by eye: no player name in either.
"""

import menu_game as mg
import menu_rig as rig
from test_upgrade_menu_busy import CANNON, moved_up
from test_upgrade_menu_flow import flow, menu_config, swipes

from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_listing import GAP, NO_END_PROOF, NO_TOWN_HALL, at_top, union_pages
from cocbot.upgrade_menu_points import SWIPE_FORWARD_SHORT
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_result import UpgradeStatus

BEFORE, AFTER = "menu_short_0", "menu_short_1"
CUT, HEADER = rig.CUT, rig.HEADER
KING = ("hero", "barbarian_king", 1, 41, 29000, "dark", True)
MIDDLE = [
    HEADER,
    KING,
    ("new", "squad_barracks", 1, None, 850000, "elixir", True),
    ("new", "crafting_station", 1, None, None, "free", False),
    HEADER,
    ("hero", "minion_prince", 1, 37, 21000, "dark", True),
    ("hero", "grand_warden", 1, 34, 3700000, "elixir", True),
]
ROWS = {
    BEFORE: [CUT, CANNON, CANNON, CANNON, rig.QUEEN, *MIDDLE, CUT],
    AFTER: [
        CUT,
        rig.QUEEN,
        *MIDDLE,
        ("wall", "wall", 6, 13, 750000, "elixir", True),
        ("wall", "wall", 1, 12, 500000, "elixir", True),
        CUT,
    ],
}
# Every row of the two pages once, top to bottom (busy rows included).
JOINED = [
    ("building", "cannon", 1, None, None, "unknown"),
    ("building", "cannon", 1, None, None, "unknown"),
    ("building", "cannon", 1, None, None, "unknown"),
    ("hero", "archer_queen", 1, None, None, "unknown"),
    ("hero", "barbarian_king", 1, 41, 29000, "dark"),
    ("new", "squad_barracks", 1, None, 850000, "elixir"),
    ("new", "crafting_station", 1, None, None, "free"),
    ("hero", "minion_prince", 1, 37, 21000, "dark"),
    ("hero", "grand_warden", 1, 34, 3700000, "elixir"),
    ("wall", "wall", 6, 13, 750000, "elixir"),
    ("wall", "wall", 1, 12, 500000, "elixir"),
]


def rows_of(name, shift=0):
    frame = rig.panel(name)
    return read_page(moved_up(frame, shift) if shift else frame).rows


def signatures(listing):
    return [
        (row.kind.value, row.name_id, row.count, row.badge, row.price, row.resource.value)
        for row in listing.rows
    ]


def test_both_pages_read_every_row_with_the_kings_badge():
    for name, expected in ROWS.items():
        assert [rig.as_expected(row) for row in rows_of(name)] == expected
    assert at_top(rows_of(BEFORE)) and not at_top(rows_of(AFTER))


def test_the_two_pages_join_into_one_list_with_every_row_once():
    listing = union_pages([rows_of(BEFORE), rows_of(AFTER)])
    assert listing.moved and listing.reason == NO_END_PROOF
    assert signatures(listing) == JOINED


def test_the_page_seen_again_is_the_end_and_no_gap():
    listing = union_pages([rows_of(BEFORE), rows_of(AFTER), rows_of(AFTER)])
    assert (listing.complete, listing.reason) == (False, NO_TOWN_HALL)
    assert signatures(listing) == JOINED


def test_a_move_beyond_the_overlap_is_still_a_gap():
    # Moved on by 400 px more, only the two walls are left: nothing they share with the
    # first page, so a page was skipped.
    far = rows_of(AFTER, 400)
    assert [row.name_id for row in far if not row.partial] == ["wall", "wall"]
    listing = union_pages([rows_of(BEFORE), far])
    assert (listing.complete, listing.reason) == (False, GAP)


def test_the_flow_joins_the_short_swipe_and_reads_on_to_the_end(window_config):
    # before -> after -> after again: the list was read to its end (no town hall on these
    # two pages), never "list gap"; nothing is bought from an incomplete list.
    game = mg.MenuGame(pages=(BEFORE, AFTER))
    result = flow(menu_config(window_config), game).run()
    assert (result.status, result.complete) == (UpgradeStatus.NOTHING_ELIGIBLE, False)
    assert result.reason == "list no town hall at the end"
    assert swipes(game)[0] == SWIPE_FORWARD_SHORT and game.page == 1
    assert CONFIRM_POINT not in game.taps and (game.state, game.strays) == ("home", [])
