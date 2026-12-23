"""Spells on aimed targets before the first troop, in whole attacks on the simulator."""

import cv2
import frames
import numpy as np
import pytest
from attack_rig import quick_classifier, shipped_attack_layout
from test_dragon_balloons import SelectedBalloonSim

from cocbot.attack import Attack, AttackStatus
from cocbot.attack_battle import Battle
from cocbot.attack_zap import EARTHQUAKE, LIGHTNING, Zap
from cocbot.errors import VisionError
from cocbot.geometry import Point
from cocbot.zoom_dump import enemy_dump_for

A, B = Point(560, 300), Point(660, 380)
SPELLS = ("lightning_spell", "earthquake_spell", "rage_spell")


def attack(config, sim, clock, aim=None):
    return Attack(
        config.scout,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
        aim=aim,
    ).run(0, lambda _loot: True)


def before_troops(sim) -> list[tuple[str, Point]]:
    first = next(i for i, (unit, _) in enumerate(sim.deployed) if unit not in SPELLS)
    return sim.deployed[:first]


def test_the_spells_fall_on_their_targets_before_the_first_troop(config, clock):
    sim, seen = SelectedBalloonSim(clock), []

    def aim(frame, spells):
        seen.append((frame.shape, spells))
        return [Zap(EARTHQUAKE, A, 2), Zap(LIGHTNING, A, 2), Zap(LIGHTNING, B, 3)]

    result = attack(config, sim, clock, aim)
    assert result.status is AttackStatus.DONE and sim.bad == [] and result.report.wasted == []
    assert seen == [
        ((750, 1200, 3), {"rage_spell": 1, "earthquake_spell": 3, "lightning_spell": 6})
    ]
    assert before_troops(sim) == [
        *[("earthquake_spell", A)] * 2,
        *[("lightning_spell", A)] * 2,
        *[("lightning_spell", B)] * 3,
    ]
    # What is left goes down later, by the plan; every troop still goes in.
    assert result.report.deployed["lightning_spell"] == 6
    assert result.report.deployed["earthquake_spell"] == 3
    assert result.report.deployed["dragon"] == 11 and result.report.deployed["balloon"] == 8


def test_when_a_spell_fails_the_others_of_its_target_stay_for_the_plan(config, clock, monkeypatch):
    real, failed = Battle._put_one, []

    def put(self, unit, number, spell):
        if unit == EARTHQUAKE and not failed:
            failed.append(number)
            return False
        return real(self, unit, number, spell)

    monkeypatch.setattr(Battle, "_put_one", put)
    sim = SelectedBalloonSim(clock)
    aim = [Zap(EARTHQUAKE, A, 2), Zap(LIGHTNING, A, 2), Zap(LIGHTNING, B, 3)]
    result = attack(config, sim, clock, lambda _f, _s: aim)
    assert result.status is AttackStatus.DONE and len(failed) == 1
    assert before_troops(sim) == [("lightning_spell", B)] * 3


def test_the_clock_of_the_plan_starts_with_the_first_troop(config, clock):
    plain, aimed = SelectedBalloonSim(clock), SelectedBalloonSim(clock)
    attack(config, plain, clock)
    attack(config, aimed, clock, lambda _f, _s: [Zap(LIGHTNING, A, 6)])
    troops = [entry for entry in aimed.deployed if entry[0] not in SPELLS]
    assert troops == [entry for entry in plain.deployed if entry[0] not in SPELLS]
    assert aimed.deployed[:6] == [("lightning_spell", A)] * 6


def unreadable(_frame, _spells):
    raise VisionError("no air defense found")


@pytest.mark.parametrize(
    "aim",
    [
        None,
        lambda _f, _s: [],
        unreadable,
        # Under the counters, off the map, and a spell the army does not have.
        lambda _f, _s: [Zap(LIGHTNING, Point(1100, 60), 3)],
        lambda _f, _s: [Zap(LIGHTNING, Point(5000, 60), 3)],
        lambda _f, _s: [Zap("freeze_spell", A, 1)],
    ],
)
def test_without_a_usable_target_the_plan_runs_as_before(config, clock, aim):
    plain, sim = SelectedBalloonSim(clock), SelectedBalloonSim(clock)
    attack(config, plain, clock)
    result = attack(config, sim, clock, aim)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert sim.deployed == plain.deployed


def test_the_enemy_village_is_saved_and_the_attack_goes_on_as_before(config, clock, tmp_path):
    plain, sim = SelectedBalloonSim(clock), SelectedBalloonSim(clock)
    attack(config, plain, clock)
    aim = enemy_dump_for(tmp_path, max_per_run=1)
    assert attack(config, sim, clock, aim).status is AttackStatus.DONE
    assert sim.deployed == plain.deployed
    (saved,) = (tmp_path / "enemy").glob("*.png")
    assert cv2.imread(str(saved)).shape == (750, 1200, 3)
    # The limit of the run, and a folder that cannot be written: no error, no target.
    assert aim(np.zeros((750, 1200, 3), np.uint8), {}) == []
    assert len(list((tmp_path / "enemy").glob("*.png"))) == 1
    (tmp_path / "file").write_text("x")
    assert enemy_dump_for(tmp_path / "file")(np.zeros((750, 1200, 3), np.uint8), {}) == []
