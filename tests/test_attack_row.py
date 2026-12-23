"""A row of the same troop goes out in one go and is counted once (``attack_row``)."""

import pytest
from attack_rig import AttackSim
from test_attack import FULL, accept, assert_clean, make

from cocbot.attack import AttackStatus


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


def test_a_swallowed_tap_of_a_row_is_made_up_for(config, sim, clock, caplog):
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


def test_refused_points_leave_no_troop_behind(config, sim, clock):
    sim.red_points = {point for n, point in enumerate(sorted_points(), start=1) if n in (3, 4)}
    result = make(config.scout, sim, clock).run(0, accept)
    assert result.status is AttackStatus.DONE and len(pekkas(sim)) == FULL["pekka"]
    assert_clean(sim)


def sorted_points():
    from attack_rig import shipped_attack_layout

    return shipped_attack_layout().battle.deploy["sw"].points
