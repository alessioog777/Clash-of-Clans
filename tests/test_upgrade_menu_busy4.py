"""Four busy rows on top of the builder menu (live 19.12. run 28): after the bot had
bought a cannon, the "New" rows lay at 333..390 and 398..456 and every swipe path crossed
one; the page was refused ("the swipe crosses a row that is new") and nothing was bought.
The short path 496..604 presses and releases on the Minion Prince and the Grand Warden
and crosses no row but those.

``menu_busy4top_0`` .. ``_3`` are the panel strips (x 808..1199) of the four frames
``captures/en/busy4/*_busy4_00001..4.png`` of the menu's top page standing still: the
cannon 2h, the cannon 7h, the cannon 9h and the queen 2d busy. Checked by eye: no player
name in any of them.
"""

import itertools

import menu_frames as mf
import menu_game as mg
import menu_rig as rig
import pytest
from test_upgrade_menu_busy import CANNON, moved_up
from test_upgrade_menu_flow import flow, menu_config, swipes
from test_upgrade_menu_tap import sent, tapper

from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_listing import at_top, same_page
from cocbot.upgrade_menu_points import (
    SWIPE_BACK_SHORT,
    SWIPE_FORWARD_LOW,
    SWIPE_FORWARD_SHORT,
    SWIPE_MARGIN,
)
from cocbot.upgrade_menu_tap import SWIPES, swipe_problem, untouchable
from cocbot.upgrade_menu_vision import MenuPage, read_page
from cocbot.upgrade_result import UpgradeStatus

FRAMES = [f"menu_busy4top_{index}" for index in range(4)]
CUT, HEADER = rig.CUT, rig.HEADER
ROWS = [
    CUT,
    CANNON,
    CANNON,
    CANNON,
    rig.QUEEN,
    HEADER,
    ("hero", "barbarian_king", 1, 41, 29000, "dark", True),
    ("new", "squad_barracks", 1, None, 850000, "elixir", True),
    ("new", "crafting_station", 1, None, None, "free", False),
    HEADER,
    ("hero", "minion_prince", 1, 37, 21000, "dark", True),
    ("hero", "grand_warden", 1, 34, 3700000, "elixir", True),
    CUT,
]
# The page each committed crop is swiped on (forward and back), before the short path
# was added: every one of them keeps its path.
PATHS = {
    **dict.fromkeys(
        [f"menu_burst_{i}" for i in range(10)] + ["menu_busy2_live", "menu_busy2_p1"], "low"
    ),
    **{f"menu_busy3top_{i}": "bottom" for i in range(6)},
    **dict.fromkeys(["menu_e01_p1", "menu_e01_p2", "menu_e01_p3"], "main"),
    **dict.fromkeys(["menu_e02_top", "menu_e11_top2"], "main"),
    **dict.fromkeys(["menu_e01_p4", "menu_e01_p5", "menu_e01_p6"], "high"),
    "menu_e06_hero_hall": "high",
    **dict.fromkeys(["menu_e04_tower_sel", "menu_e07_wall_sel", "menu_e09_wall_sel"], None),
    **dict.fromkeys(FRAMES, "short"),
}
NAMES = ("main", "high", "low", "bottom", "short")


def page_of(name: str) -> MenuPage:
    page = read_page(rig.panel(name))
    assert page is not None
    return page


def first_path(rows, forward: bool) -> str | None:
    paths = SWIPES[forward]
    return next((n for n, p in zip(NAMES, paths, strict=True) if not swipe_problem(*p, rows)), None)


@pytest.mark.parametrize("name", FRAMES)
def test_every_frame_reads_four_busy_rows_on_top(name):
    rows = page_of(name).rows
    assert [rig.as_expected(row) for row in rows] == ROWS
    assert at_top(rows) and sum(row.in_progress for row in rows) == 4


def test_every_two_frames_are_the_same_page():
    pages = [page_of(name) for name in FRAMES]
    assert all(same_page(a, b) for a, b in itertools.combinations(pages, 2))


@pytest.mark.parametrize("name", FRAMES)
def test_only_the_short_path_keeps_off_the_new_rows(name):
    rows = page_of(name).rows
    for forward in (True, False):
        *longer, short = SWIPES[forward]
        assert all("new" in swipe_problem(*path, rows) for path in longer)
        assert swipe_problem(*short, rows) == ""
    # Pressed and released on a plain row (never a header, "New" or busy row) with the
    # margin, and nothing but plain rows and gaps lie between.
    low, high = SWIPE_FORWARD_SHORT[1].y, SWIPE_FORWARD_SHORT[0].y
    near = [r for r in rows if r.top - SWIPE_MARGIN <= high and low <= r.bottom + SWIPE_MARGIN]
    assert [row.name_id for row in near] == ["minion_prince", "grand_warden"]
    assert all(row.kind is RowKind.HERO and untouchable(row) == "" for row in near)
    for y in (low, high):
        assert any(row.top + SWIPE_MARGIN <= y <= row.bottom - SWIPE_MARGIN for row in near)


def test_the_page_is_swiped_on_the_short_path_both_ways():
    t, device = tapper([mf.menu_frame(FRAMES[0])])
    assert t.page(forward=True).sent and t.page(forward=False).sent
    assert sent(device) == [
        ("swipe", *SWIPE_FORWARD_SHORT, 300),
        ("swipe", *SWIPE_BACK_SHORT, 300),
    ]


def test_after_one_short_page_the_new_rows_lie_above_the_low_path():
    # Moved up by the short path's 108 px (black below: the rows further down are not in
    # the crop) the "New" rows lie above the low path, which pages on from there.
    frame = moved_up(rig.panel(FRAMES[0]), SWIPE_FORWARD_SHORT[0].y - SWIPE_FORWARD_SHORT[1].y)
    rows = read_page(frame).rows
    new_rows = [row for row in rows if row.kind is RowKind.NEW]
    assert [(row.top, row.bottom) for row in new_rows] == [(225, 282), (291, 348)]
    assert all(row.bottom + SWIPE_MARGIN < SWIPE_FORWARD_LOW[1].y for row in new_rows)


@pytest.mark.parametrize("name", sorted(PATHS))
def test_every_committed_page_keeps_its_path(name):
    rows = page_of(name).rows
    assert first_path(rows, True) == first_path(rows, False) == PATHS[name]


def test_the_flow_pages_busy4_on_the_short_path_and_buys_nothing_from_one_page(window_config):
    # The game shows busy4 only: the short swipe is sent, the list does not move ("never
    # moved"), nothing is bought.
    game = mg.MenuGame(pages=(FRAMES[0],))
    result = flow(menu_config(window_config), game).run()
    assert (result.status, result.complete) == (UpgradeStatus.NOTHING_ELIGIBLE, False)
    assert result.reason == "list never moved"
    assert swipes(game) and set(swipes(game)) == {SWIPE_FORWARD_SHORT}
    assert CONFIRM_POINT not in game.taps and (game.state, game.strays) == ("home", [])
