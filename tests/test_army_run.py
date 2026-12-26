"""config/army.toml, the routine of ``cocbot run --army`` and the command ``cocbot army``."""

import logging
import shutil
import tomllib
from dataclasses import replace
from types import SimpleNamespace

import army_rig as rig
import pytest
from conftest import REPO_ROOT
from fakes import png_bytes

from cocbot import cli, run_cli
from cocbot.army_config import ArmyConfig, load_army_config, parse_army
from cocbot.army_flow import ArmyResult, ArmyStatus
from cocbot.army_heroes import HeroOutcome
from cocbot.army_run import (
    STATE_FILE,
    ArmyRoutine,
    load_army_files,
    make_army_routine,
    read_state,
    write_state,
)
from cocbot.errors import ConfigError
from cocbot.handlers import build_registry
from cocbot.state import GameState, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification

ARMY_TOML = REPO_ROOT / "config" / "army.toml"
FIRE = "th12_fire_in_the_sky_3"
KNOWN = {FIRE, "fresh_army"}


def data() -> dict:
    with ARMY_TOML.open("rb") as handle:
        return tomllib.load(handle)


def test_the_shipped_file_is_off_and_dry():
    cfg = load_army_config(ARMY_TOML, KNOWN)
    assert not cfg.enabled and cfg.dry_run
    assert cfg.town_hall == 12 and cfg.wanted() == (FIRE,)
    assert cfg.restore_recipe == "saved:Army 4"


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("enabled", 1, "enabled"),
        ("town_hall", 12.5, "town_hall"),
        ("town_hall", 0, "town_hall"),
        ("max_swipes", 99, "max_swipes"),
        ("min_interval_h", -1, "min_interval_h"),
        ("recipes", {"th12": ["th12_lavaloon_9"]}, "unknown recipe"),
        ("recipes", {"town12": [FIRE]}, "th1"),
        ("recipes", {"th12": [FIRE, FIRE]}, "twice"),
        ("colour", "red", "unknown key"),
        ("restore_recipe", "Army 4", "restore_recipe"),
        ("restore_recipe", "saved:", "restore_recipe"),
    ],
)
def test_a_wrong_value_is_named(key, value, message):
    values = data()
    values[key] = value
    with pytest.raises(ConfigError, match=message):
        parse_army(values, ARMY_TOML, KNOWN)


def test_no_recipe_for_another_town_hall():
    values = data()
    values["town_hall"] = 11
    assert parse_army(values, ARMY_TOML, KNOWN).wanted() == ()


def test_the_state_file_round_trip(tmp_path):
    path = tmp_path / "logs" / STATE_FILE
    assert read_state(path) is None
    write_state(path, FIRE, 12)
    assert read_state(path) == FIRE
    path.write_text("not json", encoding="utf-8")
    assert read_state(path) is None


def tick(now: float, screen: Screen = Screen.VILLAGE, since: float = 0.0) -> TickContext:
    state = GameState()
    state.update_screen(screen, 1.0, since)
    return TickContext(None, None, state, None, Classification(screen, 1.0, ()), now)


CFG = ArmyConfig(True, False, 12, 6, 8, {12: (FIRE,)})


def routine(tmp_path, results):
    calls = []

    def start(device):
        calls.append(device)
        return results.pop(0)

    return ArmyRoutine(CFG, 3.0, start, tmp_path / STATE_FILE), calls


def test_the_routine_runs_at_the_start_then_waits(tmp_path):
    ok = ArmyResult(ArmyStatus.SELECTED, recipe=FIRE, home=True)
    army, calls = routine(tmp_path, [ok])
    army.handle(tick(1.0))
    assert calls == []  # settling
    army.handle(tick(10.0))
    assert len(calls) == 1 and read_state(tmp_path / STATE_FILE) == FIRE
    army.handle(tick(20.0))
    assert army.not_now(tick(20.0)) == "interval"
    assert army.not_now(tick(10.0 + 6 * 3600)) == "selected"
    assert len(calls) == 1


def test_the_routine_runs_again_when_the_recipe_changed(tmp_path):
    army, calls = routine(tmp_path, [ArmyResult(ArmyStatus.DRY_RUN, recipe=FIRE)] * 2)
    army.handle(tick(10.0))
    write_state(tmp_path / STATE_FILE, "fresh_army", 12)
    army.handle(tick(10.0 + 6 * 3600))
    assert len(calls) == 2


def test_the_routine_waits_away_from_the_village(tmp_path):
    army, calls = routine(tmp_path, [])
    assert army.not_now(tick(10.0, Screen.ATTACK_MENU)) == "not_village"
    state_tick = tick(10.0)
    state_tick.state.last_collect_at = 10.0
    assert army.not_now(state_tick) == "collected"


def test_a_hero_sent_to_be_upgraded_is_replaced_at_once(tmp_path):
    ok = ArmyResult(ArmyStatus.SELECTED, recipe=FIRE, home=True)
    army, calls = routine(tmp_path, [ok, ok])
    bought = 0
    army.hero_buys = lambda: bought
    army.handle(tick(10.0))
    bought = 1
    army.handle(tick(20.0))
    assert len(calls) == 2
    assert army.not_now(tick(30.0)) == "interval"


def test_a_failed_look_after_a_hero_upgrade_is_repeated_later(tmp_path):
    ok = ArmyResult(ArmyStatus.SELECTED, recipe=FIRE, home=True)
    army, calls = routine(tmp_path, [ok, ArmyResult(ArmyStatus.ABORTED, reason="popup"), ok])
    bought = 0
    army.hero_buys = lambda: bought
    army.handle(tick(10.0))
    bought = 1
    army.handle(tick(20.0))
    assert army.not_now(tick(30.0)) == "hero_retry"
    army.handle(tick(620.0))
    assert len(calls) == 3 and army.stopped is None
    assert army.not_now(tick(630.0)) == "interval"


def test_a_swap_that_failed_is_tried_again_but_not_for_ever(tmp_path):
    ok = ArmyResult(ArmyStatus.SELECTED, recipe=FIRE, home=True)
    empty = replace(ok, heroes=HeroOutcome.FAILED)
    army, calls = routine(tmp_path, [ok, *[empty] * 3])
    bought = 0
    army.hero_buys = lambda: bought
    army.handle(tick(10.0))
    bought = 1
    for now in (20.0, 620.0, 1220.0):
        army.handle(tick(now))
        army.handle(tick(now + 10.0))
    assert len(calls) == 4 and army.stopped is None
    assert army.not_now(tick(1900.0)) == "interval"


def test_an_older_failure_does_not_delay_the_look_after_a_hero_upgrade(tmp_path):
    bad = ArmyResult(ArmyStatus.ABORTED, reason="popup")
    army, calls = routine(tmp_path, [bad, bad, bad, bad])
    bought = 0
    army.hero_buys = lambda: bought
    army.handle(tick(10.0))
    bought = 1
    for now in (20.0, 620.0, 1220.0):
        army.handle(tick(now))
    assert len(calls) == 4
    assert army.stopped is None and army.failures == 1


def test_what_failed_is_said_until_a_call_does_its_work(tmp_path):
    bad = ArmyResult(ArmyStatus.ABORTED, reason="popup")
    army, _ = routine(tmp_path, [bad, ArmyResult(ArmyStatus.SELECTED, recipe=FIRE, home=True)])
    assert army.failed == ""
    army.handle(tick(10.0))
    assert army.failed == "popup"
    army.handle(tick(10.0 + 7 * 3600))
    assert army.failed == ""
    army.started.append(0.0)  # a call that raised has no result
    assert army.failed == "it was cut off"


def test_danger_stops_the_routine(tmp_path):
    bad = ArmyResult(ArmyStatus.ABORTED, reason="after Use ...", danger=True)
    army, calls = routine(tmp_path, [bad])
    army.handle(tick(10.0))
    assert army.stopped == "after Use ..."
    assert army.not_now(tick(10.0 + 7 * 3600)) == "stopped"


def test_three_failures_stop_the_routine(tmp_path):
    bad = ArmyResult(ArmyStatus.ABORTED, reason="no")
    army, _ = routine(tmp_path, [bad, bad, bad])
    for hour in range(3):
        army.handle(tick(10.0 + hour * 7 * 3600))
    assert army.stopped == "no"


@pytest.fixture
def project_config(window_config):
    shutil.copyfile(ARMY_TOML, window_config.root / "config" / "army.toml")
    return window_config


def test_the_files_load_and_the_disabled_routine_is_refused(project_config):
    files = load_army_files(project_config, rig.classifier())
    assert files.attack.tap.x == 72 and files.cfg.wanted() == (FIRE,)
    with pytest.raises(ConfigError, match="enabled is false"):
        make_army_routine(project_config, rig.classifier())


def test_the_enabled_routine_wraps_the_village(project_config):
    path = project_config.root / "config" / "army.toml"
    path.write_text(path.read_text().replace("enabled = false", "enabled = true"))
    army = make_army_routine(project_config, rig.classifier())
    seen = []
    handler = army.wrap(lambda ctx: seen.append(ctx))
    handler(tick(1.0))
    assert len(seen) == 1 and army.started == []


def test_the_files_need_the_editor_screen(project_config):
    class NoEditor:
        def defines(self, screen):
            return screen is not Screen.ARMY_EDITOR

    with pytest.raises(Exception, match="army_editor"):
        load_army_files(project_config, NoEditor())


def test_the_parser_knows_the_command():
    parser = cli.build_parser()
    args = parser.parse_args(["army", "--select", "--dry-run"])
    assert args.select and args.dry_run and not args.read
    assert parser.parse_args(["run", "--army"]).army
    with pytest.raises(SystemExit):
        parser.parse_args(["army"])


def test_the_run_tells_the_army_of_hero_upgrades(project_config, monkeypatch):
    class Built(Exception):
        pass

    def stop(*args, **kwargs):
        raise Built

    army = ArmyRoutine(CFG, 3.0, lambda device: None, project_config.root / STATE_FILE)
    menu = SimpleNamespace(hero_buys=lambda: 7)
    monkeypatch.setattr(run_cli, "build_classifier", lambda config: rig.classifier())
    monkeypatch.setattr(run_cli, "make_army_routine", lambda *a, **k: army)
    monkeypatch.setattr(run_cli, "make_upgrader", lambda *a, **k: SimpleNamespace(menu=menu))
    monkeypatch.setattr(run_cli, "research_village_wrap", stop)
    args = cli.build_parser().parse_args(["run", "--army", "--upgrade"])
    with pytest.raises(Built):
        cli._cmd_run(args, project_config, None, None, None)
    assert army.hero_buys() == 7


@pytest.fixture
def quiet_logging():
    yield
    logger = logging.getLogger("cocbot")
    for handler in list(logger.handlers):
        if getattr(handler, "_cocbot_handler", False):
            logger.removeHandler(handler)
            handler.close()


def test_read_prints_the_cards_of_an_image(tmp_path, monkeypatch, capsys, quiet_logging):
    root = tmp_path / "project"
    (root / "config").mkdir(parents=True)
    for name in ("default.toml", "screens.toml", "village.toml", "scout.toml", "army.toml"):
        shutil.copyfile(REPO_ROOT / "config" / name, root / "config" / name)
    monkeypatch.chdir(root)
    image = root / "frame.png"
    image.write_bytes(png_bytes(rig.editor_frame("cookbook", "top")))
    assert cli.main(["army", "--read", "--image", str(image)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "screen: army_editor",
        "tab: cookbook",
        "  fresh_army: use at 1056,229",
        f"  {FIRE}: use at 1056,433",
        "  th12_over_and_under_2: use at 1056,638",
    ]


def test_dry_run_on_the_command_line_wins_over_the_file(project_config):
    from cocbot.army_run import make_select

    files = load_army_files(project_config, rig.classifier())
    files = replace(files, cfg=replace(files.cfg, dry_run=False))
    select = make_select(project_config, files, rig.classifier(), None, dry_run=True)
    assert select._cfg.dry_run


def test_the_registry_wraps_the_village_handler_with_the_army(window_config):
    wrapped = []

    def army(village):
        wrapped.append(village)
        return village

    registry = build_registry(window_config, rig.classifier(), army=army)
    assert len(wrapped) == 1 and registry.get(Screen.VILLAGE) is wrapped[0]
