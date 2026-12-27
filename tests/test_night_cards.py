import numpy as np
import pytest
from night_battle_game import draw_card, fight

from cocbot.geometry import Point
from cocbot.night_cards import (
    CARD_POINTS,
    HERO,
    CardState,
    all_placed,
    card_count,
    chosen,
    in_hand,
    read_cards,
)
from cocbot.night_tap import KINDS, allowed

R, P, U, D, E = (
    CardState.READY,
    CardState.PLACED,
    CardState.USED,
    CardState.DEAD,
    CardState.EMPTY,
)


def bar(name: str, map_name: str = "second_a.jpg"):
    frame = fight(map_name).copy()
    frame[606:750, 110:830] = fight(f"bar_{name}.png")
    return frame


@pytest.mark.parametrize(
    ("name", "states"),
    [
        ("hand", [R, R, R, R, R, R, E, E]),
        ("placed", [P, P, P, P, P, P, E, E]),
        # The hero's ability is loading: a white veil.
        ("used", [U, U, U, U, U, U, E, E]),
        # Live 24.12.: the veil is gone, the hero's ability waits again.
        ("ready_again", [P, U, U, D, U, U, E, E]),
        # Card 4 is chosen (white frame, a little higher) and not placed yet.
        ("selected", [P, P, P, P, R, R, E, E]),
        ("left", [R, R, R, D, R, R, R, E]),
        ("six", [R, U, U, D, U, U, P, E]),
        ("six_used", [R, U, D, D, U, U, U, E]),
        # Battle 6 after 99 s: everybody fell, the hero was chosen but never placed.
        ("dead", [R, D, D, D, D, D, D, E]),
    ],
)
def test_the_cards_of_the_recorded_battles(name, states):
    cards = read_cards(bar(name))
    # The eighth card is only there with six army camps.
    assert list(cards.values()) == [*states, E]
    assert all_placed(cards) == (R not in states)


def test_unsure_is_never_all_placed():
    frame = bar("placed")
    frame[660:695, 300:380] = (20, 120, 240)
    cards = read_cards(frame)
    assert cards[2] is CardState.UNKNOWN and not all_placed(cards)
    assert not all_placed(read_cards(fight("scout_a.jpg")))  # no cards at all


@pytest.mark.parametrize("slot", range(7))
def test_one_card_in_the_hand_is_enough(slot):
    frame = bar("used")
    draw_card(frame, 6, "field")
    assert all_placed(read_cards(frame))
    draw_card(frame, slot, "hand")
    cards = read_cards(frame)
    assert in_hand(cards) == [slot] and not all_placed(cards)


def test_card_points():
    assert [p.x for p in CARD_POINTS] == [158, 257, 345, 433, 521, 609, 697, 785, 866]
    assert HERO == 0


def test_the_eighth_squad_of_the_second_stage_is_in_the_hand():
    """Six army camps and two reinforcements; the fifth squad fell in the first stage."""
    cards = read_cards(fight("second_eight.png"))
    assert in_hand(cards) == [1, 2, 3, 4, 6, 7, 8] and cards[5] is CardState.DEAD
    assert not all_placed(cards)


def test_the_card_that_is_chosen():
    frame = fight("scout_b.jpg").copy()
    strip = fight("cards_counted.png")
    # The same witch, then chosen; four archers, then chosen.
    for slot, (place, wanted) in enumerate([(8, False), (9, True), (0, False), (1, True)], 1):
        x = CARD_POINTS[slot].x - 44
        frame[606:, x : x + 84] = strip[:, 84 * place : 84 * (place + 1)]
        assert chosen(frame, slot) is wanted, slot
        assert read_cards(frame)[slot] is R
    hero = fight("hero_chosen.png")
    for part, wanted in ((hero[:, :92], False), (hero[:, 92:], True)):
        frame[606:, 110:202] = part
        assert chosen(frame, HERO) is wanted


def test_the_count_of_a_squad():
    frame = fight("scout_b.jpg").copy()
    strip = fight("cards_counted.png")
    x = CARD_POINTS[2].x - 44
    seen = []
    for place in range(10):
        frame[606:, x : x + 84] = strip[:, 84 * place : 84 * (place + 1)]
        seen.append(card_count(frame, 2))
    # The seventh is grey (nobody is left), the last two are witches: no count.
    assert seen == [4, 4, 3, 2, 1, 0, None, 1, None, None]


@pytest.mark.parametrize("place", [0, 1])
def test_no_tap_on_a_card_reaches_its_green_button(place):
    """Its picture on a card and on a chosen one; it answers above that too."""
    card = fight("cards_counted.png")[:, 84 * place : 84 * (place + 1)].astype(int)
    green = (card[:, :, 1] >= 180) & (card[:, :, 1] >= card[:, :, 0] + 70)
    top = 606 + int(np.nonzero(green.sum(axis=1) >= 20)[0][0])
    assert 700 <= top <= 710
    band = KINDS["card"].band
    assert band.y + band.h <= top - 20
    assert all(allowed("card", point) for point in CARD_POINTS)
    assert not allowed("card", Point(CARD_POINTS[1].x, 690))
