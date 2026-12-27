"""The shipped screen definitions on the English game (decision of 18.12.: English only).

The positives are regions of English captures (``tests/data/en``, no names) pasted at the
place the game showed them: the button row of an enemy village during the countdown and
during the battle, the left panel of the attack menu (two looks of its button), the
inactivity dialog, the surrender button, the reward banners, the result button and the
chest scene of one won battle (captures/en/atk2), the star bonus window
(captures/en/star) and the English upgrade dialog (``tests/data/upgrade/*_e08``,
``*_e03``).
"""

import battle_frames
import cv2
import frames
import pytest
import upgrade_rig as rig
from attack_rig import shipped_attack_layout
from frames import Point

from cocbot.attack import require_attack_screens
from cocbot.battle_layout import contains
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


@pytest.mark.parametrize("row, screen", [(SCOUT_ROW, Screen.SCOUT), (BATTLE_ROW, Screen.BATTLE)])
def test_a_red_button_with_larger_words_is_known_too(shipped, row, screen):
    """Live 25.12.2026, after one start of the game: 0.875 against the first crop."""
    frame = enemy(row)
    frames.put(frame, frames.data("en/end_battle_large.png"), Point(6, 560))
    assert shipped.classify(frame).screen is screen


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


def test_the_lit_find_a_match_button_is_recognised(shipped):
    # The same menu with the lit button of captures/en/atk2 f02.
    frame = frames.texture(4)
    frames.put(frame, frames.data("en/attack_menu_f02.png"), Point(0, 0))
    assert shipped.classify(frame).screen is Screen.ATTACK_MENU


def test_a_surrender_button_is_the_running_battle(shipped):
    frame = enemy(BATTLE_ROW)
    frame[560:620, 0:160] = frames.texture(9)[560:620, 0:160]
    frames.put(frame, frames.data(battle_frames.SURRENDER), battle_frames.SURRENDER_AT)
    result = shipped.classify(frame)
    assert (result.screen, result.tap) == (Screen.BATTLE_ACTIVE, None)


ENGLISH = {
    Screen.BATTLE_ACTIVE: battle_frames.battle_active_frame,
    Screen.REWARD_POPUP: battle_frames.reward_popup_frame,
    Screen.BATTLE_RESULT: battle_frames.result_frame,
    Screen.BONUS_CHEST: battle_frames.chest_frame,
    Screen.CHEST_REWARD: battle_frames.chest_reward_frame,
}


@pytest.mark.parametrize("screen", list(ENGLISH))
@pytest.mark.parametrize("seed", range(2))
def test_the_english_battle_screens_are_recognised_and_never_tapped(shipped, screen, seed):
    result = shipped.classify(ENGLISH[screen](seed))
    assert (result.screen, result.tap) == (screen, None)


def test_the_reward_popup_after_the_battle_is_recognised(shipped):
    result = shipped.classify(battle_frames.reward_popup_frame(end=True))
    assert result.screen is Screen.REWARD_POPUP


def test_the_shipped_file_lets_an_attack_run(shipped):
    require_attack_screens(shipped)


def test_the_inactivity_dialog_taps_reload_game(shipped):
    result = shipped.classify(frames.dialog_frame())
    assert (result.screen, result.tap) == (Screen.DISCONNECTED, frames.DIALOG_TAP)


@pytest.mark.parametrize("seed", range(3))
def test_the_wish_for_a_rating_is_answered_with_never(shipped, seed):
    result = shipped.classify(frames.rate_frame(seed))
    assert result.screen is Screen.RATE_DIALOG
    # "NEVER" stands at 739..784, "REVIEW" from 809 on.
    assert 745 <= result.tap.x <= 780 and 420 <= result.tap.y <= 436


@pytest.mark.parametrize("seed", range(3))
def test_the_news_of_an_attack_are_answered_with_okay(shipped, seed):
    result = shipped.classify(frames.welcome_frame(seed))
    assert result.screen is Screen.WELCOME_BACK
    # The green button stands at 541..690, 585..653.
    assert 600 <= result.tap.x <= 630 and 607 <= result.tap.y <= 627


@pytest.mark.parametrize("seed", range(3))
def test_the_question_for_notifications_is_answered_with_not_now(shipped, seed):
    result = shipped.classify(frames.notifications_frame(seed))
    assert result.screen is Screen.NOTIFICATION_POPUP
    # "Not now" stands at 392..561, "Yes" from 626 on.
    assert 465 <= result.tap.x <= 487 and 495 <= result.tap.y <= 513


@pytest.mark.parametrize("seed", range(3))
def test_a_lost_connection_is_tried_again(shipped, seed):
    result = shipped.classify(frames.lost_frame(seed))
    assert result.screen is Screen.CONNECTION_LOST
    assert 345 <= result.tap.x <= 410 and 420 <= result.tap.y <= 436


def test_a_dialog_of_that_shape_with_another_title_is_not_tapped(shipped):
    result = shipped.classify(frames.dialog_frame(title=False))
    assert (result.screen, result.tap) == (Screen.SYSTEM_DIALOG, None)


# --- "Star Bonus received!" (captures/en/star) ---


@pytest.mark.parametrize("seed", range(3))
def test_the_star_bonus_is_recognised_with_its_claim_button(shipped, seed):
    # The village HUD beside the window still matches; the window wins.
    result = shipped.classify(battle_frames.star_bonus_frame(seed))
    assert (result.screen, result.tap) == (Screen.STAR_BONUS, battle_frames.STAR_CLAIM_TAP)


def test_the_claim_taps_lie_on_the_button_of_the_battle_layout():
    button = shipped_attack_layout().battle.buttons["star_bonus_claim"]
    assert (button.screen, button.tap) == (Screen.STAR_BONUS, Point(600, 590))
    assert contains(button.rect, button.tap)
    assert contains(button.rect, battle_frames.STAR_CLAIM_TAP)


def test_a_claim_button_that_is_not_green_is_not_the_star_bonus(shipped):
    frame = battle_frames.star_bonus_frame()
    button = frame[560:625, 500:700]
    grey = cv2.cvtColor(cv2.cvtColor(button, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    frame[560:625, 500:700] = grey
    result = shipped.classify(frame)
    assert (result.screen, result.tap) == (Screen.VILLAGE, None)


def test_the_green_beside_the_label_is_checked_too(shipped):
    frame = battle_frames.star_bonus_frame()
    frame[584:612, 664:692] = (60, 60, 200)
    assert shipped.classify(frame).screen is Screen.VILLAGE


@pytest.mark.parametrize(("rows", "cols"), [((130, 190), (340, 860)), ((570, 605), (580, 668))])
def test_the_star_bonus_needs_its_title_and_its_label(shipped, rows, cols):
    frame = battle_frames.star_bonus_frame()
    frame[rows[0] : rows[1], cols[0] : cols[1]] = frames.texture(7)[
        rows[0] : rows[1], cols[0] : cols[1]
    ]
    result = shipped.classify(frame)
    assert (result.screen, result.tap) == (Screen.VILLAGE, None)
