"""The look at the own army before an attack of the war, with a number that is covered."""

from types import SimpleNamespace

import pytest
from test_war_attack import AttackDesk
from war_attack_game import WarAttackGame

from cocbot import war_army
from cocbot.ranked_look import SPELLS, RankedArmy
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


FULL = RankedArmy((5, 5), (320, 320), (11, 11))
LESS = RankedArmy((5, 5), (300, 320), (11, 11))
NO_SPELLS = RankedArmy((5, 5), (320, 320), None)
NO_HEROES = RankedArmy(None, (320, 320), (11, 11))


def counts(monkeypatch, seen):
    """What ``_counts`` says, and after how long; ``seen(look, seconds)``: the army each look
    reads, None when the editor is not shown."""
    now, looks = [0.0], [0]

    def screenshot():
        now[0] += 0.2
        looks[0] += 1
        return seen(looks[0], now[0])

    def sleep(seconds):
        now[0] += seconds
        assert now[0] < 100, "it never ends"

    look = war_army.ArmyLook.__new__(war_army.ArmyLook)
    look._clock, look._sleep, look._halt = lambda: now[0], sleep, lambda: False
    look._device = SimpleNamespace(screenshot=screenshot)
    look._is = lambda frame, _screen: frame is not None
    monkeypatch.setattr(war_army, "army_counts", lambda frame: frame)
    monkeypatch.setattr(war_army, "castle_fill", lambda _frame: war_army.Fill.UNKNOWN)
    return look._counts(), now[0]


@pytest.mark.parametrize(
    "pair", [(FULL, NO_SPELLS), (NO_HEROES, NO_SPELLS), (LESS, NO_SPELLS), (None, NO_SPELLS)]
)
def test_looks_that_never_agree_end_it(monkeypatch, pair):
    army, seconds = counts(monkeypatch, lambda look, _seconds: pair[look % 2])
    assert army is None and 34 <= seconds < 36


def test_a_short_look_at_something_else_does_not_end_the_wait(monkeypatch):
    def seen(_look, seconds):
        return FULL if seconds > 14 else None if 12 < seconds < 13 else NO_SPELLS

    army, seconds = counts(monkeypatch, seen)
    assert army == FULL and seconds < 16


def test_an_editor_that_is_not_shown_ends_it_soon(monkeypatch):
    army, seconds = counts(monkeypatch, lambda _look, _seconds: None)
    assert army is None and 8 <= seconds < 10
