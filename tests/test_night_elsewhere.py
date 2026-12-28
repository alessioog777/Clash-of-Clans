"""A base that leaves no place on the usual side of the first stage."""

import math

import pytest
from night_battle_game import BattleGame, battle_hand, fight

from cocbot import night_placing
from cocbot.geometry import Point
from cocbot.night_battle import NightBattle
from cocbot.night_first import elsewhere, free, on_button
from cocbot.night_tap import allowed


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
