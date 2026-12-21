"""``cocbot run --items``: when the scheduler calls the flow, and the farm's hook."""

from dataclasses import replace
from pathlib import Path

import pytest
from items_game import FakeItemsGame, frame_of

from cocbot.attack import AttackResult, AttackStatus
from cocbot.cli import build_parser
from cocbot.errors import SessionLocked
from cocbot.farm import Farm
from cocbot.farm_config import FarmConfig
from cocbot.items_config import load_items_config
from cocbot.items_flow import ItemsResult, ItemsStatus
from cocbot.items_run import ItemsScheduler, log_targets, make_items
from cocbot.items_tap import ItemsError
from cocbot.state import GameState, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification

ROOT = Path(__file__).resolve().parents[1]
CFG = replace(load_items_config(ROOT, ROOT / "config" / "items.toml"), enabled=True)


class StubFlow:
    def __init__(self, owner):
        self.owner = owner

    def _next(self, what):
        self.owner.calls.append(what)
        item = self.owner.script.pop(0) if self.owner.script else ItemsStatus.NOTHING
        if isinstance(item, BaseException):
            raise item
        return ItemsResult(what, item, "", taps=["x"] if item is not ItemsStatus.NOTHING else [])

    def use_item(self, item):
        return self._next(item)

    def use_treat(self, choose):
        return self._next("treat")


class Harness:
    def __init__(self, cfg=CFG, script=()):
        self.calls: list[str] = []
        self.script = list(script)
        self.items = ItemsScheduler(cfg, lambda device: StubFlow(self), settle_s=3.0)
        self.state = GameState()

    def ctx(self, now, screen=Screen.VILLAGE):
        self.state.update_screen(screen, 1.0, now - 10.0)
        self.state.update_screen(screen, 1.0, now)
        return TickContext(
            FakeItemsGame(), None, self.state, frame_of("village"),
            Classification(screen, 1.0, ()), now,
        )  # fmt: skip


def test_a_village_tick_looks_only_at_the_treats_by_default():
    h = Harness()
    h.items.on_village(h.ctx(100.0))
    assert h.calls == ["treat"]
    h.items.on_village(h.ctx(200.0))
    assert h.calls == ["treat"]  # treat_check_interval_s
    h.items.on_village(h.ctx(100.0 + CFG.treat_check_interval_s))
    assert h.calls == ["treat", "treat"]


def test_before_an_attack_the_power_potion_and_the_treats():
    h = Harness(script=[ItemsStatus.USED, ItemsStatus.USED])
    h.items.on_village(h.ctx(100.0))  # a village look does not delay the attack's look
    h.calls.clear()
    assert h.items.before_attack(h.ctx(100.0), 10) is True
    assert h.calls == ["power_potion", "treat"]
    assert h.items.used_at == {"power_potion": 100.0}
    # The potion runs for an hour; the box waits a tenth of its interval.
    assert h.items.before_attack(h.ctx(400.0), 9) is True
    assert h.calls == ["power_potion", "treat", "treat"]


def test_no_power_potion_for_the_last_attacks_of_a_run():
    h = Harness()
    h.items.before_attack(h.ctx(100.0), 2)
    assert h.calls == ["treat"]


def test_an_unknown_outcome_stops_items_and_holds_the_attack():
    h = Harness(script=[ItemsStatus.UNKNOWN])
    assert h.items.before_attack(h.ctx(100.0), 10) is False
    assert h.items.stopped is not None
    assert h.items.before_attack(h.ctx(5000.0), 10) is True
    assert h.calls == ["power_potion"]


def test_a_refused_input_stops_items_and_holds_the_attack():
    h = Harness(script=[ItemsError("a tap on Sell")])
    assert h.items.before_attack(h.ctx(100.0), 10) is False
    assert "a tap on Sell" in h.items.stopped


def test_a_potion_not_in_the_backpack_is_not_tried_again():
    h = Harness(script=[ItemsStatus.NOT_FOUND])
    h.items.before_attack(h.ctx(100.0), 10)
    h.items.before_attack(h.ctx(9000.0), 10)
    assert h.calls.count("power_potion") == 1
    assert h.items.stopped is None


def test_a_locked_session_ends_the_call_without_stopping_items():
    h = Harness(script=[SessionLocked("locked")])
    with pytest.raises(SessionLocked):
        h.items.before_attack(h.ctx(100.0), 10)
    assert h.items.stopped is None


def test_the_run_limit_and_the_gates():
    h = Harness(cfg=replace(CFG, max_uses_per_run=1), script=[ItemsStatus.USED])
    h.items.before_attack(h.ctx(100.0), 10)
    assert h.calls == ["power_potion"]
    assert h.items.not_now(h.ctx(200.0)) == "run_limit"
    assert Harness().items.not_now(Harness().ctx(1.0, Screen.UNKNOWN)) == "not_village"


def test_off_by_default(window_config, clock):
    cfg = load_items_config(ROOT, ROOT / "config" / "items.toml")
    made = make_items(window_config, None, cfg, sleep=clock.sleep, dump=lambda frame, label: None)
    assert made is None


def test_items_with_a_target_are_only_logged():
    lines = log_targets(frame_of("bag"))
    assert lines == [
        "would use book_of_building on the longest running building upgrade (dry-run only)",
        "would use wall_ring on a wall piece of the lowest level (dry-run only)",
        "would use hammer_of_building on the next building upgrade while a builder is free "
        "(dry-run only)",
    ]


def test_the_farm_waits_when_the_hook_says_the_village_is_not_shown():
    answers = [False, True]
    seen = []

    def hook(ctx, left):
        seen.append(left)
        return answers.pop(0)

    attacks = []

    def start(device):
        attacks.append(device)
        return AttackResult(AttackStatus.DONE, home=True)

    class Village:
        def classify(self, frame):
            return Classification(Screen.VILLAGE, 1.0, ())

    cfg = FarmConfig(0.0, 5, 10, 10, 0.95, 0, 0, 0)
    farm = Farm(cfg, 3.0, lambda ctx: None, start, Village(), hook)
    h = Harness()
    farm.handle(h.ctx(100.0))
    assert attacks == [] and seen == [5]
    farm.handle(h.ctx(200.0))
    assert len(attacks) == 1 and seen == [5, 5]


def test_the_command_line():
    parser = build_parser()
    assert parser.parse_args(["run"]).items is False
    assert parser.parse_args(["run", "--items"]).items is True
    args = parser.parse_args(["items", "--dry-run", "--before-attack"])
    assert (args.command, args.dry_run, args.before_attack, args.look) == (
        "items", True, True, False,
    )  # fmt: skip
