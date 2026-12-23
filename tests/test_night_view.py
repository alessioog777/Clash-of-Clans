from dataclasses import replace

import numpy as np
import pytest
from frames import data

from cocbot.geometry import Point
from cocbot.night_view import (
    NightView,
    cart_place,
    find_boat,
    find_cart,
    night_view,
    on_counters,
    outpost_shown,
)


def night(name):
    return data(f"night/{name}")


@pytest.mark.parametrize(
    ("name", "scale", "dx", "dy", "sure"),
    [
        ("village.jpg", 1.0, 0, 0, True),
        # There the gate stands under the blanked name: the pier alone.
        ("village_shifted.jpg", 1.0, -98, -39, False),
        ("village_zoomed.jpg", 1.025, 111, 100, True),
    ],
)
def test_the_reference_view_is_found_moved_and_zoomed(name, scale, dx, dy, sure):
    view = night_view(night(name))
    assert view.ok and (view.sure, view.scale) == (sure, scale)
    assert abs(view.dx - dx) <= 3 and abs(view.dy - dy) <= 3


@pytest.mark.parametrize("name", ["clock_moved.jpg", "outpost.jpg", "outpost_zoomed.jpg"])
def test_without_a_landmark_there_is_no_view_and_no_boat(name):
    frame = night(name)
    assert not night_view(frame).ok
    assert find_boat(frame) is None and find_cart(frame) is None


@pytest.mark.parametrize(
    ("name", "x", "y"),
    [
        # Between the two counters over the boat (live tap: (995, 90)).
        ("village.jpg", (970, 1030), (93, 100)),
        ("village_shifted.jpg", (870, 930), (45, 85)),
        ("village_zoomed.jpg", (1100, 1165), (185, 230)),
    ],
)
def test_the_boat_is_tapped_on_its_hull_and_off_the_counters(name, x, y):
    point = find_boat(night(name))
    assert point is not None and not on_counters(point)
    assert x[0] <= point.x <= x[1] and y[0] <= point.y <= y[1]


def test_a_boat_that_cannot_be_seen_needs_both_landmarks():
    frame = night("village.jpg").copy()
    frame[165:245, 350:420] = 60  # no gate
    view = night_view(frame)
    assert view.ok and not view.sure
    assert find_boat(frame) is None
    frame = night("village_shifted.jpg")
    assert not night_view(frame).sure
    assert find_boat(frame) is not None  # there the hull itself is seen


@pytest.mark.parametrize("name", ["village.jpg", "village_shifted.jpg", "village_zoomed.jpg"])
def test_the_elixir_cart(name):
    frame = night(name)
    point = find_cart(frame)
    assert point is not None and point == cart_place(night_view(frame))
    gone = frame.copy()
    gone[point.y - 25 : point.y + 25, point.x - 25 : point.x + 25] = 60
    # Not seen: only two landmarks that agree place it.
    assert find_cart(gone) == (point if night_view(gone).sure else None)
    assert find_cart(gone, replace(night_view(gone), sure=False)) is None


def test_a_full_elixir_cart_has_a_bubble_and_is_found_too():
    # Live 24.12.: one trip looked for it, dragging the map to and fro.
    frame = night("cart_full.jpg")
    point = find_cart(frame)
    assert point is not None and abs(point.x - 930) <= 4 and abs(point.y - 240) <= 4


def test_the_outpost_is_told_from_the_village():
    assert outpost_shown(night("outpost.jpg")) and outpost_shown(night("outpost_zoomed.jpg"))
    for name in ("village.jpg", "village_zoomed.jpg", "clock_moved.jpg", "menu_1.png"):
        assert not outpost_shown(night(name)), name


def test_a_dimmed_village_gives_no_view():
    dim = (night("village.jpg") * 0.55).astype(np.uint8)
    assert not night_view(dim).ok
    assert NightView(True, 2.0, 1, 2).map(Point(10, 20)) == Point(21, 42)
