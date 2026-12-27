"""The trips of ``cocbot run --night``, the way home of a stray game, and the wiring."""

import argparse
from dataclasses import replace

import pytest
from fakes import FakeClock, FakeDevice, FakeGame
from frames import SIZE, data, rig_classifier
from night_game import NightGame, make_hand, make_travel

from cocbot import cli, night_run
from cocbot.control import RunControl
from cocbot.control_files import ControlAction, read_state, write_request
from cocbot.errors import CommandTimeout, ConfigError, SessionLocked
from cocbot.geometry import Point
from cocbot.handlers import build_registry
from cocbot.night_config import NightConfig
from cocbot.night_flow import NightFlow
from cocbot.night_result import STOPS, NightResult
from cocbot.night_result import NightStatus as S
from cocbot.night_run import MAX_RETURNS, NightReturn, NightRoutine
from cocbot.night_state import UNREADABLE, NightLog
from cocbot.night_tap import DryStop
from cocbot.screen_groups import NIGHT_SCREENS
from cocbot.state import GameState, Screen
from cocbot.supervisor import HandlerRegistry, TickContext
from cocbot.vision import Classification

CFG = NightConfig(enabled=True, dry_run=False)
WALL = 1_800_000_000.0
FRAME = None


class FakeFlow:
    def __init__(self, status=S.DONE, *, raises=None, home=(True,)):
        self.status, self.raises, self.home = status, raises, list(home)
        self.runs, self.tidied = [], 0

    def run(self, parts, battles):
        self.runs.append((parts, battles))
        if self.raises is not None:
            raise self.raises
        return NightResult(self.status)

    def tidy(self):
        self.tidied += 1
        if self.raises is not None:
            raise self.raises
        return self.home.pop(0) if len(self.home) > 1 else self.home[0]


class Rig:
    def __init__(self, flow=None, cfg=CFG, memory=None, stop=lambda: False):
        self.flow = flow or FakeFlow()
        self.device = FakeDevice([data("night/village.jpg")], SIZE)
        self.state = GameState()
        self.state.update_screen(Screen.VILLAGE, 1.0, 0.0)
        self.inner = lambda ctx: None
        self.routine = NightRoutine(
            cfg, lambda _: self.flow, memory or NightLog(None), settle_s=5, stop_wanted=stop,
            wall=lambda: WALL,
        )  # fmt: skip
        self.handler = self.routine.wrap(lambda ctx: self.inner(ctx))

    def context(self, now, screen=Screen.VILLAGE):
        shown = Classification(screen, 1.0, ())
        return TickContext(self.device, FakeGame(), self.state, FRAME, shown, now)

    def tick(self, now, screen=Screen.VILLAGE):
        self.handler(self.context(now, screen))

    @property
    def trips(self):
        return len(self.flow.runs)


def test_a_trip_and_the_next_after_the_interval():
    rig = Rig()
    rig.tick(4)  # settling
    assert rig.trips == 0
    for now, trips in ((10, 1), (9 + CFG.interval_s, 1), (10 + CFG.interval_s, 2)):
        rig.tick(now)
        assert rig.trips == trips
    parts, battles = rig.flow.runs[0]
    assert len(parts) == 6 and battles == CFG.max_battles_per_trip


def test_the_interval_goes_on_across_runs():
    memory = NightLog(None, wall=lambda: WALL - 1000)
    memory.trip()
    rig = Rig(memory=memory)
    rig.tick(10)
    rig.tick(10 + CFG.interval_s - 1001)
    assert rig.trips == 0
    rig.tick(10 + CFG.interval_s - 1000)
    assert rig.trips == 1


def test_whatever_is_due_at_home_goes_first():
    rig = Rig()
    rig.inner = lambda ctx: ctx.device.tap(Point(5, 5))
    rig.tick(10)
    rig.inner = lambda ctx: None
    rig.tick(11, Screen.UNKNOWN)
    rig.state.last_collect_at = 12
    rig.tick(12)
    assert rig.trips == 0
    rig.tick(13)
    assert rig.trips == 1


def test_no_trip_once_a_stop_was_asked_for():
    rig = Rig(stop=lambda: True)
    rig.tick(10)
    assert rig.trips == 0


@pytest.mark.parametrize("status", [S.SKIPPED, S.BOAT_NOT_FOUND, S.UNREADABLE, S.NO_OPPONENT])
def test_a_trip_that_did_not_end_well_waits_the_backoff(status):
    rig = Rig(FakeFlow(status))
    rig.tick(10)
    assert rig.routine.next_at == 10 + CFG.backoff_s and rig.routine.stopped is None


@pytest.mark.parametrize("status", sorted(STOPS))
def test_the_routine_stops_for_the_run_but_the_village_goes_on(status):
    rig, seen = Rig(FakeFlow(status)), []
    rig.inner = seen.append
    rig.tick(10)
    rig.tick(10 + 10 * CFG.interval_s)
    assert rig.trips == 1 and rig.routine.stopped and len(seen) == 2


@pytest.mark.parametrize("error", [SessionLocked("locked"), CommandTimeout(["x"], 1.0)])
def test_an_error_goes_up_and_the_next_trip_waits(error):
    rig = Rig(FakeFlow(raises=error))
    with pytest.raises(type(error)):
        rig.tick(10)
    assert rig.routine.next_at == 10 + CFG.backoff_s


# -- a game that stands in the night village -------------------------------------------------


def test_the_way_home_is_tried_a_few_times():
    flow = FakeFlow(home=(False,))
    home = NightReturn(lambda _: flow)
    for now in range(10, 1000, 10):  # with a pause after each
        home.handle(Rig().context(now, Screen.NIGHT_VILLAGE))
    assert flow.tidied == MAX_RETURNS


def test_a_way_home_that_worked_starts_the_count_again():
    flow = FakeFlow(home=(False, False, True, False))
    home = NightReturn(lambda _: flow)
    now = 10
    while flow.tidied < 3:
        home.handle(Rig().context(now, Screen.NIGHT_BATTLE))
        now += 10
    assert home.failed == 0


def test_a_dry_way_home_ends_quietly():
    home = NightReturn(lambda _: FakeFlow(raises=DryStop("boat_back")))
    home.handle(Rig().context(10, Screen.NIGHT_VILLAGE))
    assert home.failed == 1


def test_a_stray_game_comes_home_on_the_offline_game():
    game = NightGame(place="night")

    def flow(_device):
        hand = make_hand(game)
        return NightFlow(hand, make_travel(hand))

    home = NightReturn(flow)
    home.handle(Rig().context(10, Screen.NIGHT_VILLAGE))
    assert home.failed == 0 and game.place == "home"


# -- the wiring ------------------------------------------------------------------------------


def arguments(*argv):
    return cli.build_parser().parse_args(["run", *argv])


def build(config, args, monkeypatch, cfg=CFG):
    monkeypatch.setattr(night_run, "night_config", lambda path: cfg)
    clock = FakeClock()
    return night_run.night_for_run(
        args, config, rig_classifier(), lambda: False, clock.sleep, clock
    )


def test_nothing_changes_without_the_flag(config, monkeypatch):
    extra: dict[str, object] = {}
    assert build(config, arguments(), monkeypatch) is None

    def farm(village):
        return village

    assert night_run.night_village_wrap(None, farm, extra) is farm and extra == {}


def test_the_flag_needs_the_table_switched_on(config, monkeypatch):
    with pytest.raises(ConfigError, match="enabled is false"):
        build(config, arguments("--night"), monkeypatch, replace(CFG, enabled=False))


@pytest.mark.parametrize(
    ("argv", "limit", "seen"),
    [
        (["--night"], 9, 9),
        (["--night", "--night-farm"], 9, night_run.ASKED_BATTLES),
        (["--night", "--once"], 9, night_run.ASKED_BATTLES),
        (["--night", "--night-farm"], 0, 0),
    ],
)
def test_the_limit_of_the_day_is_only_for_trips_nobody_asked_for(
    config, monkeypatch, argv, limit, seen
):
    given = []
    monkeypatch.setattr(night_run, "make_flow_factory", lambda _, cfg, *a, **k: given.append(cfg))
    build(config, arguments(*argv), monkeypatch, replace(CFG, max_battles_per_day=limit))
    assert given[0].max_battles_per_day == seen < UNREADABLE


def test_the_flag_adds_the_trips_and_the_way_home(config, monkeypatch):
    # The frames of the test configuration have another size.
    monkeypatch.setattr(night_run, "make_flow_factory", lambda *a, **k: lambda _: FakeFlow())
    routine, way_home = build(config, arguments("--night"), monkeypatch)
    kept = {Screen.BUILDER_MENU: lambda ctx: None}
    extra: dict[str, object] = {"closers": kept}
    seen = []
    inner = lambda village: seen.append("farm") or village  # noqa: E731
    wrap = night_run.night_village_wrap((routine, way_home), inner, extra)
    registry = build_registry(config, rig_classifier(), farm=wrap, **extra)
    assert isinstance(registry, HandlerRegistry) and seen == ["farm"]
    assert all(registry.get(screen) == way_home.handle for screen in NIGHT_SCREENS)
    assert registry.get(Screen.BUILDER_MENU) is kept[Screen.BUILDER_MENU]


def test_a_halt_is_heard_in_the_middle_of_a_tick(tmp_path):
    control = RunControl(tmp_path, night=True)
    with control:
        assert read_state(tmp_path).night is True
        assert control.asked_to_halt() is False
        write_request(tmp_path, "0" * 32, ControlAction.STOP, 1.0)
        assert control.asked_to_halt() is False
        write_request(tmp_path, control.state.run_id, ControlAction.RESUME, 1.0)
        assert control.asked_to_halt() is False
        write_request(tmp_path, control.state.run_id, ControlAction.PAUSE, 1.0)
        assert control.asked_to_halt() is True
        control.step(0.0)  # read, not carried out yet
        assert control.asked_to_halt() is True
        assert control.holds(Screen.VILLAGE) and control.asked_to_halt() is False


def test_the_flag_is_off_by_default():
    assert arguments().night is False and isinstance(arguments("--night"), argparse.Namespace)
