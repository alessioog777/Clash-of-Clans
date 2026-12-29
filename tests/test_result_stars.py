"""The stars of the result screen, the defeat screen and the loot event digits.

Two English result screens were seen: a defeat without a star (captures/en/result
20261219-215540, cut to the result panel) and a victory with three during a loot event
(captures/en/atk2 f06). One and two stars were never seen: the frames with them here are
SYNTHETIC, made by pasting the stars of one screen into the places of the other.
"""

from dataclasses import replace

import battle_frames
import cv2
import frames
import numpy as np
import pytest
from attack_rig import quick_classifier
from frames import Point
from war_attack_game import war_result_frame

from cocbot.attack_home import STARS_S
from cocbot.battle_result import (
    RESULT_READ_S,
    STAR_SHAPES,
    BattleResult,
    ResultWatch,
    load_result_templates,
    merge_results,
    read_battle_result,
)
from cocbot.state import Screen
from cocbot.vision import TEMPLATES_DIR

DEFEAT_EN = "en/result_defeat_res.png"
DEFEAT_AT = Point(380, 10)
DEFEAT = BattleResult(stars=0, percent=44, gold=977891, elixir=734230, dark_elixir=9953)
VICTORY_EN = "en/result_victory_f06.png"
VICTORY_AT = Point(400, 20)
VICTORY = BattleResult(stars=3, percent=100, gold=854990, elixir=1187464, dark_elixir=23508)
# Where the star shapes lie in the frame.
SHAPES_AT = Point(400, 20)


@pytest.fixture(scope="module")
def templates():
    return load_result_templates(TEMPLATES_DIR)


def screen(name: str, at: Point, seed: int = 0) -> np.ndarray:
    frame = battle_frames.dimmed(frames.texture(seed + 340))
    frames.put(frame, frames.data(name), at)
    return frame


def star_mask(place: int) -> np.ndarray:
    """The pixels of star ``place`` (0 = left), a little widened, in a whole frame."""
    shapes = cv2.imread(str(TEMPLATES_DIR / STAR_SHAPES), cv2.IMREAD_GRAYSCALE)
    star = cv2.dilate((shapes == 85 * (place + 1)).astype(np.uint8), np.ones((7, 7), np.uint8))
    mask = np.zeros((750, 1200), bool)
    mask[SHAPES_AT.y : SHAPES_AT.y + star.shape[0], SHAPES_AT.x : SHAPES_AT.x + star.shape[1]] = (
        star > 0
    )
    return mask


def pasted(target: np.ndarray, source: np.ndarray, places: tuple[int, ...]) -> np.ndarray:
    """SYNTHETIC: ``target`` with the stars of ``places`` taken from ``source``."""
    frame = target.copy()
    for place in places:
        mask = star_mask(place)
        frame[mask] = source[mask]
    return frame


@pytest.mark.parametrize("seed", range(3))
def test_the_defeat_screen_has_no_star(templates, seed):
    assert read_battle_result(screen(DEFEAT_EN, DEFEAT_AT, seed), templates) == DEFEAT


@pytest.mark.parametrize("seed", range(3))
def test_the_loot_event_digits_are_read(templates, seed):
    # Yellow digits, a cake and "2x" right of the icons.
    assert read_battle_result(screen(VICTORY_EN, VICTORY_AT, seed), templates) == VICTORY


@pytest.mark.parametrize("places", [(0,), (0, 1), (0, 1, 2)])
def test_won_stars_pasted_into_the_defeat_are_counted(templates, places):
    frame = pasted(screen(DEFEAT_EN, DEFEAT_AT), screen(VICTORY_EN, VICTORY_AT), places)
    result = read_battle_result(frame, templates)
    assert result.stars == len(places)
    assert (result.gold, result.dark_elixir) == (DEFEAT.gold, DEFEAT.dark_elixir)


@pytest.mark.parametrize("places", [(2,), (1, 2), (0, 1, 2)])
def test_empty_stars_pasted_into_the_victory_are_counted(templates, places):
    frame = pasted(screen(VICTORY_EN, VICTORY_AT), screen(DEFEAT_EN, DEFEAT_AT), places)
    result = read_battle_result(frame, templates)
    assert result.stars == 3 - len(places)
    assert result.gold == VICTORY.gold


@pytest.mark.parametrize("places", [(1,), (2,), (1, 2), (0, 2)])
def test_won_stars_out_of_order_are_unknown(templates, places):
    # The game fills the stars from the left; anything else is no star count.
    frame = pasted(screen(DEFEAT_EN, DEFEAT_AT), screen(VICTORY_EN, VICTORY_AT), places)
    assert read_battle_result(frame, templates).stars is None


@pytest.mark.parametrize("x", [475, 600, 727])
def test_a_half_won_star_is_unknown(templates, x):
    frame = screen(DEFEAT_EN, DEFEAT_AT)
    won = screen(VICTORY_EN, VICTORY_AT)
    stars = (star_mask(0) | star_mask(1) | star_mask(2))[:, :, None]
    frame[:, x:] = np.where(stars, won, frame)[:, x:]
    assert read_battle_result(frame, templates).stars is None


def test_a_star_place_that_is_as_bright_as_the_village_is_unknown(templates):
    frame = screen(DEFEAT_EN, DEFEAT_AT)
    mask = star_mask(2)
    # Neither silver nor darker than beside the stars (village there is 105 to 135).
    frame[mask] = (80, 150, 110)
    assert read_battle_result(frame, templates).stars is None


# -- after a battle of the clan war -----------------------------------------------------------
WAR = BattleResult(stars=2, percent=62, gold=63249, elixir=106800, dark_elixir=1130)


@pytest.mark.parametrize("seed", range(3))
def test_the_result_of_a_war_battle_is_read(templates, seed):
    frame = war_result_frame(seed)
    assert quick_classifier().classify(frame).screen is Screen.BATTLE_RESULT
    assert read_battle_result(frame, templates) == WAR


def test_the_stars_of_a_war_battle_are_read_without_any_loot(templates):
    frame = war_result_frame()
    frame[320:460, 440:680] = (60, 90, 60)
    assert read_battle_result(frame, templates) == BattleResult(stars=2, percent=62)


@pytest.mark.parametrize("share", [0.5, 0.8])
def test_a_war_result_that_still_fades_in_is_not_read(templates, share):
    frame = war_result_frame(share=share)
    assert quick_classifier().classify(frame).screen is Screen.UNKNOWN
    assert read_battle_result(frame, templates) == BattleResult()


@pytest.mark.parametrize("stars", [1, 3])
def test_other_stars_of_a_war_battle_are_counted(templates, stars):
    """SYNTHETIC: won places in plain gold, the others dark."""
    frame = war_result_frame()
    for place in range(3):
        mask = np.roll(star_mask(place), 42, axis=0)
        frame[mask] = (65, 193, 245) if place < stars else (15, 45, 50)
    assert read_battle_result(frame, templates).stars == stars


@pytest.mark.parametrize(
    ("stars", "read"),
    [
        (0, BattleResult(0, 28, 32200, 0, None)),
        (3, BattleResult(3, 100, 160000, 160000, 850)),
    ],
)
def test_a_star_the_clan_had_before_is_not_an_own_one(templates, stars, read):
    assert read_battle_result(war_result_frame(stars=stars), templates) == read


def test_a_victory_whose_stars_are_still_on_their_way_has_no_number(templates):
    """SYNTHETIC: as at the start of the real one, where 0 was read."""
    frame = war_result_frame()
    for place in range(3):
        frame[np.roll(star_mask(place), 42, axis=0)] = (15, 45, 50)
    assert read_battle_result(frame, templates).stars is None


def test_a_victory_with_a_pale_star_is_not_guessed(templates):
    """SYNTHETIC: the first star of two is pale, so nobody knows whose it is."""
    frame = war_result_frame()
    frame[130:300, 400:535] = war_result_frame(stars=3)[130:300, 400:535]
    assert read_battle_result(frame, templates).stars is None


def test_the_watch_waits_until_the_stars_have_landed():
    watch = ResultWatch(0.0, STARS_S)
    first = replace(WAR, stars=1)
    assert [watch.add(at / 5, first) for at in range(5)] == [None] * 5
    looks = [(at / 5, watch.add(at / 5, WAR)) for at in range(5, 25)]
    assert next((at, read) for at, read in looks if read is not None) == (STARS_S, WAR)


def test_merge_takes_the_later_value():
    earlier = BattleResult(1, 40, 10, None, 3)
    later = BattleResult(2, None, 20, None, None)
    assert merge_results(earlier, later) == BattleResult(2, 40, 20, None, 3)


def test_the_watch_waits_for_three_looks_alike():
    counting = BattleResult(0, 44, 500000, 734230, 9953)
    watch = ResultWatch(10.0)
    assert watch.add(10.0, counting) is None
    assert watch.add(10.3, DEFEAT) is None
    assert watch.add(10.6, DEFEAT) is None  # two alike: one pair
    assert watch.add(10.9, DEFEAT) == DEFEAT


def test_the_watch_gives_the_last_agreed_values_after_its_time():
    watch = ResultWatch(0.0)
    first = BattleResult(None, 44, 977891, None, None)
    second = BattleResult(None, 44, 977891, 734230, None)
    assert watch.add(0.0, first) is None
    assert watch.add(0.5, first) is None
    assert watch.add(1.0, second) is None
    assert watch.add(1.5, second) is None
    late = BattleResult(None, None, 1, 2, 3)
    assert watch.add(RESULT_READ_S, late) == BattleResult(None, 44, 977891, 734230, None)
