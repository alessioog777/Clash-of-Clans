"""A wall bought from the builder menu, end to end on the offline game of
``menu_wall_game``: decide only, gold and elixir, and every way the call must end without
a tap on the bar's other buttons or a second confirm."""

from dataclasses import dataclass

import menu_game as mg
import menu_wall_game as wg
import pytest
import upgrade_rig as ur
from test_upgrade_menu_flow import captures, flow, menu_config

from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_run import make_chooser
from cocbot.upgrade_priority import MenuDecision, PriorityChooser, PriorityTable
from cocbot.upgrade_result import UpgradeStatus

PRICE = wg.WALL_PRICE
FORBIDDEN_ON_BAR = (wg.RING,)


class WallPick:
    """Picks the wall row with ``badge`` (c9's bar is the one of the badge 11 row)."""

    def __init__(self, badge: int = 11, pay: str = "gold") -> None:
        self.badge, self.pay = badge, pay

    def choose(self, snapshot):
        index = next(
            i
            for i, row in enumerate(snapshot.rows)
            if row.kind == "wall" and row.target_level == self.badge
        )
        return MenuDecision(index, "wall", "priority walls/wall", pay=self.pay)


def walls_config(window_config, **menu):
    return menu_config(window_config, menu_walls=True, heroes=False, **menu)


def bar_taps(game):
    return [t for t in game.taps if t in (wg.GOLD_BUTTON, wg.ELIXIR_BUTTON, *FORBIDDEN_ON_BAR)]


def assert_home(game):
    assert (game.state, game.strays) == ("home", [])
    assert not [t for t in game.taps if t in FORBIDDEN_ON_BAR]


# -- choosing ----------------------------------------------------------------------------


def walls_only(config, **kw):
    table = PriorityTable(("defense",), {"defense": ("archer_tower",)})
    return PriorityChooser(table, config.upgrade.menu, game_caps(), **kw)


def test_decide_only_chooses_the_lowest_wall_and_taps_no_row(window_config):
    config = walls_config(window_config)
    game = wg.WallGame(gold=600_000)
    result = flow(config, game, chooser=walls_only(config), decide_only=True).run()
    assert (result.status, result.item, result.kind) == (UpgradeStatus.SKIPPED, "wall", "wall")
    assert result.decided and result.reason == "decide_only: priority walls/wall"
    assert not [t for t in game.taps if t.x == 940] and bar_taps(game) == []
    assert_home(game)


def test_menu_walls_off_never_chooses_a_wall(window_config):
    config = menu_config(window_config, heroes=False)
    game = wg.WallGame(gold=600_000)
    result = flow(config, game, chooser=walls_only(config), decide_only=True).run()
    assert result.status is UpgradeStatus.NOTHING_ELIGIBLE and result.item is None


# -- buying ------------------------------------------------------------------------------


def test_a_wall_is_bought_with_gold_on_the_menu_and_the_village_left_plain(window_config):
    game = wg.WallGame()
    result = flow(walls_config(window_config), game, chooser=WallPick()).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    assert (result.item, result.kind, result.resource) == ("wall", "wall", "gold")
    assert (result.price, result.spent) == (PRICE, PRICE)
    # Paid exactly the price; a wall takes no builder.
    assert (game.gold, game.elixir, game.free) == (mg.GOLD - PRICE, mg.ELIXIR, 5)
    assert bar_taps(game) == [wg.GOLD_BUTTON] and game.taps.count(CONFIRM_POINT) == 1
    assert result.taps.count("menu_wall_bar") == 1 and result.taps.count("menu_confirm") == 1
    assert result.taps[-3:] == ("menu_x", "menu_zoom", "menu_deselect")
    assert captures(game) == []
    assert_home(game)


def test_a_wall_is_bought_with_elixir(window_config, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "cocbot.upgrade_vision.TEMPLATES_DIR", ur.drop_template(tmp_path / "templates")
    )
    game = wg.WallGame(after="village")
    result = flow(walls_config(window_config), game, chooser=WallPick(pay="elixir")).run()
    assert (result.status, result.resource, result.spent) == (UpgradeStatus.DONE, "elixir", PRICE)
    assert (game.gold, game.elixir, game.free) == (mg.GOLD, mg.ELIXIR - PRICE, 5)
    assert bar_taps(game) == [wg.ELIXIR_BUTTON] and game.taps.count(CONFIRM_POINT) == 1
    # The menu closed by itself after the confirm: no menu X.
    assert "menu_x" not in result.taps
    assert_home(game)


def test_the_wall_limits_keep_the_menu_from_buying_a_wall(window_config):
    config = walls_config(window_config)
    game = wg.WallGame()
    upgrade = flow(config, game, chooser=WallPick())
    upgrade._wall_budget = 0
    result = upgrade.run()
    assert result.status is UpgradeStatus.NOTHING_ELIGIBLE and "wall limits" in result.reason
    assert not [t for t in game.taps if t.x == 940] and CONFIRM_POINT not in game.taps
    assert_home(game)


def test_without_menu_walls_a_wall_decision_is_never_bought(window_config):
    # Defence in depth: a chooser other than PriorityChooser picks a wall anyway.
    config = menu_config(window_config, menu_walls=False, heroes=False)
    game = wg.WallGame()
    result = flow(config, game, chooser=WallPick()).run()
    assert result.status is UpgradeStatus.NOTHING_ELIGIBLE and "walls are off" in result.reason
    assert not [t for t in game.taps if t.x == 940] and CONFIRM_POINT not in game.taps
    assert game.gold == mg.GOLD
    assert_home(game)


def test_a_wall_is_bought_while_every_builder_is_busy(window_config):
    game = wg.WallGame(free=0)
    result = flow(walls_config(window_config), game, chooser=WallPick()).run()
    assert (result.status, result.spent) == (UpgradeStatus.DONE, PRICE)
    assert (game.gold, game.free) == (mg.GOLD - PRICE, 0)
    assert_home(game)


def test_without_walls_no_free_builder_opens_no_menu(window_config):
    game = wg.WallGame(free=0)
    upgrade = flow(walls_config(window_config), game, chooser=WallPick())
    upgrade._wall_budget = 0
    result = upgrade.run()
    assert (result.status, result.reason) == (UpgradeStatus.SKIPPED, "no free builder")
    assert game.taps == []


# -- what the bar must show --------------------------------------------------------------


def test_a_banner_of_another_level_is_never_paid(window_config):
    # The real chooser takes the lowest level (badge 10): the bar shows level 10, not 9.
    config = walls_config(window_config)
    game = wg.WallGame(gold=600_000)
    result = flow(config, game, chooser=walls_only(config)).run()
    assert result.status is UpgradeStatus.ABORTED
    assert result.reason == "wall bar: banner_level 10 not 9"
    assert bar_taps(game) == [] and CONFIRM_POINT not in game.taps
    assert captures(game) == ["menu_wall_bar"]
    assert (game.gold, game.badge) == (600_000, 10)
    assert_home(game)


@pytest.mark.parametrize(("bar", "why"), [("smudged", "price None")])
def test_a_bar_that_fails_a_check_is_left_untouched(window_config, bar, why):
    game = wg.WallGame(bar=bar)
    result = flow(walls_config(window_config), game, chooser=WallPick()).run()
    assert result.status is UpgradeStatus.ABORTED and why in result.reason
    assert bar_taps(game) == [] and captures(game) == ["menu_wall_bar"]
    assert_home(game)


def test_a_dialog_price_other_than_the_list_price_is_never_confirmed(window_config):
    # The live elixir dialog asks 750 000 for the row of 250 000.
    game = wg.WallGame(real_elixir=True)
    result = flow(walls_config(window_config), game, chooser=WallPick(pay="elixir")).run()
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "dialog check price_mismatch",
    )
    assert bar_taps(game) == [wg.ELIXIR_BUTTON]
    assert CONFIRM_POINT not in game.taps and DIALOG_X_POINT in game.taps
    assert captures(game) == ["menu_dialog_price_mismatch"]
    assert game.elixir == mg.ELIXIR
    assert_home(game)


# -- unexpected screens and payments -----------------------------------------------------


def test_a_screen_never_seen_after_the_row_tap_stops_supervised(window_config):
    game = wg.WallGame(on_row="unknown")
    result = flow(walls_config(window_config), game, chooser=WallPick()).run()
    assert result.status is UpgradeStatus.STOP_SUPERVISED
    assert captures(game) == ["menu_wall_unexpected"] and bar_taps(game) == []
    assert_home(game)


def test_an_unknown_screen_after_the_confirm_stops_supervised(window_config):
    game = wg.WallGame(after="unknown", unknown_looks=16)
    result = flow(walls_config(window_config), game, chooser=WallPick()).run()
    assert result.status is UpgradeStatus.STOP_SUPERVISED and result.spent == 0
    assert captures(game) == ["menu_after_confirm"]
    assert game.taps.count(CONFIRM_POINT) == 1
    assert_home(game)


@pytest.mark.parametrize("after", ["unpaid", "stays"])
def test_a_counter_that_does_not_drop_is_unverified(window_config, after):
    game = wg.WallGame(after=after)
    result = flow(walls_config(window_config), game, chooser=WallPick()).run()
    assert result.status is UpgradeStatus.UNVERIFIED and result.spent == 0
    assert game.taps.count(CONFIRM_POINT) == 1 and game.gold == mg.GOLD
    assert bar_taps(game) == [wg.GOLD_BUTTON]
    assert_home(game)


@dataclass
class HiddenCounter(wg.WallGame):
    """After the confirm the gold counter cannot be read until the wheel turns out (never
    with ``for_good``): live 23.12., the waterfall behind the bar's transparent part."""

    for_good: bool = False

    def stamp(self, frame, builders=True):
        super().stamp(frame, builders)
        turned = any(a[0] == "wheel" for a in self.actions)
        if CONFIRM_POINT in self.taps and (self.for_good or not turned):
            frame[749, mg._COLUMN["gold"]] = 0
        return frame


def test_a_counter_hidden_after_the_confirm_is_proven_at_home(window_config):
    game = HiddenCounter()
    result = flow(walls_config(window_config), game, chooser=WallPick()).run()
    assert result.status is UpgradeStatus.DONE, result.reason
    assert (result.walls, mg.GOLD - game.gold) == (1, result.spent) and result.spent > 0
    assert game.taps.count(CONFIRM_POINT) == 1 and captures(game) == ["menu_counter_unread"]


@pytest.mark.parametrize(("after", "for_good"), [("menu", True), ("unpaid", False)])
def test_a_hidden_counter_that_proves_nothing_at_home_stays_unverified(
    window_config, after, for_good
):
    game = HiddenCounter(after=after, for_good=for_good)
    result = flow(walls_config(window_config), game, chooser=WallPick()).run()
    assert result.status is UpgradeStatus.UNVERIFIED and "at home:" in result.reason
    assert (result.spent, result.walls) == (0, 0) and game.taps.count(CONFIRM_POINT) == 1


def test_the_shipped_chooser_takes_walls_only_with_menu_walls(window_config):
    config = walls_config(window_config)
    chooser = make_chooser(config.upgrade.menu, ("gold", "elixir"), 0.0)
    assert isinstance(chooser, PriorityChooser)
