"""A base that leaves no place on the usual side of the first stage."""

import math

import pytest
from frames import DATA_DIR
from night_battle_game import BattleGame, battle_hand, fight

from cocbot import night_placing
from cocbot.geometry import Point
from cocbot.images import read_image
from cocbot.night_battle import NightBattle
from cocbot.night_first import elsewhere, free, on_button
from cocbot.night_layout import POTION_X
from cocbot.night_tap import allowed
from cocbot.night_vision import boost_window


@pytest.mark.parametrize("name", ["scout_a.jpg", "scout_b.jpg", "scout_c.jpg"])
def test_the_largest_free_part_of_the_floor(name):
    frame = fight(name)
    places, away = elsewhere(frame), free(frame)
    assert len(places) >= 3
    for at in places:
        assert away[at.y, at.x] >= 26 and not on_button(at) and allowed("ground", at)
        assert any(0 < math.dist((at.x, at.y), (p.x, p.y)) < 35 for p in places)


def test_everybody_goes_down_when_the_only_place_is_under_the_button(monkeypatch):
    """Battles 1401 and 1464 of 28.12.2026: not one troop was placed, 0 stars."""
    monkeypatch.setattr(night_placing, "first_places", lambda *_: ([Point(385, 545)], []))
    monkeypatch.setattr(night_placing, "elsewhere", lambda _: [Point(200, 480), Point(224, 500)])
    game = BattleGame()
    outcome = NightBattle(battle_hand(game)).fight()
    assert (outcome.stages, game.in_hand()) == (2, [])


def test_the_place_under_the_button_serves_once_the_battle_began(monkeypatch):
    monkeypatch.setattr(night_placing, "first_places", lambda *_: ([Point(385, 545)], []))
    monkeypatch.setattr(night_placing, "elsewhere", lambda _: [])
    game = BattleGame(maps=("scout_a.jpg", "second_a.jpg"))
    game.refused = lambda slot, point: False
    NightBattle(battle_hand(game)).fight()
    ground = [at for at, kind, _ in game.log if kind == "ground"]
    assert ground and ground[0] - game.log[0][0] >= 0 and game.stage == 2


def test_the_army_is_not_split_when_only_one_usual_place_is_left(monkeypatch):
    """Battle 1284 of 27.12.2026: one place at the left and one at the right."""
    usual = [Point(200, 480)], [Point(960, 440)]
    monkeypatch.setattr(night_placing, "first_places", lambda *_: usual)
    monkeypatch.setattr(night_placing, "elsewhere", lambda _: [Point(940, 460), Point(916, 470)])
    game = BattleGame()
    NightBattle(battle_hand(game)).fight()
    assert [point.x for _, point in game.kinds("ground")][:6] == [200] * 6


def test_the_gap_beside_boost_army_is_kept_off():
    """Live 1.1.2027, twice in 891 battles: the tap opened "Boost Troops and Spells?"."""
    for at in (Point(335, 535), Point(337, 540), Point(240, 560), Point(385, 545)):
        assert on_button(at)
    for at in (Point(326, 526), Point(300, 515), Point(240, 592), Point(560, 560)):
        assert not on_button(at)


def test_the_question_for_a_potion_is_closed_by_its_x(monkeypatch):
    window = read_image(DATA_DIR / "night" / "boost_army.webp")
    assert boost_window(window) and not boost_window(fight("scout_b.jpg"))
    assert allowed("boost_close", POTION_X)
    assert not allowed("boost_close", Point(597, 456))  # the blue button
    game = BattleGame()
    shown = iter([True])
    monkeypatch.setattr(night_placing, "boost_window", lambda _: next(shown, False))
    taps = []
    hand = battle_hand(game)
    tap = hand.tapper.tap

    def spy(kind, point, *rest, **more):
        taps.append((kind, point))
        return None if kind == "boost_close" else tap(kind, point, *rest, **more)

    monkeypatch.setattr(hand.tapper, "tap", spy)
    outcome = NightBattle(hand).fight()
    assert taps.count(("boost_close", POTION_X)) == 1 and outcome.stages == 2


def test_a_place_that_opened_the_question_is_not_tried_again(monkeypatch):
    bad, good = Point(200, 480), Point(224, 500)
    monkeypatch.setattr(night_placing, "first_places", lambda *_: ([bad, good], []))
    monkeypatch.setattr(night_placing, "elsewhere", lambda _: [Point(248, 480)])
    game = BattleGame()
    hand = battle_hand(game)
    tap, open_window, ground = hand.tapper.tap, [], []

    def spy(kind, point, *rest, **more):
        if kind == "boost_close":
            return open_window.clear()
        if kind == "ground":
            ground.append(point)
            if point == bad:
                return open_window.append(1)
        return tap(kind, point, *rest, **more)

    monkeypatch.setattr(hand.tapper, "tap", spy)
    monkeypatch.setattr(night_placing, "boost_window", lambda _: bool(open_window))
    assert NightBattle(hand).fight().stages == 2
    assert ground.count(bad) == 1 and not open_window
