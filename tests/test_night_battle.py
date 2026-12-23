"""Whole night battles against the offline game."""

import pytest
from night_battle_game import BattleGame, battle_hand, fight

from cocbot.geometry import Point
from cocbot.night_battle import NightBattle
from cocbot.night_cards import HERO
from cocbot.night_result import NightEnd, NightStatus


def play(game: BattleGame, **config):
    hand = battle_hand(game, **config)
    return NightBattle(hand).fight(), hand


def order(game: BattleGame) -> list[int]:
    return [slot for slot, _ in game.kinds("ground")]


def test_both_stages_are_won():
    game = BattleGame()
    outcome, _ = play(game)
    assert (outcome.stars, outcome.stages, game.place) == (6, 2, "village")
    # The giant and the hero first, then the witches; what is left and card 6 after that.
    assert order(game) == [3, HERO, 1, 2, 4, 5, 3, HERO, 1, 4, 5, 6]
    assert game.kinds("refused") == []


def test_speed_once_per_stage_and_only_after_the_last_troop():
    game = BattleGame(speed_from=0.0)
    play(game)
    assert game.kinds("speed") == [1, 2]
    speed = [at for at, kind, _ in game.log if kind == "speed"]
    ground = [at for at, kind, _ in game.log if kind == "ground"]
    assert ground[5] < speed[0] < ground[6] and ground[-1] < speed[1]


@pytest.mark.parametrize("stage", [1, 2])
@pytest.mark.parametrize("slot", [HERO, 4])
def test_no_speed_while_one_troop_cannot_be_placed(stage, slot):
    game = BattleGame(speed_from=0.0, refuses=lambda s, c, _: (s, c) == (stage, slot))
    outcome, _ = play(game)
    assert outcome.stages == stage and slot in game.in_hand()
    assert stage not in game.kinds("speed")
    # The others fight on with their abilities.
    assert game.kinds("ability")


def test_speed_can_be_switched_off():
    game = BattleGame(speed_from=0.0)
    play(game, speed_up=False)
    assert game.kinds("speed") == []


@pytest.mark.parametrize("name", ["second_a.jpg", "second_b.jpg", "second_c.jpg", "second_d.jpg"])
def test_a_refused_hero_goes_further_out_in_the_second_stage(name):
    """Battle 6: the hero's point lay inside the base; he stayed in the hand to the end."""
    first: list[Point] = []

    def refuses(stage, slot, point):
        if stage == 1 or slot != HERO:
            return False
        first.append(point)
        return len(first) <= 2

    game = BattleGame(maps=("scout_b.jpg", name), refuses=refuses)
    outcome, _ = play(game)
    assert outcome.stages == 2 and game.in_hand() == []
    assert len(first) == 3 and len(set(first)) == 3
    assert game.kinds("speed") == [1, 2]


def test_every_ability_once_and_the_hero_again():
    game = BattleGame()
    play(game)
    used = game.kinds("ability")
    assert used.count(4) == 2 and used.count(6) == 1  # once per stage
    assert used.count(HERO) > 4


def test_a_blinking_header_does_not_end_the_battle():
    game = BattleGame(wins_after=(0.0, 0.0), blink=(80.0, 120.0))
    outcome, _ = play(game)
    assert outcome.stages == 1 and game.place == "village"


def test_the_giant_goes_first_wherever_he_is():
    from cocbot.night_cards import front_slots

    frame = fight("scout_b.jpg").copy()
    frame[606:750, 110:830] = fight("bar_hand.png")
    assert front_slots(frame) == {HERO, 3}


def test_a_battle_that_is_gone_ends_the_trip():
    game = BattleGame()
    hand = battle_hand(game)
    inner = game.screenshot

    def shot():
        if game.kinds("ability"):
            game.place = "village"
        return inner()

    game.screenshot = shot
    with pytest.raises(NightEnd) as end:
        NightBattle(hand).fight()
    assert end.value.status is NightStatus.SKIPPED


def test_no_opponent_found():
    game = BattleGame(place="village")
    with pytest.raises(NightEnd, match="no village"):
        NightBattle(battle_hand(game)).fight()
    assert game.log == []
