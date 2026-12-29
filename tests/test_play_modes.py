"""The play modes: home farm, night farm, both by boat, and exactly one attack."""

from dataclasses import replace

import pytest
import test_night_run
from frames import rig_classifier
from supervisor_rig import Rig as SupervisorRig
from test_app_state import made, order
from test_control import Screens
from test_farm import SETTLE_S, Attacks, Harness, farm_cfg
from test_night_run import CFG, FakeFlow
from test_panel import STOPPED, World, going

from cocbot import cli, night_run, run_cli
from cocbot.attack import AttackResult, AttackStatus
from cocbot.control import RunControl
from cocbot.control_files import ControlAction, Phase, read_state, write_request
from cocbot.errors import InputError
from cocbot.farm import ONCE_TRIES, ONCE_WAIT_S, Farm
from cocbot.geometry import Point
from cocbot.night_flow import Part
from cocbot.night_pace import (
    AROUND_S,
    ATTACKS_PER_TRIP,
    BATTLE_S,
    HOME_S,
    NightFarm,
    NightOnce,
)
from cocbot.night_pace import ONCE_TRIES as NIGHT_TRIES
from cocbot.night_result import NightResult
from cocbot.night_result import NightStatus as S
from cocbot.night_state import NightLog
from cocbot.panel_keys import Ask, Do, press
from cocbot.panel_run import Mode, RunStatus
from cocbot.state import Resources, Screen
from cocbot.supervisor import HandlerRegistry

FULL = Resources(gold=100, elixir=100, dark_elixir=100)
STORES = dict(gold_capacity=100, elixir_capacity=100, dark_elixir_capacity=100)


def result(status, **more) -> AttackResult:
    return AttackResult(status, home=True, **more)


NO_TARGET = result(AttackStatus.NO_TARGET)


# -- one attack at home ----------------------------------------------------------------------


def once(*results, cfg=None) -> Harness:
    h = Harness(attacks=Attacks(*results))
    h.farm = Farm(cfg or farm_cfg(), SETTLE_S, h.village, h.attacks, h.classifier, once=True)
    return h


def ticks(h: Harness, count: int, start: float = 100.0, step: float = 2 * ONCE_WAIT_S) -> None:
    for number in range(count):
        h.tick(start + number * step)


def test_exactly_one_attack():
    h = once()
    ticks(h, 50, step=1000.0)
    assert h.attacked == 1 and h.farm.ended == "done"


def test_the_one_attack_does_not_ask_for_the_storages():
    h = once(cfg=farm_cfg(**STORES))
    h.state.resources = FULL
    h.tick(100.0)
    assert h.attacked == 1


def test_a_search_without_a_battle_is_not_the_attack():
    h = once(NO_TARGET, result(AttackStatus.DONE))
    ticks(h, 10)
    assert h.attacked == 2 and h.farm.ended == "done"


def test_the_searches_end_as_well():
    h = once(NO_TARGET)
    ticks(h, 200)
    assert h.attacked == ONCE_TRIES and h.farm.ended == "no_battle"


def test_an_attack_that_was_cut_off_may_have_fought_and_is_never_repeated():
    h = once(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        h.tick(100.0)
    ticks(h, 10, 1000.0)
    assert h.attacked == 1 and h.farm.ended == "interrupted"
    h = once(AttackResult(AttackStatus.ABORTED, "lost", home=True, committed=True))
    ticks(h, 10)
    assert h.attacked == 1 and h.farm.ended == "done"


# -- the farm at home --------------------------------------------------------------------------


@pytest.mark.parametrize("low", ["gold", "elixir", "dark_elixir"])
def test_a_full_storage_does_not_stop_the_farm_while_another_is_not_full(low):
    h = Harness(farm_cfg(**STORES))
    h.state.resources = replace(FULL, **{low: 10})
    h.tick(100.0)
    assert h.attacked == 1


def test_how_long_no_attack_is_due_at_home():
    h = Harness(farm_cfg(max_attacks=3, full_interval_s=3600.0, **STORES))
    low = replace(FULL, gold=1)
    assert h.farm.free_s(100.0, low) == 0
    h.state.resources = low
    h.tick(100.0)
    assert h.farm.free_s(200.0, low) == 800
    assert h.farm.free_s(200.0, FULL) == 3500
    assert h.farm.free_s(1100.0, Resources()) == 0  # not read yet: it may be due
    for now in (1000.0, 1900.0):
        h.state.resources = low
        h.tick(now)
    assert h.farm.free_s(9000.0, low) == float("inf")
    assert Harness(farm_cfg(**STORES)).farm.free_s(0.0, FULL) == float("inf")


# -- the trips -----------------------------------------------------------------------------------


class Fights(FakeFlow):
    """Every trip fights as many battles as it may, with ``stars`` each."""

    def __init__(self, stars=3, **more):
        super().__init__(**more)
        self.stars = stars

    def run(self, parts, battles):
        done = super().run(parts, battles)
        return replace(done, battles=battles, stars=self.stars * battles)


class Home:
    def __init__(self, free=0.0, started=0):
        self.free, self.started = free, [0.0] * started

    def free_s(self, now, resources):
        return self.free


def night(pace, flow) -> test_night_run.Rig:
    rig = test_night_run.Rig(flow)
    rig.routine.pace = pace
    return rig


def test_the_night_farm_goes_on_trip_after_trip():
    rig = night(NightFarm(CFG), Fights())
    rig.tick(10)
    assert rig.trips == 1
    rig.tick(500)  # the pause starts now, after the trip
    rig.tick(500 + HOME_S - 1)
    assert rig.trips == 1
    rig.tick(500 + HOME_S)
    assert rig.trips == 2
    assert all(Part.BATTLE in parts for parts, _ in rig.flow.runs)


@pytest.mark.parametrize("flow", [FakeFlow(), Fights(stars=0)])
def test_trips_without_a_battle_or_with_lost_ones_wait_the_interval(flow):
    rig = night(NightFarm(CFG), flow)
    rig.tick(10)
    rig.tick(11)
    assert rig.routine.next_at == 11 + CFG.interval_s


def test_an_attack_due_at_home_goes_before_the_boat():
    home = Home()
    rig = night(NightFarm(CFG, lambda: home), Fights())
    rig.tick(10)
    home.free = AROUND_S + BATTLE_S - 1
    rig.tick(11)
    assert rig.trips == 0
    home.free = AROUND_S + BATTLE_S
    rig.tick(12)
    assert [battles for _, battles in rig.flow.runs] == [1]
    home.free = float("inf")
    rig.tick(13)
    rig.tick(13 + HOME_S)
    assert rig.flow.runs[1][1] == CFG.max_battles_per_trip


def test_without_breaks_at_home_the_two_take_turns():
    home = Home(started=ATTACKS_PER_TRIP - 1)
    rig = night(NightFarm(CFG, lambda: home), Fights())
    rig.tick(10)
    assert rig.trips == 0
    home.started.append(0.0)
    rig.tick(11)
    assert rig.trips == 1
    rig.tick(12)
    rig.tick(12 + HOME_S)
    assert rig.trips == 1, "home has its turn again"


def test_no_trip_in_the_tick_of_an_attack():
    rig = night(NightFarm(CFG), Fights())
    rig.inner = lambda ctx: ctx.device.tap(Point(5, 5))
    rig.tick(10)
    assert rig.trips == 0


# -- one battle in the night village -----------------------------------------------------------


class Battle(FakeFlow):
    """The battle is written down before the search, as the real one does."""

    def __init__(self, memory, **more):
        super().__init__(**more)
        self.memory = memory

    def run(self, parts, battles):
        self.memory.battle()
        return replace(super().run(parts, battles), battles=1)


def single(flow, memory):
    pace = NightOnce(CFG, memory)
    rig = night(pace, flow)
    for number in range(20):
        rig.tick(10 + number * 100)
    return rig, pace


def test_exactly_one_battle_in_the_night_village():
    memory = NightLog(None)
    rig, pace = single(Battle(memory), memory)
    assert rig.flow.runs == [(frozenset({Part.BATTLE}), 1)] and pace.ended == "done"


def test_a_battle_that_was_cut_off_is_not_repeated():
    memory = NightLog(None)
    pace = NightOnce(CFG, memory)
    rig = night(pace, Battle(memory, raises=RuntimeError("x")))
    with pytest.raises(RuntimeError):
        rig.tick(10)
    rig.tick(1000)
    assert rig.trips == 1 and pace.ended == "interrupted"


def test_the_limit_of_the_day_is_said():
    memory = NightLog(None)
    for _ in range(CFG.max_battles_per_day):
        memory.battle()
    rig, pace = single(FakeFlow(), memory)
    assert rig.trips == 1 and pace.ended == "limit"


@pytest.mark.parametrize(("status", "trips"), [(S.SKIPPED, NIGHT_TRIES), (S.DONE, 1)])
def test_no_battle_ends_too(status, trips):
    rig, pace = single(FakeFlow(status), NightLog(None))
    assert rig.trips == trips and pace.ended == "no_battle"


def test_the_result_of_a_trip_has_what_the_rules_need():
    assert (NightResult(S.DONE).battles, NightResult(S.DONE).stars) == (0, 0)


# -- the run ---------------------------------------------------------------------------------------


def test_a_run_ends_by_itself_once_the_attack_is_over(config, clock, tmp_path):
    seen, ended = [], [""]
    registry = HandlerRegistry()

    def handler(ctx):
        seen.append(ctx.now)
        ended[0] = "done"

    registry.register(Screen.VILLAGE, handler)
    # The popup after the attack is no village: the run goes on until it is gone.
    screens = Screens(Screen.VILLAGE, Screen.POPUP, Screen.VILLAGE)
    rig = SupervisorRig(config, clock, classifier=screens, registry=registry)
    control = RunControl(tmp_path, wall_clock=lambda: 1.0)
    control.ended = lambda: ended[0]
    rig.supervisor._control = control
    with control:
        rig.supervisor.run(max_ticks=50)
    state = read_state(tmp_path)
    assert len(seen) == 1 and (state.phase, state.reason) == (Phase.STOPPED, "once:done")


def arguments(*argv):
    return cli.build_parser().parse_args(["run", *argv])


@pytest.mark.parametrize(
    "argv",
    [
        ["--once"],
        ["--once", "--attack", "--night"],
        ["--once", "--night", "--night-farm"],
        ["--night-farm"],
        ["--night-farm", "--attack"],
        ["--walls-only"],
        ["--walls-only", "--attack"],
        ["--walls-only", "--upgrade", "--attack", "--once"],
    ],
)
def test_switches_that_do_not_go_together_are_refused_before_the_game(argv, window_config):
    def go_first():
        raise AssertionError("the game was touched")

    with pytest.raises(InputError, match="needs"):
        cli._cmd_run(arguments(*argv), window_config, go_first, lambda s: None, lambda: 0.0)


@pytest.mark.parametrize(
    ("argv", "first"),
    [
        (["attack"], True),
        (["night"], True),
        (["ranked", "--look"], False),
        (["war", "--target", "a" * 32, "--attack", "on"], True),
        (["scout"], False),
        (["obstacles"], False),
    ],
)
def test_every_battle_goes_before_the_other_programs(argv, first, monkeypatch, window_config):
    # The first real war attack did not: it was 14 s late and won only two stars (29.12.).
    done = []
    monkeypatch.setattr(cli, "go_first", lambda: done.append("first"))
    for name in ("cmd_attack", "cmd_scout", "cmd_night", "cmd_ranked", "cmd_war", "cmd_obstacles"):
        monkeypatch.setattr(cli, name, lambda *_: done.append("command") or 0)
    args = cli.build_parser().parse_args(argv)
    assert cli._dispatch(args, window_config, None, None, None, None) == 0
    assert done == (["first", "command"] if first else ["command"])


@pytest.mark.parametrize("mode", [mode for mode in Mode if mode is not Mode.WAR])
def test_the_run_knows_every_switch_of_the_panel(mode):
    args = arguments(*mode.flags(army=True))
    night_run.check_play(args)
    assert Mode.of(mode.flags(army=True)) is mode
    assert args.once is (mode in (Mode.SINGLE, Mode.NIGHT_SINGLE, Mode.RANKED_ONE))


def test_the_wall_farm_never_researches_or_uses_items():
    assert Mode.WALLS.flags(army=False) == ("--attack", "--upgrade", "--walls-only")


@pytest.mark.parametrize("switch", [True, False])
def test_the_switch_leaves_only_the_walls_of_the_menu(switch, window_config, monkeypatch, tmp_path):
    given = []
    monkeypatch.setattr(
        run_cli, "make_upgrader", lambda config, *a, **k: given.append(config.upgrade.menu)
    )
    argv = ["--upgrade", *(["--walls-only"] if switch else [])]
    run_cli._run_registry(
        arguments(*argv), window_config, rig_classifier(), RunControl(tmp_path),
        lambda s: None, lambda: 0.0,
    )  # fmt: skip
    menu = window_config.upgrade.menu
    assert not menu.walls_only and given == [menu.only_walls() if switch else menu]


@pytest.mark.parametrize(
    ("argv", "pace"),
    [
        (["--night"], type(None)),
        (["--night", "--night-farm"], NightFarm),
        (["--night", "--night-farm", "--attack"], NightFarm),
        (["--night", "--once"], NightOnce),
        (["--attack", "--once"], None),
    ],
)
def test_the_registry_is_built_with_the_pace(argv, pace, window_config, monkeypatch, tmp_path):
    monkeypatch.setattr(night_run, "night_config", lambda path: CFG)
    monkeypatch.setattr(night_run, "make_flow_factory", lambda *a, **k: lambda _: FakeFlow())
    trips, farms = [], []
    real_night = run_cli.night_for_run

    def keep_night(*args, **kwargs):
        trips.append((real_night(*args, **kwargs), kwargs["home"]))
        return trips[0][0]

    def make_farm(*args, once, made, **kwargs):
        h = Harness()  # the layouts of the real one are not part of this configuration
        farms.append(Farm(farm_cfg(), SETTLE_S, h.village, h.attacks, h.classifier, once=once))
        made(farms[0])  # as ``farm.make_farm`` when the registry is built
        return lambda village: farms[0].handle

    monkeypatch.setattr(run_cli, "night_for_run", keep_night)
    monkeypatch.setattr(run_cli, "make_farm", make_farm)
    control = RunControl(tmp_path)
    run_cli._run_registry(
        arguments(*argv), window_config, rig_classifier(), control, lambda s: None, lambda: 0.0
    )
    night_pair, home = trips[0]
    if pace is None:
        assert night_pair is None
        farms[0].ended = "done"
        assert control.ended() == "done"
        return
    routine = night_pair[0]
    assert type(routine.pace) is pace
    assert home() is (farms[0] if "--attack" in argv else None)
    if pace is NightOnce:
        routine.pace.ended = "limit"
        assert control.ended() == "limit"
    else:
        assert control.ended() == ""


# -- the panel ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "mode"),
    [("5", Mode.BOTH), ("6", Mode.SINGLE), ("7", Mode.NIGHT_SINGLE), ("9", Mode.WALLS)],
)
def test_the_new_keys(key, mode):
    assert (press(key, Ask.NONE, STOPPED).do, press(key, Ask.NONE, STOPPED).mode) == (
        Do.START, mode,
    )  # fmt: skip
    assert press(key, Ask.NONE, going()).do is Do.SWITCH
    assert press(key, Ask.NONE, going(mode=mode)).do is Do.NOTHING
    off = press(key, Ask.NONE, STOPPED, night=False)
    assert (off.do is Do.START) is (mode in (Mode.SINGLE, Mode.WALLS))


@pytest.mark.parametrize("key", ["1", "2", "4", "5", "6", "7", "9"])
def test_nothing_is_started_beside_the_clan_war(key):
    war = press(key, Ask.NONE, going(mode=Mode.WAR))
    assert war.do is Do.NOTHING and "Clankrieg" in war.message
    leaving = going(mode=Mode.WAR, waiting=ControlAction.STOP)
    assert press(key, Ask.NONE, leaving).do is Do.SWITCH, "after it has ended"


@pytest.mark.parametrize("mode", [mode for mode in Mode if mode is not Mode.WAR])
def test_a_run_is_shown_as_what_it_is(tmp_path, mode):
    world, flags = World(tmp_path), mode.flags(army=True)
    world.state(args=" ".join(flags), attack="--attack" in flags, night="--night" in flags)
    view = world.runs.look()
    assert (view.status, view.mode) == (RunStatus.RUNNING, mode)
    earlier = world.runs.earlier()
    if {"--once", "--ranked"} & set(flags):
        assert earlier is None, "started again it would attack twice"
    else:
        assert (earlier.flags, earlier.title) == (flags, mode.title)


@pytest.mark.parametrize(
    ("end", "words"),
    [("done", "Angriff ist gemacht"), ("no_battle", "nicht gekämpft"),
     ("interrupted", "unterbrochen"), ("limit", "Für heute"), ("else", "unterbrochen")],
)  # fmt: skip
def test_the_end_of_a_single_attack_is_said(tmp_path, end, words):
    world = World(tmp_path)
    world.state(Phase.STOPPED, reason=f"once:{end}", args="--attack --once")
    assert words in world.runs.look().ended


def test_the_window_starts_the_new_modes(tmp_path):
    for mode, flags in (("both", Mode.BOTH.flags(army=False)), ("single", ("--attack", "--once"))):
        rig = made(tmp_path / mode)
        order(rig, do="mode", mode=mode)
        assert rig.started[0][0] == "run" and set(flags) <= set(rig.started[0])


def test_a_stop_reaches_a_single_attack_before_it_begins(tmp_path):
    control = RunControl(tmp_path, wall_clock=lambda: 1000.0)
    with control:
        write_request(tmp_path, control.state.run_id, ControlAction.STOP, 1001.0)
        control.step(0.0)
        assert control.holds(Screen.VILLAGE)
        control.step(1.0)
    assert read_state(tmp_path).reason == "control"
