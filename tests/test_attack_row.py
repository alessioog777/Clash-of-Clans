"""A row of the same troop goes out in one go and is counted once (``attack_row``)."""

from dataclasses import replace

import pytest
from attack_rig import AttackSim
from test_attack import FULL, accept, assert_clean, events, logs, make  # noqa: F401

from cocbot.attack import AttackStatus
from cocbot.troop_bar import TroopBar


@pytest.fixture
def sim(clock) -> AttackSim:
    return AttackSim(clock)


def pekkas(sim):
    return [point for unit, point in sim.deployed if unit == "pekka"]


def test_a_row_is_faster_than_one_count_after_each_troop(config, sim, clock, monkeypatch):
    from cocbot.attack_battle import Battle

    def last_pekka(run_sim, run_clock):
        times = []
        put = run_sim.tap

        def tap(point):
            before = len(pekkas(run_sim))
            put(point)
            if len(pekkas(run_sim)) > before:
                times.append(run_clock.now)

        monkeypatch.setattr(run_sim, "tap", tap)
        result = make(config.scout, run_sim, run_clock).run(0, accept)
        assert result.status is AttackStatus.DONE and len(times) == FULL["pekka"]
        assert_clean(run_sim)
        return times[-1] - times[0], pekkas(run_sim)

    row, points = last_pekka(sim, clock)
    monkeypatch.setattr(Battle, "_row", lambda self, unit, numbers: 0)
    clock2 = type(clock)()
    single, same_points = last_pekka(AttackSim(clock2), clock2)
    # A look takes no time in the model: only the waits for the counts are saved here.
    assert row < single * 0.7 and points == same_points


def test_a_swallowed_tap_of_a_row_is_made_up_for(config, sim, clock):
    sim.drop = []
    put, seen = sim.tap, []

    def tap(point):
        if len(pekkas(sim)) == 3 and not seen:
            seen.append(point)
            sim.drop.append("map")
        put(point)

    sim.tap = tap
    result = make(config.scout, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and seen
    assert len(pekkas(sim)) == FULL["pekka"]
    assert_clean(sim)


def test_a_popup_in_the_middle_of_a_row_gets_no_tap(config, sim, clock):
    sim.popups = [0.5]
    result = make(config.scout, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and len(pekkas(sim)) == FULL["pekka"]
    assert_clean(sim)


@pytest.mark.parametrize("lost_s", [1.0, 5.0])
def test_a_row_whose_count_is_not_readable_loses_no_troop(config, sim, clock, lost_s):
    # A tap of the row is swallowed, then the digits of the card are lost for a while.
    read, put, since = sim.read_bar, sim.tap, []

    def tap(point):
        if len(pekkas(sim)) == 3 and not since:
            since.append(clock.now)
            sim.drop.append("map")
        put(point)

    def losing(frame):
        bar = read(frame)
        if bar is None or not since or not 0.6 <= clock.now - since[0] < 0.6 + lost_s:
            return bar
        slots = [replace(s, count=None) if s.unit == "pekka" else s for s in bar.slots]
        return TroopBar(tuple(slots), bar.clean)

    sim.tap, sim.read_bar = tap, losing
    result = make(config.scout, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and since
    assert result.report.deployed["pekka"] == len(pekkas(sim)) == FULL["pekka"]
    assert_clean(sim)


def test_after_a_short_row_the_refused_point_is_found_and_blocked(config, sim, clock, logs):  # noqa: F811
    sim.red_points = {sorted_points()[2]}
    result = make(config.scout, sim, clock).run(0, accept)
    assert len(events(logs, "attack_row_short")) == 1
    assert result.report.deployed == FULL and len(pekkas(sim)) == FULL["pekka"]


def test_refused_points_leave_no_troop_behind(config, sim, clock):
    sim.red_points = {point for n, point in enumerate(sorted_points(), start=1) if n in (3, 4)}
    result = make(config.scout, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and len(pekkas(sim)) == FULL["pekka"]
    assert_clean(sim)


def sorted_points():
    from attack_rig import shipped_attack_layout

    return shipped_attack_layout().battle.deploy["sw"].points
