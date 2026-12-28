"""The card of an event beside the army: 30 cardboard P.E.K.K.As (28.12.2026)."""

import cv2
import frames
import numpy as np
import pytest

from cocbot.geometry import Point, Region
from cocbot.troop_bar import CardState, SlotKind, confirm_bar, read_troop_bar

UNITS = [
    ("balloon", 2),
    ("electro_dragon", 11),
    ("cardboard_pekka", 30),
    ("battle_blimp", None),
    ("minion_prince", None),
    ("dragon_duke", None),
    ("grand_warden", None),
    ("royal_champion", None),
    ("rage_spell", 5),
    ("freeze_spell", 1),
]
CARD = Region(291, 641, 77, 103)


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


@pytest.fixture
def frame():
    image = frames.enemy_frame()
    image[640:750] = frames.data("troop_bar/event/bar_cardboard.png")
    return image


def test_the_bar_is_complete_with_the_card_of_the_event(frame, layout):
    bar = confirm_bar(read_troop_bar(frame, layout), read_troop_bar(frame, layout))
    assert bar is not None and bar.complete
    assert [(slot.unit, slot.count) for slot in bar.slots] == UNITS
    assert {slot.state for slot in bar.slots} == {CardState.READY}
    event = bar.slot("cardboard_pekka")
    assert event is not None and event.kind is SlotKind.TROOP and event.rect == CARD


@pytest.mark.parametrize("light", range(0, 60, 6))
def test_the_light_that_runs_over_it_changes_nothing(frame, layout, light):
    """Its rim is as bright as that of a usual card in one place and too dark in another."""
    rows = slice(CARD.y + 98, CARD.y + 101)
    part = frame[rows, CARD.x + 6 + light : CARD.x + 12 + light]
    part[:] = np.clip(part * 0.6, 0, 255).astype(np.uint8)
    bar = read_troop_bar(frame, layout)
    assert bar is not None and bar.complete
    assert [(slot.unit, slot.count) for slot in bar.slots] == UNITS


def test_the_selected_card_is_read_by_its_picture(frame, layout):
    """Composed: larger, higher and with a white line around it, as every selected card."""
    card = CARD.crop(frame).copy()
    large = cv2.resize(card, (82, 110), interpolation=cv2.INTER_CUBIC)
    # The corners are round: the line on top is shorter than the card is wide.
    large[:2, 5:-5] = large[-2:, 5:-5] = 255
    large[5:-5, :2] = large[5:-5, -2:] = 255
    frames.put(frame, large, Point(CARD.x - 2, CARD.y - 5))
    bar = read_troop_bar(frame, layout)
    assert bar is not None and bar.clean and len(bar.slots) == len(UNITS)
    event = bar.slot("cardboard_pekka")
    assert event is not None and event.state is CardState.SELECTED and event.count == 30


def test_no_other_bar_has_such_a_card(layout):
    bar = read_troop_bar(frames.bar_frame(), layout)
    assert bar is not None and bar.slot("cardboard_pekka") is None
