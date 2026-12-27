from dataclasses import dataclass, field

import pytest
from fakes import FakeClock
from frames import SIZE, data
from night_game import inside, make_hand

from cocbot import night_attack
from cocbot.night_attack import NightAttacker
from cocbot.night_battle import BattleOutcome
from cocbot.night_config import NightConfig
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_state import NightLog
from cocbot.night_tap import KINDS

PICTURES = {"village": "village.jpg", "start": "start.png", "bonus": "bonus.png"}


@dataclass
class Lobby:
    """The windows around the battles; the battle itself is ``fight``."""

    outcomes: list[BattleOutcome] = field(default_factory=list)
    counter: tuple[int, int] | None = (1, 9)
    # The counter is not there at all: the bonus of the day is earned.
    gone: bool = False
    bonus_after: int = 0
    place: str = "village"
    fought: int = 0
    clock: FakeClock = field(default_factory=FakeClock)
    # How many battles the log held when "Find Now!" was tapped.
    counted: list[int] = field(default_factory=list)
    size = SIZE

    def screenshot(self):
        self.clock.sleep(0.1)
        return data(f"night/{PICTURES[self.place]}").copy()

    def tap(self, point):
        if self.place == "village":
            assert inside(point, KINDS["battle"].band)
            self.place = "start"
        elif self.place == "bonus":
            assert inside(point, KINDS["bonus_okay"].band)
            self.place = "village"
        elif inside(point, KINDS["x_start"].band):
            self.place = "village"
        else:
            assert inside(point, KINDS["find_now"].band)
            self.counted.append(self.memory.battles_today())
            self.place = "fight"

    def fight(self):
        assert self.place == "fight"
        self.fought += 1
        self.place = "bonus" if self.fought == self.bonus_after else "village"
        return self.outcomes[self.fought - 1] if self.outcomes else BattleOutcome(6, 2)


@pytest.fixture
def go(monkeypatch):
    def run(game: Lobby, limit: int, *, army: str = "", stop=lambda: False, **config):
        game.memory = NightLog(None)
        for _ in range(config.pop("before", 0)):
            game.memory.battle()
        cfg = NightConfig(enabled=True, dry_run=False, **config)
        hand = game.hand = make_hand(game, cfg, memory=game.memory)
        checks = []

        def ensure(_self):
            checks.append(1)
            game.place = "village"  # the X of the army window leads there
            return army

        monkeypatch.setattr(night_attack, "star_counter", lambda frame: game.counter)
        monkeypatch.setattr(night_attack, "star_counter_gone", lambda frame: game.gone)
        monkeypatch.setattr(night_attack.NightArmy, "ensure", ensure)
        attacker = NightAttacker(hand, stop_wanted=stop, fight=game.fight)
        return attacker(limit), hand, checks

    return run


def test_battles_up_to_the_limit(go):
    game = Lobby(bonus_after=2)
    summary, hand, checks = go(game, 3)
    assert (summary.fought, summary.stars, game.place) == (3, 18, "village")
    assert len(checks) == 1  # the army is looked at once per trip
    # Written down before the search begins.
    assert game.counted == [1, 2, 3] and hand.memory.battles_today() == 3


def test_the_limit_of_the_day(go):
    summary, _, _ = go(Lobby(), 6, before=2, max_battles_per_day=4)
    assert summary.fought == 2
    summary, hand, _ = go(Lobby(), 6, before=4, max_battles_per_day=4)
    assert summary.fought == 0 and "day" in hand.result.notes[0]


def test_no_battle_without_the_army(go):
    game = Lobby()
    summary, hand, _ = go(game, 2, army="the army is not the wanted one")
    assert (summary.fought, game.place, game.counted) == (0, "village", [])
    assert "not the wanted" in hand.result.notes[0]


def test_the_star_bonus_ends_it(go):
    assert go(Lobby(counter=(9, 9)), 3)[0].fought == 0
    assert go(Lobby(counter=None), 3)[0].fought == 1  # there, but not read
    summary, hand, _ = go(Lobby(counter=None, gone=True), 3)
    assert summary.fought == 0 and "earned" in hand.result.notes[0]
    assert go(Lobby(counter=None, gone=True), 3, until_star_bonus=False)[0].fought == 3
    assert go(Lobby(counter=(9, 9)), 3, until_star_bonus=False)[0].fought == 3


def test_two_poor_battles_in_a_row(go):
    poor, good = BattleOutcome(0, 1), BattleOutcome(2, 1)
    assert go(Lobby(outcomes=[poor, good, poor, poor, good]), 5)[0].fought == 4


def test_a_stop_is_heard_between_two_battles(go):
    game = Lobby()
    assert go(game, 3, stop=lambda: game.fought >= 1)[0].fought == 1


def test_a_battle_that_broke_off_was_fought(go, monkeypatch):
    game = Lobby()

    def broken():
        raise NightEnd(NightStatus.UNREADABLE, "x")

    game.fight = broken
    hands = []
    real = night_attack.NightAttacker.__init__
    monkeypatch.setattr(
        night_attack.NightAttacker,
        "__init__",
        lambda self, hand, **kw: hands.append(hand) or real(self, hand, **kw),
    )
    with pytest.raises(NightEnd):
        go(game, 2)
    assert hands[0].result.battles == 1


def test_the_army_is_checked_again_after_a_battle_with_other_troops(go):
    """27.12.2026: the bot had changed its army in the first battle of a trip."""
    game = Lobby()
    inner = game.fight

    def fight():
        if game.fought == 0:
            game.hand.army_unsure = True
        return inner()

    game.fight = fight
    summary, _, checks = go(game, 3)
    assert summary.fought == 3 and len(checks) == 2
