"""What the first real run on a 16:9 screen (27.12.2026) could not read: the window that asks
the clan for troops, and an "x6" on the selected card, which left six dragons at home."""

import cv2
import pytest
from frames import shipped_troop_bar_layout
from wide_game import SMALL, TAKEN, WideGame, wide_picture

from cocbot import scaled
from cocbot.castle_look import request_window, text_empty
from cocbot.geometry import Size
from cocbot.troop_bar import read_troop_bar
from cocbot.troop_bar_layout import CardState
from cocbot.wide_view import WideEye

SIZES = pytest.mark.parametrize("size", [TAKEN, Size(1903, 1070), Size(1366, 768), SMALL], ids=str)
SHARP = pytest.mark.parametrize("how", [cv2.INTER_LINEAR, cv2.INTER_AREA], ids=["linear", "area"])


@SIZES
@SHARP
def test_the_request_window_is_read(size, how):
    with scaled.reading_wide():
        eye = WideEye()
        frame = eye.look(wide_picture("castle_request", size, how))[0]
        assert eye.view.layout.name == "window"
        assert request_window(frame)
        # The text of the last request still stands there: "Send" is not allowed yet.
        assert not text_empty(frame)


def test_the_request_window_is_not_seen_elsewhere(window_config):
    for name in ("army", "attack_menu", "builder_menu", "backpack", "night_army", "run_05"):
        frame = WideGame(window_config, wide_picture(name)).device.screenshot()
        with scaled.reading_wide():
            assert not request_window(frame), name


@pytest.mark.parametrize("size", [TAKEN, Size(1903, 1070), Size(1366, 768)], ids=str)
@SHARP
def test_the_six_on_the_selected_card_is_read(size, how):
    with scaled.reading_wide():
        frame = WideEye().look(wide_picture("bar_x6", size, how))[0]
        bar = read_troop_bar(frame, shipped_troop_bar_layout())
    card = bar.slot("electro_dragon")
    assert card.state is CardState.SELECTED and card.count == 6


@pytest.mark.parametrize("size", [TAKEN, Size(1903, 1070), Size(1366, 768)], ids=str)
@SHARP
def test_a_hero_that_used_its_ability_and_still_fights_is_spent(size, how):
    # The Grand Warden, fourth of the grown cards: his grey card has a longer lower edge.
    with scaled.reading_wide():
        frame = WideEye().look(wide_picture("bar_used", size, how))[0]
        bar = read_troop_bar(frame, shipped_troop_bar_layout())
    warden = [slot for slot in bar.slots if abs(slot.rect.x - 562) <= 3]
    assert [slot.state for slot in warden] == [CardState.SPENT]
