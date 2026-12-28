"""Whole night battles against the offline game."""

import pytest
from night_battle_game import RED_LEFT, BattleGame, battle_hand, fight

from cocbot import night_placing
from cocbot.geometry import Point
from cocbot.night_battle import NightBattle
from cocbot.night_cards import HERO, CardState
from cocbot.night_ground import further_out, inset
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_second import clearance
from cocbot.night_swap import hero_life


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


def test_no_witch_stays_alone_when_the_front_is_refused():
    """Battle 1283 of 27.12.2026: the giants and the hero were refused, the witches stood alone
    for 14 s and two of them fell."""
    out = []

    def refuses(stage, slot, point):
        return stage == 1 and slot in (3, HERO) and not out

    game = BattleGame()

    def refuse(stage, slot, point):
        if refuses(stage, slot, point):
            return True
        out.append(slot)
        return False

    game.refuses = refuse
    outcome, _ = play(game)
    assert outcome.stages == 2 and order(game)[:4] == [1, 3, HERO, 2]
    assert game.kinds("ground")[1][1] == game.kinds("ground")[0][1]


def test_the_giant_does_not_wait_with_his_ability():
    game = BattleGame()
    battle = NightBattle(battle_hand(game))
    cards = dict.fromkeys((1, 2, 3, 4, 5, 6), CardState.PLACED)
    battle._stage.front = {HERO, 3, 6}
    assert battle._late(cards) == {4, 5}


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


def test_the_first_stage_takes_another_side_when_the_lower_left_has_no_room():
    """Battles 970 and 977 of 27.12.2026: not one troop went down."""
    for name in RED_LEFT:
        game = BattleGame(maps=(f"{name}.jpg", "second_a.jpg"))
        outcome, _ = play(game)
        assert (outcome.stages, game.in_hand()) == (2, []), name
        assert game.kinds("refused") == [] and game.kinds("changed") == []


def test_a_refused_point_of_the_first_stage_is_not_tried_again():
    """Neither with the next troop nor when a troop is tried again later."""
    game = BattleGame(refuses=lambda stage, slot, _: stage == 1 and slot in (HERO, 4))
    play(game)
    refused = [point for _, point in game.kinds("refused")]
    assert len(refused) >= 15 and len(set(refused[:15])) == 15


def test_a_later_round_goes_where_the_first_troops_went():
    """The own troops on the field must not send the rest to the other side of the base."""
    tries: list[Point] = []

    def refuses(stage, slot, point):
        if (stage, slot) != (1, 4):
            return False
        tries.append(point)
        return len(tries) <= 6

    game = BattleGame(refuses=refuses)
    play(game)
    landed = [point for slot, point in game.kinds("ground") if slot != 4]
    assert len(tries) == 7 and tries[6] in landed[:6]


def test_a_chosen_card_is_not_tapped_again():
    """Until the battle begins the second tap could open "Change Troops"."""
    game = BattleGame(refuses=lambda stage, slot, _: (stage, slot) == (1, 3))
    play(game)
    begun = next(i for i, (_, kind, _) in enumerate(game.log) if kind == "ground")
    before = [slot for _, kind, slot in game.log[:begun] if kind == "card"]
    assert len(game.kinds("refused")) >= 2 and before.count(3) == 1


def open_window(game: BattleGame, slot: int) -> None:
    """The game opens the window after the first tap on this card."""
    inner = game.tap

    def tap(point: Point) -> None:
        first = slot not in game.kinds("card")
        inner(point)
        if first and slot in game.kinds("card"):
            game.changing = slot

    game.tap = tap


def test_the_window_change_troops_is_closed_and_is_no_refusal():
    game = BattleGame()
    open_window(game, 3)
    outcome, hand = play(game)
    assert outcome.stages == 2 and game.kinds("closed") == [3]
    assert game.kinds("changed") == [] and game.kinds("refused") == []
    assert order(game)[:6] == [3, HERO, 1, 2, 4, 5]
    assert hand.army_unsure


def test_a_window_that_is_open_later_is_closed_too():
    """Battle 970: it stayed open for the whole battle."""
    game = BattleGame()
    game.changing = 5
    play(game)
    assert game.kinds("closed") == [5] and game.in_hand() == []


def test_a_squad_with_a_count_is_placed_completely():
    """Battle 971: a count that fell was taken for a refusal, and the last ones stayed."""
    game = BattleGame(counts={1: 4, 4: 4}, speed_from=0.0)
    outcome, hand = play(game)
    assert outcome.stages == 2 and game.kinds("refused") == []
    first = order(game)[:12]
    assert first == [3, HERO, 1, 1, 1, 1, 2, 4, 4, 4, 4, 5]
    down = game.kinds("ground")[:12]
    assert len({point for slot, point in down if slot == 1}) == 1
    # They are not what the army should be.
    assert hand.army_unsure


def test_a_squad_with_a_count_goes_elsewhere_when_its_point_is_refused():
    game = BattleGame(counts={4: 4})
    spots: list[Point] = []

    def refuses(stage, slot, point):
        if (stage, slot) != (1, 4):
            return False
        spots.append(point)
        return point == spots[0]

    game.refuses = refuses
    play(game)
    assert len(game.kinds("refused")) == 1 and order(game).count(4) >= 4


def test_the_wanted_army_is_not_checked_again():
    game = BattleGame()
    _, hand = play(game)
    assert not hand.army_unsure


def test_the_second_stage_stays_on_one_side_when_it_has_few_places(monkeypatch):
    """Battle 1004 of 27.12.2026: five places at the left for seven troops."""
    left, right = [Point(420, 500), Point(456, 517)], [Point(800, 480), Point(840, 460)]
    monkeypatch.setattr(night_placing, "second_places", lambda _: (left, right))
    game = BattleGame()
    play(game)
    used = {point for _, point in game.kinds("ground")[6:]}
    assert used == set(left)


def test_the_second_stage_goes_to_the_other_side_when_one_is_refused(monkeypatch):
    left, right = [Point(420, 500), Point(456, 517)], [Point(800, 480), Point(840, 460)]
    monkeypatch.setattr(night_placing, "second_places", lambda _: (left, right))
    game = BattleGame(refuses=lambda stage, _, point: stage == 2 and point.x < 600)
    outcome, _ = play(game)
    assert outcome.stages == 2 and game.in_hand() == []
    assert {point for _, point in game.kinds("refused")} == set(left)


@pytest.mark.parametrize(
    ("card", "on", "swapped"),
    [
        ("hero_low", True, [2]),
        ("hero_nearly_dead", True, [2]),
        ("hero_hurt", True, []),
        ("hero_full_chosen", True, []),  # full life, his card a little higher
        ("hero_low", False, []),
    ],
)
def test_a_machine_with_little_life_is_changed_for_the_copter(card, on, swapped):
    game = BattleGame(hero_card=card)
    outcome, hand = play(game, swap_hero=on)
    assert (outcome.stars, outcome.stages, game.in_hand()) == (6, 2, [])
    assert game.kinds("copter") == swapped and game.kinds("closed") == []
    assert not hand.army_unsure


@pytest.mark.parametrize("card", ["hero_low", "hero_hurt", "hero_full_chosen"])
def test_every_machine_is_changed_when_it_is_wanted(card):
    game = BattleGame(hero_card=card)
    cfg = {"swap_hero": True, "swap_below": 1.0}
    outcome, hand = play(game, **cfg)
    assert (outcome.stars, outcome.stages, game.in_hand()) == (6, 2, [])
    assert game.kinds("copter") == [2] and game.kinds("closed") == []
    assert not hand.army_unsure


def test_the_life_of_the_hero_is_read():
    seen = {}
    for name in ("hero_low", "hero_hurt", "bar_hand"):
        frame = fight("second_a.jpg").copy()
        picture = fight(f"{name}.png")
        x = 110 if name == "bar_hand" else 118
        frame[606:750, x : x + picture.shape[1]] = picture
        seen[name] = hero_life(frame)
    assert seen["bar_hand"] is None
    assert 0.2 < seen["hero_low"] < 0.4 and 0.7 < seen["hero_hurt"] < 0.9


@pytest.mark.parametrize("name", ["scout_a.jpg", "scout_b.jpg", "scout_c.jpg"])
def test_boost_heroes_is_never_tapped_when_everything_is_refused(name):
    """Battles 1031, 1401 and 1464: some 30 troops were not placed. The game fails the test
    at a tap on the button."""
    tries = []
    game = BattleGame(maps=(name, "second_a.jpg"))
    game.refuses = lambda stage, slot, point: (
        stage == 1 and (tries.append(point) or len(tries) < 60)
    )
    play(game)
    assert len(tries) >= 60
