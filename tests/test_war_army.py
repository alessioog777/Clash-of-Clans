"""The look at the own army before an attack of the war, with a number that is covered."""

import pytest
from test_war_attack import AttackDesk
from war_attack_game import WarAttackGame

from cocbot.ranked_look import SPELLS
from cocbot.war_files import TargetCode


def covered(game: WarAttackGame, seconds: float) -> WarAttackGame:
    """The sign "no connection" lies on the spells of the editor for so long."""
    look, since = game.screenshot, []

    def screenshot():
        frame = look()
        if game.place == "editor":
            since.append(game.clock.now)
            if game.clock.now - since[0] < seconds:
                frame = frame.copy()
                at = SPELLS
                frame[at.y : at.y + at.h, at.x : at.x + at.w] = (50, 60, 70)
        return frame

    game.screenshot = screenshot
    game.editor_seen = since
    return game


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return AttackDesk(tmp_path, monkeypatch)


def test_a_number_that_is_covered_for_a_while_is_waited_for(desk):
    game = covered(WarAttackGame(), 12.0)
    assert desk.attack(game) is TargetCode.ATTACKED
    assert 12 <= game.editor_seen[-1] - game.editor_seen[0] < 16


def test_a_number_that_stays_covered_lets_nothing_begin(desk):
    game = covered(WarAttackGame(), 1000.0)
    assert desk.attack(game) is TargetCode.NOT_ATTACKED
    assert (game.struck, game.place) == (0, "village")
    assert 30 <= game.editor_seen[-1] - game.editor_seen[0] < 34


def test_an_army_that_is_not_full_is_not_waited_for(desk):
    game = covered(WarAttackGame(army_full=False), 0.0)
    assert desk.attack(game) is TargetCode.ARMY_NOT_FULL
    assert game.editor_seen[-1] - game.editor_seen[0] < 8
