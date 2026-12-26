import battle_frames
import frames
import numpy as np
import pytest
from frames import Point

from cocbot.battle_result import (
    BattleResult,
    confirm_result,
    format_result,
    load_result_templates,
    read_battle_result,
)
from cocbot.errors import VisionError

WON = BattleResult(**battle_frames.RESULT_VALUES)
LOOT_AT = {"gold": 346, "elixir": 395, "dark_elixir": 443}


@pytest.fixture(scope="module")
def templates():
    return load_result_templates(frames.TEMPLATES_DIR)


@pytest.mark.parametrize("seed", range(4))
def test_the_result_of_the_battle_that_was_seen(templates, seed):
    result = read_battle_result(battle_frames.result_frame(seed), templates)
    assert result == WON
    assert result.complete
    # The button below the numbers is not part of the read.
    assert read_battle_result(battle_frames.result_frame(seed, button=False), templates) == WON


@pytest.mark.parametrize(
    "builder",
    [
        frames.texture,
        frames.village_frame,
        frames.enemy_frame,
        frames.clouds_frame,
        frames.popup_frame,
        battle_frames.reward_popup_frame,
        battle_frames.chest_reward_frame,
    ],
)
def test_another_screen_has_no_result(templates, builder):
    result = read_battle_result(builder(2), templates)
    assert result == BattleResult()
    assert not result.complete


@pytest.mark.parametrize("share", [0.5, 0.8, 0.9])
def test_a_screen_that_still_fades_in_is_not_read(templates, share):
    # The numbers count up from 0 while the screen fades in: seen as three zeros.
    frame = battle_frames.dimmed(battle_frames.result_frame(), share)
    assert read_battle_result(frame, templates) == BattleResult()


@pytest.mark.parametrize("name", ["gold", "elixir", "dark_elixir"])
def test_a_row_without_its_icon_is_not_read(templates, name):
    frame = battle_frames.result_frame()
    frame[LOOT_AT[name] - 14 : LOOT_AT[name] + 14, 640:690] = (60, 90, 60)
    result = read_battle_result(frame, templates)
    if name == "gold":
        # The gold icon is also what says that the screen has faded in.
        assert result == BattleResult()
    else:
        assert getattr(result, name) is None
        assert result.gold == WON.gold and result.stars == 3 and result.percent == 100


@pytest.mark.parametrize("name", ["gold", "elixir", "dark_elixir"])
def test_a_number_with_a_covered_last_digit_is_not_read(templates, name):
    frame = battle_frames.result_frame()
    frame[LOOT_AT[name] - 14 : LOOT_AT[name] + 14, 600:632] = (60, 90, 60)
    assert getattr(read_battle_result(frame, templates), name) is None


def test_a_number_cut_through_a_digit_is_not_read(templates):
    frame = battle_frames.result_frame()
    frame[332:360, 505:541] = (60, 90, 60)
    assert read_battle_result(frame, templates).gold is None


def test_a_star_of_another_look_makes_the_stars_unknown(templates):
    for x in (475, 600, 727):
        frame = battle_frames.result_frame()
        frame[136:180, x - 22 : x + 22] = (70, 70, 70)
        result = read_battle_result(frame, templates)
        assert result.stars is None
        assert result.gold == WON.gold


def test_damage_without_its_percent_sign_is_not_read(templates):
    frame = battle_frames.result_frame()
    frame[106:136, 616:646] = frame[150:151, 600:601]
    result = read_battle_result(frame, templates)
    assert result.percent is None
    assert result.stars == 3 and result.gold == WON.gold


def test_damage_with_a_covered_digit_is_not_read(templates):
    frame = battle_frames.result_frame()
    frame[106:136, 560:574] = frame[150:151, 600:601]
    assert read_battle_result(frame, templates).percent is None


def test_two_reads_must_agree():
    counting = BattleResult(3, 100, 120000, 513161, None)
    assert confirm_result(WON, WON) == WON
    assert confirm_result(counting, WON) == BattleResult(3, 100, None, 513161, None)
    assert confirm_result(WON, BattleResult()) == BattleResult()


def test_the_log_line():
    assert format_result(WON) == "stars=3 percent=100 gold=535150 elixir=513161 dark_elixir=3934"
    assert format_result(BattleResult(gold=0)) == (
        "stars=? percent=? gold=0 elixir=? dark_elixir=?"
    )


def test_bad_input(templates, tmp_path):
    with pytest.raises(VisionError, match="uint8 BGR"):
        read_battle_result(np.zeros((750, 1200), np.uint8), templates)
    # A frame of another size has the screen somewhere else: nothing is read.
    assert read_battle_result(np.zeros((720, 1280, 3), np.uint8), templates) == BattleResult()
    with pytest.raises(VisionError):
        load_result_templates(tmp_path)


# The English result screen (captures/en/atk2 f06, loot event: the numbers are yellow, read
# in test_result_stars): "Victory", three stars, "Total damage: 100%" without a space.
VICTORY_EN = "en/result_victory_f06.png"


def english_result(seed: int = 0):
    frame = battle_frames.dimmed(frames.texture(seed + 330))
    frames.put(frame, frames.data(VICTORY_EN), Point(400, 20))
    return frame


@pytest.mark.parametrize("seed", range(3))
def test_the_english_result_gives_stars_and_damage(templates, seed):
    result = read_battle_result(english_result(seed), templates)
    assert (result.stars, result.percent) == (3, 100)
    assert format_result(confirm_result(result, result)).startswith("stars=3 percent=100 ")


def test_an_english_damage_without_its_sign_is_not_read(templates):
    frame = english_result()
    frame[108:134, 616:637] = frame[175:176, 600:601]
    result = read_battle_result(frame, templates)
    assert result.percent is None and result.stars == 3


def test_an_english_digit_in_the_place_of_the_sign_is_not_read(templates):
    # "1000" is no damage: the last box must be a percent sign.
    frame = english_result()
    zero = frame[108:134, 597:616].copy()
    frame[108:134, 616:637] = frame[175:176, 600:601]
    frame[108:134, 617:636] = zero
    assert read_battle_result(frame, templates).percent is None


def test_the_result_of_a_ranked_battle_has_a_row_for_the_trophies(templates):
    # Live 26.12.: the rows are closer together, their digits a little smaller.
    frame = frames.texture(4)
    frames.put(frame, frames.data("ranked/result.png"), Point(440, 280))
    read = read_battle_result(frame, templates)
    assert (read.gold, read.elixir, read.dark_elixir) == (886_838, 886_838, 9_019)


def test_a_defeat_without_a_row_for_dark_elixir_is_read(templates):
    # Live 26.12.2026: two rows, further down than the first two of three.
    frame = battle_frames.dimmed(frames.texture(311))
    frames.put(frame, frames.data("battle/result_two_rows.png"), Point(540, 345))
    result = read_battle_result(frame, templates)
    assert (result.gold, result.elixir, result.dark_elixir) == (0, 160, 0)
