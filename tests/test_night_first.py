"""The side of the base for the first stage (battles 970 and 977 of 27.12.2026)."""

import numpy as np
import pytest
from night_battle_game import LEFT, RED, RED_LEFT, fight, outside, polygon

from cocbot import night_first
from cocbot.geometry import Point
from cocbot.night_first import first_places, next_out
from cocbot.night_ground import Outline, drop_points, further_out, red_line
from cocbot.night_tap import allowed

# Every place the bot tried in both battles; the game refused all of them.
REFUSED = [
    Point(*at)
    for at in (
        (295, 460), (271, 492), (315, 480), (303, 496), (255, 425), (231, 457), (345, 505),
        (333, 521), (215, 385), (191, 417), (385, 545), (373, 561), (275, 440), (251, 472),
    )
]  # fmt: skip


@pytest.mark.parametrize("name", sorted(RED_LEFT))
def test_a_base_without_room_at_the_lower_left_is_attacked_from_the_other_side(name):
    frame = fight(f"{name}.jpg")
    outline = red_line(frame)
    assert outline is not None
    points, _ = first_places(frame, outline, 7)
    assert len(points) >= 7 and not set(points) & set(REFUSED)
    drawn = polygon(LEFT)
    for point in points[:7]:
        assert outside(drawn, point) >= 10, point
        assert allowed("ground", point)
        out = next_out(point)
        assert out is None or outside(drawn, out) > outside(drawn, point)


@pytest.mark.parametrize("name", sorted(RED))
def test_the_points_of_the_usual_side_stay_as_they_are(name):
    frame = fight(f"{name}.jpg")
    outline = red_line(frame)
    points, spare = first_places(frame, outline, 7)
    assert points[:7] == drop_points(outline, 7)
    drawn = polygon(RED[name])
    assert spare and all(outside(drawn, point) >= 8 for point in spare)
    assert next_out(points[0]) == further_out(points[0])


def test_without_an_outline_nothing_that_stands_on_a_building():
    points, _ = first_places(fight("scout_left_a.jpg"), None, 7)
    assert points  # something is always tried
    clear, _ = first_places(fight("scout_b.jpg"), None, 7)
    assert set(clear) <= set(drop_points(None, 8))


def test_the_stones_at_the_edge_of_the_floor_are_no_building():
    # Battle 918: seven of these points were taken by the game, the stones lie beside them.
    frame = fight("scout_rim.jpg")
    outline = red_line(frame)
    points, _ = first_places(frame, outline, 7)
    assert points[:7] == drop_points(outline, 7)


def test_a_single_place_on_the_right_is_no_reason_to_change_the_side(monkeypatch):
    frame = fight("scout_rim.jpg")
    outline = red_line(frame)
    left = [Point(250, 300), Point(260, 310)]
    blocked = [Point(300, 400)] * 6
    far = np.zeros(frame.shape[:2], np.float32)
    far[295:315, 245:265] = 50
    far[290:310, 955:975] = 50
    monkeypatch.setattr(night_first, "free", lambda _: far)
    sides = iter([[*blocked, *left], [Point(240, 300)]])  # the second one is mirrored
    monkeypatch.setattr(night_first, "_distinct", lambda _: next(sides))
    monkeypatch.setattr(Outline, "distance", lambda *_: 100.0)
    assert first_places(frame, outline, 7)[0] == left
