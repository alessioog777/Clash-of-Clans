"""Other troops in the first stage of a night battle, against the offline game."""

import json

import numpy as np
import pytest
from night_battle_game import battle_hand, draw_card, fight
from night_troops_game import BOOSTS, CARTS, USUAL, TroopsGame, draw_troop

from cocbot import night_troops, scaled
from cocbot.night_battle import NightBattle
from cocbot.night_cards import HERO, CardState, chosen, read_cards, slot_troop
from cocbot.night_config import TROOP_NAMES
from cocbot.night_layout import TROOP_SWAPS
from cocbot.night_state import BATTLES_NAME, FILE_NAME, NightLog
from cocbot.night_swap import swap_button
from cocbot.night_tap import KINDS, NightError, allowed, check_point


def play(game: TroopsGame, path=None, **config):
    hand = battle_hand(game, **config)
    if path is not None:
        hand.memory = NightLog(path / FILE_NAME)
    battle = NightBattle(hand)
    outcome = battle.fight()
    assert (outcome.stars, outcome.stages, game.in_hand()) == (6, 2, [])
    return battle.record.line(), hand


# -- the change -----------------------------------------------------------------------
def test_only_the_cards_that_differ_are_changed(tmp_path):
    game = TroopsGame()
    line, hand = play(game, tmp_path, troops=CARTS)
    assert game.taken == [(slot, "cannon_cart") for slot in (1, 2, 4, 5)]
    assert game.swaps() == [1, 2, 4, 5] and game.kinds("closed") == []
    assert (line["army"], line["army_plan"], line["army_failed"]) == (list(CARTS), "troops", {})
    first = next(at for at, kind, _ in game.log if kind == "ground")
    assert first - game.log[0][0] < 25
    # This is the wanted army: it is not put back before the next battle.
    assert not hand.army_unsure
    text = (tmp_path / BATTLES_NAME).read_text(encoding="utf-8")
    assert json.loads(text)["army"] == list(CARTS)


def test_every_troop_can_be_chosen_and_fights():
    for army in (TROOP_NAMES[:6], TROOP_NAMES[6:]):
        game = TroopsGame()
        line, _ = play(game, troops=army)
        assert line["army"] == list(army) and line["army_failed"] == {}
        down = [slot for slot, _ in game.kinds("ground")][:7]
        assert sorted(down) == [0, 1, 2, 3, 4, 5, 6]


def test_the_wanted_army_is_there_already():
    game = TroopsGame(army=dict(enumerate(CARTS, 1)))
    line, hand = play(game, troops=CARTS)
    assert game.swaps() == [] and line["army"] == list(CARTS) and not hand.army_unsure


@pytest.mark.parametrize(
    ("fault", "why"),
    [
        ({"fault": "no_window"}, "did not open"),
        ({"fault": "stays"}, "stayed open"),
        ({"fault": "wrong"}, "shows bomber"),
        ({"missing": "cannon_cart"}, "not in the window"),
    ],
)
def test_a_change_that_fails_does_not_stop_the_battle(fault, why):
    game = TroopsGame(**fault)
    line, hand = play(game, troops=CARTS)
    assert set(line["army_failed"]) == {"1", "2", "4", "5"}
    assert all(why in text for text in line["army_failed"].values())
    shown = "bomber" if fault.get("fault") == "wrong" else "night_witch"
    assert line["army"] == [shown, shown, "boxer_giant", shown, shown, "boxer_giant"]
    # Each card once; the army is checked before the next battle.
    assert game.swaps() == [1, 2, 4, 5] and hand.army_unsure


def test_a_window_that_closes_late_is_waited_for():
    game = TroopsGame(closes_after=1.5)
    line, hand = play(game, troops=CARTS)
    assert len(game.taken) == 4 and game.kinds("closed") == []
    assert line["army_failed"] == {} and not hand.army_unsure


def test_no_change_begins_when_the_time_runs_out():
    game = TroopsGame(fault="slow")
    line, _ = play(game, troops=CARTS)
    assert line["army_failed"] and "no time left" in line["army_failed"].values()
    swaps = [at for at, kind, _ in game.log if kind == "card"][: len(game.swaps())]
    assert all(at - game.opened < night_troops.STARTS_S for at in swaps)


def test_the_last_seconds_are_never_used(monkeypatch):
    monkeypatch.setattr(night_troops, "STARTS_S", 15.0)
    game = TroopsGame()
    line, _ = play(game, troops=CARTS)
    assert game.swaps() == [] and set(line["army_failed"].values()) == {"no time left"}


def test_off_by_default_and_never_on_a_wide_screen(monkeypatch):
    game = TroopsGame()
    line, hand = play(game)
    assert game.swaps() == [] and hand.memory._data.troop_battles == 0
    assert line["army"] == list(USUAL) and line["army_plan"] == ""
    monkeypatch.setattr(scaled, "wide", lambda: True)
    hand = battle_hand(game, troops=CARTS, troops_every=2)
    battle = NightBattle(hand)

    def never():
        raise AssertionError("looked at the cards")

    night_troops.change_troops(hand, never, never, battle.record)
    assert hand.memory._data.troop_battles == 0 and battle.record.army_plan == ""


def test_a_tap_that_takes_a_troop_never_reaches_a_boost_button():
    for x in range(0, 1200, 3):
        for boost in BOOSTS:
            for y in range(boost.y, boost.y + boost.h, 3):
                with pytest.raises(NightError):
                    check_point("take_troop", type(boost.center())(x, y))
    assert night_troops.TAKE_Y < min(boost.y for boost in BOOSTS)
    for button in TROOP_SWAPS:
        assert allowed("swap_troop", button.center())
    assert KINDS["swap_troop"].budget >= 6 * 6


# -- every n-th battle ----------------------------------------------------------------
def test_the_wanted_army_fights_every_second_battle(tmp_path):
    """The cards of the last battle are still there in the next one."""
    army, seen = dict(enumerate(USUAL, 1)), []
    for _ in range(4):
        game = TroopsGame(army=army)
        line, _ = play(game, tmp_path, troops=CARTS, troops_usual=USUAL, troops_every=2)
        seen.append((line["army_plan"], tuple(line["army"])))
    assert seen == [("usual", USUAL), ("troops", CARTS)] * 2


def test_without_a_usual_army_the_cards_stay():
    game = TroopsGame()
    line, _ = play(game, troops=CARTS, troops_every=3)
    assert game.swaps() == [] and (line["army_plan"], line["army"]) == ("usual", list(USUAL))


# -- the fight with other troops ------------------------------------------------------
@pytest.mark.parametrize("by_life", [False, True])
def test_a_cannon_cart_changes_its_mode_once_per_stage(by_life):
    game = TroopsGame(army=dict(enumerate(CARTS, 1)))
    line, _ = play(game, ability_by_life=by_life)
    down = {}
    for at, kind, what in game.log:
        if kind == "ground":
            down[what[0]] = at
        elif kind == "ability" and what in (1, 2, 4, 5):
            assert at - down[what] >= 2.0
    carts = [(a["slot"], a["stage"]) for a in line["abilities"] if a["slot"] in (1, 2, 4, 5)]
    # Squad 2 falls between the stages.
    assert sorted(carts) == [(1, 1), (1, 2), (2, 1), (4, 1), (4, 2), (5, 1), (5, 2)]
    assert [s for s in game.kinds("ability") if s in (1, 2, 4, 5)] == [s for s, _ in carts]


@pytest.mark.parametrize("name", TROOP_NAMES)
@pytest.mark.parametrize(
    ("state", "expected"),
    [("hand", "ready"), ("field", "placed"), ("used", "used"), ("dead", "dead")],
)
def test_the_state_of_a_card_with_any_troop(name, state, expected):
    frame = fight("second_a.jpg").copy()
    for slot in (HERO, 1, 2, 4, 5):
        draw_card(frame, slot, state)
        if slot:
            draw_troop(frame, slot, name, state)
    cards = read_cards(frame)
    assert {cards[slot] for slot in (1, 2, 4, 5)} == {CardState(expected)}
    if state == "hand":
        assert {slot_troop(frame, slot) for slot in (1, 2, 4, 5)} == {name}


def test_the_pictures_of_a_change_in_the_game():
    """28.12.2026: the P.E.K.K.A was chosen for card 1, went down and fell."""
    strip = fight("cards_pekka.png")
    seen = []
    for place in range(3):
        frame = fight("second_a.jpg").copy()
        frame[606:750, 215:299] = strip[:, 84 * place : 84 * (place + 1)]
        seen.append((read_cards(frame)[1], slot_troop(frame, 1)))
        assert swap_button(frame, TROOP_SWAPS[0]) is (place == 0)
        assert place > 0 or chosen(frame, 1)
        # Under an open window nothing is read as a card in the hand.
        dim = (frame * 0.5).astype(np.uint8)
        assert read_cards(dim)[1] not in (CardState.READY, CardState.PLACED)
    assert seen == [(state, "power_pekka") for state in ("ready", "placed", "dead")]
