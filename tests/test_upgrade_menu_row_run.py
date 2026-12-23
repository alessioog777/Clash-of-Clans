"""Whole rows of walls and the list that jumps to its top, end to end on ``RowGame``."""

import menu_live_walls as lw
import menu_long_game as long
import menu_row_game as rg
import pytest
from test_upgrade_menu_flow import captures
from test_upgrade_menu_long import live_call

from cocbot import (
    upgrade_menu_flow,
    upgrade_menu_row_run,
    upgrade_menu_tap,
    upgrade_menu_wall_flow,
)
from cocbot.errors import UpgradeError
from cocbot.upgrade_menu_home import COMMITS
from cocbot.upgrade_menu_kinds import MAX_RETURNS, RETURN_PAGES
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_result import MenuEnd, MenuLocked, UpgradeStatus

ONE = long.PRICE
READERS = (
    upgrade_menu_flow, upgrade_menu_row_run, upgrade_menu_tap, upgrade_menu_wall_flow, long,
)  # fmt: skip
PAGES = {}


@pytest.fixture(autouse=True)
def read_once(monkeypatch):
    """``read_page`` (0.6 s, a pure function of the panel) once for each different panel."""

    def read(frame):
        panel = frame[:, 808:].tobytes()
        if panel not in PAGES:
            PAGES[panel] = read_page(frame)
        return PAGES[panel]

    for module in READERS:
        monkeypatch.setattr(module, "read_page", read)


def call(window_config, game, *, walls=20, **menu):
    return live_call(window_config, game, walls=walls, **{"walls_select_row": True, **menu})


def assert_clean(game):
    """Home, no tap beside a button, "Rotate Row" and "Upgrade More" never touched."""
    assert (game.state, game.strays) == ("home", [])
    assert game.tapped_near(rg.ROTATE_ROW) == 0 and game.tapped_near(rg.UPGRADE_MORE) == 0


# -- the list jumps to its top (B) ---------------------------------------------------------------


def test_after_a_jump_to_the_top_the_cheapest_walls_are_paged_to_again(window_config):
    game = rg.RowGame(jump="any")
    result = live_call(window_config, game, walls=3).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    # Never the lone "Wall x 7" (750 000) of the top page.
    assert game.paid == [ONE] * 3 and result.walls == 3
    assert result.taps.count("menu_page") == 7 + 2 * 5
    assert_clean(game)


@pytest.mark.parametrize("stuck", [(0, 1, 2, 3, 4), (1, 1)])
def test_swallowed_swipes_on_the_way_back_do_not_end_the_call(window_config, stuck):
    # A page shown once more for each swallowed swipe: five single ones, or two in a row.
    class Swallowed(rg.RowGame):
        def _to_top(self):
            down = (rg.JUMP, *long.LONG[1:])
            self.pages = tuple(p for i, p in enumerate(down) for _ in range(1 + stuck.count(i)))
            self.page = 0

    game = Swallowed(jump="any")
    result = live_call(window_config, game, walls=3).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    assert game.paid == [ONE] * 3 and result.walls == 3
    assert_clean(game)


def test_the_returns_of_one_call_are_limited(window_config):
    game = rg.RowGame(jump="any")
    result = live_call(window_config, game, walls=20).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    assert game.paid == [ONE] * (MAX_RETURNS + 1)
    assert result.taps.count("menu_page") <= 7 + MAX_RETURNS * RETURN_PAGES
    assert_clean(game)


def test_walls_that_are_not_found_again_end_the_call_with_what_it_bought(window_config):
    class Short(rg.RowGame):
        def _to_top(self):
            self.pages, self.page = (rg.JUMP, *long.LONG[1:3]), 0

    game = Short(jump="any")
    result = live_call(window_config, game, walls=3).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    assert game.paid == [ONE] and result.walls == 1
    assert_clean(game)


# -- a whole row (C) -------------------------------------------------------------------------


def test_a_row_of_14_is_bought_with_one_okay_then_single_walls_fill_the_call(window_config):
    game = rg.RowGame()
    result = call(window_config, game).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    # 14 walls at once; the list jumped; the next row of 14 is more than the 6 left.
    assert game.paid == [rg.TOTAL] + [ONE] * 6
    assert (result.walls, result.spent) == (20, rg.TOTAL + 6 * ONE)
    assert (game.gold, game.elixir) == (14_000_000 - 5_000_000, 13_693_126)
    assert result.taps.count("menu_wall_row_okay") == 1
    assert result.taps.count("menu_wall_select_row") == 2
    assert result.taps.count("menu_wall_reselect") == 2
    # Every wall counts toward the hourly limit, not every tap.
    assert result.wall_inputs == 20
    assert_clean(game)


def test_exactly_the_walls_left_are_bought_as_a_row(window_config):
    game = rg.RowGame()
    result = call(window_config, game, walls=rg.WALLS).run()
    assert (result.status, result.walls, game.paid) == (UpgradeStatus.DONE, 14, [rg.TOTAL])
    assert "menu_confirm" not in result.taps and result.wall_inputs == 14
    assert_clean(game)


def test_a_row_is_paid_with_elixir_when_that_is_the_full_storage(window_config):
    # 6.5M gold, 13.7M elixir (the elixir dialog of this game is composed).
    game = rg.RowGame(gold=6_500_000)
    result = call(window_config, game).run()
    assert (result.status, result.resource) == (UpgradeStatus.DONE, "elixir")
    assert game.paid == [rg.TOTAL] + [ONE] * 6
    assert (game.gold, game.elixir) == (6_500_000, 13_693_126 - 5_000_000)
    assert_clean(game)


def test_off_by_default_no_row_is_ever_selected(window_config):
    game = rg.RowGame()
    result = live_call(window_config, game, walls=3).run()
    assert game.paid == [ONE] * 3 and result.status is UpgradeStatus.DONE
    assert not [t for t in result.taps if t.startswith(("menu_wall_row", "menu_wall_select"))]
    assert_clean(game)


@pytest.mark.parametrize(
    ("walls", "menu"),
    [
        (10, {}),  # 14 walls, 10 left to the call
        (20, {"reserve_gold": 10_600_000}),  # 3.4M above the reserve
    ],
)
def test_a_row_that_does_not_fit_leads_back_to_single_walls(window_config, walls, menu):
    game = rg.RowGame()
    result = call(window_config, game, walls=walls, **menu).run()
    assert result.status is UpgradeStatus.DONE and set(game.paid) == {ONE}
    assert result.walls == len(game.paid) >= 10
    assert result.taps.count("menu_wall_select_row") == 1
    assert "menu_wall_row_buy" not in result.taps
    assert game.gold >= menu.get("reserve_gold", 0)
    assert_clean(game)


def test_the_way_back_to_one_wall_pages_down_after_a_jump(window_config):
    # Live 23.12.: the tap on the other wall row brought the list to its top.
    game = rg.RowGame(jump_back=True)
    result = call(window_config, game, walls=3).run()
    assert (result.status, result.walls, game.paid) == (UpgradeStatus.DONE, 3, [ONE] * 3)
    assert result.taps.count("menu_wall_reselect") == 2
    assert "menu_wall_row_buy" not in result.taps
    assert_clean(game)


def test_without_another_wall_row_the_row_is_selected_anew(window_config, monkeypatch):
    # Live 23.12.: the tap on the selected row deselected it and the list jumped to its top.
    real = upgrade_menu_row_run.entry_problem
    monkeypatch.setattr(
        upgrade_menu_row_run,
        "entry_problem",
        lambda row: "not on the page" if row.badge != 11 else real(row),
    )
    game = rg.RowGame(jump_back=True)
    result = call(window_config, game, walls=3).run()
    assert (result.status, result.walls, game.paid) == (UpgradeStatus.DONE, 3, [ONE] * 3)
    assert result.taps.count("menu_wall_reselect") == 2
    assert_clean(game)


def test_a_row_still_on_the_page_is_not_paged_away_from(window_config):
    game = rg.RowGame()
    result = call(window_config, game, walls=3).run()
    single = rg.RowGame()
    plain = live_call(window_config, single, walls=3).run()
    assert result.taps.count("menu_wall_reselect") == 2 and game.paid == [ONE] * 3
    assert result.taps.count("menu_page") == plain.taps.count("menu_page")


def test_another_screen_on_the_way_back_ends_the_call_without_input(window_config, monkeypatch):
    game = rg.RowGame(jump_back=True)
    menu = call(window_config, game, walls=3)
    sent = []

    def lost(*_args, **_kwargs):
        sent.append(len(game.actions))
        raise MenuEnd(UpgradeStatus.STUCK, "unexpected screen")

    monkeypatch.setattr(menu, "_back_to_walls", lost)
    result = menu.run()
    assert (result.status, result.reason) == (UpgradeStatus.STUCK, "unexpected screen")
    assert len(game.actions) == sent[0] and game.paid == []


def test_no_row_is_tried_when_two_walls_do_not_fit(window_config):
    game = rg.RowGame()
    result = call(window_config, game, walls=1).run()
    assert game.paid == [ONE] and "menu_wall_select_row" not in result.taps
    game = rg.RowGame()
    result = call(window_config, game, reserve_gold=13_600_000).run()
    assert game.paid == [ONE] and "menu_wall_select_row" not in result.taps


def test_a_bar_without_select_row_buys_one_wall(window_config):
    game = rg.RowGame(select_row=False)
    result = call(window_config, game, walls=2).run()
    assert (result.status, game.paid) == (UpgradeStatus.DONE, [ONE] * 2)
    assert "menu_wall_select_row" not in result.taps
    assert_clean(game)


def test_an_unread_total_leads_back_to_single_walls(window_config):
    bar = lw.crop("row_row_bar").copy()
    bar[66:77, 132:141] = bar[95, 209]  # the "3" of the gold total painted over
    game = rg.RowGame(row_bar=bar)
    result = call(window_config, game, walls=2 + rg.WALLS).run()
    assert result.status is UpgradeStatus.DONE and set(game.paid) == {ONE}
    assert "menu_row_bar" in captures(game) and "menu_wall_row_buy" not in result.taps
    assert_clean(game)


@pytest.mark.parametrize("dialog", ["amount", "resource"])
def test_a_dialog_that_asks_something_else_is_cancelled(window_config, dialog):
    shown = lw.crop("row_dlg_gold40") if dialog == "amount" else rg.elixir_dialog()
    game = rg.RowGame(dialog=shown)
    result = call(window_config, game, walls=15).run()
    assert result.status is UpgradeStatus.DONE and set(game.paid) == {ONE}
    assert result.taps.count("menu_wall_row_cancel") == 1
    assert "menu_wall_row_okay" not in result.taps and "menu_row_dialog" in captures(game)
    assert_clean(game)


@pytest.mark.parametrize("takes", [0, 250_000, 3_250_000, 3_750_000])
def test_a_storage_that_does_not_drop_by_the_total_ends_the_call(window_config, takes):
    game = rg.RowGame(takes=takes)
    result = call(window_config, game).run()
    assert result.status is UpgradeStatus.UNVERIFIED and not result.free_abort
    assert game.paid == [takes] and (result.walls, result.spent) == (0, 0)
    # Unproven, but the walls count toward the limits.
    assert result.wall_inputs == 14 and "menu_wall_row_okay" in COMMITS
    assert MenuLocked("locked", result).confirmed
    assert_clean(game)


def test_a_row_that_stays_selected_buys_nothing(window_config):
    game = rg.RowGame(leads_back=False)
    result = call(window_config, game, walls=10).run()
    assert (result.status, game.paid) == (UpgradeStatus.ABORTED, [])
    assert result.free_abort and "wall bar" in result.reason
    assert_clean(game)


def test_okay_is_never_sent_twice_in_a_round(window_config):
    game = rg.RowGame()
    upgrade = call(window_config, game)
    upgrade.tapper.committed = True
    with pytest.raises(UpgradeError, match="never twice"):
        upgrade.tapper.row("wall_row_okay", lambda frame: rg.ROW_GOLD, "x")
    with pytest.raises(UpgradeError, match="no input of a row"):
        upgrade.tapper.row("wall_bar", lambda frame: rg.ROW_GOLD, "x")
