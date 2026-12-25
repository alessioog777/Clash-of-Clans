"""The play modes when something holds the attack back: a pause during the boat trip, a stop that
is taken back, storages that cannot be read, midnight, and settings that forbid battles."""

import argparse
from dataclasses import replace
from types import SimpleNamespace

import pytest
import test_night_run
from test_farm import SETTLE_S, Attacks, Harness, farm_cfg
from test_night_run import CFG
from test_play_modes import NO_TARGET, STORES, Battle

from cocbot import night_run
from cocbot.attack import AttackResult, AttackStatus
from cocbot.control import RunControl
from cocbot.control_files import ControlAction, write_request
from cocbot.farm import ONCE_TRIES, ONCE_WAIT_S, UNREAD_S, Farm
from cocbot.night_attack import NightAttacker
from cocbot.night_flow import Part
from cocbot.night_pace import ATTACKS_PER_TRIP, HOME_S, NightFarm, NightOnce
from cocbot.night_result import NightResult
from cocbot.night_result import NightStatus as S
from cocbot.night_state import NightLog
from cocbot.state import Resources, Screen


class World:
    """The real control, attacker, pace and routine as ``run_cli`` puts them together; only the
    boat and the battle itself are faked."""

    def __init__(self, tmp_path, monkeypatch, *flags, cfg=CFG, home=None, status=S.DONE):
        self.dir, self.status = tmp_path, status
        self.control = RunControl(tmp_path, wall_clock=lambda: 1.0)
        self.control._save()
        # What the user presses on the way there, and before the trip is home again.
        self.on_the_way, self.on_the_way_back = [], []
        self.runs, self.fought, self.at = [], 0, 100.0
        monkeypatch.setattr(night_run, "night_config", lambda path: cfg)
        monkeypatch.setattr(night_run, "make_flow_factory", self._factory)
        args = argparse.Namespace(
            night=True, config=None, night_farm="farm" in flags, once="once" in flags
        )
        config = SimpleNamespace(
            logging=SimpleNamespace(dir=tmp_path),
            capture=SimpleNamespace(dir=tmp_path),
            village=SimpleNamespace(settle_s=5),
        )
        self.routine, _ = night_run.night_for_run(
            args, config, None, self.control.asked_to_halt, None, None, home=lambda: home
        )
        self.pace = self.routine.pace
        self.rig = test_night_run.Rig()
        self.rig.routine = self.routine

    def _factory(self, _config, cfg, _classifier, memory, *, battles, **_more):
        self.cfg, self.memory, self._battles = cfg, memory, battles
        return lambda _device: self

    def press(self, actions):
        while actions:
            self.at += 1
            write_request(self.dir, self.control.state.run_id, actions.pop(0), self.at)

    def run(self, parts, battles):
        """The trip of ``NightFlow``."""
        self.runs.append((parts, battles))
        self.press(self.on_the_way)
        hand = SimpleNamespace(config=self.cfg, memory=self.memory, note=lambda why: None)
        attacker = self._battles(hand)
        assert type(attacker) is NightAttacker

        def start():
            self.memory.battle()
            self.fought += 1
            return True

        attacker._start, attacker._back_in_village = start, lambda: None
        attacker._fight = lambda: SimpleNamespace(stars=3)
        summary = attacker(battles) if Part.BATTLE in parts else SimpleNamespace(fought=0, stars=0)
        self.press(self.on_the_way_back)
        return NightResult(self.status, battles=summary.fought, stars=summary.stars)

    def tick(self, now):
        """One look of the run at the village: requests first, as in the supervisor."""
        self.control.step(now)
        if not self.control.holds(Screen.VILLAGE):
            self.routine.handle(self.rig.context(now), tick_used=False)


PAUSE, RESUME, STOP = ControlAction.PAUSE, ControlAction.RESUME, ControlAction.STOP


@pytest.mark.parametrize("mode", ["farm", "once"])
@pytest.mark.parametrize("request_", [PAUSE, STOP])
@pytest.mark.parametrize("already_back", [False, True])
def test_a_halt_that_is_taken_back_does_not_count_the_trip(
    tmp_path, monkeypatch, mode, request_, already_back
):
    """``already_back``: pressed again before the trip is over; then nothing ever halted."""
    world = World(tmp_path, monkeypatch, mode)
    world.on_the_way = [request_]
    if already_back:
        world.on_the_way_back = [RESUME]
    world.tick(10)
    assert len(world.runs) == 1 and world.fought == 0
    if request_ is PAUSE and not already_back:
        world.tick(20)
        assert world.control.state.phase.value == "paused"
    if not already_back:
        world.press([RESUME])
    world.tick(1000)
    world.tick(1000 + HOME_S - 1)
    assert len(world.runs) == 1
    world.tick(1000 + HOME_S)
    assert len(world.runs) == 2 and world.fought == world.runs[1][1]
    if mode == "once":
        assert world.pace.ended == "done"


def test_a_pause_does_not_use_up_the_tries_of_the_single_battle(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, "once", status=S.SKIPPED)
    now = 10
    for _ in range(5):
        world.on_the_way = [PAUSE]
        world.tick(now)
        world.press([RESUME])
        world.tick(now + 1)
        now += 1000
        assert world.pace.ended == ""


def test_a_pause_does_not_help_a_trip_that_ends_the_routine(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, "once", status=S.STUCK)
    world.on_the_way = [PAUSE]
    world.tick(10)
    assert world.pace.ended == "no_battle"


def test_after_a_pause_the_turn_of_the_boat_is_not_lost(tmp_path, monkeypatch):
    home = SimpleNamespace(started=[0.0] * ATTACKS_PER_TRIP, free_s=lambda now, resources: 0.0)
    world = World(tmp_path, monkeypatch, "farm", home=home)
    world.on_the_way, world.on_the_way_back = [PAUSE], [RESUME]
    for now in (10, 20, 20 + HOME_S, 90, 90 + HOME_S):
        world.tick(now)
    assert len(world.runs) == 2, "the trip again, then it is the turn of the attacks at home"


# -- settings that forbid battles --------------------------------------------------------------


@pytest.mark.parametrize("off", [dict(attack=False), dict(max_battles_per_trip=0)])
def test_the_night_farm_keeps_to_settings_without_battles(tmp_path, monkeypatch, off):
    cfg = replace(CFG, **off)
    world = World(tmp_path, monkeypatch, "farm", cfg=cfg)
    assert world.pace is None and world.cfg == cfg
    world.tick(10)
    world.tick(10 + CFG.interval_s - 1)
    assert len(world.runs) == 1 and world.fought == 0
    once = World(tmp_path, monkeypatch, "once", cfg=cfg)
    once.tick(10)
    assert once.fought == 1, "this one battle was asked for"


def test_with_battles_the_farm_is_built(tmp_path, monkeypatch):
    assert type(World(tmp_path, monkeypatch, "farm").pace) is NightFarm


# -- midnight ----------------------------------------------------------------------------------


class Midnight(test_night_run.FakeFlow):
    def __init__(self, clock):
        super().__init__(S.SKIPPED)
        self.clock = clock

    def run(self, parts, battles):
        self.clock[0] += 86400
        return super().run(parts, battles)


def test_midnight_is_no_battle():
    clock = [test_night_run.WALL]
    memory = NightLog(None, wall=lambda: clock[0])
    for _ in range(3):
        memory.battle()
    rig, pace = test_night_run.Rig(Midnight(clock)), NightOnce(CFG, memory)
    rig.routine.pace = pace
    rig.tick(10)
    assert memory.battles_today() == 0 and pace.ended == ""


def test_a_battle_after_midnight_that_was_cut_off_is_not_repeated():
    clock = [test_night_run.WALL]
    memory = NightLog(None, wall=lambda: clock[0])
    for _ in range(3):
        memory.battle()

    class Cut(Battle):
        def run(self, parts, battles):
            clock[0] += 86400
            return super().run(parts, battles)

    rig, pace = test_night_run.Rig(Cut(memory, raises=RuntimeError("x"))), NightOnce(CFG, memory)
    rig.routine.pace = pace
    with pytest.raises(RuntimeError):
        rig.tick(10)
    assert memory.battles_today() == 1 and pace.ended == "interrupted"


# -- the farm at home --------------------------------------------------------------------------


def test_storages_that_cannot_be_read_let_the_boat_go():
    h = Harness(farm_cfg(**STORES))
    unread = Resources(gold=1, elixir=1)
    h.state.resources = unread
    pace = NightFarm(CFG, lambda: h.farm)
    rig = test_night_run.Rig()
    rig.state = h.state
    for now, wait in ((100.0, "home_first"), (99.0 + UNREAD_S, "home_first")):
        h.tick(now)
        assert pace.not_yet(rig.context(now)) == wait
    h.tick(100.0 + UNREAD_S)
    assert h.attacked == 0 and pace.not_yet(rig.context(100.0 + UNREAD_S)) is None
    # As soon as the counter is read again, home goes first.
    h.state.resources = Resources(gold=1, elixir=1, dark_elixir=1)
    h.tick(1000.0)
    assert h.attacked == 1
    assert h.farm.free_s(1000.0 + farm_cfg().min_interval_s, unread) == 0


def test_the_single_attack_does_not_wait_long_after_one_given_up_for_free():
    given_up = AttackResult(AttackStatus.ABORTED, "zoom", home=True)
    for first in (given_up, NO_TARGET):
        h = Harness(attacks=Attacks(first))
        h.farm = Farm(farm_cfg(), SETTLE_S, h.village, h.attacks, h.classifier, once=True)
        for number in range(ONCE_TRIES):
            h.tick(100.0 + number * ONCE_WAIT_S)
        assert h.attacked == ONCE_TRIES and h.farm.ended == "no_battle"
