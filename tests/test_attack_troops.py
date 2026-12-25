"""Where the own troops are: ice on enemy buildings is no troop, and a troop that the
ability of the Grand Warden protects is one.

The crops (tests/data/battle/troops, two looks about a second apart) come from battles of
25.12.2026; each is put on plain grass where it was taken."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from cocbot.attack_troops import spell_point
from cocbot.geometry import Frame, Point

CROPS = Path(__file__).parent / "data" / "battle" / "troops"
VILLAGE = (Point(600, 355), 435, 326)
# The top left corner of each crop.
ICE = {"ice": (640, 200)}  # The Minion Prince freezes a group of buildings.
GOLDEN = {"golden": (390, 70)}  # An Electro Dragon in the circle of the Grand Warden.
RAGING = {"raging": (300, 150)}  # Two Electro Dragons in a Rage.


def looks(*crops: dict[str, tuple[int, int]]) -> tuple[Frame, Frame]:
    """The picture now and the one before it."""
    pictures = []
    for look in ("after", "before"):
        frame = np.full((750, 1200, 3), (60, 110, 70), np.uint8)
        for name, (x, y) in (item for crop in crops for item in crop.items()):
            data = np.fromfile(CROPS / f"{name}_{look}.jpg", np.uint8)
            crop = cv2.imdecode(data, cv2.IMREAD_COLOR)
            assert crop is not None
            frame[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
        pictures.append(frame)
    return pictures[0], pictures[1]


def place(*crops: dict[str, tuple[int, int]]) -> Point:
    found = spell_point(*looks(*crops), VILLAGE, [])
    assert found is not None
    return found[0]


def test_buildings_that_turn_to_ice_are_no_troops():
    assert spell_point(*looks(ICE), VILLAGE, []) is None


def test_a_golden_dragon_is_seen():
    spot = place(GOLDEN)
    assert abs(spot.x - 445) <= 40 and abs(spot.y - 154) <= 40


@pytest.mark.parametrize("dragons", [GOLDEN, RAGING])
def test_a_spell_goes_to_the_dragons_not_to_the_ice(dragons):
    assert place(ICE, dragons) == place(dragons)


def test_a_picture_that_only_gets_brighter_shows_no_troops():
    """The flash of a spell, or gold over the buildings: every shape is still there."""
    frame, _ = looks(ICE, RAGING)
    brighter = cv2.convertScaleAbs(frame, alpha=0.6, beta=100)
    assert spell_point(brighter, frame, VILLAGE, []) is None
