"""Walls only (``upgrade_menu_walls_only``) on an offline game: the list of town hall 19 from
real crops of 27.12. (panel strips and the bar of a level 19 wall, no names), and the walls of
the town hall 12 list of 22.12. (``menu_long_game``) paid through their real dialog.

The dialog of ONE wall at 10 000 000 was never captured: the town hall 19 game pays when the
bar's button was tapped, in place of ``_on_dialog``.
"""

from dataclasses import dataclass, field, replace

import frames
import menu_game as mg
import menu_long_game as long
import pytest
from test_upgrade_menu_flow import flow, menu_config

from cocbot import account_run, upgrade_menu_flow, upgrade_menu_tap, upgrade_menu_wall_flow
from cocbot.account import Account
from cocbot.geometry import Frame, Point
from cocbot.upgrade_menu_kinds import RETURN_STILLS
from cocbot.upgrade_menu_points import MENU_X_POINT
from cocbot.upgrade_menu_run import make_chooser
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_menu_walls_only import END_UNPROVEN, NO_WALL_LEFT
from cocbot.upgrade_result import UpgradeStatus

PRICE, FULL = 10_000_000, 29_000_000
# The top of the list, a page without a wall, the wall row above a cut row, the same row
# between whole rows. No page of this list has a town hall row.
TH19 = ("menu_walls19_top", "menu_th19_p4", "menu_walls19_gold", "menu_walls19_elixir")
GOLD, ELIXIR = Point(296, 659), Point(403, 659)


@pytest.fixture(autouse=True)
def each_frame_read_once(monkeypatch):
    """The same frame is looked at many times: ``read_page`` answers from its first read."""
    known = {}

    def read(frame):
        key = frame.tobytes()
        if key not in known:
            known[key] = read_page(frame)
        return known[key]

    for module in (upgrade_menu_flow, upgrade_menu_tap, upgrade_menu_wall_flow):
        monkeypatch.setattr(module, "read_page", read)


def bar_crop(gold: bool) -> Frame:
    """The bar; with ``gold`` its red gold price is the elixir button's white one."""
    crop = frames.data("menu/wall_bar_th19.png").copy()
    if gold:
        crop[160:182, 18:84] = crop[160:182, 126:192]
    return crop


@dataclass
class Th19Game(long.LongGame):
    pages: tuple[str, ...] = TH19
    gold: int = FULL
    elixir: int = 5_000_000
    total: int = 6
    tapped_rows: list[int] = field(default_factory=list)

    def frame(self) -> Frame:
        if self.once or self.state != "bar":
            return super().frame()
        frame = long.bordered(self._panel(), self.row)
        frames.put(frame, bar_crop(self.gold >= PRICE), Point(236, 455))
        return self.stamp(frame)

    def tap(self, point: Point) -> None:
        if self.state == "bar" and point in (GOLD, ELIXIR):
            self.actions.append(("tap", point))
            self.state, self.pay = "dialog", "gold" if point == GOLD else "elixir"
        elif self.state == "bar" and not mg._near(point, MENU_X_POINT, 10):
            self.actions.append(("tap", point))
            self.strays.append(("tap", point))
        else:
            super().tap(point)

    def _entry(self, point: Point) -> None:
        rows = [r for r in long.rows_of(self.pages[self.page]) if r.top + 10 <= point.y]
        row = rows[-1]
        if row.name_id == "wall" and point.y < row.top + 28:
            self.row, self.tapped, self.state = row, "wall", "bar"
            self.tapped_rows.append(row.badge)
        else:
            self.strays.append(("entry", row.name_id))


def th19_call(window_config, game, *, walls=20, **menu):
    config = menu_config(window_config, **menu)
    config = replace(config, upgrade=replace(config.upgrade, menu=only(config)))
    upgrade = flow(
        config, game, chooser=make_chooser(config.upgrade.menu, ("gold", "elixir"), 0.95)
    )
    upgrade._wall_budget, upgrade._th = walls, 19
    upgrade._caps = {"gold": FULL, "elixir": FULL, "dark_elixir": 470_000}

    def paid(row, kind, pay, before):
        assert (game.state, game.pay, kind) == ("dialog", pay, "wall")
        assert before.resources[pay] >= PRICE == row.price
        setattr(game, pay, getattr(game, pay) - PRICE)
        game.paid.append(pay)
        game.state, upgrade._spent = "menu", PRICE
        return UpgradeStatus.DONE, ""

    upgrade._on_dialog = paid
    return upgrade


def only(config):
    return config.upgrade.menu.only_walls()


def test_a_full_gold_storage_of_town_hall_19_buys_two_walls_and_keeps_the_rest(window_config):
    game = Th19Game()
    result = th19_call(window_config, game).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    # 29 M, 19 M (66 %), 9 M: below half, and no third wall.
    assert (game.paid, game.gold, game.elixir) == (["gold", "gold"], 9_000_000, 5_000_000)
    assert (result.walls, result.spent, result.kind) == (2, 2 * PRICE, "wall")
    # Three swipes down to the walls, not one more: the storage says that it is over.
    assert result.taps.count("menu_page") == 3 and game.tapped_rows == [20, 20]
    assert (game.state, game.strays) == ("home", [])


def test_the_fuller_storage_pays(window_config):
    game = Th19Game(pages=TH19[3:], gold=28_000_000, elixir=FULL)
    th19_call(window_config, game, walls=1).run()
    assert (game.paid, game.elixir, game.gold) == (["elixir"], 19_000_000, 28_000_000)


def test_the_red_gold_price_is_no_button(window_config, monkeypatch):
    # The counter says 29 M, the bar's price is red: nothing is tapped on it.
    monkeypatch.setitem(globals(), "bar_crop", lambda gold: frames.data("menu/wall_bar_th19.png"))
    game = Th19Game(pages=TH19[3:])
    result = th19_call(window_config, game).run()
    assert result.status is UpgradeStatus.ABORTED and result.free_abort
    assert (game.paid, game.strays, game.state) == ([], [], "home")


def test_storages_that_are_not_full_buy_nothing(window_config):
    game = Th19Game(pages=TH19[3:], gold=20_000_000, elixir=20_000_000)
    result = th19_call(window_config, game).run()
    assert result.status is UpgradeStatus.NOTHING_ELIGIBLE and "not_full" in result.reason
    assert (game.paid, game.tapped_rows, game.state) == ([], [], "home")


def test_a_list_without_walls_ends_quietly_and_nothing_else_is_tapped(window_config):
    # Rows that both storages pay, and the switches for them on: none is touched. Nothing
    # lies below the last row of the second page: here the list ends with it.
    game = Th19Game(pages=long.LONG[:2], gold=14_000_000, elixir=14_000_000)
    upgrade = th19_call(window_config, game, heroes=True, new_free=True)
    upgrade._caps, upgrade._th = {"gold": 14_000_000, "elixir": 14_000_000}, 12
    result = upgrade.run()
    assert (result.status, result.reason) == (UpgradeStatus.NOTHING_ELIGIBLE, NO_WALL_LEFT)
    assert result.complete and set(result.taps) == {"menu_open", "menu_page", "menu_x"}
    # To the end, the swipes that do not move it, and one back up that does.
    assert result.taps.count("menu_page") == 1 + RETURN_STILLS + 1
    assert (game.paid, game.tapped_rows, game.strays) == ([], [], [])


def test_a_hole_in_the_list_is_no_proof_that_no_wall_is_left(window_config):
    game = Th19Game(pages=TH19[:2])
    result = th19_call(window_config, game).run()
    assert result.status is UpgradeStatus.NOTHING_ELIGIBLE and not result.complete


def test_walls_above_the_town_hall_are_no_walls_left(window_config):
    # The whole list of 22.12. to its end; its walls lead to the levels 11, 12 and 13.
    game = Th19Game(pages=long.LONG)
    upgrade = th19_call(window_config, game)
    upgrade._th = 7
    result = upgrade.run()
    assert (result.status, result.reason) == (UpgradeStatus.NOTHING_ELIGIBLE, NO_WALL_LEFT)
    assert result.complete and game.tapped_rows == []


@pytest.mark.parametrize(
    ("pages", "moves"),
    [
        (TH19, 0),  # at the top
        (long.LONG, 3),  # further down, a cut row below
        (long.LONG, 1),  # further down, where the last row just fits: only the swipe back tells
    ],
)
def test_swallowed_swipes_are_no_end_of_the_list(window_config, pages, moves):
    # Live 22.12., run 93: the game took no swipe any more. Walls lie further down.
    class Stuck(Th19Game):
        def swipe(self, start, end, duration_ms=300):
            if self.page < moves:
                super().swipe(start, end, duration_ms)

    game = Stuck(pages=pages)
    result = th19_call(window_config, game).run()
    assert result.status is UpgradeStatus.NOTHING_ELIGIBLE and not result.complete
    assert END_UNPROVEN in result.reason and result.reason != NO_WALL_LEFT
    assert (game.paid, game.tapped_rows, game.state) == ([], [], "home")


def test_no_free_builder_opens_nothing(window_config):
    game = Th19Game(free=0)
    result = th19_call(window_config, game).run()
    assert (result.status, result.reason) == (UpgradeStatus.SKIPPED, "no free builder")
    assert game.inputs == []


# -- the real dialog, town hall 12 -------------------------------------------------------


def th12_call(window_config, game, *, walls=20, **menu):
    config = menu_config(window_config, **menu)
    config = replace(config, upgrade=replace(config.upgrade, menu=only(config)))
    upgrade = flow(
        config, game, chooser=make_chooser(config.upgrade.menu, ("gold", "elixir"), 0.95)
    )
    upgrade._wall_budget = walls
    return upgrade


def test_the_walls_of_town_hall_12_are_paid_through_their_dialog(window_config):
    game = long.LongGame(gold=14_000_000, elixir=13_500_000)
    result = th12_call(window_config, game, walls=2).run()
    assert (result.reason, result.walls, game.paid) == ("", 2, [long.PRICE] * 2)
    assert (game.gold, game.elixir) == (13_500_000, 13_500_000)
    assert (game.free, game.state, game.strays) == (1, "home", [])


def test_a_dialog_in_another_currency_is_left(window_config):
    # The elixir button is tapped; this game only has the picture of the gold dialog.
    game = long.LongGame(gold=13_500_000, elixir=14_000_000)
    result = th12_call(window_config, game, walls=2).run()
    assert (result.status, result.reason) == (UpgradeStatus.ABORTED, "dialog check confirm_icon")
    assert result.free_abort and game.pay == "elixir"
    assert (game.paid, game.state, game.strays) == ([], "home", [])


def test_the_reserve_of_a_storage_is_kept(window_config):
    game = Th19Game(pages=TH19[3:])
    result = th19_call(window_config, game, reserve_gold=10_000_000).run()
    assert (result.walls, game.gold) == (1, 19_000_000)


# -- the look at the account ---------------------------------------------------------------


def test_the_town_hall_is_read_with_walls_only_in_the_configuration(window_config, monkeypatch):
    config = menu_config(window_config)
    config = replace(config, upgrade=replace(config.upgrade, menu=only(config)))
    game = long.LongGame()

    def make(config, classifier, device, files, chooser, menu, *, decide_only, **_):
        config = replace(config, upgrade=replace(config.upgrade, menu=menu))
        return flow(config, game, chooser=chooser, decide_only=decide_only)

    monkeypatch.setattr(account_run, "make_menu_upgrade", make)
    look = account_run.make_look(config, frames.shipped_classifier(), lambda s: None, lambda: 0.0)
    account = look(game, Account(gold=14_000_000, elixir=14_000_000))
    assert (account.town_hall, game.paid, game.state) == (12, [], "home")
