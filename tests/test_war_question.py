"""The questions of a war between "Attack!" of the base and the battle (seen on 29.12.2026)."""

import pytest
from test_war_attack import AttackDesk
from war_attack_game import WarAttackGame

from cocbot.errors import SessionLocked
from cocbot.war_attack import WarSearch
from cocbot.war_files import TargetCode


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return AttackDesk(tmp_path, monkeypatch)


@pytest.mark.parametrize("way", [("stars",), ("stars", "window", "confirm"), ("stars", "confirm")])
def test_a_base_with_stars_is_attacked_and_every_question_answered_at_once(desk, way):
    game = WarAttackGame(way=way)
    assert desk.attack(game) is TargetCode.ATTACKED and desk.exit == 0
    assert (game.struck, game.place) == (1, "village") and len(game.battle.deployed) > 20
    assert len(game.answered) == sum(step != "window" for step in way)
    assert game.answered[-1] - game.answered[0] < 10


def test_a_second_question_that_does_nothing_is_cancelled_like_the_first(desk):
    game = WarAttackGame(slow="confirm", way=("stars", "confirm"), lag=9999)
    assert desk.attack(game) is TargetCode.NOT_ATTACKED
    assert (len(game.answered), game.pressed, game.place) == (1, 2, "village")


def test_a_question_about_the_stars_that_does_nothing_is_cancelled(desk):
    game = WarAttackGame(slow="stars", way=("stars",), lag=9999)
    assert desk.attack(game) is TargetCode.NOT_ATTACKED
    assert (game.pressed, game.place) == (2, "village") and desk.note.begun is False


WAYS = [("confirm",), ("stars", "confirm")]


@pytest.mark.parametrize("way", WAYS)
def test_a_stop_at_the_last_question_is_obeyed(desk, monkeypatch, way):
    game = WarAttackGame(way=way)
    begin = WarSearch.__init__

    def init(self, *args, halt, **kwargs):
        begin(self, *args, halt=lambda: halt() or game.place == "confirm", **kwargs)

    monkeypatch.setattr(WarSearch, "__init__", init)
    assert desk.attack(game) is not TargetCode.ATTACKED
    assert not game.fought and desk.note.begun is False and game.place == "village"


@pytest.mark.parametrize("way", WAYS)
def test_a_session_locked_at_the_last_question_uses_up_no_attack(desk, way):
    game = WarAttackGame(way=way)
    look, locked = game.screenshot, []

    def screenshot():
        frame = look()
        if game.place == "confirm" and not locked:
            locked.append(True)
            raise SessionLocked("locked")
        return frame

    game.screenshot = screenshot
    try:
        desk.attack(game)
    except SessionLocked:
        pass
    assert locked and not game.fought and desk.note.begun is False
