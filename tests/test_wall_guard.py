"""The wall checks of ``cocbot upgrade`` against a Town Hall (English game).

"Wall" and "Town Hall" differ in one letter before "all", which barely moves a template
score. The Town Hall stand-ins below are built from the committed English crops: the
dialog title with one more word in front of "Wall" ("Upgrade Town Hall to ..." has one,
"Town"), centred again as the game centres it, and the banner with a word in front of
"Wall (Lev". The letter H itself is not needed: the checks must refuse the layout.
"""

import frames
import numpy as np
import upgrade_rig as rig
from frames import Point

from cocbot.upgrade_layout import BANNER_BAND
from cocbot.upgrade_vision import dialog_verdict, template, wall_banner, wall_title
from cocbot.vision import match_in_region

TITLE_AT = Point(60, 28)  # where rig.dialog pastes the title band
# Columns of the words on e08, in frame pixels: "Upgrade " 382.., "Wall " 541.., "to"
# 625.., the text ending at 816; the title is centred on x 599.
UPGRADE, WALL, TO, END = 382, 541, 625, 817
CENTRE = 599
WORD = 63  # "Wall" of the banner, from the "W" of the template on


def _title_band(text: np.ndarray) -> np.ndarray:
    """The e08 title band with ``text`` (rows of the band) centred in it."""
    band = frames.data("upgrade/title_e08.png").copy()
    background = band[:, 100:101]
    band[:] = np.repeat(background, band.shape[1], axis=1)
    left = CENTRE - TITLE_AT.x - text.shape[1] // 2
    band[:, left : left + text.shape[1]] = text
    return band


def _cols(band: np.ndarray, x0: int, x1: int) -> np.ndarray:
    return band[:, x0 - TITLE_AT.x : x1 - TITLE_AT.x]


def _dialog_with(band: np.ndarray):
    frame = rig.dialog()
    frames.put(frame, band, TITLE_AT)
    return frame


def _verdict(frame):
    return dialog_verdict(frame, "gold", cost_cap=10**7, storage=10**7)


def test_the_recentred_wall_title_still_passes():
    band = frames.data("upgrade/title_e08.png")
    frame = _dialog_with(_title_band(_cols(band, UPGRADE, END)))
    assert wall_title(frame)
    assert _verdict(frame).ok


def test_a_title_with_a_word_before_wall_is_refused():
    # "Upgrade Wall Wall to Level 11?": the shape of "Upgrade Town Hall to Level 11?".
    band = frames.data("upgrade/title_e08.png")
    text = np.hstack([_cols(band, UPGRADE, WALL), _cols(band, WALL, TO), _cols(band, WALL, END)])
    frame = _dialog_with(_title_band(text))
    assert not wall_title(frame)
    assert _verdict(frame).reason == "title"


def test_the_wall_title_away_from_its_place_is_refused():
    # The width of "Town " moves a centred title about 50 pixels left.
    band = frames.data("upgrade/title_e08.png")
    shifted = np.roll(band, -50, axis=1)
    assert not wall_title(_dialog_with(shifted))


def test_to_level_must_follow_the_wall_title():
    band = frames.data("upgrade/title_e08.png").copy()
    to_level = _cols(band, TO, END).copy()
    band[:, TO - TITLE_AT.x :] = band[:, 40:41]
    band[:, TO - TITLE_AT.x + 30 : TO - TITLE_AT.x + 30 + to_level.shape[1]] = to_level
    assert not wall_title(_dialog_with(band))


def _banner_at(frame) -> Point:
    return match_in_region(frame, template("upgrade/wall_banner_en.png"), BANNER_BAND).location


def test_the_wall_banner_with_nothing_in_front_passes():
    assert wall_banner(rig.selected()).ok


def test_a_banner_with_a_word_in_front_of_wall_is_refused():
    # "Wall Wall (Lev": the shape of "Town Hall (Lev", one word gap (9 pixels) apart.
    frame = rig.selected()
    at = _banner_at(frame)
    word = frame[at.y : at.y + 28, at.x : at.x + WORD].copy()
    frame[at.y : at.y + 28, at.x - WORD - 9 : at.x - 9] = word
    verdict = wall_banner(frame)
    assert not verdict.ok
    assert verdict.reason == "a word in front of the banner"
