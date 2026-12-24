"""A busy computer: one look at the game takes longer than a short wait (live on 24.12.: the
plain village was seen, its second look never came, and the rewards stopped for the run)."""

import pytest
from equipment_game import Clock as EquipmentClock
from equipment_game import FakeGame
from equipment_game import is_village as equipment_village
from fakes import FakeClock
from items_game import FakeItemsGame, is_village
from rewards_game import RewardsGame, speed_up
from test_equipment_flow import CFG

from cocbot.equipment_flow import EquipmentFlow, EquipmentStatus
from cocbot.items_flow import ItemsFlow, ItemsStatus
from cocbot.rewards_result import RewardStatus

LOOK_TAKES_S = 30.0


class Slow:
    """The device of a game whose every screenshot takes ``LOOK_TAKES_S``."""

    def __init__(self, game, clock):
        self._game, self._clock = game, clock

    def __getattr__(self, name):
        return getattr(self._game, name)

    def screenshot(self):
        self._clock.now += LOOK_TAKES_S
        return self._game.screenshot()


def test_the_cart_is_deselected_on_a_slow_computer(config, monkeypatch):
    speed_up(monkeypatch)
    game = RewardsGame(cart=True)
    game.hud.update(gold=6_000_000)
    result = game.flow(config, device=Slow(game, game.clock)).run()
    assert result.status is RewardStatus.NOTHING, result.reason
    assert result.taps == ["cart", "deselect"] and not game.selected


def test_an_item_is_used_on_a_slow_computer():
    game, clock = FakeItemsGame(), FakeClock()
    flow = ItemsFlow(
        Slow(game, clock),
        is_village,
        dry_run=False,
        dump=lambda _frame, _label: None,
        sleep=clock.sleep,
        clock=clock,
    )
    assert flow.use_item("power_potion").status is ItemsStatus.USED
    assert game.state == "village"


def test_equipment_is_upgraded_on_a_slow_computer():
    game, clock = FakeGame(), EquipmentClock()
    flow = EquipmentFlow(
        Slow(game, clock),
        equipment_village,
        CFG,
        dump=lambda _frame, _label: None,
        sleep=clock.sleep,
        clock=clock,
    )
    assert flow.run(1, frozenset()).status is EquipmentStatus.UPGRADED


@pytest.mark.parametrize("sees", [[False] * 9, [True, False] * 5])
def test_a_wait_still_ends(config, sees):
    game = RewardsGame()
    hand = game.flow(config, device=Slow(game, game.clock))._hand
    answers = iter(sees)
    _, done = hand.wait(lambda _frame: next(answers), 1.0)
    assert not done
    assert len(list(answers)) >= len(sees) - 2
