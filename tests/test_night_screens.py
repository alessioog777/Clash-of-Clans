"""The screens of the night village: each picture as itself, and none of them at home."""

from pathlib import Path

import numpy as np
import pytest

from cocbot.screen_groups import NIGHT_SCREENS, UNATTENDED_SCREENS
from cocbot.state import Screen
from tests.frames import DATA_DIR, data, shipped_classifier, texture, village_frame

SHOWN = {
    "village.jpg": Screen.NIGHT_VILLAGE,
    "village_shifted.jpg": Screen.NIGHT_VILLAGE,
    "village_zoomed.jpg": Screen.NIGHT_VILLAGE,
    "clock_moved.jpg": Screen.NIGHT_VILLAGE,
    "outpost.jpg": Screen.NIGHT_VILLAGE,
    "clock_bar.png": Screen.NIGHT_VILLAGE,
    "menu_1.png": Screen.NIGHT_MENU,
    "menu_4.png": Screen.NIGHT_MENU,
    "menu_lab.png": Screen.NIGHT_MENU,
    "menu_busy.png": Screen.NIGHT_MENU,
    "dialog.png": Screen.NIGHT_UPGRADE_DIALOG,
    "cart.png": Screen.NIGHT_CART,
    "boost.png": Screen.NIGHT_BOOST_DIALOG,
    "start.png": Screen.NIGHT_START_ATTACK,
    "army.png": Screen.NIGHT_ARMY,
    "scout.png": Screen.NIGHT_SCOUT,
    "battle.png": Screen.NIGHT_BATTLE,
    "result.png": Screen.NIGHT_RESULT,
    "result_six.png": Screen.NIGHT_RESULT,
    "bonus.png": Screen.NIGHT_STAR_BONUS,
}


def painted(definition) -> np.ndarray:
    """Every anchor of ``definition``, each where its region begins."""
    frame = texture()
    for anchor in definition.anchors:
        at = anchor.region
        if anchor.template is None:  # a colour
            frame[at.y : at.y + at.h, at.x : at.x + at.w] = anchor.color
            continue
        image = anchor.template.image
        frame[at.y : at.y + image.shape[0], at.x : at.x + image.shape[1]] = image
    return frame


@pytest.mark.parametrize("name", sorted(SHOWN))
def test_each_picture_is_its_night_screen(name):
    seen = shipped_classifier().classify(data(f"night/{name}"))
    assert seen.screen is SHOWN[name]
    assert seen.tap is None


def test_no_screen_of_the_home_village_matches_a_night_screen():
    classifier = shipped_classifier()
    night = [d for d in classifier._definitions if d.screen in NIGHT_SCREENS]
    home = [d for d in classifier._definitions if d.screen not in NIGHT_SCREENS]
    assert (len(night), len(home) > 15) == (len(NIGHT_SCREENS), True)
    for definition in home:
        frame = painted(definition)
        assert classifier._score(frame, definition).score > 0.7, definition.screen
        hits = [d.screen for d in night if classifier._score(frame, d).matched]
        assert hits == [], definition.screen
    assert classifier.classify(village_frame()).screen is Screen.VILLAGE


def test_a_night_picture_matches_no_screen_of_the_home_village():
    """Above all not the two whose handlers would tap: the star bonus and the dialog."""
    for name in SHOWN:
        details = shipped_classifier().classify(data(f"night/{name}")).details
        homes = {d.screen for d in details if d.matched and d.screen not in NIGHT_SCREENS}
        # "Return Home" looks the same after every battle; the night screen goes first.
        assert homes <= {Screen.BATTLE_RESULT}, name


def test_the_main_loop_never_acts_on_a_night_screen():
    assert set(NIGHT_SCREENS) <= set(UNATTENDED_SCREENS)


def test_the_name_of_the_player_is_blank_in_every_fixture():
    for path in sorted(Path(DATA_DIR / "night").glob("*.jpg")):
        area = data(f"night/{path.name}")[2:204, 2:284]
        assert area.max() < 40, path.name
