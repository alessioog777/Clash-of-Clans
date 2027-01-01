"""The first start of a season during the event "Clash of Cards" (live 1.1.2027): the button
"Battle" shows a pack of cards, and the bank of the season, the trader and a pack wait for a
tap. Names, numbers and the village are covered in the three pictures."""

import frames
import menu_rig
import pytest

from cocbot.builder_count import read_builder_strip
from cocbot.geometry import Point
from cocbot.handlers import CHEST_POINTS
from cocbot.images import read_image
from cocbot.research_vision import active_tab, panel_open
from cocbot.state import Screen
from cocbot.stray_window import village_behind, window_x
from cocbot.upgrade_menu_screens import builder_face, read_builders
from cocbot.upgrade_menu_vision import read_page

WORD_AT = Point(38, 711)


@pytest.fixture(scope="module")
def classifier():
    return frames.shipped_classifier()


def window(name: str):
    return read_image(frames.DATA_DIR / "window" / f"{name}.webp")


def without_icon(frame):
    """An event nobody has seen yet: another picture over the word."""
    frame[634:706, 30:118] = (40, 120, 90)
    return frame


@pytest.mark.parametrize("hide", [False, True])
def test_the_village_is_known_by_the_cards_or_by_the_word_alone(classifier, hide):
    village = frames.village_frame()
    without_icon(village)
    assert classifier.classify(village).screen is Screen.UNKNOWN
    if hide:
        frames.put(village, frames.template("village/battle_word_en.png"), WORD_AT)
    else:
        frames.put(village, frames.template("village/attack_cards.png"), Point(32, 634))
    assert classifier.classify(village).screen is Screen.VILLAGE


@pytest.mark.parametrize(
    "name, at",
    [("popup/attack_cards_dim.png", Point(32, 634)), ("popup/battle_word_dim_en.png", WORD_AT)],
)
def test_a_window_over_that_village_is_a_popup_and_no_village(classifier, name, at):
    popup = without_icon(frames.popup_frame())
    frames.put(popup, frames.template(name), at)
    seen = classifier.classify(popup)
    assert seen.screen is Screen.POPUP and seen.tap == frames.popup_tap_point()
    assert village_behind(popup)
    dimmed = without_icon(frames.village_frame(dim=0.5))
    frames.put(dimmed, frames.template(name), at)
    assert classifier.classify(dimmed).screen is Screen.UNKNOWN


def test_the_offer_of_the_season_is_closed_by_its_x_and_never_by_its_price(classifier):
    season = window("season")
    assert classifier.classify(season).screen is Screen.UNKNOWN
    assert window_x(season) == ("season", Point(1097, 86))


def test_the_bank_of_the_season_and_the_trader_are_known(classifier):
    assert classifier.classify(window("bank")).screen is Screen.SEASON_BANK
    assert classifier.classify(window("event_talk")).screen is Screen.EVENT_TALK


@pytest.mark.parametrize(
    "name, at, screen",
    [
        ("card_continue_en", Point(564, 608), Screen.CHEST_REWARD),
        ("bank_continue_en", Point(560, 616), Screen.CHEST_REWARD),
    ],
)
def test_both_rewards_are_known(classifier, name, at, screen):
    frame = frames.texture(3)
    frames.put(frame, frames.template(f"battle/{name}.png"), at)
    assert classifier.classify(frame).screen is screen


def test_a_half_torn_pack_is_known(classifier):
    """Live 1.1. after a battle: without "Tap!" the bot stood before it for a minute."""
    assert classifier.classify(window("torn_pack")).screen is Screen.CARD_PACK


def test_each_point_lies_on_what_it_opens():
    """The pack 505..735 x 190..550, the pig 515..710 x 305..475, "Continue" of the bank
    539..662 x 605..654 and of the card 536..710 x 597..654, "Open Pack!" 328..492 x 491..550."""
    assert CHEST_POINTS[Screen.CARD_PACK] == Point(590, 400)
    assert CHEST_POINTS[Screen.SEASON_BANK] == Point(590, 400)
    assert CHEST_POINTS[Screen.CHEST_REWARD] == Point(600, 628)
    assert CHEST_POINTS[Screen.EVENT_TALK] == Point(410, 520)


# -- the goblin an event lends -----------------------------------------------------------------


def goblin_frame(name: str, x: int, y: int):
    frame = frames.texture(5)
    frames.put(frame, read_image(frames.DATA_DIR / "menu" / f"{name}.png"), Point(x, y))
    return frame


def test_the_goblin_is_no_free_builder():
    """ "1/7" with his face while all six own builders were at work."""
    village, menu = goblin_frame("goblin_hud", 1070, 560), goblin_frame("goblin_tab", 806, 664)
    assert read_builders(village, Screen.VILLAGE) == (0, 6)
    assert read_builders(menu, Screen.BUILDER_MENU) == (0, 6)
    assert read_builder_strip(village) == (0, 6)


def test_the_menu_opens_by_his_face_too():
    assert builder_face(goblin_frame("goblin_hud", 1070, 560)) is not None


def test_seven_builders_without_his_face_stay_unread():
    village = goblin_frame("goblin_hud", 1070, 560)
    village[565:597, 1079:1121] = 90
    assert read_builders(village, Screen.VILLAGE) is None and builder_face(village) is None


def test_the_menu_with_him_on_its_tab_is_known_and_read(classifier):
    """Opened by his face, it must be recognised, or nothing would close it again."""
    menu = menu_rig.panel("goblin_menu")
    assert classifier.classify(menu).screen is Screen.BUILDER_MENU
    page = read_page(menu)
    assert page.builders == (0, 6) and sum(row.in_progress for row in page.rows) == 6
    assert panel_open(menu) and active_tab(menu) == 0
