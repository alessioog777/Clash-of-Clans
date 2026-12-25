from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from attack_rig import shipped_attack_layout
from siege_rig import SiegeSim
from test_attack_siege import attack

from cocbot.enemy_hall import HALL_DIR, find_hall, nearest_first, side_by_hall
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
    hall, score = find_hall(village(name, 700, 150))
    assert score > 0.9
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
        # Only the top shows above the troop bar.
        ("cut_th11.png", (598, 584), (648, 615)),
        ("cut_th12.png", (530, 584), (582, 625)),
        ("cut_th19.png", (545, 584), (597, 628)),
    ],
)
def test_hall_of_a_real_village_found(name, corner, middle):
    """Cut from battles whose pictures are not among the templates."""
    hall, score = find_hall(village(name, *corner, folder=CROPS))
    assert score > 0.54
    assert abs(hall.x - middle[0]) < 15 and abs(hall.y - middle[1]) < 20


@pytest.mark.parametrize(
    ("name", "corner"), [("none_tree.png", (315, 475)), ("none_walls.png", (515, 580))]
)
def test_what_looks_most_like_a_hall_is_none(name, corner):
    assert find_hall(village(name, *corner, folder=CROPS)) is None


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
        (Point(607, 100), "ne"),
        (Point(800, 450), "se"),
        (Point(400, 450), "sw"),
    ],
)
def test_nearest_first(hall, edge):
    order = nearest_first(EDGES, hall)
    assert order[0] == edge
    assert sorted(order) == sorted(EDGES)


def test_no_hall_or_one_side_keeps_the_order():
    empty = np.full((750, 1200, 3), 90, np.uint8)
    assert side_by_hall(EDGES, empty) == EDGES
    assert side_by_hall(["se"], village("th19.png", 700, 150)) == ["se"]


@pytest.mark.parametrize(
    ("aim", "chosen", "first"), [(True, False, "ne"), (True, True, "sw"), (False, False, "sw")]
)
def test_only_a_plan_that_aims_its_spells_turns_to_the_hall(
    config, clock, monkeypatch, aim, chosen, first
):
    """Its fixed spell points belong to one side, and a side the user named stays."""
    monkeypatch.setattr("cocbot.enemy_hall.find_hall", lambda _frame: (Point(750, 200), 0.9))
    layout = shipped_attack_layout()
    dragons = replace(layout.plan.others[0], aim_spells=aim, edge_chosen=chosen)
    layout = replace(layout, plan=replace(layout.plan, others=(dragons,)))
    sim = SiegeSim(clock)
    attack(config, sim, clock, layout)
    point = next(point for unit, point in sim.deployed if unit == "dragon")
    middle = layout.battle.spells[0]
    assert ("ne" if point.x > middle.x and point.y < middle.y else "sw") == first
