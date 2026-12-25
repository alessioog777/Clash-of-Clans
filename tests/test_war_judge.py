from dataclasses import replace

import numpy as np
import pytest
from war_game import ground

from cocbot import war_judge as wj
from cocbot.enemy_map import EnemyMap
from cocbot.war_base import AIR_DEFENSE, SWEEPER, TOWN_HALL, WarBuilding, load_war_looks

MAP = EnemyMap(1.0, 600.0, 30.0)
CORNERS = ((8, 8), (8, 36), (36, 8), (36, 36))


def base(hall_at=(22, 22), defenses=CORNERS, hall=14, sweepers=()):
    kinds = [(TOWN_HALL, at) for at in ([hall_at] if hall_at else [])]
    kinds += [(AIR_DEFENSE, at) for at in defenses] + [(SWEEPER, at) for at in sweepers]
    return wj.EnemyBase(MAP, tuple(WarBuilding(k, x, y, 0.9) for k, (x, y) in kinds), hall)


@pytest.mark.parametrize(
    ("at", "side"), [((22, 38), "sw"), ((38, 22), "se"), ((6, 22), "nw"), ((22, 6), "ne")]
)
def test_the_side_nearest_to_the_town_hall(at, side):
    choice = wj.choose_side(base(at))
    assert (choice.side, choice.clear) == (side, True)
    assert "6 tiles" in choice.reason


def test_a_hall_in_the_middle_gives_no_clear_side():
    choice = wj.choose_side(base())
    assert not choice.clear
    assert "about as good" in choice.reason


def test_missing_defenses_are_said_and_make_it_unclear():
    choice = wj.choose_side(base((22, 38), CORNERS[:2]))
    assert not choice.clear
    assert "only 2 of 4 Air Defenses" in choice.reason


def test_without_a_hall_there_is_no_side():
    assert wj.choose_side(base(None)) is None


def test_the_ends_of_an_edge_are_named_as_on_the_screen():
    edges = {"sw": lambda t: (t, 44), "ne": lambda t: (t, 0),
             "se": lambda t: (44, t), "nw": lambda t: (0, t)}  # fmt: skip
    corners = {"left": (0, 44), "right": (44, 0), "top": (0, 0), "bottom": (44, 44)}
    assert MAP.to_pixel(0, 44)[0] < 600 < MAP.to_pixel(44, 0)[0]
    for side, edge in edges.items():
        assert "middle" in wj.flank_word(side, edge(22))
        for t in (2, 42):
            word = wj.flank_word(side, edge(t)).split()[1]
            assert corners[word] == edge(0 if t == 2 else 44)


def test_town_hall_19_has_five_air_defenses():
    looks = wj.load_plan_looks()
    levels = set(looks[TOWN_HALL].levels.tolist())
    assert {13, 14, 15, 16, 17, 18, 19} <= levels
    assert max(load_war_looks()[TOWN_HALL].levels) in (18, 19)
    found = tuple(WarBuilding(AIR_DEFENSE, 8 * i, 10, 0.9 - i / 10) for i in range(5))
    assert len(wj._believable(found, 19)) == 5


def test_too_many_of_a_kind_keep_only_the_sure_ones():
    def many(last):
        rest = [WarBuilding(AIR_DEFENSE, 8 * i, 10, 0.9) for i in range(4)]
        return (*rest, WarBuilding(AIR_DEFENSE, 40, 10, last))

    assert len(wj._believable(many(0.7), 14)) == 4
    assert wj._believable(many(0.88), 14) == ()


def test_what_is_no_base_is_not_read():
    reader = wj.load_enemy_reader()
    assert [s.name for s in reader.sceneries] == ["war", "war_arena"]
    assert reader.read(ground((90, 140, 130))) is None
    assert "not recognised" in wj.describe(None)[0]
    lines = wj.describe(base())
    assert "Air Defenses: 4 of 4 found" in lines
    assert "Clan Castle: not recognised" in lines


def test_a_view_from_further_out_is_measured_on_an_enlarged_frame(monkeypatch):
    calls = []

    def fake(frame, _sceneries):
        calls.append(frame.shape)
        return None if len(calls) == 1 else EnemyMap(1.12, 600.0, 53.4)

    monkeypatch.setattr(wj, "measure_enemy_map", fake)
    found = wj.measure_war_map(np.zeros((750, 1200, 3), np.uint8), [])
    assert (found.scale, found.top_x, found.top_y) == pytest.approx((1.0, 600.0, 87.857), abs=0.01)


def with_low(found, at):
    low = WarBuilding(AIR_DEFENSE, *at, 0.9, low=True)
    return replace(found, buildings=(*found.buildings, low))


def test_an_air_defense_of_the_lowest_level_does_not_count_for_the_side():
    strong = base((22, 30), ((22, 36), (30, 36), (8, 8), (36, 8)), hall=19)
    plain, low = wj._side_scores(strong), wj._side_scores(with_low(strong, (22, 43)))
    assert plain == low
    choice = wj.choose_side(with_low(strong, (22, 43)))
    assert "2 of 4 Air Defenses are met early (1 of a very low level not counted)" in choice.reason
    assert any("5 of" in x and "1 of a very low level" in x
               for x in wj.describe(with_low(strong, (22, 43))))  # fmt: skip


def test_only_low_air_defenses_count_after_all():
    alone = with_low(base(defenses=()), (22, 43))
    assert len(alone.air_defenses) == 1
