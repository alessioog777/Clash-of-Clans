"""What the ranked card and the ranked army window say, on crops of the real game."""

import cv2
import frames
import numpy as np
import pytest
from frames import data, put

from cocbot import scaled
from cocbot.geometry import Point
from cocbot.ranked_look import (
    CardState,
    RankedArmy,
    RankedCard,
    confirm_shown,
    ranked_army,
    ranked_card,
    ranked_window,
    stars_question,
)
from cocbot.state import Screen

CARD_AT = Point(364, 440)
TITLE_AT, CAMPS_AT, SPELLS_AT = Point(74, 168), Point(525, 200), Point(525, 350)
HEROES_AT = Point(74, 196)


def menu(card: str = "card_open", seed: int = 0):
    frame = frames.attack_menu_frame(seed).copy()
    put(frame, data(f"ranked/{card}.png"), CARD_AT)
    return frame


def window(*, spells: str = "army_spells", heroes: str | None = None, title: bool = True):
    frame = frames.army_window_frame(1).copy()
    if title:
        put(frame, data("ranked/army_title.png"), TITLE_AT)
    if heroes is not None:
        put(frame, data(f"ranked/{heroes}.png"), HEROES_AT)
    put(frame, data("ranked/army_camps.png"), CAMPS_AT)
    put(frame, data(f"ranked/{spells}.png"), SPELLS_AT)
    return frame


def count(first: str, moved: int = 0):
    """Another number in the place of "0/12", put together from its own picture; the whole line
    ``moved`` to the left, as a line in the middle of the button moves when it grows."""
    frame = menu()
    rows = slice(528, 562)
    line = frame[rows].copy()
    pieces = {"0": line[:, 456:476], "1": line[:, 488:497], "12": line[:, 489:513]}
    parts = [line[:, 420:456], pieces[first], line[:, 476:488], pieces["12"]]
    frame[rows, 410:560] = line[:, 520:521]
    new = np.hstack(parts)
    frame[rows, 420 - moved : 420 - moved + new.shape[1]] = new
    return frame


def test_the_question_before_the_battle():
    frame = window()
    assert not confirm_shown(frame)
    frame = (frame * 0.4).astype(frame.dtype)  # the game darkens the window behind the question
    put(frame, data("ranked/confirm.png"), Point(330, 196))
    assert confirm_shown(frame)
    # The buttons of the question belong to no screen the classifier knows.
    assert frames.shipped_classifier().classify(frame).screen is Screen.UNKNOWN
    grey = frame.copy()
    grey[436:520, 613:803] = grey[436:520, 613:803].mean(axis=2, keepdims=True).astype(np.uint8)
    assert not confirm_shown(grey)
    dim = (frame * 0.5).astype(np.uint8)
    assert not confirm_shown(dim)
    assert not stars_question(frame)


def test_the_question_of_a_war_about_the_stars():
    frame = (window() * 0.4).astype(np.uint8)
    put(frame, data("ranked/stars_question.png"), Point(331, 206))
    assert stars_question(frame) and confirm_shown(frame)
    assert frames.shipped_classifier().classify(frame).screen is Screen.UNKNOWN
    # "Anyone there?" over it, as the game showed it: nothing is to be tapped then.
    covered = frame.copy()
    covered[290:460, 346:854] = (32, 26, 23)
    assert not confirm_shown(covered)
    assert not confirm_shown((frame * 0.5).astype(np.uint8))


def test_the_card_with_attacks_left():
    card = ranked_card(menu())
    assert card == RankedCard(CardState.OPEN, 0, 12) and card.left == 12


def test_the_card_that_asks_to_sign_up():
    assert ranked_card(menu("card_sign_up")) == RankedCard(CardState.SIGN_UP)


def test_the_card_with_every_attack_used():
    for moved in (0, 3, 6, 9):
        assert ranked_card(count("12", moved)) == RankedCard(CardState.NONE_LEFT, 12, 12)


def test_the_card_after_the_first_attack():
    for moved in range(-6, 3):
        assert ranked_card(count("1", moved)) == RankedCard(CardState.OPEN, 1, 12)


def test_a_card_that_says_something_else_is_unknown():
    frame = menu()
    frame[492:560, 366:602] = (60, 160, 240)
    assert ranked_card(frame) == RankedCard(CardState.UNKNOWN)
    frame = menu()
    frame[528:560, 420:530] = (60, 160, 240)  # "Find a Match" without its number
    assert ranked_card(frame) == RankedCard(CardState.UNKNOWN)


def test_no_card_on_other_screens_or_under_a_dialog():
    dark = (menu().astype(np.float32) * 0.5).astype(np.uint8)
    for frame in (frames.attack_menu_frame(), frames.village_frame(1), window(), dark):
        assert ranked_card(frame) is None
    assert ranked_card(menu()[:700]) is None


def test_the_ranked_army_window():
    army = ranked_army(window())
    assert army == RankedArmy((4, 4), (340, 340), (11, 11))
    assert army.full and army.missing == ""


def test_an_army_that_is_not_full():
    army = ranked_army(window(spells="army_spells_10"))
    assert not army.full and army.missing == "spells 10/11"
    army = ranked_army(window(heroes="army_heroes_2"))
    assert not army.full and army.missing == "heroes 2/3"


def test_a_number_that_cannot_be_read_is_not_full():
    frame = window()
    frame[200:226, 540:660] = (60, 90, 130)
    army = ranked_army(frame)
    assert army.camps is None and not army.full and army.missing == ""


def test_the_army_window_of_the_farm_is_not_the_ranked_one():
    assert ranked_window(window())
    assert not ranked_window(window(title=False)) and ranked_army(window(title=False)) is None
    assert not ranked_window(menu())


@pytest.mark.parametrize("size", [1.6, 1.25, 0.9])
def test_pictures_of_another_window_size_say_the_same(size):
    def other(frame):
        way = cv2.INTER_AREA if size < 1 else cv2.INTER_CUBIC
        back = cv2.INTER_CUBIC if size < 1 else cv2.INTER_AREA
        there = cv2.resize(frame, None, fx=size, fy=size, interpolation=way)
        return cv2.resize(there, (1200, 750), interpolation=back)

    with scaled.reading_scaled():
        assert ranked_card(other(menu())) == RankedCard(CardState.OPEN, 0, 12)
        assert ranked_card(other(menu("card_sign_up"))).state is CardState.SIGN_UP
        assert ranked_army(other(window())).full
        assert not ranked_army(other(window(spells="army_spells_10"))).full
