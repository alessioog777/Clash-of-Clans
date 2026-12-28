"""Walls only in ``cocbot run --upgrade``: when a call starts, what it may buy, how it ends,
and that neither the old wall path nor the farm is held up by it."""

from dataclasses import replace

import frames
import pytest
from fakes import FakeDevice
from test_upgrade_menu_flow import PRIORITY
from test_upgrade_menu_run import DONE, NOTHING, MenuCalls, logs  # noqa: F401
from test_upgrade_run import Calls, Screens, cfg

from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import TickContext
from cocbot.upgrade_menu_run import (
    INCOMPLETE_RETRY_S,
    MenuScheduler,
    make_menu_scheduler,
    walls_due_for,
)
from cocbot.upgrade_menu_walls_only import NO_WALL_LEFT
from cocbot.upgrade_run import Upgrader, load_upgrade_files
from cocbot.vision import Classification

SIZE = 29_000_000
WALLS = replace(DONE, item="wall", kind="wall", walls=2, taps=(*DONE.taps, "menu_confirm"))


class Rig:
    def __init__(self, window_config, *results, **menu):
        config = cfg(window_config)
        only = replace(config.upgrade.menu, menu_retry_s=21600, **menu).only_walls()
        self.config = replace(
            config,
            farm=replace(config.farm, gold_capacity=SIZE, elixir_capacity=SIZE),
            upgrade=replace(
                config.upgrade, menu=only, resources=("gold", "elixir"), town_hall_level=19
            ),
        )
        self.calls, self.wall_path = MenuCalls(*results), Calls()
        self.scheduler = MenuScheduler(
            only, self.calls, min_interval_s=60, walls_due=walls_due_for(self.config)
        )
        self.upgrader = Upgrader(
            self.config, self.wall_path, Screens(), cost_cap=10_000_000, menu=self.scheduler
        )
        self.state = GameState()
        self.device = FakeDevice([frames.village_frame(1)], frames.SIZE)
        self.attacks = 0

    def tick(self, now, *, gold=None, elixir=None):
        """One round of ``farm.wrap(upgrader.wrap(village))``."""
        self.state.resources = Resources(gold=gold, elixir=elixir)
        if self.state.screen_since is None:
            self.state.update_screen(Screen.VILLAGE, 1.0, now - 10.0)
        self.state.update_screen(Screen.VILLAGE, 1.0, now)
        frame = frames.village_frame(1)
        shown = Classification(Screen.VILLAGE, 1.0, ())
        ctx = TickContext(self.device, None, self.state, frame, shown, now)
        self.upgrader.wrap(lambda ctx: None)(ctx)
        self.attacks += 1

    @property
    def made(self):
        return len(self.calls.devices)


def test_a_call_starts_only_while_gold_or_elixir_is_nearly_full(window_config):
    rig = Rig(window_config, WALLS)
    rig.tick(100.0, gold=20_000_000, elixir=27_000_000)
    assert rig.made == 0
    rig.tick(200.0, gold=20_000_000, elixir=28_000_000)
    rig.tick(300.0, gold=28_000_000, elixir=8_000_000)
    rig.tick(400.0, gold=8_000_000, elixir=8_000_000)
    # Up to 20 walls, never a building; the farm went on after every tick.
    assert (rig.calls.walls, rig.calls.buildings) == ([20, 20], [False, False])
    assert len(rig.scheduler.wall_buys) == 4 and rig.scheduler.purchases == []
    assert rig.attacks == 4 and rig.scheduler.stopped is None


def test_the_old_wall_path_never_runs(window_config):
    # Its points in config/upgrade.toml belong to one village.
    rig = Rig(window_config, replace(NOTHING, taps=(), reason="no free builder"))
    rig.tick(100.0, gold=SIZE, elixir=SIZE)
    rig.tick(200.0, gold=SIZE)
    assert rig.wall_path.devices == [] and rig.made >= 1


def test_no_wall_left_is_looked_for_again_only_after_the_long_wait(window_config):
    rig = Rig(window_config, replace(NOTHING, reason=NO_WALL_LEFT))
    rig.tick(100.0, gold=SIZE)
    rig.tick(100.0 + INCOMPLETE_RETRY_S, gold=SIZE)
    assert rig.made == 1 and rig.scheduler.stopped is None
    rig.tick(100.0 + 21600, gold=SIZE)
    assert rig.made == 2


def test_a_look_that_proved_nothing_is_made_again_soon(window_config):
    rig = Rig(window_config, replace(NOTHING, complete=False, reason="no wall to buy ()"))
    rig.tick(100.0, gold=SIZE)
    rig.tick(100.0 + INCOMPLETE_RETRY_S, gold=SIZE)
    assert rig.made == 2


def test_the_walls_of_an_hour_are_bounded(window_config):
    rig = Rig(window_config, WALLS, walls_max_per_hour=2)
    for now in (100.0, 200.0, 300.0):
        rig.tick(now, gold=SIZE)
    assert rig.made == 1
    rig.tick(100.0 + 3600, gold=SIZE)
    assert rig.made == 2


@pytest.mark.parametrize(("hall", "size", "warned"), [(19, SIZE, 0), (0, SIZE, 1), (19, 0, 1)])
def test_what_is_missing_is_said_at_the_start(window_config, logs, hall, size, warned):  # noqa: F811
    config = Rig(window_config).config
    config = replace(
        config,
        farm=replace(config.farm, gold_capacity=size, elixir_capacity=size),
        upgrade=replace(
            config.upgrade,
            town_hall_level=hall,
            menu=replace(config.upgrade.menu, priority_file=PRIORITY),
        ),
    )
    files = load_upgrade_files(config)
    assert make_menu_scheduler(config, frames.shipped_classifier(), files) is not None
    assert sum("menu_walls_only_off" in r.getMessage() for r in logs.records) == warned


@pytest.mark.parametrize(("walls", "old"), [(True, 0), (False, 1)])
def test_a_menu_that_buys_walls_and_buildings_leaves_the_old_points_alone(
    window_config, walls, old
):
    rig = Rig(window_config, replace(NOTHING, taps=(), reason="no free builder"))
    menu = replace(rig.config.upgrade.menu, walls_only=False, walls_first_when_full=walls)
    config = replace(rig.config, upgrade=replace(rig.config.upgrade, menu=menu))
    rig.upgrader = Upgrader(
        config, rig.wall_path, Screens(), cost_cap=10_000_000, menu=rig.scheduler
    )
    rig.tick(100.0, gold=SIZE, elixir=SIZE)
    assert len(rig.wall_path.devices) == old
