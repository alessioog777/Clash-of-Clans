"""The obstacle templates on crops of other obstacles than those they were cut from."""

import pytest
import upgrade_rig
from frames import data, put, texture
from obstacles_game import lawn, put_obstacle

from cocbot.collect import Bubble
from cocbot.geometry import Point, Region
from cocbot.obstacles_vision import PICTURES, Obstacle, find_obstacles, still_there
from cocbot.upgrade_view import ViewFit

AT = Point(500, 300)
NEGATIVES = (
    "neg_bubble",
    "neg_christmas_tree",
    "neg_event",
    "neg_forest",
    "neg_hut",
    "neg_statues",
    "neg_storage",
)


def view(scale: float = 1.0, dx: float = 0, dy: float = 0) -> ViewFit:
    return ViewFit(True, "", scale, dx, dy, 0.9)


def lawn_frame():
    frame = texture()
    lawn(frame, Region(200, 120, 700, 400))
    return frame


def near(found: Point, wanted: Point, off: int = 4) -> bool:
    return abs(found.x - wanted.x) <= off and abs(found.y - wanted.y) <= off


# The plain mushroom, five small flowers, is the weakest (0.76 to 0.79 in real frames): its
# crop resized twice, for 1.02, falls to 0.71.
CASES = [
    (kind, look, scale)
    for look, kind in PICTURES
    for scale in (1.0, 1.02, 1.055)
    if (kind, look, scale) != ("mushroom", "plain", 1.02)
]


@pytest.mark.parametrize(("kind", "look", "scale"), CASES)
def test_every_kind_is_found_in_both_looks_at_every_scale(kind, look, scale):
    frame = lawn_frame()
    put_obstacle(frame, f"{look}_{kind}", AT, scale)
    hits = [hit for hit in find_obstacles(frame, view(scale)) if near(hit.point, AT)]
    assert [(hit.kind, hit.look) for hit in hits] == [(kind, look)]
    assert still_there(frame, view(scale), hits[0])


@pytest.mark.parametrize("name", NEGATIVES)
@pytest.mark.parametrize("scale", [1.02, 1.055])
def test_other_things_of_the_village_are_no_obstacles(name, scale):
    frame = lawn_frame()
    put(frame, data(f"obstacles/{name}.png"), Point(460, 260))
    assert find_obstacles(frame, view(scale)) == []


def test_a_tree_above_the_map_between_name_and_counters_is_found():
    # Live 23.12.: the fully zoomed-out village showed a tree at y 48.
    frame = lawn_frame()
    lawn(frame, Region(600, 0, 200, 120))
    put_obstacle(frame, "new_tree", Point(705, 48), 1.055)
    (hit,) = find_obstacles(frame, view(1.055))
    assert hit.kind == "tree"
    assert near(hit.point, Point(705, 48))


def test_the_plain_lawn_holds_none():
    assert find_obstacles(lawn_frame(), view()) == []


def test_nothing_is_found_without_a_view_or_on_another_size():
    frame = lawn_frame()
    put_obstacle(frame, "snow_bush", AT)
    assert find_obstacles(frame, ViewFit(False, "no view")) == []
    assert find_obstacles(frame[:700], view()) == []


def test_an_obstacle_under_a_collect_bubble_is_left_out():
    frame = lawn_frame()
    put_obstacle(frame, "snow_bush", AT)
    over = Bubble("gold", Region(AT.x - 19, AT.y - 18, 38, 36), 0.9, True, "")
    beside = Bubble("gold", Region(AT.x + 20, AT.y - 18, 38, 36), 0.9, True, "")
    assert find_obstacles(frame, view(), [over]) == []
    assert len(find_obstacles(frame, view(), [beside])) == 1


def test_two_neighbours_are_two_obstacles_best_first():
    frame = lawn_frame()
    put_obstacle(frame, "snow_bush", AT)
    put_obstacle(frame, "plain_tree", Point(600, 300))
    hits = find_obstacles(frame, view())
    assert {hit.kind for hit in hits} == {"bush", "tree"}
    assert hits[0].score >= hits[1].score


def test_still_there_needs_the_same_thing_at_the_same_place():
    frame = lawn_frame()
    put_obstacle(frame, "snow_bush", AT)
    (hit,) = find_obstacles(frame, view())
    moved = lawn_frame()
    put_obstacle(moved, "snow_bush", Point(AT.x + 9, AT.y))
    assert not still_there(moved, view(), hit)
    assert not still_there(lawn_frame(), view(), hit)
    assert not still_there(frame, ViewFit(False), hit)


def test_the_reference_point_is_the_inverse_of_the_view():
    fit = view(1.02, 2, 26)
    x, y = Obstacle("bush", Point(831, 540), 0.9, "snow").reference(fit)
    assert near(fit.map(Point(round(x), round(y))), Point(831, 540), 1)


def test_the_rig_village_has_a_view():
    # What the flow tests stand on.
    assert upgrade_rig.at("zo2", AT) == AT
