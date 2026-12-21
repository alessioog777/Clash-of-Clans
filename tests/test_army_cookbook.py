"""The army editor screen and the cookbook reader, on crops of the English game."""

import army_rig as rig
import frames
import numpy as np
import pytest

from cocbot.army_cookbook import (
    UNKNOWN,
    list_moved,
    load_cookbook_vision,
    read_cards,
    read_tab,
    read_title,
    same_cards,
)
from cocbot.army_layout import LIST_VIEW, inside
from cocbot.army_tap import find_card, tappable
from cocbot.geometry import Point, Region
from cocbot.state import Screen
from cocbot.vision import TEMPLATES_DIR

FIRE = "th12_fire_in_the_sky_3"
# What the game showed (recipe, centre of its "Use") on each page of the list.
EXPECTED = {
    "top": [("fresh_army", 229), (FIRE, 433), ("th12_over_and_under_2", 638)],
    "cook1": [("th12_over_and_under_2", 373), ("th12_lavaloon_2", 578)],
    "end": [("th12_lavaloon_2", 309), ("th12_go_witch_4", 513)],
    "saved": [(UNKNOWN, 229), (UNKNOWN, 433), (UNKNOWN, 638)],
}
# Where the title template of "Fire in the Sky 3" lies on the top page.
FIRE_AT = Point(121, 384)


@pytest.fixture(scope="module")
def vision():
    return load_cookbook_vision(TEMPLATES_DIR)


@pytest.mark.parametrize("tab", ["my_army", "cookbook", "saved"])
def test_every_tab_of_the_editor_is_the_army_editor(tab):
    frame = rig.editor_frame(tab, "top" if tab == "cookbook" else None)
    assert rig.classifier().classify(frame).screen is Screen.ARMY_EDITOR
    assert read_tab(frame) == tab


def test_the_army_window_over_the_village_stays_the_army_window():
    # The same window opened by "Find a Match": no dimmed "Edit Army" below it.
    frame = frames.army_window_frame(1).copy()
    frames.put(frame, frames.data("army/header_my_army_a02.png"), rig.HEADER_AT)
    assert rig.classifier().classify(frame).screen is Screen.ARMY_WINDOW


def test_the_attack_menu_and_the_village_are_unchanged():
    classifier = rig.classifier()
    assert classifier.classify(rig.plain_frame("attack_menu")).screen is Screen.ATTACK_MENU
    assert classifier.classify(rig.plain_frame("village")).screen is Screen.VILLAGE
    assert read_tab(rig.plain_frame("attack_menu")) is None


def test_the_header_alone_is_no_editor():
    frame = frames.texture(9)
    frames.put(frame, frames.data("army/header_cookbook_a03.png"), rig.HEADER_AT)
    assert rig.classifier().classify(frame).screen is Screen.UNKNOWN


@pytest.mark.parametrize("page", sorted(EXPECTED))
def test_the_cards_of_every_page(vision, page):
    tab = "saved" if page == "saved" else "cookbook"
    cards = read_cards(rig.editor_frame(tab, page), vision)
    assert [(card.recipe, card.use_point.y) for card in cards] == EXPECTED[page]
    for card in cards:
        assert card.use_point.x == 1056
        assert inside(card.use, card.card) and inside(card.use, LIST_VIEW)
        assert card.use == rig.use_rect(card.use.y)


def test_only_cards_above_the_battle_band_are_tappable(vision):
    cards = read_cards(rig.editor_frame("cookbook", "top"), vision)
    assert [tappable(card) for card in cards] == [True, True, False]
    assert find_card(cards, FIRE).use_point == Point(1056, 433)
    assert find_card(cards, "th12_over_and_under_2") is None


def test_a_card_whose_title_is_cut_off_is_not_read(vision):
    # The button of the card above the list is half hidden: no card at all.
    cards = read_cards(rig.editor_frame("cookbook", "cook1"), vision)
    assert all(card.use.y >= LIST_VIEW.y for card in cards)


def test_two_looks_of_one_page_agree_and_a_moved_list_does_not(vision):
    top = rig.editor_frame("cookbook", "top")
    shifted = np.roll(top, -5, axis=0)
    assert same_cards(read_cards(top, vision), read_cards(top.copy(), vision))
    assert not list_moved(top, top.copy())
    assert list_moved(top, shifted)
    assert not same_cards(read_cards(top, vision), read_cards(shifted, vision), slack=2)


def _title(frame, vision):
    return read_title(frame, vision, Region(FIRE_AT.x - 9, FIRE_AT.y - 9, 460, 36))


def test_the_title_is_read(vision):
    assert _title(rig.editor_frame("cookbook", "top"), vision) == FIRE


def test_another_number_is_another_recipe(vision):
    # "TH12 - Fire in the Sky 2": the last glyph of LavaLoon 2 over the 3.
    frame = rig.editor_frame("cookbook", "top").copy()
    two = frames.template("army/title_th12_lavaloon_2.png")[:, -16:]
    frames.put(frame, two, Point(FIRE_AT.x + 200 - 16, FIRE_AT.y))
    assert _title(frame, vision) == UNKNOWN


def test_a_longer_title_is_another_recipe(vision):
    # "TH12 - Fire in the Sky 34": a glyph right after the end of the title.
    frame = rig.editor_frame("cookbook", "top").copy()
    four = frames.template("army/title_th12_go_witch_4.png")[:, -16:-3]
    frames.put(frame, four, Point(FIRE_AT.x + 200, FIRE_AT.y))
    assert _title(frame, vision) == UNKNOWN


def test_every_known_recipe_has_a_title_template(vision):
    assert set(vision.recipes) == {
        "fresh_army",
        FIRE,
        "th12_over_and_under_2",
        "th12_lavaloon_2",
        "th12_go_witch_4",
    }
