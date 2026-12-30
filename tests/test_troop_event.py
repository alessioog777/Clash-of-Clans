"""The card of an event beside the army: 30 cardboard P.E.K.K.As (28.12.2026)."""

from dataclasses import replace

import cv2
import frames
import numpy as np
import pytest

from cocbot import scaled
from cocbot.attack_event import own_troops, with_event_steps, without_locked_event
from cocbot.attack_plan import Action, Step
from cocbot.attack_tap import untouched
from cocbot.geometry import Point, Region
from cocbot.troop_bar import CardState, Slot, SlotKind, TroopBar, confirm_bar, read_troop_bar

UNITS = [
    ("balloon", 2),
    ("electro_dragon", 11),
    ("cardboard_pekka", 30),
    ("stone_slammer", None),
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


def select(frame):
    """Composed: larger, higher and with a white line around it, as every selected card."""
    card = CARD.crop(frame).copy()
    large = cv2.resize(card, (82, 110), interpolation=cv2.INTER_CUBIC)
    # The corners are round: the line on top is shorter than the card is wide.
    large[:2, 5:-5] = large[-2:, 5:-5] = 255
    large[5:-5, :2] = large[5:-5, -2:] = 255
    frames.put(frame, large, Point(CARD.x - 2, CARD.y - 5))


def test_the_selected_card_is_read_by_its_picture(frame, layout):
    select(frame)
    bar = read_troop_bar(frame, layout)
    assert bar is not None and bar.clean and len(bar.slots) == len(UNITS)
    event = bar.slot("cardboard_pekka")
    assert event is not None and event.state is CardState.SELECTED and event.count == 30


@pytest.mark.parametrize("height", [907, 864, 768, 720, 645])
def test_the_selected_card_is_counted_on_a_wide_screen(frame, layout, height):
    select(frame)
    small = cv2.resize(frame, (round(height * 1.6), height), interpolation=cv2.INTER_AREA)
    image = cv2.resize(small, (1200, 750), interpolation=cv2.INTER_CUBIC)
    with scaled.reading_scaled(), scaled.reading_wide():
        bar = read_troop_bar(image, layout)
    event = None if bar is None else bar.slot("cardboard_pekka")
    assert event is not None and event.state is CardState.SELECTED and event.count == 30


def test_no_other_bar_has_such_a_card(layout):
    bar = read_troop_bar(frames.bar_frame(), layout)
    assert bar is not None and bar.slot("cardboard_pekka") is None


@pytest.mark.parametrize("height", [907, 864, 768, 720, 645])
def test_the_bar_can_be_used_on_a_wide_screen(frame, layout, height):
    """The picture as a window of another size shows it."""
    small = cv2.resize(frame, (round(height * 1.6), height), interpolation=cv2.INTER_AREA)
    image = cv2.resize(small, (1200, 750), interpolation=cv2.INTER_CUBIC)
    with scaled.reading_scaled(), scaled.reading_wide():
        bar = read_troop_bar(image, layout)
    assert bar is not None and bar.countable
    event = bar.slot("cardboard_pekka")
    assert event is not None and event.count == 30


def test_a_count_no_one_can_read_does_not_stop_a_wide_attack(frame, layout):
    frame[CARD.y + 2 : CARD.y + 22, CARD.x + 26 : CARD.x + 75] = 209
    with scaled.reading_scaled(), scaled.reading_wide():
        bar = read_troop_bar(frame, layout)
    assert bar is not None and bar.countable and bar.slot("cardboard_pekka") is None


def bar_of(*cards):
    ready = CardState.READY
    return TroopBar(tuple(Slot(n, CARD, *card, ready) for n, card in enumerate(cards, 1)))


EVENT = (SlotKind.TROOP, "cardboard_pekka", 30)


def test_event_troops_are_no_army():
    assert own_troops(bar_of((SlotKind.TROOP, "pekka", 3), EVENT)) == 3


def test_locked_event_troops_get_no_step():
    army = Step("pekka", Action.DEPLOY, (1, 2))
    bar = bar_of((SlotKind.TROOP, "pekka", 3), EVENT)
    pekka, event = bar.slots
    grey = replace(bar, slots=(pekka, replace(event, state=CardState.EMPTY, count=None)))
    assert without_locked_event(bar) == bar
    assert without_locked_event(grey).slots == (pekka,)
    assert with_event_steps((army,), grey) == (army,)


def test_a_locked_event_card_says_nothing_about_the_army():
    bar = bar_of((SlotKind.TROOP, "pekka", 3), EVENT)
    pekka, event = bar.slots
    grey = replace(bar, slots=(pekka, replace(event, state=CardState.EMPTY, count=None)))
    alone = replace(bar, slots=(pekka,))
    fewer = replace(grey, slots=(replace(pekka, count=2), grey.slots[1]))
    assert untouched(grey, grey) and untouched(alone, grey) and untouched(grey, alone)
    assert not untouched(fewer, grey)
    # Event troops that could be played and are gone now were put down.
    assert not untouched(grey, bar) and not untouched(alone, bar)


def test_event_troops_go_out_after_everything_else():
    army = Step("pekka", Action.DEPLOY, (1, 2))
    rage = Step("rage_spell", Action.SPELL, (1,), at_s=4.0)
    late = Step("rage_spell", Action.SPELL, (2,), at_s=22.0)
    steps = with_event_steps((army, rage, late), bar_of(EVENT))
    assert [step.unit for step in steps] == ["pekka", "rage_spell", "rage_spell", "cardboard_pekka"]
    assert steps[3].at_s == 22.0 and len(steps[3].points) == 30
    assert set(steps[3].points) == {1, 6, 7}
    assert with_event_steps((army, rage), bar_of()) == (army, rage)
