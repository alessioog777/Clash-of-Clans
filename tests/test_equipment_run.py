from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_equipment_flow import CFG

from cocbot import equipment_cli
from cocbot.config import _Section, load_config
from cocbot.equipment_config import EquipmentConfig, parse_equipment
from cocbot.equipment_flow import EquipmentResult, EquipmentStatus
from cocbot.equipment_rules import choose, refusal
from cocbot.equipment_run import KEEP_RESULTS, RETRY_S, EquipmentRoutine
from cocbot.equipment_vision import Row
from cocbot.errors import ConfigError, ScreenshotError, SessionLocked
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


def test_other_failures_pause_and_not_ready_retries_after_a_minute():
    results = [
        EquipmentResult(EquipmentStatus.NOT_READY),
        EquipmentResult(EquipmentStatus.NOT_HOME),
        EquipmentResult(EquipmentStatus.NOTHING),
    ]
    routine, calls = _routine(results, replace(CFG, interval_s=600, refused_backoff_s=1000))
    routine.handle(_ctx(0))
    routine.handle(_ctx(1))  # not ready: not again in the next tick
    assert len(calls) == 1
    routine.handle(_ctx(RETRY_S))
    assert len(calls) == 2
    routine.handle(_ctx(RETRY_S + 700))  # paused
    assert len(calls) == 2
    routine.handle(_ctx(RETRY_S + 1100))
    assert len(calls) == 3
    assert routine.stopped is None


class _Raising:
    def __init__(self, error: Exception, calls: list) -> None:
        self._error = error
        self._calls = calls

    def run(self, limit, skip):
        self._calls.append("run")
        raise self._error

    def tidy(self):
        self._calls.append("tidy")
        return True


def test_an_error_out_of_the_call_waits_an_interval_not_every_tick():
    calls: list = []
    cfg = replace(CFG, interval_s=600, refused_backoff_s=21600)
    error = ScreenshotError("capture failed")
    routine = EquipmentRoutine(cfg, lambda device: _Raising(error, calls), settle_s=5.0)
    routine.handle(_ctx(0))
    assert routine.results[-1].status is EquipmentStatus.ERROR
    routine.handle(_ctx(1))
    routine.handle(_ctx(599))
    assert calls == ["run"]
    assert routine.paused_until is None  # a device error is no 6-hour pause
    routine.handle(_ctx(600))
    assert calls == ["run", "run"]


def test_a_lock_is_raised_and_the_next_stray_screen_is_tidied_once():
    calls: list = []
    routine = EquipmentRoutine(
        CFG, lambda device: _Raising(SessionLocked("locked"), calls), settle_s=5.0
    )
    with pytest.raises(SessionLocked):
        routine.handle(_ctx(0))
    fallback: list = []
    stray = routine.stray(lambda ctx: fallback.append(ctx.now))
    stray(_ctx(2, Screen.UNKNOWN))
    stray(_ctx(3, Screen.UNKNOWN))
    assert calls == ["run", "tidy"]
    assert fallback == [3]
    routine.handle(_ctx(4))  # the interval was set before the call
    assert calls == ["run", "tidy"]


def test_the_results_are_bounded():
    results = [EquipmentResult(EquipmentStatus.NOT_READY) for _ in range(KEEP_RESULTS + 5)]
    routine, _ = _routine(results)
    for n in range(KEEP_RESULTS + 5):
        routine.handle(_ctx(n * RETRY_S))
    assert len(routine.results) == KEEP_RESULTS


def test_add_to_run_chains_after_the_inner_wrapper_and_adds_the_closers(monkeypatch):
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
    closers = extra["closers"]
    assert set(closers) == {  # type: ignore[arg-type]
        Screen.BUILDER_MENU,
        Screen.PLACEMENT,
        Screen.TH_BLOCKED,
        Screen.UNKNOWN,
    }


def test_add_to_run_changes_nothing_while_off(monkeypatch):
    monkeypatch.setattr(equipment_cli, "make_equipment", lambda *a, **k: None)
    extra: dict[str, object] = {}
    config = SimpleNamespace(capture=SimpleNamespace(dir=None))
    equipment_cli.add_to_run(config, None, extra, lambda s: None, lambda: 0.0)  # type: ignore[arg-type]
    assert extra == {}
