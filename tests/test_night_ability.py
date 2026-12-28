import pytest
from night_battle_game import BattleGame, battle_hand, fight

from cocbot.night_ability import ability_due, card_life, idle, once_due
from cocbot.night_battle import NightBattle


def test_the_life_on_every_card():
    """Battle 1462 of 28.12.2026, 20 s after the first troop: every squad is hurt but two."""
    frame = fight("second_a.jpg").copy()
    frame[606:750, 110:830] = fight("bar_life.png")
    lives = [card_life(frame, slot) for slot in range(1, 7)]
    assert lives[0] < 0.6 < lives[1] and lives[4] < 0.6 < lives[3]
    assert 0.3 < lives[2] < 0.75


def test_the_question_mark_on_a_mortar_without_a_target():
    """Battle 1514 of 28.12.2026: squads 1, 2 and 4 have nothing in their reach, 5 has."""
    frame = fight("second_a.jpg").copy()
    frame[606:750, 110:830] = fight("cards_idle.png")
    assert [slot for slot in range(1, 7) if idle(frame, slot)] == [1, 2, 4]


@pytest.mark.parametrize("name", ["bar_life.png"])
def test_no_other_card_has_the_question_mark(name):
    frame = fight("second_a.jpg").copy()
    assert not any(idle(frame, slot) for slot in range(1, 9))
    frame[606:750, 110:830] = fight(name)
    assert not any(idle(frame, slot) for slot in range(1, 9))


@pytest.mark.parametrize(
    ("life", "since", "how", "due"),
    [
        (0.65, 3, {}, True),
        (0.65, 3, {"giant": True}, False),
        (0.55, 3, {"giant": True}, True),
        (1.0, 14, {}, False),
        (1.0, 16, {}, True),
        # The later half keeps the swarm for the second base while it is well.
        (1.0, 60, {"late": True}, False),
        (0.5, 60, {"late": True}, True),
        (None, 60, {"late": True}, False),
        (1.0, 7, {"stage": 2, "late": True}, True),
        (0.85, 3, {"fast": True}, True),
        (None, 16, {}, True),
    ],
)
def test_when_an_ability_is_due(life, since, how, due):
    rules = {"stage": 1, "giant": False, "late": False, "fast": False, **how}
    assert ability_due(life, since, **rules) is due


@pytest.mark.parametrize(
    ("life", "fast", "due"),
    [(0.49, False, True), (0.5, False, False), (0.85, True, True), (None, True, False)],
)
def test_when_the_pekka_uses_her_ability(life, fast, due):
    assert once_due("power_pekka", life, fast=fast) is due


def test_a_battle_with_abilities_by_life():
    game = BattleGame(squads=6)
    outcome = NightBattle(battle_hand(game, ability_by_life=True)).fight()
    assert (outcome.stars, outcome.stages, game.in_hand()) == (6, 2, [])
    first = [at for at, kind, _ in game.log if kind == "ground"][0]
    early = [slot for at, kind, slot in game.log if kind == "ability" and at - first < 14]
    # The giant in slot 3 is hurt on the picture of his card, the witches are well.
    assert set(early) <= {0, 3} and set(game.kinds("ability")) >= {1, 3, 4, 5, 6}
