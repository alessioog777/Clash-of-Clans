import pytest
from night_battle_game import RED, fight, outside, polygon

from cocbot.geometry import Point
from cocbot.night_ground import (
    FIXED,
    Outline,
    drop_points,
    find_outline,
    further_out,
    on_floor,
    red_line,
    structures,
)
from cocbot.night_tap import allowed


@pytest.mark.parametrize("name", sorted(RED))
def test_every_point_is_outside_the_red_line(name):
    frame = fight(f"{name}.jpg")
    outline = red_line(frame)
    assert outline is not None and find_outline(frame).source == "line"
    points = drop_points(outline, 8)
    assert len(set(points)) == 8
    drawn = polygon(RED[name])
    for point in points:
        assert outside(drawn, point) >= 15, point
        assert on_floor(point) and allowed("ground", point)
        out = further_out(point)
        assert out is None or outside(drawn, out) > outside(drawn, point)


@pytest.mark.parametrize("name", ["battle_1", "second_a", "second_b", "second_c", "second_d"])
def test_no_red_line_once_the_battle_runs_and_in_the_second_stage(name):
    assert red_line(fight(f"{name}.jpg")) is None


# The lowest left corners of what stands there, read from the pictures.
SECOND = {
    "second_a": [(420, 462), (455, 465), (600, 445)],
    "second_b": [(385, 370), (435, 480), (540, 485)],
    "second_c": [(400, 345), (540, 420), (610, 440)],
    "second_d": [(420, 495), (560, 480), (620, 455)],
}


@pytest.mark.parametrize("name", sorted(SECOND))
def test_the_base_of_the_second_stage(name):
    outline = structures(fight(f"{name}.jpg"))
    assert outline is not None and outline.source == "base"
    for corner in SECOND[name]:
        assert outline.distance(Point(*corner)) <= 16, corner
    points = drop_points(outline, 8)
    assert len(set(points)) == 8
    assert all(outline.distance(p) >= 45 and allowed("ground", p) for p in points)
    # Battle 6: this point was refused.
    if name == "second_b":
        assert outline.distance(Point(430, 470)) < 0


def test_without_an_outline_the_fixed_points():
    points = drop_points(None, 10)
    assert points[:8] == list(FIXED) and points[8:] == list(FIXED[:2])
    assert all(on_floor(point) for point in FIXED)


def test_a_base_over_the_whole_floor_leaves_no_point_inside_it():
    hull = polygon([(90, 370), (600, 60), (1100, 370), (600, 700)])
    points = drop_points(Outline(hull, (35, 24), "line"), 3)
    assert len(points) == 3  # the fixed ones: the card tells whether the game takes them


def test_further_out_ends_at_the_edge():
    point, steps = Point(400, 400), 0
    while point is not None:
        last, point, steps = point, further_out(point), steps + 1
    assert on_floor(last) and 2 <= steps <= 8
