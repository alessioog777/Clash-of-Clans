from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_equipment_flow import CFG

from cocbot import equipment_cli
from cocbot.config import _Section, load_config
from cocbot.equipment_config import EquipmentConfig, parse_equipment
from cocbot.equipment_flow import EquipmentResult, EquipmentStatus
from cocbot.equipment_rules import choose, refusal
from cocbot.equipment_run import EquipmentRoutine
from cocbot.equipment_vision import Row
from cocbot.errors import ConfigError
from cocbot.state import Screen

ORE = {"shiny": 9318, "glowy": 932, "starry": 61}
ROWS = [Row("eternal_tome", 490, 1440), Row("giant_arrow", 228, 2000), Row("dark_orb", 359, None)]


def test_choose_takes_the_priority_order_and_keeps_the_reserve():
    row, lines = choose(CFG, ROWS, ORE)
    assert row is not None and row.item == "eternal_tome"
    row, _ = choose(CFG, ROWS, ORE, skip={"eternal_tome"})
    assert row is not None and row.item == "giant_arrow"
    row, lines = choose(CFG, ROWS, {**ORE, "shiny": 3000})
    assert row is not None and row.item == "eternal_tome"
    row, lines = choose(CFG, ROWS, {**ORE, "shiny": 2900})
    assert row is None
    assert "eternal_tome: shiny 2900 - 1440 < reserve 1500" in lines


def test_an_unread_price_or_an_unequipped_item_is_never_chosen():
    row, lines = choose(replace(CFG, priority=("dark_orb", "rage_gem")), ROWS, ORE)
    assert row is None
    assert lines == ["dark_orb: no single shiny price read", "rage_gem: not seen equipped"]


def test_refusal_names_every_reason():
    assert refusal(CFG, {"shiny": 100}, ORE) == ""
    assert "starry" in refusal(CFG, {"starry": 10}, ORE)
    assert refusal(replace(CFG, allow_starry=True), {"starry": 10}, ORE) == ""
    assert "reserve" in refusal(CFG, {"glowy": 900}, ORE)
    assert "not read" in refusal(CFG, {"shiny": 10}, {**ORE, "shiny": None})
    assert "gem" in refusal(CFG, {"gem": 1}, ORE)
    assert refusal(CFG, {}, ORE) == "no price"


def test_the_default_config_has_equipment_off():
    config = load_config()
    assert config.equipment.enabled is False
    assert config.equipment.priority[0] == "eternal_tome"
    assert config.equipment.shiny_reserve == 1500


def _section(**override) -> _Section:
    table = {
        "enabled": True, "dry_run": False, "interval_s": 1800, "priority": ["rage_gem"],
        "shiny_reserve": 1500, "glowy_reserve": 100, "starry_reserve": 0,
        "allow_starry": False, "max_upgrades_per_call": 2, "max_upgrades_per_hour": 4,
        "refused_backoff_s": 21600,
    }  # fmt: skip
    table.update(override)
    return _Section("equipment", table, EquipmentConfig, None)  # type: ignore[arg-type]


def test_the_config_refuses_unknown_items_and_doubles():
    assert parse_equipment(_section()).priority == ("rage_gem",)
    with pytest.raises(ConfigError, match="unknown item"):
        parse_equipment(_section(priority=["gem_magnet"]))
    with pytest.raises(ConfigError, match="twice"):
        parse_equipment(_section(priority=["rage_gem", "rage_gem"]))
    with pytest.raises(ConfigError):
        parse_equipment(_section(max_upgrades_per_call=0))


class _Flow:
    def __init__(self, results: list[EquipmentResult], calls: list) -> None:
        self._results = results
        self._calls = calls

    def run(self, limit, skip):
        self._calls.append((limit, skip))
        return self._results.pop(0)


def _ctx(now: float, screen: Screen = Screen.VILLAGE):
    state = SimpleNamespace(screen_age=lambda at: 100.0, last_collect_at=None)
    return SimpleNamespace(
        now=now, device=None, classification=SimpleNamespace(screen=screen), state=state
    )


def _routine(results, cfg=CFG):
    calls: list = []
    routine = EquipmentRoutine(cfg, lambda device: _Flow(results, calls), settle_s=5.0)
    return routine, calls


def test_the_routine_waits_its_interval_and_the_hour_limit():
    upgraded = EquipmentResult(EquipmentStatus.UPGRADED, upgraded=[("a", {}), ("b", {})])
    routine, calls = _routine([upgraded, upgraded, upgraded], replace(CFG, interval_s=60))
    routine.handle(_ctx(0))
    routine.handle(_ctx(30))  # interval
    routine.handle(_ctx(100))
    assert calls == [(2, frozenset()), (2, frozenset())]
    routine.handle(_ctx(200))  # four upgrades in the hour
    assert len(calls) == 2
    routine.handle(_ctx(3700))
    assert len(calls) == 3
    routine.handle(_ctx(9000, Screen.ATTACK_MENU))
    assert len(calls) == 3


def test_a_refused_item_is_backed_off_and_unproven_stops():
    refused = EquipmentResult(EquipmentStatus.REFUSED, refused="rage_gem")
    unproven = EquipmentResult(EquipmentStatus.UNPROVEN, "no drop")
    routine, calls = _routine([refused, unproven], replace(CFG, interval_s=60))
    routine.handle(_ctx(0))
    routine.handle(_ctx(100))
    assert calls[1] == (2, frozenset({"rage_gem"}))
    assert routine.stopped == "no drop"
    routine.handle(_ctx(10_000))
    assert len(calls) == 2


def test_other_failures_pause_and_not_ready_retries():
    results = [
        EquipmentResult(EquipmentStatus.NOT_READY),
        EquipmentResult(EquipmentStatus.NOT_HOME),
        EquipmentResult(EquipmentStatus.NOTHING),
    ]
    routine, calls = _routine(results, replace(CFG, interval_s=60, refused_backoff_s=1000))
    routine.handle(_ctx(0))
    routine.handle(_ctx(1))  # not ready: no interval
    routine.handle(_ctx(500))  # paused
    assert len(calls) == 2
    routine.handle(_ctx(1100))
    assert len(calls) == 3
    assert routine.stopped is None


def test_add_to_run_chains_after_the_inner_wrapper(monkeypatch):
    order: list[str] = []
    routine, _ = _routine([])
    routine.handle = lambda ctx: order.append("equipment")  # type: ignore[method-assign]
    monkeypatch.setattr(equipment_cli, "make_equipment", lambda *a, **k: routine)

    def inner(village):
        def handle(ctx):
            village(ctx)
            order.append("army")

        return handle

    extra: dict[str, object] = {"army": inner}
    config = SimpleNamespace(capture=SimpleNamespace(dir=None))
    equipment_cli.add_to_run(config, None, extra, lambda s: None, lambda: 0.0)  # type: ignore[arg-type]
    extra["army"](lambda ctx: order.append("village"))(None)  # type: ignore[operator]
    assert order == ["village", "army", "equipment"]


def test_add_to_run_changes_nothing_while_off(monkeypatch):
    monkeypatch.setattr(equipment_cli, "make_equipment", lambda *a, **k: None)
    extra: dict[str, object] = {}
    config = SimpleNamespace(capture=SimpleNamespace(dir=None))
    equipment_cli.add_to_run(config, None, extra, lambda s: None, lambda: 0.0)  # type: ignore[arg-type]
    assert extra == {}
