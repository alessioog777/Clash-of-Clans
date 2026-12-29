"""The potions before a real attack of the war."""

from types import SimpleNamespace

import pytest
from items_game import FakeItemsGame, is_village
from test_war_attack import DRY, ON, AttackDesk
from war_attack_game import WarAttackGame

from cocbot import war_attack
from cocbot.errors import ConfigError
from cocbot.items_state import PotionLog
from cocbot.state import Screen
from cocbot.war_config import WarAttack, WarConfig, parse_war
from cocbot.war_files import TargetCode
from cocbot.war_potions import GOOD_S, take_potions


class Rig:
    def __init__(self, game: FakeItemsGame) -> None:
        self.game, self.now, self.halt = game, 10_000.0, False
        self.used = PotionLog(None, wall=lambda: self.now, clock=lambda: self.now)

    def classify(self, frame):
        return SimpleNamespace(screen=Screen.VILLAGE if is_village(frame) else Screen.UNKNOWN)

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def take(self, used: bool = True) -> list[str]:
        """The potions "Use" was tapped for."""
        before = self.used.used_at()
        take_potions(
            self.game, self, self.used if used else None, save=lambda *_: None,
            sleep=self.sleep, clock=lambda: self.now, halt=lambda: self.halt,
        )  # fmt: skip
        assert self.game.state == "village"
        return [item for item, at in self.used.used_at().items() if at != before.get(item)]


def test_both_potions_are_taken_once_an_hour():
    rig = Rig(FakeItemsGame())
    assert sorted(rig.take()) == ["hero_potion", "power_potion"]
    rig.now += GOOD_S - 60
    taps = len(rig.game.taps)
    assert rig.take() == [] and len(rig.game.taps) == taps
    rig.now += 60
    assert sorted(rig.take()) == ["hero_potion", "power_potion"]


def test_without_a_log_or_after_a_stop_nothing_is_tapped():
    rig = Rig(FakeItemsGame())
    assert rig.take(used=False) == []
    rig.halt = True
    assert rig.take() == []
    assert rig.game.taps == []


def test_a_window_nobody_knows_ends_it_without_the_second_potion():
    rig = Rig(FakeItemsGame(opens={"hero_potion": "super_potion"}))
    assert rig.take() == []
    assert rig.game.state == "village"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    return AttackDesk(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    ("mode", "potions", "full", "logged"),
    [(ON, True, True, True), (ON, False, True, False), (DRY, True, True, False),
     (ON, True, False, None)],
)  # fmt: skip
def test_only_a_real_attack_with_a_full_army_takes_them(
    desk, monkeypatch, mode, potions, full, logged
):
    asked: list[bool] = []
    monkeypatch.setattr(
        war_attack, "take_potions", lambda _d, _c, used, **_more: asked.append(used is not None)
    )
    desk.mode, desk.flag, desk.potions = mode, mode.value, potions
    code = desk.attack(WarAttackGame(army_full=full))
    assert asked == ([] if logged is None else [logged])
    if mode is ON:
        assert code is (TargetCode.ATTACKED if full else TargetCode.ARMY_NOT_FULL)


def test_the_key_is_read():
    assert parse_war({"attack": "on", "potions": True}) == WarConfig(WarAttack.ON, True)
    with pytest.raises(ConfigError, match=r"war\.potions"):
        parse_war({"attack": "on", "potions": "yes"})
