"""From the picture of an enemy village to the spells on its air defenses."""

import threading

import cv2
import enemy_frames as ef
import pytest

from cocbot import enemy_aim
from cocbot.attack_aim import Seen
from cocbot.attack_zap import LIGHTNING, Zap
from cocbot.enemy_aim import aim_for, air_defense_finder, limited
from cocbot.geometry import Point
from cocbot.zap_config import ZapConfig

USE = ZapConfig("use", 480.0, 25.0, 1400)
SPOTS = [(15.5, 18.5), (28.5, 24.5)]


def village():
    frame = ef.grass()
    for tx, ty in SPOTS:
        ef.put_building(frame, "v01_air_defense", tx, ty)
    ef.put_building(frame, "v01_wizard_tower", 22.5, 12.5)
    return frame


@pytest.fixture
def known_map(monkeypatch):
    monkeypatch.setattr(enemy_aim, "measure_enemy_map", lambda _frame, _sceneries: ef.PLAIN)


def spot(tx, ty):
    x, y = ef.PLAIN.to_pixel(tx, ty)
    return Point(round(x), round(y))


def test_only_the_air_defenses_are_named(known_map):
    seen = air_defense_finder()(village())
    assert set(seen.air_defenses) == {spot(*s) for s in SPOTS}
    assert seen.middle == Point(600, 355)


def test_air_defenses_of_a_low_level_are_named_too(known_map):
    """Live 23.12., 19:15: none of the four was found, all nine spells went elsewhere."""
    frame = ef.grass()
    ef.put_building(frame, "v77_low_air_defense", *SPOTS[0])
    ef.put_building(frame, "v74_low_air_defense", *SPOTS[1])
    assert set(air_defense_finder()(frame).air_defenses) == {spot(*s) for s in SPOTS}


def test_other_defenses_come_by_danger_for_the_spells_left_over(known_map):
    frame = village()
    ef.put_building(frame, "v07_inferno_tower", 30.0, 12.0)
    assert air_defense_finder()(frame).others == [spot(30.0, 12.0), spot(22.5, 12.5)]


def test_the_lightning_goes_on_the_middle_of_the_buildings(known_map, tmp_path):
    zaps = aim_for(USE, tmp_path)(village(), {LIGHTNING: 6})
    assert {z.point for z in zaps} == {spot(*s) for s in SPOTS}
    assert [z for z in zaps if z.unit == LIGHTNING] == zaps and sum(z.count for z in zaps) == 6
    assert all(isinstance(z, Zap) for z in zaps)
    assert len(list((tmp_path / "enemy").glob("*.png"))) == 1


def test_an_unknown_scenery_is_not_understood():
    assert air_defense_finder()(village()) is None


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_nothing_is_dropped_unless_told_to(known_map, tmp_path, mode):
    aim = aim_for(ZapConfig(mode, 480.0, 25.0, 1400), tmp_path)
    assert aim(village(), {LIGHTNING: 6}) == []


SEEN = Seen([Point(500, 300)], Point(600, 355))


def test_a_search_in_time_gives_its_answer():
    assert limited(lambda _frame: SEEN)(ef.grass()) is SEEN
    assert limited(lambda _frame: None)(ef.grass()) is None


def test_a_search_that_takes_too_long_is_left_alone():
    go_on, calls = threading.Event(), []

    def slow(_frame):
        calls.append(1)
        go_on.wait(10)
        return SEEN

    find = limited(slow, 0.05)
    assert find(ef.grass()) is None
    # The first search still runs: no second one beside it.
    assert find(ef.grass()) is None and len(calls) == 1
    go_on.set()
    next(t for t in threading.enumerate() if t.name == "enemy-aim").join(5)
    assert limited(slow, 5)(ef.grass()) is SEEN


@pytest.mark.parametrize("error", [cv2.error("Insufficient memory"), MemoryError(), ValueError()])
def test_an_error_of_the_search_does_not_reach_the_attack(error):
    def broken(_frame):
        raise error

    assert limited(broken)(ef.grass()) is None
