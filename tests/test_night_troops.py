"""Other troops in the first stage of a night battle, against the offline game."""

import json
from collections import Counter

import numpy as np
import pytest
from night_battle_game import battle_hand, draw_card, fight
from night_troops_game import BOOSTS, CARTS, USUAL, TroopsGame, draw_life, draw_troop

from cocbot import night_troops, scaled
from cocbot.night_battle import NightBattle
from cocbot.night_cards import HERO, CardState, chosen, read_cards, slot_troop
from cocbot.night_config import TROOP_NAMES, WITCHES_AFTER_S
from cocbot.night_layout import TROOP_SWAPS
from cocbot.night_state import BATTLES_NAME, FILE_NAME, NightLog
from cocbot.night_swap import swap_button
from cocbot.night_tap import KINDS, NightError, allowed, check_point

MIXED = ("cannon_cart", "power_pekka", "boxer_giant", "bomber", "baby_dragon", "hog_glider")


def play(game: TroopsGame, path=None, **config):
    hand = battle_hand(game, **config)
    if path is not None:
        hand.memory = NightLog(path / FILE_NAME)
    battle = NightBattle(hand)
    outcome = battle.fight()
    assert (outcome.stars, outcome.stages, game.in_hand()) == (6, 2, [])
    return battle.record.line(), hand


PEKKAS = tuple("power_pekka" if name == "boxer_giant" else name for name in USUAL)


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


@pytest.mark.parametrize("closes_after", [1.5, 3.0, 3.5, 3.8])
def test_a_window_that_closes_late_is_waited_for(closes_after):
    """The last ones close after the limit for a card: the troop was changed all the same."""
    game = TroopsGame(closes_after=closes_after)
    line, hand = play(game, troops=CARTS)
    assert len(game.taken) == 4 and bool(game.kinds("closed")) is (closes_after > 3.4)
    assert (line["army"], line["army_failed"]) == (list(CARTS), {}) and not hand.army_unsure


@pytest.mark.parametrize(
    "fault", [{"fault": "no_window"}, {"opens_after": 4.3}, {"opens_after": 6}]
)
def test_after_a_window_that_did_not_open_no_other_card_is_changed(fault):
    """It may still come, and would give this card the troop of the next one."""
    game = TroopsGame(**fault)
    line, hand = play(game, troops=MIXED)
    assert game.swaps() == [1] and game.taken == [] and line["army"] == list(USUAL)
    failed = line["army_failed"]
    assert failed.pop("1") == night_troops.NOT_OPEN and hand.army_unsure
    assert set(failed) == {"2", "4", "5", "6"}
    assert set(failed.values()) == {"the window of another card may still come"}


def test_a_window_that_opens_in_time_is_used():
    game = TroopsGame(opens_after=3.0)
    line, _ = play(game, troops=MIXED)
    assert line["army"] == list(MIXED) and line["army_failed"] == {}


@pytest.mark.parametrize("fault", ["flash", "moves"])
def test_a_troop_is_only_taken_in_a_window_that_stands_still(fault):
    game = TroopsGame(fault=fault)
    line, hand = play(game, troops=CARTS)
    assert game.taken == [] and "take_troop" not in hand.tapper.sent
    assert set(line["army_failed"].values()) == {"the window did not stand still"}


def test_all_changes_together_have_a_limit():
    game = TroopsGame(fault="stays")
    line, _ = play(game, troops=("drop_ship",) * 6)
    begun = [at for at, kind, _ in game.log if kind == "card"][: len(game.swaps())]
    assert game.swaps() == [1, 2, 3, 4, 5] and line["army_failed"]["6"] == "no time left"
    assert begun[-1] - begun[0] <= night_troops.ALL_S - night_troops.CARD_S
    # Not the other limit, the start of the battle.
    down = next(at for at, kind, _ in game.log if kind == "ground")
    assert down - game.log[0][0] < night_troops.STARTS_S - night_troops.LEFT_S


def test_slow_changes_and_refusals_do_not_end_a_running_battle():
    """The header cannot be read right after a deployment that lasted nearly a minute."""

    class Blank(TroopsGame):
        blank = 0

        def screenshot(self):
            frame = super().screenshot()
            if self.stage == 1 and self.complete_at and self.clock() - self.complete_at < 4:
                self.blank += 1
                frame[5:62, 520:680] = 60
            return frame

    tries = Counter()

    def refuses(stage, slot, point):
        tries[stage, slot] += 1
        return stage == 1 and tries[stage, slot] <= 4

    game = Blank(closes_after=3.9, refuses=refuses)
    opened = game.opened
    hand = battle_hand(game, troops=MIXED)
    battle = NightBattle(hand)
    outcome = battle.fight()
    assert (outcome.stars, outcome.stages) == (6, 2) and game.blank
    down = [at for at, kind, _ in game.log if kind == "ground"][6]
    assert down - opened > 50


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
def carts_tapped(line):
    return sorted((a["slot"], a["stage"]) for a in line["abilities"] if a["slot"] in (1, 2, 4, 5))


ONCE = [(1, 1), (1, 2), (2, 1), (4, 1), (4, 2), (5, 1), (5, 2)]


def test_a_cart_that_was_chosen_is_known_without_a_second_look(monkeypatch):
    monkeypatch.setattr("cocbot.night_placing.read_troops", lambda frame, slots: {})
    monkeypatch.setattr("cocbot.night_battle.read_troops", lambda frame, slots: {})
    line, _ = play(TroopsGame(), troops=CARTS)
    assert carts_tapped(line) == ONCE and line["army"] == list(CARTS)


@pytest.mark.parametrize("read_later", [True, False])
def test_a_cart_that_is_not_read_in_the_hand_is_tapped_once(monkeypatch, read_later):
    monkeypatch.setattr("cocbot.night_placing.read_troops", lambda frame, slots: {})
    if not read_later:
        monkeypatch.setattr("cocbot.night_battle.read_troops", lambda frame, slots: {})
    # Not due and no usual army: nobody looks at the cards before the battle.
    game = TroopsGame(army=dict(enumerate(CARTS, 1)))
    # Without ``troops`` only the later look at the card says that it is a cart.
    line, _ = play(game) if read_later else play(game, troops=CARTS, troops_every=3)
    assert read_later or line["army_plan"] == "usual"
    assert carts_tapped(line) == ONCE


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
    # Squad 2 falls between the stages.
    assert carts_tapped(line) == ONCE
    assert sorted(s for s in game.kinds("ability") if s in (1, 2, 4, 5)) == [s for s, _ in ONCE]


def test_the_pekkas_go_first_and_the_witches_behind_them():
    game = TroopsGame()
    line, hand = play(game, troops=PEKKAS)
    assert line["army"] == list(PEKKAS) and not hand.army_unsure
    down = [(at, what[0]) for at, kind, what in game.log if kind == "ground"]
    assert [slot for _, slot in down[:7]] == [3, 6, HERO, 1, 2, 4, 5]
    assert down[3][0] - down[2][0] >= WITCHES_AFTER_S
    # In the second stage too, as many of them as are left.
    second = [slot for _, slot in down[7:]]
    assert set(second[: second.index(1)]) == {HERO, 3, 6} & set(second)


def test_the_witches_wait_longer_in_every_second_battle(tmp_path):
    waits = []
    for _ in range(4):
        game = TroopsGame()
        line, _ = play(game, tmp_path, witches_after_s=6.0, witches_every=2)
        down = [(at, what[0]) for at, kind, what in game.log if kind == "ground"]
        gaps = [b[0] - a[0] for a, b in zip(down, down[1:], strict=False)]
        front = [slot for _, slot in down[:3]]
        assert HERO in front and not {1, 2, 4, 5} & set(front)
        assert (gaps[2] >= 6.0) is (line["witches_wait_s"] == 6.0)
        assert line["witches_gap_s"] >= line["witches_wait_s"]
        # Once: not between the witches, and not in the second stage.
        assert all(gap < 6.0 for gap in gaps[3:6])
        waits.append(line["witches_wait_s"])
    assert waits == [WITCHES_AFTER_S, 6.0] * 2


def test_no_long_wait_behind_a_front_that_did_not_land(tmp_path):
    game = TroopsGame()
    landed = lambda: any(kind == "ground" for _, kind, _ in game.log)  # noqa: E731
    game.refuses = lambda stage, slot, point: slot in (3, 6, HERO) and not landed()
    line, hand = play(game, tmp_path, witches_after_s=6.0, witches_every=1)
    assert next(what[0] for _, kind, what in game.log if kind == "ground") not in (3, 6, HERO)
    # Nothing to compare, and it does not count as a battle of either kind.
    assert line["witches_wait_s"] is None and line["witches_gap_s"] is None


@pytest.mark.parametrize(("life", "stages"), [(0.45, [1, 2]), (0.95, []), (None, [])])
def test_a_pekka_overcharges_once_per_stage_and_only_when_hurt(monkeypatch, life, stages):
    monkeypatch.setattr("cocbot.night_battle.card_life", lambda frame, slot: life)
    line, _ = play(TroopsGame(), troops=PEKKAS, ability_by_life=True)
    used = [(a["slot"], a["stage"]) for a in line["abilities"]]
    assert [stage for slot, stage in used if slot == 3] == stages
    assert [stage for slot, stage in used if slot == 6] == stages
    assert {1, 4, 5} <= {slot for slot, _ in used}


def test_a_mortar_without_a_target_becomes_a_cart_again():
    """Four of them stood idle for a minute on 28.12.2026: no star."""
    game = TroopsGame(army=dict(enumerate(CARTS, 1)), idle_after=5.0)
    line, _ = play(game)
    first = [slot for slot, stage in carts_tapped(line) if stage == 1]
    # Mortar, cart: not a third tap, for a cart always finds its way.
    assert first == [1, 1, 2, 2, 4, 4, 5, 5]
    assert set(game.kinds("ability")) >= {1, 2, 4, 5}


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


@pytest.mark.parametrize("name", TROOP_NAMES)
def test_a_survivor_of_any_troop_waits_in_the_hand(name):
    """Its life bar covers a part of the face: a P.E.K.K.A stayed in the hand for it."""
    frame = fight("second_eight.png").copy()
    for slot in (1, 6):
        draw_troop(frame, slot, name, "hand")
        draw_life(frame, slot)
    cards = read_cards(frame)
    assert {cards[1], cards[6]} == {CardState.READY}
    dim = (frame * 0.5).astype(np.uint8)
    assert CardState.READY not in read_cards(dim).values()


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
        if place == 0:
            survivor = frame.copy()
            draw_life(survivor, 1)
            assert read_cards(survivor)[1] is CardState.READY
        # Under an open window nothing is read as a card in the hand.
        dim = (frame * 0.5).astype(np.uint8)
        assert read_cards(dim)[1] not in (CardState.READY, CardState.PLACED)
    assert seen == [(state, "power_pekka") for state in ("ready", "placed", "dead")]
