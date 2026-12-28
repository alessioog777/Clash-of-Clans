"""The builder menu in ``cocbot run --upgrade``: when a menu call starts, its own limits
and accounting beside the wall path, when it stops, and the switches that refuse."""

import logging
import tomllib
from dataclasses import replace

import frames
import pytest
from conftest import DEFAULT_TOML
from fakes import FakeDevice
from test_upgrade_run import Calls, Screens, cfg

from cocbot.errors import ScreenshotError
from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import TickContext
from cocbot.upgrade import UpgradeResult, UpgradeStatus
from cocbot.upgrade_menu_run import (
    BUSY_LIST_S,
    INCOMPLETE_RETRY_S,
    MenuScheduler,
    implemented,
    make_menu_scheduler,
    walls_due_for,
)
from cocbot.upgrade_priority import KEPT_FOR_WALLS
from cocbot.upgrade_result import MenuResult
from cocbot.upgrade_run import Upgrader, load_upgrade_files, make_upgrader
from cocbot.vision import Classification

FULL = 14_000_000
PRIORITY = frames.REPO_ROOT / "config" / "upgrade_priority.toml"
BOUGHT = ("menu_open", "menu_page", "menu_entry", "menu_confirm", "menu_x", "menu_deselect")
DONE = MenuResult(UpgradeStatus.DONE, item="cannon", price=5, spent=5, taps=BOUGHT, complete=True)
NOTHING = MenuResult(UpgradeStatus.NOTHING_ELIGIBLE, taps=("menu_open", "menu_x"), complete=True)


class MenuCalls:
    def __init__(self, *results) -> None:
        self.results = list(results) or [DONE]
        self.devices: list[object] = []
        self.walls: list[int] = []
        self.buildings: list[bool] = []

    def __call__(self, device, walls, buildings=True) -> MenuResult:
        item = self.results[min(len(self.devices), len(self.results) - 1)]
        self.devices.append(device)
        self.walls.append(walls)
        self.buildings.append(buildings)
        if isinstance(item, BaseException):
            raise item
        return item


def menu_cfg(config, **menu):
    return replace(
        config.upgrade.menu, **{"enabled": True, "decide_only": False, "menu_retry_s": 3600, **menu}
    )


class Rig:
    def __init__(self, window_config, *results, screens=None, walls=None, **menu):
        config = cfg(window_config)
        self.menu_calls = MenuCalls(*results)
        self.walls = walls or Calls()
        self.scheduler = MenuScheduler(menu_cfg(config, **menu), self.menu_calls, min_interval_s=60)
        self.state = GameState(resources=Resources(gold=FULL))
        self.device = FakeDevice([frames.village_frame(1)], frames.SIZE)
        self.upgrader = Upgrader(
            config, self.walls, screens or Screens(), cost_cap=1_500_000, menu=self.scheduler
        )

    def tick(self, now, screen=Screen.VILLAGE):
        if self.state.screen_since is None or self.state.screen is not screen:
            self.state.update_screen(screen, 1.0, now - 10.0)
        self.state.update_screen(screen, 1.0, now)
        ctx = TickContext(
            self.device,
            None,
            self.state,
            frames.village_frame(1),
            Classification(screen, 1.0, ()),
            now,
        )
        self.upgrader.handle(ctx)

    def refill(self):
        self.state.resources = Resources(gold=FULL)


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot.upgrade")
    return caplog


def test_a_purchase_uses_the_tick_and_forgets_the_storages(window_config):
    rig = Rig(window_config)
    rig.tick(100.0)
    assert len(rig.menu_calls.devices) == 1 and rig.walls.devices == []
    assert rig.state.resources.gold is None
    assert (rig.scheduler.purchases, rig.scheduler.verified) == ([100.0], [100.0])
    # The menu's taps are no wall upgrades.
    assert rig.upgrader.upgraded == [] and rig.upgrader.idle_zooms == 0


def test_a_menu_call_that_sent_input_ends_the_tick_and_the_walls_run_next(window_config):
    rig = Rig(window_config, NOTHING)
    rig.tick(100.0)
    # The menu opened and closed: no wall call on the stale frame, no settle bypass.
    assert len(rig.menu_calls.devices) == 1 and rig.walls.devices == []
    assert rig.scheduler.purchases == [] and rig.upgrader.stopped is None
    rig.tick(110.0)
    assert len(rig.menu_calls.devices) == 1 and len(rig.walls.devices) == 1


def test_a_menu_call_that_sent_nothing_lets_the_walls_run_without_a_second_look(window_config):
    quiet = MenuResult(UpgradeStatus.SKIPPED, reason="village dimmed")
    screens = Screens(Screen.POPUP)
    rig = Rig(window_config, quiet, screens=screens)
    rig.tick(100.0)
    # No input was sent: a passing popup on a fresh frame must not stop the walls before
    # their call; the only look is the wall call's own one afterwards.
    assert len(rig.menu_calls.devices) == 1 and len(rig.walls.devices) == 1
    assert screens.calls == 1 and "the menu call" not in (rig.upgrader.stopped or "")


def test_a_decision_without_purchase_lets_the_walls_run_next_and_waits_the_retry(window_config):
    decided = MenuResult(UpgradeStatus.SKIPPED, decided=True, complete=True, taps=("menu_open",))
    rig = Rig(window_config, decided, menu_retry_s=3600)
    rig.tick(100.0)
    assert rig.walls.devices == []
    rig.tick(110.0)
    assert len(rig.walls.devices) == 1
    rig.refill()
    rig.tick(1000.0)
    assert len(rig.menu_calls.devices) == 1  # menu_retry
    rig.tick(100.0 + 3600)
    assert len(rig.menu_calls.devices) == 2


def test_the_run_and_hour_limits_count_confirms(window_config, logs):
    rig = Rig(window_config, menu_max_total=2, menu_max_per_hour=3)
    for now in (100.0, 200.0, 300.0):
        rig.tick(now)
    assert len(rig.menu_calls.devices) == 2
    assert "menu_wait why=menu_run_limit" in logs.text
    rig = Rig(window_config, menu_max_total=2, menu_max_per_hour=1)
    rig.tick(100.0)
    rig.tick(200.0)
    assert len(rig.menu_calls.devices) == 1 and "why=menu_hour_limit" in logs.text
    rig.tick(100.0 + 3600)
    assert len(rig.menu_calls.devices) == 2


def test_only_confirmed_hero_upgrades_count_as_hero_buys(window_config):
    hero = replace(DONE, item="archer_queen", kind="hero")
    seen = replace(NOTHING, item="barbarian_king", kind="hero")
    rig = Rig(
        window_config,
        replace(DONE, kind="building"),
        hero,
        seen,
        menu_max_total=5,
        menu_max_per_hour=5,
    )
    counts = []
    for now in (100.0, 200.0, 300.0):
        rig.tick(now)
        counts.append(rig.scheduler.hero_buys())
    assert len(rig.menu_calls.devices) == 3 and counts == [0, 1, 1]


def test_the_interval_between_menu_calls(window_config):
    rig = Rig(window_config, MenuResult(UpgradeStatus.SKIPPED, reason="no free builder"))
    rig.tick(100.0)
    rig.tick(130.0)
    assert len(rig.menu_calls.devices) == 1
    rig.tick(161.0)
    assert len(rig.menu_calls.devices) == 2


def test_an_incomplete_list_is_read_again_sooner_and_a_full_storage_reopens(window_config):
    incomplete = replace(NOTHING, complete=False)
    rig = Rig(window_config, incomplete, NOTHING, menu_retry_s=21600)
    rig.tick(100.0)
    rig.tick(100.0 + INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 2
    # The second list found the queen too expensive: more dark elixir reopens it at once.
    rig.scheduler._reopen = {"dark_elixir": 41_000}
    rig.state.resources = Resources(gold=FULL, dark_elixir=40_000)
    rig.tick(100.0 + INCOMPLETE_RETRY_S + 100)
    assert len(rig.menu_calls.devices) == 2
    rig.state.resources = Resources(gold=FULL, dark_elixir=41_000)
    rig.tick(100.0 + INCOMPLETE_RETRY_S + 200)
    assert len(rig.menu_calls.devices) == 3


@pytest.mark.parametrize("why", ["no free builder", KEPT_FOR_WALLS])
def test_a_whole_list_without_a_builder_to_spare_is_read_again_sooner(window_config, why):
    # Live 22.12.: 0/5, the first builder free in 2 h 22 min, menu_retry_s six hours.
    busy = replace(NOTHING, reason=why)
    rig = Rig(window_config, busy, menu_retry_s=21600)
    rig.tick(100.0)
    rig.tick(100.0 + INCOMPLETE_RETRY_S - 1)
    assert len(rig.menu_calls.devices) == 1
    rig.tick(100.0 + INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 2


def test_the_cheapest_too_expensive_price_is_kept_for_the_reopen(window_config):
    result = replace(NOTHING, cheapest={"gold": 5_000_000})
    rig = Rig(window_config, result)
    rig.tick(100.0)
    assert rig.scheduler._reopen == {"gold": 5_000_000}


@pytest.mark.parametrize(
    "status",
    [
        UpgradeStatus.STOP_SUPERVISED,
        UpgradeStatus.UNVERIFIED,
        UpgradeStatus.ABORTED,
        UpgradeStatus.NOT_HOME,
        UpgradeStatus.STUCK,
    ],
)
def test_a_call_that_went_wrong_stops_the_menu_and_not_the_walls(window_config, logs, status):
    taps = ("menu_open", "menu_confirm") if status is UpgradeStatus.UNVERIFIED else ("menu_open",)
    rig = Rig(window_config, MenuResult(status, reason="x", taps=taps))
    rig.tick(100.0)
    assert rig.scheduler.stopped is not None and "menu_stopped" in logs.text
    assert rig.walls.devices == []  # this tick was the menu's
    rig.refill()
    rig.tick(1000.0)
    assert len(rig.menu_calls.devices) == 1 and len(rig.walls.devices) == 1
    assert rig.upgrader.stopped is None


def test_a_disabling_decision_and_a_dry_run_end_the_menu(window_config):
    rig = Rig(
        window_config, MenuResult(UpgradeStatus.SKIPPED, reason="menu_th_mismatch", disable=True)
    )
    rig.tick(100.0)
    assert rig.scheduler.stopped == "menu_th_mismatch"
    rig = Rig(window_config, MenuResult(UpgradeStatus.DRY_RUN, taps=("menu_open",)))
    rig.tick(100.0)
    assert rig.scheduler.stopped == "dry run" and rig.walls.devices == []


def test_another_screen_after_the_menu_stops_all_upgrading(window_config):
    rig = Rig(window_config, NOTHING, screens=Screens(Screen.BUILDER_MENU))
    rig.tick(100.0)
    assert rig.upgrader.stopped is not None and "builder_menu" in rig.upgrader.stopped
    assert rig.walls.devices == []
    rig = Rig(window_config, NOTHING)
    rig.device = FakeDevice([ScreenshotError("gone")], frames.SIZE)
    rig.tick(100.0)
    assert rig.upgrader.stopped is not None and rig.walls.devices == []


def test_the_common_gates_hold_the_menu_too(window_config):
    rig = Rig(window_config)
    rig.tick(100.0, Screen.POPUP)
    rig.upgrader.danger = "x"
    rig.tick(200.0)
    assert rig.menu_calls.devices == []


def test_wall_results_still_count_idle_zooms_with_the_menu_on(window_config):
    zoomed = UpgradeResult(UpgradeStatus.SKIPPED, reason="view", taps=("zoom",) * 4)
    rig = Rig(window_config, NOTHING, walls=Calls(zoomed), menu_retry_s=3600)
    for now in (100.0, 200.0, 300.0, 400.0):
        rig.refill()
        rig.tick(now)
    assert len(rig.menu_calls.devices) == 1 and rig.upgrader.idle_backoffs == 1
    assert rig.upgrader.idle_wait and rig.upgrader.stopped is None


# -- configuration -----------------------------------------------------------------------


def test_off_by_default_and_safe_defaults(window_config):
    menu = window_config.upgrade.menu
    assert (menu.enabled, menu.decide_only, menu.menu_max_total, menu.supervised) == (
        False,
        True,
        2,
        False,
    )
    assert not (menu.new_buildings or menu.menu_walls or menu.town_hall)
    # The free "New" rows are on by default (the fixture switches them off for the
    # captured lists), but nothing runs while the menu is off.
    with DEFAULT_TOML.open("rb") as handle:
        assert tomllib.load(handle)["upgrade"]["menu"]["new_free"] is True
    files = load_upgrade_files(cfg(window_config))
    assert make_menu_scheduler(cfg(window_config), Screens(), files) is None
    assert make_upgrader(cfg(window_config), frames.shipped_classifier()).menu is None


def test_an_enabled_menu_loads_its_priority_before_the_run(window_config):
    config = cfg(window_config)
    menu = replace(config.upgrade.menu, enabled=True, priority_file=PRIORITY)
    config = replace(config, upgrade=replace(config.upgrade, menu=menu))
    upgrader = make_upgrader(config, frames.shipped_classifier())
    assert isinstance(upgrader.menu, MenuScheduler)
    broken = replace(menu, priority_file=PRIORITY.with_name("missing.toml"))
    with pytest.raises(Exception, match="missing.toml"):
        make_upgrader(
            replace(config, upgrade=replace(config.upgrade, menu=broken)),
            frames.shipped_classifier(),
        )


def test_the_features_not_built_yet_are_switched_off_with_a_warning(window_config, logs):
    # Walls from the menu and the free "New" rows are built: they stay as configured.
    menu = replace(
        window_config.upgrade.menu,
        new_buildings=True,
        new_free=True,
        menu_walls=True,
        town_hall=True,
        town_hall_max_price=1,
        supervised=True,
    )
    off = implemented(menu)
    assert not (off.new_buildings or off.town_hall) and off.menu_walls and off.new_free
    assert logs.text.count("menu_not_implemented") == 2
    assert implemented(window_config.upgrade.menu) is window_config.upgrade.menu


def test_without_the_menu_a_tick_is_exactly_the_wall_path(window_config):
    config = cfg(window_config)
    walls = Calls()
    upgrader = Upgrader(config, walls, Screens(), cost_cap=1_500_000)
    assert upgrader.menu is None
    state = GameState(resources=Resources(gold=FULL))
    state.update_screen(Screen.VILLAGE, 1.0, 90.0)
    state.update_screen(Screen.VILLAGE, 1.0, 100.0)
    device = FakeDevice([frames.village_frame(1)], frames.SIZE)
    upgrader.handle(
        TickContext(
            device,
            None,
            state,
            frames.village_frame(1),
            Classification(Screen.VILLAGE, 1.0, ()),
            100.0,
        )
    )
    assert len(walls.devices) == 1 and device.actions == [("screenshot",)]


def test_walls_from_the_menu_have_their_own_limits(window_config):
    # Three walls in one call (two paid, one ring): they count toward the wall caps only,
    # never toward max_upgrades nor the menu's purchase limits.
    taps = ("menu_open", "menu_entry", "menu_confirm", "menu_entry", "menu_confirm")
    taps += ("menu_entry", "menu_ring_use", "menu_x")
    wall = replace(DONE, item="wall", kind="wall", taps=taps, walls=3, rings=1)
    rig = Rig(window_config, wall, menu_max_total=2, menu_walls=True, walls_max_per_hour=4)
    rig.tick(100.0)
    assert rig.scheduler.wall_buys == [100.0] * 3 and rig.scheduler.purchases == []
    assert rig.upgrader.upgraded == [] and rig.menu_calls.walls == [1]
    # One wall left this hour (4 - 3), then none; the hour frees them again.
    assert rig.scheduler.wall_budget(200.0) == 1
    rig.scheduler.wall_buys.append(200.0)
    assert rig.scheduler.wall_budget(300.0) == 0
    assert rig.scheduler.wall_budget(100.0 + 3600) == 1  # menu_walls: one a call
    # A building from the menu never counts as a wall.
    rig = Rig(window_config)
    rig.tick(100.0)
    assert rig.upgrader.upgraded == [] and rig.scheduler.wall_buys == []
    assert rig.menu_calls.walls == [0]


def test_walls_first_buys_up_to_the_call_limit(window_config):
    rig = Rig(window_config, walls_first_when_full=True, walls_max_per_call=20)
    assert rig.scheduler.wall_budget(0.0) == 20
    rig = Rig(
        window_config, walls_first_when_full=True, walls_max_per_call=20, walls_max_per_hour=5
    )
    assert rig.scheduler.wall_budget(0.0) == 5
    # menu_walls alone: one wall a call.
    assert Rig(window_config, menu_walls=True).scheduler.wall_budget(0.0) == 1
    assert Rig(window_config).scheduler.wall_budget(0.0) == 0


def test_full_walls_open_the_menu_past_its_purchase_limit_without_buildings(window_config):
    wall = replace(DONE, item="wall", kind="wall", walls=1)
    rig = Rig(window_config, DONE, wall, menu_max_total=1, walls_first_when_full=True)
    rig.scheduler._walls_due = lambda ctx: True
    rig.tick(100.0)
    rig.refill()
    rig.tick(200.0)
    # The menu's purchase limit is reached: the call may buy walls, not buildings.
    assert len(rig.menu_calls.devices) == 2 and rig.menu_calls.walls == [20, 20]
    assert rig.menu_calls.buildings == [True, False]
    rig.scheduler._walls_due = lambda ctx: False
    rig.refill()
    rig.tick(300.0)
    assert len(rig.menu_calls.devices) == 2


def test_walls_are_due_while_gold_or_elixir_is_full(window_config):
    config = cfg(window_config)
    due = walls_due_for(config)
    fraction = config.farm.full_fraction
    rig = Rig(window_config)
    full = int(config.farm.capacity("gold") * fraction) + 1
    rig.state.resources = Resources(gold=full)
    ctx = TickContext(rig.device, None, rig.state, None, None, 0.0)
    assert due(ctx)
    rig.state.resources = Resources(gold=full // 2, elixir=full // 2)
    assert not due(ctx)


def test_the_free_builders_of_a_purchase_go_to_the_next_wall_call_once(window_config):
    rig = Rig(window_config, replace(DONE, builders=0))
    rig.tick(100.0)
    assert rig.upgrader.free_builders == 0
    assert (rig.upgrader.take_free_builders(), rig.upgrader.take_free_builders()) == (0, None)
    unverified = replace(DONE, status=UpgradeStatus.UNVERIFIED, builders=None)
    rig = Rig(window_config, unverified)
    rig.tick(100.0)
    assert rig.upgrader.free_builders is None


def test_make_upgrader_hands_the_free_builders_to_the_wall_call(window_config, monkeypatch):
    seen = []

    class Call:
        def run(self):
            return UpgradeResult(UpgradeStatus.SKIPPED)

    def make(*args, **kwargs):
        seen.append(kwargs["free_builders"])
        return Call()

    monkeypatch.setattr("cocbot.upgrade_run.make_upgrade", make)
    upgrader = make_upgrader(cfg(window_config), frames.shipped_classifier())
    upgrader.free_builders = 0
    device = FakeDevice([frames.village_frame(1)], frames.SIZE)
    upgrader._start(device)
    upgrader._start(device)
    assert seen == [0, None]


def test_past_the_purchase_limit_a_free_row_is_still_looked_for(window_config):
    # "die free sachen immer direkt holen und plazieren" (22.12.): no purchase, so no limit.
    settings = {"menu_max_total": 1, "menu_retry_s": 3600}
    rig = Rig(window_config, DONE, NOTHING, new_free=True, **settings)
    rig.tick(100.0)
    rig.tick(100.0 + 3599)
    assert len(rig.menu_calls.devices) == 1
    rig.tick(100.0 + 3600)
    # The call may place a FREE row, but buys nothing.
    assert rig.menu_calls.buildings == [True, False]
    rig = Rig(window_config, DONE, NOTHING, new_free=False, **settings)
    rig.tick(100.0)
    rig.tick(100.0 + 3600)
    assert len(rig.menu_calls.devices) == 1


def test_walls_that_were_due_and_not_bought_are_looked_for_again_soon(window_config):
    unread = replace(NOTHING, reason="nothing eligible")
    rig = Rig(window_config, unread, walls_first_when_full=True, menu_retry_s=21600)
    rig.scheduler._walls_due = lambda ctx: True
    rig.tick(100.0)
    rig.tick(100.0 + INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 2


def test_past_the_limit_a_look_that_failed_is_made_again_soon(window_config):
    """A look that met a passing state, or one that placed a FREE row (there may be a second
    one), says nothing about the next: 15 minutes, not ``menu_retry_s``."""
    busy = MenuResult(UpgradeStatus.SKIPPED, reason="no free builder")
    placed = replace(DONE, price=0, spent=0, taps=("menu_open", "menu_new_place"))
    for look in (busy, placed, replace(NOTHING, complete=False)):
        rig = Rig(
            window_config, DONE, look, NOTHING, new_free=True, menu_max_total=1, menu_retry_s=21600
        )
        rig.tick(100.0)
        rig.tick(100.0 + 21600)
        rig.tick(100.0 + 21600 + INCOMPLETE_RETRY_S - 1)
        assert len(rig.menu_calls.devices) == 2
        rig.tick(100.0 + 21600 + INCOMPLETE_RETRY_S)
        assert rig.menu_calls.buildings == [True, False, False]


def busy_rig(window_config, *counts, **menu):
    """The list was read with every builder busy; then the village shows ``counts``."""
    busy = replace(NOTHING, reason="no free builder")
    rig = Rig(window_config, busy, DONE, walls_first_when_full=True, menu_retry_s=21600, **menu)
    left = list(counts)
    rig.scheduler._builders = lambda frame, screen: left.pop(0) if len(left) > 1 else left[0]
    rig.tick(100.0)
    return rig


def test_with_every_builder_busy_the_list_is_not_opened_again_for_nothing(window_config):
    """Live 28.12.: all six builders busy for days, the list of 17 pages every 15 minutes."""
    rig = busy_rig(window_config, (0, 6), (0, 6), (1, 6))
    rig.tick(100.0 + INCOMPLETE_RETRY_S)
    rig.tick(100.0 + 2 * INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 1
    # One is free: at once, and it may go to a wall first.
    rig.tick(101.0 + 2 * INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 2 and rig.menu_calls.walls[1] > 0


def test_a_free_builder_is_used_before_the_usual_wait_is_over(window_config):
    rig = busy_rig(window_config, (1, 6))
    rig.tick(161.0)
    assert len(rig.menu_calls.devices) == 2


def test_every_two_hours_the_list_is_read_all_the_same(window_config):
    rig = busy_rig(window_config, (0, 6))
    rig.tick(100.0 + BUSY_LIST_S - 1)
    assert len(rig.menu_calls.devices) == 1
    rig.tick(100.0 + BUSY_LIST_S)
    assert len(rig.menu_calls.devices) == 2


def test_an_unread_counter_leaves_the_usual_wait(window_config):
    rig = busy_rig(window_config, None)
    rig.tick(100.0 + INCOMPLETE_RETRY_S - 1)
    assert len(rig.menu_calls.devices) == 1
    rig.tick(100.0 + INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 2


def test_an_unread_list_does_not_count_as_every_builder_busy(window_config):
    unread = replace(NOTHING, reason="no free builder", complete=False)
    rig = Rig(window_config, unread, unread)
    rig.scheduler._builders = lambda frame, screen: (0, 6)
    rig.tick(100.0)
    rig.tick(100.0 + INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 2
