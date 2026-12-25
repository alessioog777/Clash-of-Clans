"""``MenuUpgrade`` end to end on the offline game of ``menu_game``: decide only, a hero
and a building bought, and every way the call must end without a second confirm."""

from dataclasses import replace

import frames
import menu_game as mg
import pytest
import upgrade_rig as ur
from fakes import FakeClock

from cocbot import upgrade_menu_tap
from cocbot.handlers import DryRunDevice
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_flow import MenuUpgrade
from cocbot.upgrade_menu_home import MenuHome
from cocbot.upgrade_menu_points import (
    OPEN_POINT,
    SWIPE_BACK,
    SWIPE_BACK_HIGH,
    SWIPE_FORWARD,
    SWIPE_FORWARD_HIGH,
)
from cocbot.upgrade_menu_run import make_chooser
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_priority import MenuDecision, PriorityChooser, PriorityTable
from cocbot.upgrade_result import UpgradeStatus
from cocbot.upgrade_run import load_upgrade_files
from cocbot.upgrade_tap import UpgradeTapper

PRIORITY = frames.REPO_ROOT / "config" / "upgrade_priority.toml"
KING_PRICE, TOWER_PRICE = 29_000, 650_000
# One pass down: three pages on the main path, the end proven on the high one (from p5,
# whose town hall row lies on the low path).
DOWN = [SWIPE_FORWARD] * 3 + [SWIPE_FORWARD_HIGH]


def menu_config(window_config, **menu):
    settings = {"enabled": True, "decide_only": False, "priority_file": PRIORITY, **menu}
    config = ur.upgrade_config(window_config)
    return replace(
        config, upgrade=replace(config.upgrade, menu=replace(config.upgrade.menu, **settings))
    )


def king_config(window_config, **menu):
    """The queen is busy on the captured list: with a second busy hero allowed the king is
    the first candidate (the only hero dialog of the game, e05)."""
    return menu_config(window_config, heroes_max_busy=2, **menu)


def tower_chooser(config):
    cfg = replace(config.upgrade.menu, heroes=False)
    table = PriorityTable(("defense",), {"defense": ("archer_tower",)})
    return PriorityChooser(table, cfg, game_caps())


def flow(config, game, *, chooser=None, decide_only=False, device=None, clock=None):
    clock = clock or FakeClock()
    device = device or game
    classifier = frames.shipped_classifier()
    files = load_upgrade_files(config)
    cfg = config.upgrade.menu
    home = MenuHome(
        UpgradeTapper(device, classifier, files.layout, files.village.collect, clock, cost_cap=0),
        files.layout.size,
        sleep=clock.sleep,
        clock=clock,
        after_tap_s=1.0,
    )
    return MenuUpgrade(
        cfg,
        chooser or make_chooser(cfg),
        MenuTapper(device, classifier, clock),
        home,
        read_hud=mg.read_hud,
        read_builders=mg.read_builders,
        storage_caps={"gold": mg.CAPACITY, "elixir": mg.CAPACITY, "dark_elixir": 300_000},
        town_hall_level=12,
        decide_only=decide_only,
        live=not getattr(device, "dry_run", False),
        after_tap_s=1.0,
        verify_s=6.0,
        sleep=clock.sleep,
        clock=clock,
        capture=lambda frame, label: game.actions.append(("capture", label)),
    )


def captures(game):
    return [a[1] for a in game.actions if a[0] == "capture"]


def swipes(game):
    return [(a[1], a[2]) for a in game.actions if a[0] == "swipe"]


# -- decide only -------------------------------------------------------------------------


def test_decide_only_reads_the_whole_list_chooses_the_cannon_and_closes_the_menu(window_config):
    # The queen is busy (no other hero), the New rows are off: the cheaper cannon row.
    game = mg.MenuGame()
    result = flow(menu_config(window_config), game, decide_only=True).run()
    assert (result.status, result.item, result.kind) == (
        UpgradeStatus.SKIPPED,
        "cannon",
        "building",
    )
    assert result.decided and result.complete and result.reason.startswith("decide_only")
    assert (result.price, result.resource) == (None, "gold")
    # Four swipes down (the last one proves the end, on the high path that keeps off the
    # town hall row), no entry, no confirm, the X.
    assert game.taps[0] == OPEN_POINT and len(game.taps) == 2
    assert swipes(game) == DOWN
    assert result.taps == ("menu_open",) + ("menu_page",) * 4 + ("menu_x",)
    assert (game.state, game.strays, game.dark) == ("home", [], mg.DARK)


def test_the_decision_is_logged(window_config, caplog):
    caplog.set_level("INFO", logger="cocbot.upgrade")
    flow(menu_config(window_config), mg.MenuGame(), decide_only=True).run()
    decision = next(r.getMessage() for r in caplog.records if "menu_decision" in r.getMessage())
    assert "item=cannon" in decision and "price=500000" in decision and "level=14" in decision
    assert "complete=True" in decision and "decide_only=True" in decision


# -- purchases ---------------------------------------------------------------------------


def test_a_hero_is_bought_verified_on_the_menu_and_the_village_left_plain(window_config):
    game = mg.MenuGame()
    result = flow(king_config(window_config), game).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    assert (result.item, result.price, result.spent) == ("barbarian_king", KING_PRICE, KING_PRICE)
    assert (game.dark, game.free) == (mg.DARK - KING_PRICE, 4)
    # The free builders read after the payment, for the next wall call.
    assert result.builders == 4
    # Down to the end, back up to the king on the first page.
    assert swipes(game) == DOWN + [SWIPE_BACK_HIGH] + [SWIPE_BACK] * 2
    assert game.taps.count(CONFIRM_POINT) == 1
    assert result.taps.count("menu_confirm") == 1
    assert result.taps[-3:] == ("menu_x", "menu_zoom", "menu_deselect")
    assert (game.state, game.strays, captures(game)) == ("home", [], [])


def test_a_building_is_bought_and_verified_on_the_village(window_config):
    config = menu_config(window_config)
    game = mg.MenuGame(after="village")
    result = flow(config, game, chooser=tower_chooser(config)).run()
    assert (result.status, result.item, result.spent) == (
        UpgradeStatus.DONE,
        "archer_tower",
        TOWER_PRICE,
    )
    assert (game.gold, game.free, game.state, game.strays) == (
        mg.GOLD - TOWER_PRICE,
        4,
        "home",
        [],
    )
    # The tower lies fully on the second page.
    assert swipes(game) == DOWN + [SWIPE_BACK_HIGH, SWIPE_BACK]
    # The menu closed by itself: no menu X.
    assert "menu_x" not in result.taps and result.taps[-2:] == ("menu_zoom", "menu_deselect")


# -- after the confirm -------------------------------------------------------------------


def test_an_unknown_screen_after_the_confirm_stops_supervised_and_gets_home(window_config):
    # It stays longer than the payment is looked for.
    game = mg.MenuGame(after="unknown", unknown_looks=16)
    result = flow(king_config(window_config), game).run()
    assert result.status is UpgradeStatus.STOP_SUPERVISED
    assert "unknown" in result.reason and result.spent == 0
    assert captures(game) == ["menu_after_confirm"]
    assert game.taps.count(CONFIRM_POINT) == 1
    # No input on the unknown screen; the menu it gave way to is closed to the village.
    assert (game.state, game.strays) == ("home", [])


def test_a_screen_that_only_passes_after_the_confirm_leaves_the_payment_to_the_counter(
    window_config,
):
    game = mg.MenuGame(after="unknown")
    result = flow(king_config(window_config), game).run()
    assert (result.status, result.spent) == (UpgradeStatus.DONE, result.price)
    assert game.taps.count(CONFIRM_POINT) == 1
    assert (game.state, game.strays) == ("home", [])


@pytest.mark.parametrize("after", ["unpaid", "stays"])
def test_a_counter_that_does_not_drop_is_unverified_and_never_confirmed_again(window_config, after):
    game = mg.MenuGame(after=after)
    result = flow(king_config(window_config), game).run()
    assert result.status is UpgradeStatus.UNVERIFIED and result.spent == 0
    assert result.builders is None
    assert game.taps.count(CONFIRM_POINT) == 1
    assert (game.dark, game.state, game.strays) == (mg.DARK, "home", [])
    if after == "stays":
        assert DIALOG_X_POINT in game.taps


def test_a_dialog_that_fails_its_spec_is_closed_unconfirmed(window_config):
    game = mg.MenuGame(dark=20_000)
    # The dark storage holds less than the king costs: the chooser passes him over.
    result = flow(king_config(window_config), game).run()
    assert result.item != "barbarian_king"
    config = king_config(window_config, reserve_dark=0)
    game = mg.MenuGame()
    upgrade = flow(config, game)
    # The storage changes between the choice and the dialog: the dialog check refuses.
    upgrade._cfg = replace(config.upgrade.menu, reserve_dark=mg.DARK)
    result = upgrade.run()
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "dialog check price_over_storage",
    )
    assert CONFIRM_POINT not in game.taps and DIALOG_X_POINT in game.taps
    assert captures(game) == ["menu_dialog_price_over_storage"]
    # The chooser counts the failed dialog against the king's row.
    assert [item for item, _ in upgrade._chooser._dialog_misses] == ["barbarian_king"]
    assert (game.state, game.strays) == ("home", [])


# -- what ends a call early --------------------------------------------------------------


def test_a_spent_page_budget_leaves_the_list_incomplete(window_config, monkeypatch):
    budgets = {**upgrade_menu_tap.MENU_BUDGETS, "menu_page": 2}
    monkeypatch.setattr(upgrade_menu_tap, "MENU_BUDGETS", budgets)
    game = mg.MenuGame()
    result = flow(menu_config(window_config), game).run()
    assert result.status is UpgradeStatus.NOTHING_ELIGIBLE
    assert result.complete is False and "list" in result.reason
    assert len(swipes(game)) == 2 and CONFIRM_POINT not in game.taps
    assert (game.state, game.strays) == ("home", [])


def test_a_list_without_its_end_is_never_bought_from(window_config):
    game = mg.MenuGame(pages=("menu_e01_p1", "menu_e01_p2"))
    result = flow(menu_config(window_config), game).run()
    assert (result.status, result.complete) == (UpgradeStatus.NOTHING_ELIGIBLE, False)
    assert result.reason == "list no town hall at the end"
    assert result.item is None and CONFIRM_POINT not in game.taps
    assert (game.state, game.strays) == ("home", [])


def test_a_whole_budget_of_inputs_is_never_exceeded(window_config, monkeypatch):
    monkeypatch.setattr(upgrade_menu_tap, "MENU_MAX_INPUTS", 6)
    game = mg.MenuGame()
    result = flow(menu_config(window_config), game).run()
    assert result.status in (UpgradeStatus.ABORTED, UpgradeStatus.NOT_HOME)
    assert len([a for a in game.inputs if a[0] != "wheel"]) <= 6
    assert CONFIRM_POINT not in game.taps


def test_no_free_builder_and_a_closed_menu_send_nothing_or_abort(window_config):
    game = mg.MenuGame(free=0)
    result = flow(menu_config(window_config), game).run()
    assert (result.status, result.reason, game.inputs) == (
        UpgradeStatus.SKIPPED,
        "no free builder",
        [],
    )
    game = mg.MenuGame()
    game.tap = lambda point: game.actions.append(("tap", point))  # the game ignores it
    result = flow(menu_config(window_config), game).run()
    assert result.status is UpgradeStatus.ABORTED and "did not open" in result.reason
    assert game.inputs == [("tap", OPEN_POINT)]


def test_a_dry_run_logs_the_open_tap_and_stops(window_config):
    game = mg.MenuGame()
    result = flow(menu_config(window_config), game, device=DryRunDevice(game)).run()
    assert result.status is UpgradeStatus.DRY_RUN and game.inputs == []


class Fixed:
    """A chooser that always picks one row of the snapshot."""

    def __init__(self, index: int) -> None:
        self.index = index

    def choose(self, snapshot):
        return MenuDecision(self.index, "squad_barracks", "test")


def test_a_row_this_version_does_not_buy_stops_the_menu_path(window_config):
    game = mg.MenuGame()
    # Row 2 of the list is the "New" Squad Barracks: placement is not built yet.
    result = flow(menu_config(window_config), game, chooser=Fixed(2)).run()
    assert result.status is UpgradeStatus.SKIPPED and result.disable
    assert result.reason.startswith("menu_not_bought")
    assert CONFIRM_POINT not in game.taps and not [t for t in game.taps if t.x == 940]
    assert (game.state, game.strays) == ("home", [])


def test_a_call_that_sent_nothing_leaves_a_selection_alone(window_config):
    game = mg.MenuGame(state="selected")
    result = flow(menu_config(window_config), game).run()
    assert (result.status, result.reason) == (UpgradeStatus.SKIPPED, "a building is selected")
    assert game.inputs == [] and game.state == "selected"


class Seen:
    """A chooser that chooses nothing and keeps the snapshot it was shown."""

    def __init__(self) -> None:
        self.snapshots: list = []

    def choose(self, snapshot):
        self.snapshots.append(snapshot)
        return MenuDecision(None, None, "test")


@pytest.mark.parametrize(("walls", "buildings"), [(0, True), (2, False), (1, True)])
def test_the_chooser_knows_what_the_call_may_buy(window_config, walls, buildings):
    config = menu_config(window_config, menu_walls=True)
    seen = Seen()
    upgrade = flow(config, mg.MenuGame(), chooser=seen)
    upgrade._wall_budget, upgrade._buildings = walls, buildings
    assert upgrade.run().status is UpgradeStatus.NOTHING_ELIGIBLE
    (snap,) = seen.snapshots
    assert (snap.walls_allowed, snap.buildings_allowed) == (walls > 0, buildings)
