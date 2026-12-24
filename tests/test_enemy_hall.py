import cv2
import numpy as np
import pytest

from cocbot.enemy_hall import HALL_DIR, find_hall, nearest_first, side_by_hall
from cocbot.geometry import Point

EDGES = ["sw", "se", "nw", "ne"]


def village(name, x, y):
    rng = np.random.default_rng(1)
    frame = rng.integers(60, 120, (750, 1200, 3), np.uint8)
    picture = cv2.imread(str(HALL_DIR / name))
    frame[y : y + picture.shape[0], x : x + picture.shape[1]] = picture
    return frame


@pytest.mark.parametrize("name", ["th17.png", "th19.png", "th19_roof.png"])
def test_hall_found(name):
    hall, score = find_hall(village(name, 700, 150))
    assert score > 0.9
    assert abs(hall.x - 732) < 8 and abs(hall.y - 185) < 25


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
