import logging
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from attack_rig import shipped_attack_layout
from conftest import logged
from siege_rig import SiegeSim
from test_attack_siege import attack

from cocbot.enemy_hall import HALL_DIR, Hall, find_hall, look_for_hall, nearest_first, side_by_hall
from cocbot.geometry import Point

EDGES = ["sw", "se", "nw", "ne"]
CROPS = Path(__file__).parent / "data" / "enemy_hall"


def village(name, x, y, folder=HALL_DIR):
    rng = np.random.default_rng(1)
    frame = rng.integers(60, 120, (750, 1200, 3), np.uint8)
    picture = cv2.imread(str(folder / name))
    frame[y : y + picture.shape[0], x : x + picture.shape[1]] = picture
    return frame


@pytest.mark.parametrize("name", ["th17.png", "th19.png", "th19_roof.png"])
def test_hall_found(name):
    found = find_hall(village(name, 700, 150))
    hall, score, picture = found
    assert score > 0.9 and f"{picture}.png" == name
    assert found.level == int(name[2:4])
    assert abs(hall.x - 732) < 8 and abs(hall.y - 185) < 25


@pytest.mark.parametrize(
    ("name", "corner", "middle"),
    [
        ("th11.png", (552, 262), (595, 302)),
        ("th12.png", (556, 265), (601, 305)),
        # Half behind a hero, and the colours of town hall 19.
        ("th19_hero.png", (595, 345), (640, 400)),
        ("th19_cyan.png", (560, 140), (605, 185)),
        ("th19_pink.png", (510, 336), (552, 378)),
        ("th19_gold.png", (542, 290), (587, 336)),
        # Not found in 62 of 602 battles until 26.12.: mostly these two.
        ("dark_blue.png", (555, 304), (600, 352)),
        ("th18_guarded.png", (482, 322), (523, 346)),
        # Only the top shows above the troop bar.
        ("cut_th11.png", (598, 584), (648, 615)),
        ("cut_th12.png", (530, 584), (582, 625)),
        ("cut_th19.png", (545, 584), (597, 628)),
    ],
)
def test_hall_of_a_real_village_found(name, corner, middle):
    """Cut from battles whose pictures are not among the templates."""
    hall, score, _ = find_hall(village(name, *corner, folder=CROPS))
    assert score > 0.54
    assert abs(hall.x - middle[0]) < 15 and abs(hall.y - middle[1]) < 20


@pytest.mark.parametrize(
    ("name", "corner"), [("none_tree.png", (315, 475)), ("none_walls.png", (515, 580))]
)
def test_what_looks_most_like_a_hall_is_none(name, corner):
    assert find_hall(village(name, *corner, folder=CROPS)) is None


@pytest.mark.parametrize(
    ("name", "x", "level"),
    [("th19_gold", 604, 19), ("dark_blue", 624, None), ("th19_cyan", 617, 19), ("th17", 604, 17)],
)
def test_hall_in_the_upper_corner_is_found_below_the_clock(name, x, level):
    found = find_hall(village(f"clock_{name}.png", x - 46, 34, folder=CROPS))
    assert (found.picture, found.level) == (name, level)
    assert abs(found.at.x - x) < 8 and 55 < found.at.y < 95
    assert nearest_first(EDGES, found.at)[0] == "nw"


def test_what_looks_most_like_a_hall_below_the_clock_is_none():
    assert find_hall(village("none_clock.png", 571, 34, folder=CROPS)) is None


def test_no_hall_outside_the_village():
    """Trees and rocks around the village are never taken for one."""
    assert find_hall(village("th12.png", 130, 60)) is None
    assert find_hall(village("th12.png", 980, 540)) is None


@pytest.mark.parametrize(
    ("hall", "edge"),
    [
        (Point(600, 355), "sw"),
        (Point(640, 340), "sw"),
        (Point(750, 200), "ne"),
        (Point(450, 200), "nw"),
        # The upper right side only when it is clearly nearer than the upper left one.
        (Point(607, 100), "nw"),
        (Point(610, 200), "nw"),
        (Point(660, 200), "nw"),
        (Point(670, 200), "ne"),
        (Point(800, 450), "se"),
        (Point(400, 450), "sw"),
        # A little nearer: by turns (2.1.2027), but never for a few pixels.
        (Point(560, 330), "nw"),
        (Point(561, 330), "sw"),
        (Point(640, 380), "se"),
        (Point(641, 380), "sw"),
        # Much nearer: always.
        (Point(701, 330), "ne"),
        (Point(801, 450), "se"),
        (Point(598, 350), "sw"),
    ],
)
def test_nearest_first(hall, edge):
    order = nearest_first(EDGES, hall)
    assert order[0] == edge
    assert sorted(order) == sorted(EDGES)


def test_the_upper_right_side_stays_second_and_a_plan_without_the_left_keeps_it():
    assert nearest_first(EDGES, Point(660, 200)) == ["nw", "ne", "sw", "se"]
    assert nearest_first(["sw", "ne"], Point(660, 200)) == ["ne", "sw"]
    # The first side of a plan stays the first when none is much nearer.
    assert nearest_first(["ne", "nw"], Point(610, 200)) == ["ne", "nw"]
    # The order of the trial plan.
    assert nearest_first(["nw", "ne"], Point(660, 200)) == ["nw", "ne"]
    assert nearest_first(["nw", "ne"], Point(670, 200)) == ["ne", "nw"]


def test_the_log_names_the_level_and_the_leads(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.INFO, logger="cocbot")
    side_by_hall(EDGES, Hall(Point(660, 200), 0.91234, "th19_cyan"))
    assert logged(caplog) == [
        "event=attack_side edge=nw x=660 y=200 score=0.9 level=19 picture=th19_cyan "
        "lead=1.23 ne_over_nw=0.28"
    ]


def test_no_hall_or_one_side_keeps_the_order():
    empty = np.full((750, 1200, 3), 90, np.uint8)
    assert side_by_hall(EDGES, look_for_hall(empty)) == EDGES
    assert side_by_hall(["se"], Hall(Point(450, 200), 0.9)) == ["se"]


@pytest.mark.parametrize(("shown_at", "first"), [(1, "ne"), (3, "ne"), (4, "sw")])
def test_a_hall_covered_for_a_moment_is_looked_for_again(
    config, clock, monkeypatch, shown_at, first
):
    looks = []

    def find(_frame):
        looks.append(clock())
        return Hall(Point(750, 200), 0.9) if len(looks) >= shown_at else None

    monkeypatch.setattr("cocbot.enemy_hall.find_hall", find)
    layout = shipped_attack_layout()
    dragons = replace(layout.plan.others[0], aim_spells=True, edge_chosen=False)
    layout = replace(layout, plan=replace(layout.plan, others=(dragons,)))
    sim = SiegeSim(clock)
    attack(config, sim, clock, layout)
    assert len(looks) == min(shown_at, 3)
    assert all(b - a > 0.59 for a, b in zip(looks, looks[1:], strict=False))
    point = next(point for unit, point in sim.deployed if unit == "dragon")
    middle = layout.battle.spells[0]
    assert ("ne" if point.x > middle.x and point.y < middle.y else "sw") == first


def test_a_slow_pc_does_not_look_for_the_hall_again_and_again(config, clock, monkeypatch):
    looks = []

    def find(_frame):
        looks.append(clock())
        clock.sleep(3.0)

    monkeypatch.setattr("cocbot.enemy_hall.find_hall", find)
    layout = shipped_attack_layout()
    dragons = replace(layout.plan.others[0], aim_spells=True, edge_chosen=False)
    layout = replace(layout, plan=replace(layout.plan, others=(dragons,)))
    attack(config, SiegeSim(clock), clock, layout)
    assert len(looks) == 1


@pytest.mark.parametrize(
    ("aim", "chosen", "first"), [(True, False, "ne"), (True, True, "sw"), (False, False, "sw")]
)
def test_only_a_plan_that_aims_its_spells_turns_to_the_hall(
    config, clock, monkeypatch, aim, chosen, first
):
    """Its fixed spell points belong to one side, and a side the user named stays."""
    monkeypatch.setattr("cocbot.enemy_hall.find_hall", lambda _frame: Hall(Point(750, 200), 0.9))
    layout = shipped_attack_layout()
    dragons = replace(layout.plan.others[0], aim_spells=aim, edge_chosen=chosen)
    layout = replace(layout, plan=replace(layout.plan, others=(dragons,)))
    sim = SiegeSim(clock)
    attack(config, sim, clock, layout)
    point = next(point for unit, point in sim.deployed if unit == "dragon")
    middle = layout.battle.spells[0]
    assert ("ne" if point.x > middle.x and point.y < middle.y else "sw") == first
