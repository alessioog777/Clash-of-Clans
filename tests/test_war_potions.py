"""The potions before a real attack of the war."""

from itertools import pairwise
from types import SimpleNamespace

import pytest
from items_game import FakeItemsGame, crop, is_village
from test_war_attack import DRY, ON, AttackDesk
from war_attack_game import WarAttackGame

from cocbot import war_attack
from cocbot.control_files import ControlAction
from cocbot.errors import CommandTimeout, ConfigError, SessionLocked
from cocbot.items_layout import CONFIRM_POINT, USE_POINT
from cocbot.items_state import PotionLog
from cocbot.state import Screen
from cocbot.war_config import WarAttack, WarConfig, parse_war
from cocbot.war_files import TargetCode
from cocbot.war_potions import take_potions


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
    rig.now += 49 * 60
    taps = len(rig.game.taps)
    assert rig.take() == [] and len(rig.game.taps) == taps
    rig.now += 2 * 60
    assert sorted(rig.take()) == ["hero_potion", "power_potion"]


def test_without_a_log_or_after_a_stop_nothing_is_tapped():
    rig = Rig(FakeItemsGame())
    assert rig.take(used=False) == []
    rig.halt = True
    assert rig.take() == []
    assert rig.game.taps == []


def test_the_window_that_asks_again_is_confirmed():
    rig = Rig(
        FakeItemsGame(
            after_use="speedup",
            speedup=crop("confirm_hero_potion"),
            after_confirm="used:hero_potion",
        )
    )
    rig.used.record("power_potion")
    assert rig.take() == ["hero_potion"]
    assert CONFIRM_POINT in rig.game.taps


@pytest.mark.parametrize("after_use", ["same", "confirm"])
def test_a_window_that_stays_after_use_is_closed(after_use):
    rig = Rig(FakeItemsGame(after_use=after_use))
    assert rig.take() == ["hero_potion"]


def test_a_slow_answer_after_use_is_waited_for():
    rig = Rig(FakeItemsGame(after_use="unknown"))
    look = rig.game.screenshot

    def screenshot():
        if rig.game.state == "unknown" and rig.now > 10_030:
            rig.game.state = "bag"
        return look()

    rig.game.screenshot = screenshot
    assert rig.take() == ["hero_potion"]
    assert rig.now < 10_040


def test_a_game_that_hangs_gets_no_pile_of_taps():
    rig = Rig(FakeItemsGame(after_use="same"))
    tap, late = rig.game.tap, []

    def tapped(point):
        if rig.game.taps and rig.game.taps[-1] == USE_POINT and rig.now < 10_040:
            late.append(rig.now)
        else:
            tap(point)

    rig.game.tap = tapped
    assert rig.take() == ["hero_potion"]
    assert 2 <= len(late) <= 4
    assert all(b - a >= 10 for a, b in pairwise(late))


@pytest.mark.parametrize("shot", [1, 3, 8, 14])
def test_an_error_of_the_device_leaves_nothing_open(shot):
    rig = Rig(FakeItemsGame())
    look = rig.game.screenshot

    def screenshot():
        frame = look()
        if rig.game.shots in (shot, shot + 1):
            raise CommandTimeout("screencap", 5.0)
        return frame

    rig.game.screenshot = screenshot
    assert "power_potion" not in rig.take()


def test_a_locked_session_goes_up():
    rig = Rig(FakeItemsGame())

    def screenshot():
        raise SessionLocked("locked")

    rig.game.screenshot = screenshot
    with pytest.raises(SessionLocked):
        rig.take()


@pytest.mark.parametrize(("taps", "taken"), [(1, []), (2, []), (4, ["hero_potion"])])
def test_a_stop_in_the_middle_uses_nothing_more(taps, taken):
    rig = Rig(FakeItemsGame())
    tap = rig.game.tap

    def tapped(point):
        tap(point)
        rig.halt = len(rig.game.taps) >= taps

    rig.game.tap = tapped
    assert rig.take() == taken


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


def test_a_stop_during_the_potions_ends_it_in_the_village(desk, monkeypatch):
    game = WarAttackGame()
    before: list[int] = []

    def stop(*_args, **_more):
        before.append(len(game.taps))
        desk.ask(ControlAction.STOP)

    monkeypatch.setattr(war_attack, "take_potions", stop)
    desk.potions = True
    assert desk.attack(game) is TargetCode.STOPPED
    assert (game.struck, game.place) == (0, "village")
    assert before == [len(game.taps)]  # not even the war was opened


def test_the_key_is_read():
    assert parse_war({"attack": "on", "potions": True}) == WarConfig(WarAttack.ON, True)
    with pytest.raises(ConfigError, match=r"war\.potions"):
        parse_war({"attack": "on", "potions": "yes"})
