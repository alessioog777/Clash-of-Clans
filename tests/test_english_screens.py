"""The shipped screen definitions on the English game (decision of 18.12.: English only).

The positives are regions of English captures (``tests/data/en``, no names: the button
row of an enemy village during the countdown and during the battle, the left panel of the
attack menu) pasted at the place the game showed them, and the English upgrade dialog
(``tests/data/upgrade/*_e08``, ``*_e03``). The negatives keep the shipped templates from
firing on other screens, and the screens without an English capture (the stand-ins of
``tests/data/stand_in``) from being recognised at all: they must stay unknown, untapped.
"""

import battle_frames
import frames
import pytest
import upgrade_rig as rig
from frames import Point

from cocbot.state import Screen

SCOUT_ROW = "en/scout_buttons_atk06.png"
BATTLE_ROW = "en/battle_buttons_e20.png"
ROW_AT = Point(0, 520)


def enemy(row: str, seed: int = 0):
    frame = frames.texture(seed + 300)
    frames.put(frame, frames.data(row), ROW_AT)
    return frame


@pytest.fixture(scope="module")
def shipped():
    return frames.shipped_classifier()


def test_the_enemy_village_with_the_next_button_is_scout(shipped):
    result = shipped.classify(enemy(SCOUT_ROW))
    assert result.screen is Screen.SCOUT
    assert result.tap is None


def test_the_enemy_village_after_the_countdown_is_battle(shipped):
    assert shipped.classify(enemy(BATTLE_ROW)).screen is Screen.BATTLE


def test_the_english_attack_menu_is_recognised(shipped):
    # The panel covers the attack button of the village: its HUD does not match.
    frame = frames.texture(3)
    frames.put(frame, frames.data("en/attack_menu_atk03.png"), Point(0, 0))
    assert shipped.classify(frame).screen is Screen.ATTACK_MENU


@pytest.mark.parametrize("title", ["title_e08", "title_e03"])
def test_the_english_upgrade_dialog_is_recognised(shipped, title):
    lower = "dialog_lower_e08" if title == "title_e08" else "dialog_lower_e03"
    frame = rig.dialog(lower=lower, title=title)
    assert shipped.classify(frame).screen is Screen.UPGRADE_DIALOG


def test_the_village_and_the_enemy_rows_are_not_mistaken_for_each_other(shipped):
    assert shipped.classify(frames.village_frame(1)).screen is Screen.VILLAGE
    for row in (SCOUT_ROW, BATTLE_ROW):
        assert shipped.classify(enemy(row)).screen not in {Screen.VILLAGE, Screen.UPGRADE_DIALOG}
    assert shipped.classify(rig.dialog()).screen is not Screen.BATTLE


def test_a_surrender_button_is_unknown_until_it_is_captured(shipped):
    # The stand-in "Kapitulieren" button in place of the red "End Battle" button: the
    # shipped file knows no surrender button yet, so this is not "battle" but unknown.
    frame = enemy(BATTLE_ROW)
    frame[560:620, 0:160] = frames.texture(9)[560:620, 0:160]
    frames.put(frame, frames.stand_in("surrender_de.png"), battle_frames.SURRENDER_AT)
    assert shipped.classify(frame).screen is Screen.UNKNOWN


@pytest.mark.parametrize(
    "make",
    [
        battle_frames.battle_active_frame,
        battle_frames.reward_popup_frame,
        battle_frames.result_frame,
        battle_frames.notification_frame,
        battle_frames.star_bonus_frame,
        battle_frames.chest_frame,
        battle_frames.chest_reward_frame,
    ],
)
def test_screens_without_an_english_capture_are_never_recognised(shipped, make):
    result = shipped.classify(make())
    assert (result.screen, result.tap) == (Screen.UNKNOWN, None)


def test_the_inactivity_dialog_is_a_plain_dialog_and_is_not_tapped(shipped):
    result = shipped.classify(frames.dialog_frame())
    assert result.screen is Screen.SYSTEM_DIALOG
    assert result.tap is None


def test_the_stand_ins_drive_the_rig_classifier_only():
    rig_classifier = frames.rig_classifier()
    assert rig_classifier.classify(frames.dialog_frame()).screen is Screen.DISCONNECTED
    assert rig_classifier.classify(battle_frames.result_frame()).screen is Screen.BATTLE_RESULT
