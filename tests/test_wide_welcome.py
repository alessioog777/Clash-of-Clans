""" "Welcome Back Chief!" at 16:9: larger than at 16:10. On 28.12. the bot of a player stood
before it, "something unknown is on the screen"."""

import cv2
import pytest
from frames import shipped_classifier
from wide_game import PLAYER, SMALL, TAKEN, WideGame, wide_picture

from cocbot.geometry import Point, Size
from cocbot.state import Screen
from cocbot.wide_layouts import WELCOME, WINDOW
from cocbot.wide_pick import pick

# By hand in the picture of 1587x893: the green button.
OKAY = (719, 703, 904, 788)
WAYS = {"linear": cv2.INTER_LINEAR, "area": cv2.INTER_AREA, "cubic": cv2.INTER_CUBIC}


@pytest.mark.parametrize("way", WAYS.values(), ids=WAYS)
@pytest.mark.parametrize("size", [PLAYER, TAKEN, Size(1366, 768), SMALL], ids=str)
def test_the_window_is_closed_with_okay(window_config, size, way):
    game = WideGame(window_config, wide_picture("welcome", size, way))
    found = shipped_classifier().classify(game.device.screenshot())
    assert game.layout == WELCOME.name and found.screen is Screen.WELCOME_BACK
    at, unit = game.tapped(found.tap), size.height / PLAYER.height
    left, top, right, bottom = (n * unit for n in OKAY)
    assert left + 20 < at.x < right - 20 and top + 20 < at.y < bottom - 20


@pytest.mark.parametrize(
    "covered", [(480, 60, 620, 110), (719, 703, 185, 85)], ids=["title", "okay"]
)
def test_half_of_it_is_not_enough(covered):
    picture = wide_picture("welcome", PLAYER)
    x, y, w, h = covered
    picture[y : y + h, x : x + w] = 90
    assert pick(picture) is WINDOW


def test_the_buttons_of_the_village_behind_it_are_not_tapped(window_config):
    """They lie at the edges of the wide picture, not where the frame has them."""
    game = WideGame(window_config, wide_picture("welcome", PLAYER))
    game.device.screenshot()
    for point in (Point(1130, 670), Point(1145, 375), Point(1100, 180), Point(70, 665)):
        assert game.tapped(point) is None
