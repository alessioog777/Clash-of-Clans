"""Whole night battles against the offline game."""

import pytest
from night_battle_game import BattleGame, battle_hand, fight

from cocbot.geometry import Point
from cocbot.night_battle import NightBattle
from cocbot.night_cards import HERO
from cocbot.night_ground import further_out, inset
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_second import clearance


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


def test_both_stages_with_six_squads():
    game = BattleGame(squads=6, speed_from=0.0)
    outcome, _ = play(game)
    assert (outcome.stars, outcome.stages, game.in_hand()) == (6, 2, [])
    assert order(game) == [3, HERO, 1, 2, 4, 5, 6, 3, HERO, 1, 4, 5, 6, 7]
    assert game.kinds("speed") == [1, 2] and {6, 7} <= set(game.kinds("ability"))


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
def test_a_refused_hero_goes_somewhere_else_in_the_second_stage(name):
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


# Live 24.12.2026, 03:04: every place the bot tried for the last witch.
REFUSED = [Point(*at) for at in ((160, 251), (353, 541), (365, 525), (373, 561), (385, 545))]


def as_live(stage, _slot, point):
    """What the game took in the second stage: nothing within 45 px of the edge of the floor
    and nothing on or beside a building or a wall."""
    return stage == 2 and (inset(point) < 45 or CLEAR[point.y, point.x] < 40)


CLEAR = clearance(fight("second_e.jpg"))


def test_the_last_witch_goes_down_beside_two_long_walls():
    assert all(as_live(2, 6, point) for point in REFUSED)
    assert not as_live(2, 6, Point(420, 500))  # taken by hand
    game = BattleGame(maps=("scout_b.jpg", "second_e.jpg"), refuses=as_live)
    outcome, _ = play(game)
    assert outcome.stages == 2 and game.in_hand() == [] and game.kinds("refused") == []


def test_a_refused_place_is_not_tried_again_in_the_same_stage():
    game = BattleGame(refuses=lambda stage, slot, point: stage == 2 and slot in (HERO, 4))
    play(game)
    refused = [point for _, point in game.kinds("refused")]
    assert len(refused) >= 30 and len(set(refused)) == len(refused)


def test_a_troop_that_was_refused_goes_where_another_one_stands():
    taken: list[Point] = []

    def refuses(stage, _slot, point):
        if stage == 1:
            return False
        if not taken:
            taken.append(point)
        return point != taken[0]

    game = BattleGame(refuses=refuses)
    play(game)
    assert game.in_hand() == []
    # Each troop after the first tries its own place, then that one.
    assert len(game.kinds("refused")) <= 5


def test_the_first_stage_still_goes_further_out():
    game = BattleGame(refuses=lambda stage, slot, _: (stage, slot) == (1, HERO))
    play(game)
    points = [point for slot, point in game.kinds("refused")][:2]
    assert further_out(points[0]) == points[1]


def test_every_ability_once_and_the_hero_again():
    game = BattleGame()
    play(game)
    used = game.kinds("ability")
    assert used.count(4) == 2 and used.count(6) == 1  # once per stage
    assert used.count(HERO) > 4


def first_abilities(game: BattleGame) -> dict[int, float]:
    """Per squad of the first stage: seconds from the first ability to its own."""
    used = [(at, slot) for at, kind, slot in game.log if kind == "ability" and slot != HERO]
    first: dict[int, float] = {}
    for at, slot in used:
        first.setdefault(slot, at - used[0][0])
    return {slot: at for slot, at in first.items() if slot != 6}


def test_half_of_the_abilities_wait_for_the_second_half_of_the_base():
    """Live 24.12.: all bats flew at the start, three battles ended at 71 to 86 percent."""
    game = BattleGame()
    play(game, ability_spread_s=15.0)
    at = first_abilities(game)
    assert all(at[slot] < 5 for slot in (1, 2, 3))
    assert all(14 <= at[slot] < 20 for slot in (4, 5))
    together = BattleGame()
    play(together)
    assert max(first_abilities(together).values()) < 5


def test_a_troop_that_is_tried_again_does_not_start_the_wait_again():
    game = BattleGame(refuses=lambda stage, slot, _: (stage, slot) == (1, 5))
    play(game, ability_spread_s=15.0)
    assert 14 <= first_abilities(game)[4] < 24


def test_nobody_waits_in_the_second_stage_after_a_loss_in_the_first():
    game = BattleGame()
    play(game, ability_spread_s=15.0)
    # Squad 2 fell in the first stage; the last ability of the others comes soon after them.
    down = max(at for at, kind, _ in game.log if kind == "ground")
    used = [at for at, kind, slot in game.log if kind == "ability" and at > down and slot != HERO]
    assert used and max(used) - down < 15


def test_the_abilities_that_wait_come_at_once_when_a_squad_has_fallen():
    game = BattleGame()
    hand = battle_hand(game, ability_spread_s=15.0)
    inner = game.screenshot

    def shot():
        if game.stage == 1 and "ability" in {kind for _, kind, _ in game.log}:
            game.cards[1] = "dead"
        return inner()

    game.screenshot = shot
    NightBattle(hand).fight()
    at = first_abilities(game)
    assert at[4] < 6 and at[5] < 6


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
