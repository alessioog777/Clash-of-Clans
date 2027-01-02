"""A hero with a pet: its badge covers the upper left of his card. Live 2.1.2027 the King with
a pet was "unknown", and the strongest hero of the attack stayed in the bar."""

import frames
import numpy as np
import pytest

from cocbot.geometry import Point
from cocbot.troop_cards import unit_of

# The part of a card under the badge of a pet, relative to the card (frame included).
BADGE = (slice(4, 38), slice(3, 32))


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


@pytest.mark.parametrize(
    ("unit", "x"),
    [
        ("minion_prince", 396),
        ("barbarian_king", 481),
        ("grand_warden", 565),
        ("royal_champion", 648),
    ],
)
def test_every_hero_is_known_beside_his_pet(layout, unit, x):
    """The bar of that attack (from a JPG, so only the pictures are compared, not the rims)."""
    frame = np.full((750, 1200, 3), 60, np.uint8)
    frame[620:750] = frames.data("troop_bar/live/king_with_pet.png")
    found = unit_of(frame, Point(x, frames.CARD_TOP), layout)
    assert found is not None and found[0].unit == unit


def test_no_picture_of_a_hero_reaches_under_the_badge_of_a_pet(layout):
    heroes = [icon for icon in layout.icons if icon.kind.value == "hero"]
    assert len(heroes) == 6
    for icon in heroes:
        assert icon.offset.x >= BADGE[1].stop or icon.offset.y >= BADGE[0].stop, icon.unit
