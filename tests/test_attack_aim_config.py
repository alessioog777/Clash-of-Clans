"""The aim of ``[zap]``: which air defenses, in which mode; its settings."""

import logging
from dataclasses import replace

import numpy as np
import pytest

from cocbot.attack_aim import Seen, make_aim
from cocbot.attack_zap import EARTHQUAKE, LIGHTNING, Zap
from cocbot.config import _Section
from cocbot.errors import ConfigError
from cocbot.geometry import Point
from cocbot.zap_config import ZapConfig, parse_zap

FRAME = np.zeros((750, 1200, 3), np.uint8)
USE = ZapConfig("use", 480.0, 29.0, 1400)
ARMY = {"rage_spell": 1, LIGHTNING: 6, EARTHQUAKE: 3}
MIDDLE = Point(600, 355)
NEAR, FAR, FURTHER = Point(590, 330), Point(480, 300), Point(850, 360)


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    return caplog


def find(_frame):
    return Seen([FURTHER, FAR, NEAR], MIDDLE)


def test_the_air_defenses_of_the_middle_go_first(logs):
    zaps = make_aim(USE, find)(FRAME, ARMY)
    assert {zap.point for zap in zaps if zap.unit == LIGHTNING} == {NEAR, FAR}
    assert "mode=use air_defenses=3 taken=2" in logs.text


def test_a_spare_earthquake_goes_to_the_next_air_defense(logs):
    # Live 23.12.: 1 earthquake + 3 lightning on two air defenses, the third earthquake fell
    # on the fixed point of the plan, into walls.
    zaps = make_aim(replace(USE, earthquake_percent=25.0, air_defense_hitpoints=1650), find)(
        FRAME, ARMY
    )
    assert zaps[-1] == Zap(EARTHQUAKE, FURTHER, 1)
    assert sum(z.count for z in zaps) == 9 and "spare=earthquake_spell*1@850:360" in logs.text


def test_with_every_air_defense_taken_a_spare_earthquake_hits_another_defense():
    # Live 23.12.: only two air defenses were recognised, both taken.
    seen, inferno = [NEAR, FAR], Point(640, 400)
    zaps = make_aim(
        replace(USE, earthquake_percent=25.0, air_defense_hitpoints=1650),
        lambda _f: Seen(seen, MIDDLE, [inferno, FURTHER]),
    )(FRAME, ARMY)
    assert zaps[-1] == Zap(EARTHQUAKE, inferno, 1) and len({z.point for z in zaps}) == 3


def test_without_an_air_defense_the_spells_are_spread_over_other_defenses():
    # Live 23.12. 19:15: no air defense recognised, all nine spells fell on one building.
    others = [Point(640, 400), Point(560, 300), Point(700, 330)]
    army = {LIGHTNING: 6, EARTHQUAKE: 3}
    zaps = make_aim(USE, lambda _f: Seen([], MIDDLE, others))(FRAME, army)
    a, b, c = others
    assert zaps == [
        Zap(EARTHQUAKE, a, 1),
        Zap(LIGHTNING, a, 3),
        Zap(EARTHQUAKE, b, 1),
        Zap(LIGHTNING, b, 3),
        Zap(EARTHQUAKE, c, 1),
    ]
    alone = make_aim(USE, lambda _f: Seen([], MIDDLE, [a]))(FRAME, army)
    assert alone == [Zap(EARTHQUAKE, a, 3), Zap(LIGHTNING, a, 6)]


def test_no_spell_is_planned_on_a_building_under_the_buttons():
    # 23.12. 01:22: a building at 601:575 lies under the bar; its share was dropped.
    hidden, a = Point(601, 575), Point(640, 400)
    army = {LIGHTNING: 6, EARTHQUAKE: 3}
    for others in ([a, hidden], [hidden, a]):
        zaps = make_aim(USE, lambda _f, seen=others: Seen([], MIDDLE, seen))(FRAME, army)
        assert zaps == [Zap(EARTHQUAKE, a, 3), Zap(LIGHTNING, a, 6)]
    zaps = make_aim(USE, lambda _f: Seen([hidden, NEAR], MIDDLE))(FRAME, ARMY)
    assert {zap.point for zap in zaps} == {NEAR}


def test_spare_spells_stay_for_the_plan_when_no_air_defense_is_left(logs):
    zaps = make_aim(USE, lambda _f: Seen([NEAR, FAR], MIDDLE))(FRAME, ARMY)
    assert {zap.unit for zap in zaps} == {LIGHTNING} and "spare=-" in logs.text


def test_near_is_measured_in_tiles_not_in_pixels():
    # 110 pixels aside are 5.6 tiles, 100 pixels below 6.8: a tile is wider than high.
    aside = [Point(MIDDLE.x - 110, MIDDLE.y), Point(MIDDLE.x + 110, MIDDLE.y)]
    below = [Point(MIDDLE.x, MIDDLE.y - 100), Point(MIDDLE.x, MIDDLE.y + 100)]
    zaps = make_aim(USE, lambda _f: Seen([*below, *aside], MIDDLE))(FRAME, ARMY)
    assert {zap.point for zap in zaps if zap.unit == LIGHTNING} == set(aside)


def test_the_next_lightning_level_takes_all_three():
    zaps = make_aim(replace(USE, lightning_damage=560.0), find)(FRAME, ARMY)
    assert {zap.point for zap in zaps} == {NEAR, FAR, FURTHER}


def test_shadow_only_says_what_it_would_do(logs):
    assert make_aim(replace(USE, mode="shadow"), find)(FRAME, ARMY) == []
    assert "mode=shadow air_defenses=3 taken=2 zaps=" in logs.text and "@590:330" in logs.text


def test_off_leaves_only_what_sees_every_village():
    seen = []

    def then(frame, spells):
        seen.append(spells)
        return [Zap(LIGHTNING, NEAR, 6)]

    off = replace(USE, mode="off")
    assert make_aim(off, find) is None and make_aim(off, find, then) is then
    # Its targets are never those of the aim.
    zaps = make_aim(USE, lambda _f: None, then)(FRAME, ARMY)
    assert zaps == [] and seen == [ARMY]


@pytest.mark.parametrize("seen", [None, Seen([], MIDDLE)])
def test_nothing_found_aims_at_nothing(seen):
    assert make_aim(USE, lambda _f: seen)(FRAME, ARMY) == []


def test_without_the_spells_nothing_is_aimed():
    assert make_aim(USE, find)(FRAME, {"rage_spell": 5}) == []


def test_the_shipped_settings_are_off(window_config):
    assert window_config.zap == ZapConfig("off", 480.0, 25.0, 1400)


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": "on"},
        {"lightning_damage": 0},
        {"earthquake_percent": 101},
        {"air_defense_hitpoints": 0},
        {"air_defense_hitpoints": 1400.5},
    ],
)
def test_wrong_settings_are_refused(tmp_path, bad):
    table = {
        "mode": "use",
        "lightning_damage": 480,
        "earthquake_percent": 29,
        "air_defense_hitpoints": 1400,
    }
    with pytest.raises(ConfigError, match=next(iter(bad))):
        parse_zap(_Section("zap", {**table, **bad}, ZapConfig, tmp_path))
