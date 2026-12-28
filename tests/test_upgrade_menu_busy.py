"""Rows of upgrades in progress on top of the builder menu (p1_busy2, 18.12.: the cannon
and the queen busy), the proof of the list's top over such a stack, and the low swipe
path that pages it (both other paths cross a "New" row there).

``menu_busy2_p1`` is the panel strip (x 808..1199) of
``captures/en/dlg/20261218-173054-221_p1_busy2.png``. The synthetic stacks are pieced
from its real pixel rows: the strip of one busy row with the gap below it is repeated or
blanked out, everything below is moved down with it.
"""

from dataclasses import replace

import menu_frames as mf
import menu_game as mg
import menu_rig as rig
import numpy as np
from test_upgrade_menu_flow import flow, menu_config, swipes
from test_upgrade_menu_listing import WHOLE_LIST, pages, signatures
from test_upgrade_menu_tap import sent, tapper

from cocbot import upgrade_menu_listing as listing_mod
from cocbot import upgrade_menu_names as names
from cocbot import upgrade_menu_rows as rows_mod
from cocbot import upgrade_menu_vision as vision
from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_layout import LIST_BOTTOM, LIST_TOP, PANEL, RowKind
from cocbot.upgrade_menu_listing import COMPLETE, at_top, union_pages
from cocbot.upgrade_menu_points import (
    SWIPE_BACK,
    SWIPE_BACK_BOTTOM,
    SWIPE_BACK_HIGH,
    SWIPE_BACK_LOW,
    SWIPE_FORWARD,
    SWIPE_FORWARD_BOTTOM,
    SWIPE_FORWARD_HIGH,
    SWIPE_FORWARD_LOW,
    SWIPE_FORWARD_SHORT,
)
from cocbot.upgrade_menu_tap import swipe_problem
from cocbot.upgrade_menu_vision import SUGGESTED, read_page
from cocbot.upgrade_result import UpgradeStatus

BUSY2 = "menu_busy2_p1"
CUT, HEADER = rig.CUT, rig.HEADER
CANNON = ("building", "cannon", 1, None, None, "unknown", False)
BUSY2_ROWS = [
    CUT,
    CANNON,
    rig.QUEEN,
    HEADER,
    ("hero", "barbarian_king", 1, 41, 29000, "dark", True),
    ("new", "squad_barracks", 1, None, 850000, "elixir", True),
    ("new", "crafting_station", 1, None, None, "free", False),
    HEADER,
    ("hero", "minion_prince", 1, 37, 21000, "dark", True),
    ("hero", "grand_warden", 1, 34, 3700000, "elixir", True),
    ("wall", "wall", 6, 13, 750000, "elixir", True),
    ("wall", "wall", 1, 12, 500000, "elixir", True),
]
# The pixel rows of p1_busy2: the cannon's row and the gap below it (65..109), the
# queen's row with the gap above it (99..143).
CANNON_STRIP = (65, 110)
QUEEN_STRIP = (99, 144)


def busy2():
    return rig.panel(BUSY2)


def stacked(frame, at, strip, times=1):
    """``frame`` with the pixel rows ``strip`` put in ``times`` times at y ``at``; the
    list below moves down and leaves at the list's bottom."""
    out = frame.copy()
    piece = np.concatenate([frame[strip[0] : strip[1]]] * times)
    end = min(LIST_BOTTOM, at + len(piece))
    out[at:end] = piece[: end - at]
    out[end:LIST_BOTTOM] = frame[at : at + LIST_BOTTOM - end]
    return out


def blackened(frame, strip):
    """``frame`` with the pixel rows ``strip`` of the panel painted black (a border)."""
    out = frame.copy()
    out[strip[0] : strip[1], PANEL.x :] = 0
    return out


def test_both_rows_in_progress_are_whole_busy_rows():
    rows = read_page(busy2()).rows
    assert [rig.as_expected(row) for row in rows] == BUSY2_ROWS
    cannon, queen = rows[1], rows[2]
    assert ((cannon.top, cannon.bottom), (queen.top, queen.bottom)) == ((65, 98), (110, 143))
    assert cannon.busy and cannon.in_progress and cannon.kind is RowKind.BUILDING
    assert queen.busy and queen.in_progress and queen.kind is RowKind.HERO
    assert at_top(rows)


def test_the_dark_lower_half_of_a_busy_row_is_no_border(monkeypatch):
    # Not joined again, the queen's row is cut in two and the stack is no top.
    monkeypatch.setattr(rows_mod, "BUSY_SPLIT", 0)
    rows = read_page(busy2()).rows
    assert [(row.top, row.bottom) for row in rows[:3]] == [(55, 62), (65, 98), (110, 129)]
    assert rows[2].partial and not at_top(rows)


def test_a_busy_name_without_a_mask_stays_an_unknown_busy_row(monkeypatch):
    real = vision.match_name

    def no_cannon(frame, top, anchor, *, busy=False):
        found = real(frame, top, anchor, busy=busy)
        return (
            found
            if found.name_id != "cannon"
            else names.NameMatch(None, 0.4, reason="no name fits")
        )

    monkeypatch.setattr(vision, "match_name", no_cannon)
    rows = read_page(busy2()).rows
    assert (rows[1].kind, rows[1].busy, rows[1].in_progress) == (RowKind.UNKNOWN, True, True)
    assert at_top(rows)


def test_a_stack_of_three_busy_rows_is_the_top():
    frame = stacked(busy2(), QUEEN_STRIP[1], QUEEN_STRIP)
    rows = read_page(frame).rows
    assert [rig.as_expected(row) for row in rows[:5]] == [CUT, CANNON, rig.QUEEN, rig.QUEEN, HEADER]
    assert rows[4].name_id == SUGGESTED and at_top(rows)
    frame = stacked(busy2(), CANNON_STRIP[1], CANNON_STRIP, times=2)
    rows = read_page(frame).rows
    assert [rig.as_expected(row) for row in rows[:5]] == [CUT, CANNON, CANNON, CANNON, rig.QUEEN]
    assert at_top(rows)


def test_a_row_for_each_of_six_builders_is_still_the_top():
    # Live 28.12.: all six busy at town hall 19; eight with two builders of an event.
    for times, count, top in ((3, 5, True), (4, 6, True), (6, 8, True), (7, 9, False)):
        rows = read_page(stacked(busy2(), CANNON_STRIP[1], CANNON_STRIP, times)).rows
        busy = [row for row in rows if row.in_progress]
        assert (len(busy), at_top(rows)) == (count, top)


def test_a_busy_row_missing_from_the_stack_is_no_top(monkeypatch):
    # The queen's row and its gap painted black: a gap of a whole row between the
    # cannon and the header, as if a box had not been read.
    rows = read_page(blackened(busy2(), QUEEN_STRIP)).rows
    assert [rig.as_expected(row) for row in rows[:3]] == [CUT, CANNON, HEADER]
    assert not at_top(rows)
    monkeypatch.setattr(listing_mod, "HEADER_GAP", (0, 50))
    assert at_top(rows)


def moved_up(frame, dy):
    """``frame`` with its list moved up by ``dy`` px (as by a swipe), black below."""
    out = frame.copy()
    out[LIST_TOP : LIST_BOTTOM - dy] = frame[LIST_TOP + dy : LIST_BOTTOM]
    out[LIST_BOTTOM - dy : LIST_BOTTOM] = 0
    return out


def test_a_list_moved_up_is_no_top_even_with_a_busy_row_and_the_header():
    # Moved up by 40..50 px, the cannon's busy row lies hidden above the list and the page
    # still shows a busy row and the header (by 70: the header alone); on e01 by 32..53
    # the queen is hidden. Only the strip at 55..62 proves that nothing lies above.
    for name in (BUSY2, "menu_e01_p1"):
        frame = rig.panel(name)
        assert at_top(read_page(frame).rows)
        for dy in range(2, 120, 2):
            assert not at_top(read_page(moved_up(frame, dy)).rows), (name, dy)
    hidden = read_page(moved_up(busy2(), 45)).rows
    assert [rig.as_expected(row) for row in hidden[:2]] == [rig.QUEEN, HEADER]


def test_busy2_is_paged_on_the_low_path_off_the_new_rows():
    rows = read_page(busy2()).rows
    assert "new" in swipe_problem(*SWIPE_FORWARD, rows)
    assert "new" in swipe_problem(*SWIPE_FORWARD_HIGH, rows)
    assert "new" in swipe_problem(*SWIPE_BACK, rows)
    assert "new" in swipe_problem(*SWIPE_BACK_HIGH, rows)
    assert swipe_problem(*SWIPE_FORWARD_LOW, rows) == ""
    new_rows = [row for row in rows if row.kind is RowKind.NEW]
    low, high = SWIPE_FORWARD_LOW[1].y, SWIPE_FORWARD_LOW[0].y
    assert all(row.bottom < low or row.top > high for row in new_rows)
    t, device = tapper([mf.menu_frame(BUSY2)])
    assert t.page(forward=True).sent and t.page(forward=False).sent
    assert sent(device) == [("swipe", *SWIPE_FORWARD_LOW, 300), ("swipe", *SWIPE_BACK_LOW, 300)]


def test_the_low_path_is_tried_only_after_the_two_others():
    # Where the main path is free (e01 p1) or only the high one (e01 p5) they are taken.
    for name, path in (("menu_e01_p1", SWIPE_FORWARD), ("menu_e01_p5", SWIPE_FORWARD_HIGH)):
        t, device = tapper([mf.menu_frame(name)])
        assert t.page(forward=True).sent
        assert sent(device) == [("swipe", *path, 300)]


def moved_210():
    """e01 p1 moved up by 210 px (the low path) instead of 267 (p2): its upper part from
    p1, its lower part from p2 (p1 moved by 267), joined on the border at y 404."""
    p1, p2 = rig.panel("menu_e01_p1"), rig.panel("menu_e01_p2")
    out = p1.copy()
    out[55:404] = p1[265:614]
    out[404:LIST_BOTTOM] = p2[347 : LIST_BOTTOM - 57]
    return out


def test_pages_moved_by_210_px_still_join_to_the_whole_list():
    middle = read_page(moved_210()).rows
    passed = [pages("menu_e01_p1")[0], middle, *pages(*rig.FIRST_PASS[1:])]
    listing = union_pages(passed)
    assert (listing.complete, listing.reason) == (True, COMPLETE)
    assert signatures(listing) == WHOLE_LIST


def test_the_flow_pages_busy2_on_the_low_path_and_buys_nothing_from_one_page(window_config):
    # The game shows busy2 only: the low swipe is sent, the list does not move, nothing is
    # bought (live 18.12. no path was free and the swipe was refused instead).
    game = mg.MenuGame(pages=(BUSY2,))
    result = flow(menu_config(window_config), game).run()
    assert (result.status, result.complete) == (UpgradeStatus.NOTHING_ELIGIBLE, False)
    assert result.reason == "list never moved"
    # Every swipe of the pass (the flow tries again while the list stays) is the low one.
    assert swipes(game) and set(swipes(game)) == {SWIPE_FORWARD_LOW}
    assert CONFIRM_POINT not in game.taps and (game.state, game.strays) == ("home", [])


def test_three_busy_rows_are_paged_on_the_bottom_path_off_the_new_rows():
    # The "New" rows lie at 289..352 and 354..412: the low path crosses the second.
    rows = read_page(stacked(busy2(), QUEEN_STRIP[1], QUEEN_STRIP)).rows
    assert at_top(rows) and sum(row.in_progress for row in rows) == 3
    assert "new" in swipe_problem(*SWIPE_FORWARD_LOW, rows)
    assert swipe_problem(*SWIPE_FORWARD_BOTTOM, rows) == ""
    low, high = SWIPE_FORWARD_BOTTOM[1].y, SWIPE_FORWARD_BOTTOM[0].y
    assert high - low == 210
    for row in rows:
        if row.kind is RowKind.NEW or row.partial or row.in_progress:
            assert row.bottom < low or row.top > high
    frame = stacked(mf.menu_frame(BUSY2), QUEEN_STRIP[1], QUEEN_STRIP)
    t, device = tapper([frame])
    assert t.page(forward=True).sent and t.page(forward=False).sent
    assert sent(device) == [
        ("swipe", *SWIPE_FORWARD_BOTTOM, 300),
        ("swipe", *SWIPE_BACK_BOTTOM, 300),
    ]


def test_four_busy_rows_are_paged_on_the_short_path():
    # The "New" rows at 334..397 and 399..457, the cut row at 622: no band of 210 px,
    # only the short path over the Minion Prince and the Grand Warden (busy4, live 19.12.).
    frame = stacked(mf.menu_frame(BUSY2), QUEEN_STRIP[1], QUEEN_STRIP, times=2)
    rows = read_page(frame).rows
    assert at_top(rows) and sum(row.in_progress for row in rows) == 4
    t, device = tapper([frame])
    assert t.page(forward=True).sent
    assert sent(device) == [("swipe", *SWIPE_FORWARD_SHORT, 300)]


def test_five_busy_rows_leave_no_free_path_and_nothing_is_swiped():
    # The "New" rows at 379..442 and 444..502, the Minion Prince the last plain row.
    frame = stacked(mf.menu_frame(BUSY2), QUEEN_STRIP[1], QUEEN_STRIP, times=3)
    rows = read_page(frame).rows
    assert at_top(rows) and sum(row.in_progress for row in rows) == 5
    t, device = tapper([frame])
    outcome = t.page(forward=True)
    assert not outcome.sent and "new" in outcome.why and sent(device) == []


def test_the_live_top_with_the_cannon_row_one_px_higher_is_the_top():
    # menu_busy2_live: the same top live at 18:33 (18.12.), the cannon's row at 64..98,
    # one px closer to the strip than on p1_busy2; it was refused as "not at the top".
    page = read_page(rig.panel("menu_busy2_live"))
    assert page is not None
    assert [(r.top, r.bottom) for r in page.rows[:4]] == [
        (55, 62),
        (64, 98),
        (109, 143),
        (144, 176),
    ]
    assert at_top(page.rows)


def test_a_header_right_below_the_strip_still_needs_its_exact_gap():
    page = read_page(busy2())
    assert page is not None
    strip, header = page.rows[0], next(r for r in page.rows if r.kind is RowKind.HEADER)
    for gap in (0, 1, 3):
        moved = replace(header, top=strip.bottom + 1 + gap, bottom=strip.bottom + 33 + gap)
        assert not at_top([strip, moved])
    assert at_top([strip, replace(header, top=strip.bottom + 3, bottom=strip.bottom + 35)])
