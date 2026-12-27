"""The places of the second stage, on the pictures of 23. and 24.12.2026."""

import math

import numpy as np
import pytest
from night_battle_game import fight
from wide_game import WideGame, wide_picture

from cocbot import night_second, scaled
from cocbot.geometry import Point
from cocbot.night_ground import inset, red_line, structures
from cocbot.night_second import (
    clearance,
    next_place,
    on_second_floor,
    second_places,
)
from cocbot.night_tap import allowed

NAMES = ["second_a", "second_b", "second_c", "second_d", "second_e"]
# Every point of all night battles so far.
ACCEPTED = [
    (427, 559), (464, 585), (484, 600), (363, 449), (436, 502), (456, 517), (400, 474),
    (494, 533), (420, 500),
]  # fmt: skip
REFUSED = [(353, 541), (365, 525), (373, 561), (385, 545), (376, 561), (407, 591), (398, 573)]


def inside(point: Point) -> bool:
    """Far enough inside the edge of the floor on its own side."""
    return on_second_floor(point) or on_second_floor(Point(1200 - point.x, point.y))


def test_the_edge_takes_what_the_game_took():
    assert all(on_second_floor(Point(*at)) for at in ACCEPTED)
    assert not any(on_second_floor(Point(*at)) for at in REFUSED)


@pytest.mark.parametrize("name", NAMES)
def test_every_place_is_inside_the_edge_and_clear_of_what_is_built(name):
    frame = fight(f"{name}.jpg")
    away, (places, spare) = clearance(frame), second_places(frame)
    assert all(p.x > 600 and inside(p) and away[p.y, p.x] >= 40 for p in spare)
    assert len(places) >= 16 and len(set(places)) == len(places)
    for point in places:
        assert inside(point) and allowed("ground", point), point
        assert away[point.y, point.x] >= 45, point
    # The first ones stand in front of the base, each at its own place.
    first = places[:8]
    assert all(inset(a) >= 48 for a in first)
    assert all(math.dist((a.x, a.y), (600, 350)) < 330 for a in first)
    assert all(
        math.dist((a.x, a.y), (b.x, b.y)) >= 12 for i, a in enumerate(first) for b in first[:i]
    )


def test_two_long_walls_and_a_single_building():
    """The base of 24.12.: its hull reached the edge, and one point lay on the X-Bow."""
    frame = fight("second_e.jpg")
    away = clearance(frame)
    assert away[251, 160] == 0  # the X-Bow, far away from the base
    assert away[400, 175] < 10 and away[500, 420] >= 60
    # The dent between the walls and the lower side of the base is used.
    assert any(math.dist((p.x, p.y), (420, 500)) < 30 for p in second_places(frame)[0][:8])


def test_without_a_base_the_fixed_places_come_first():
    floor = np.full((750, 1200, 3), 90, np.uint8)
    places, _ = second_places(floor)
    assert len(places) >= 16 and all(inside(point) for point in places)
    assert math.dist((places[0].x, places[0].y), (295, 460)) < 5


def test_no_free_place_is_no_error():
    noise = np.random.default_rng(1).integers(0, 255, (750, 1200, 3), np.uint8)
    assert second_places(noise) == ([], [])


def test_the_next_place_is_away_from_the_refused_ones():
    a, near, far = Point(400, 500), Point(420, 510), Point(500, 550)
    assert next_place([a, near, far], []) == a
    assert next_place([a, near, far], [a]) == far
    assert next_place([a, near], [a]) == near
    assert next_place([a], [a]) is None


def test_a_base_without_room_at_the_lower_left_is_attacked_from_the_right():
    """Battle 1003 of 27.12.2026: no place at all, seven troops stayed in the hand."""
    frame = fight("second_left.jpg")
    away, (places, spare) = clearance(frame), second_places(frame)
    assert len(places) >= 8 and spare == []
    for point in places:
        assert point.x > 600 and inside(point) and allowed("ground", point), point
        assert away[point.y, point.x] >= 40, point


def test_a_base_that_fills_the_lower_half_is_attacked_from_above():
    """Battle 1031 of 27.12.2026: no place on either lower side."""
    frame = fight("second_low.jpg")
    away, (places, spare) = clearance(frame), second_places(frame)
    assert len(places) >= 8 and spare == []
    for point in places:
        assert allowed("ground", point) and away[point.y, point.x] >= 45, point
        assert point.y < 350, point
    first = places[0]
    assert all(math.dist((p.x, p.y), (first.x, first.y)) < 200 for p in places[:8])


def test_a_few_doubtful_places_do_not_hide_those_above(monkeypatch):
    """Battle 1031 while the picture still moved: one place, in the trees."""
    frame, doubtful = fight("second_low.jpg"), Point(493, 608)
    sides = iter([[doubtful], []])
    monkeypatch.setattr(night_second, "_side", lambda *_: next(sides))
    places, spare = second_places(frame)
    assert places == [doubtful] and len(spare) >= 8
    assert all(point.y < 350 for point in spare)


def test_far_walls_and_stones_everywhere_leave_a_place_between_them():
    """Battle 1282 of 27.12.2026: the walls lie far away from the buildings with stones all
    around, nothing was found, and four troops stayed in the hand."""
    frame = fight("second_scattered.jpg")
    away = clearance(frame)
    assert night_second._around(away, structures(frame)) == []  # nor from above
    places, spare = second_places(frame)
    assert len(places) >= 8 and spare == [] and len(set(places)) == len(places)
    for point in places:
        assert allowed("ground", point) and away[point.y, point.x] >= 8, point
        assert inside(point), point
    # The first ones on the open floor left of the buildings, not beside the two archers.
    assert all(math.dist((p.x, p.y), (495, 315)) < 40 for p in places[:4])
    guards = night_second._guards(frame)
    assert len(guards) == 2
    assert all(math.dist((p.x, p.y), (g.x, g.y)) >= 90 for p in places[:4] for g in guards)


def test_places_between_are_only_looked_for_when_nothing_else_is_found(monkeypatch):
    monkeypatch.setattr(night_second, "_between", lambda _: pytest.fail("not needed"))
    for name in (*NAMES, "second_left", "second_low"):
        assert second_places(fight(f"{name}.jpg"))[0]


def test_places_between_on_a_wide_screen(window_config):
    """No second stage of a 16:9 screen is on file: the first one has the same map."""
    frame = WideGame(window_config, wide_picture("night_scout1")).device.screenshot()
    with scaled.reading_wide():
        places = night_second._between(frame)
        assert len(places) >= 8 and all(allowed("ground", p) for p in places)
    line = red_line(frame)
    # In front of the red line, or in a dent of it (the outline is its hull).
    assert line is not None and all(line.distance(p) > -20 for p in places[:8])
