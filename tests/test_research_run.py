"""``ResearchScheduler``'s gates and statuses, the ``[research]`` file and the CLI."""

from dataclasses import replace
from pathlib import Path

import cv2
import frames
import pytest
import research_game as rg

from cocbot.cli import build_parser
from cocbot.errors import ConfigError, SessionLocked
from cocbot.research_cli import read_lab_files
from cocbot.research_config import load_research_config
from cocbot.research_flow import ResearchResult
from cocbot.research_run import ResearchScheduler
from cocbot.screen_groups import NIGHT_SCREENS
from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import TickContext
from cocbot.upgrade_result import UpgradeStatus
from cocbot.vision import Classification

CFG = load_research_config(frames.REPO_ROOT, frames.REPO_ROOT / "config" / "research.toml")
FULL = Resources(gold=1, elixir=13_500_000, dark_elixir=240_000)


class Starter:
    def __init__(self, *results: ResearchResult) -> None:
        self.results = list(results)
        self.calls = 0

    def __call__(self, device) -> ResearchResult:
        self.calls += 1
        return self.results.pop(0)


def scheduler(starter, cfg=CFG, screen=Screen.VILLAGE):
    return ResearchScheduler(
        replace(cfg, enabled=True),
        starter,
        storage_caps=rg.CAPS,
        settle_s=2.0,
        check_screen=lambda device: screen,
    )


def ctx(now, *, resources=FULL, screen=Screen.VILLAGE, collected=False):
    state = GameState()
    state.update_screen(screen, 1.0, 0.0)
    state.resources = resources
    state.last_collect_at = now if collected else None
    return TickContext(object(), object(), state, None, Classification(screen, 1.0, ()), now)


def result(status, *, taps=(), lab=(1, 1), free=False):
    return ResearchResult(status, lab=lab, taps=taps, free_abort=free)


def test_the_gates_before_any_call():
    s = scheduler(Starter())
    assert s.not_now(ctx(10.0, screen=Screen.BUILDER_MENU)) == "not_village"
    assert s.not_now(ctx(1.0)) == "settling"
    assert s.not_now(ctx(10.0, collected=True)) == "collected"
    assert s.not_now(ctx(10.0, resources=Resources())) == "resources_unknown"
    low = Resources(elixir=11_000_000, dark_elixir=239_000)
    assert s.not_now(ctx(10.0, resources=low)) == "not_full"
    assert s.not_now(ctx(10.0)) is None


def test_a_busy_lab_waits_the_retry_and_the_interval():
    starter = Starter(result(UpgradeStatus.SKIPPED, taps=("menu_open", "menu_x"), lab=(0, 1)))
    s = scheduler(starter)
    s.handle(ctx(10.0))
    assert starter.calls == 1 and s.stopped is None
    assert s.not_now(ctx(10.0 + CFG.interval_s)) == "retry"
    assert s.not_now(ctx(10.0 + CFG.retry_s)) is None


def test_a_dry_run_ends_research_for_the_run():
    taps = ("menu_open", "lab_tab", "lab_page", "lab_entry", "builders_tab", "menu_x")
    s = scheduler(Starter(result(UpgradeStatus.DRY_RUN, taps=taps)))
    s.handle(ctx(10.0))
    assert s.stopped == "dry run" and s.entries == [10.0]
    assert s.not_now(ctx(10_000.0)) == "stopped"


def test_free_aborts_back_off_and_the_third_stops():
    starter = Starter(*[result(UpgradeStatus.ABORTED, taps=("menu_open",), free=True)] * 3)
    s = scheduler(starter, replace(CFG, interval_s=300))
    s.handle(ctx(10.0))
    assert s.not_now(ctx(400.0)) == "backoff" and s.free_aborts == 1
    s.handle(ctx(700.0))
    s.handle(ctx(700.0 + 1800.0))
    assert s.stopped is not None and "3 calls in a row" in s.stopped


def test_any_other_end_stops_and_a_wrong_screen_after_the_call_too():
    s = scheduler(Starter(result(UpgradeStatus.NOT_HOME, taps=("menu_open",))))
    s.handle(ctx(10.0))
    assert s.stopped is not None and s.stopped.startswith("research status not_home")
    taps = ("menu_open", "menu_x")
    s = scheduler(Starter(result(UpgradeStatus.SKIPPED, taps=taps)), screen=Screen.UNKNOWN)
    s.handle(ctx(10.0))
    assert s.stopped == "the screen after the research call is unknown"


def test_the_run_limit_counts_calls_that_tapped_a_row():
    entry = ("menu_open", "lab_tab", "lab_entry", "menu_x")
    starter = Starter(*[result(UpgradeStatus.SKIPPED, taps=entry)] * 3)
    s = scheduler(starter, replace(CFG, max_per_run=2, interval_s=300))
    s.handle(ctx(10.0))
    s.handle(ctx(400.0))
    assert s.not_now(ctx(800.0)) == "run_limit" and starter.calls == 2


def test_the_shipped_file_is_off_and_dry_by_default(tmp_path):
    assert (CFG.enabled, CFG.dry_run, CFG.min_fill) == (False, True, 0.8)
    assert CFG.priority[:3] == ("dragon", "balloon", "lightning_spell")
    root = tmp_path
    (root / "config").mkdir()
    shipped = (frames.REPO_ROOT / "config" / "research.toml").read_text(encoding="utf-8")
    (root / "config" / "research.toml").write_text(shipped, encoding="utf-8")
    (root / "config" / "local.toml").write_text("[research]\nenabled = true\n", encoding="utf-8")
    assert load_research_config(root).enabled and load_research_config(root).dry_run
    bad = root / "bad.toml"
    bad.write_text('[research]\npriority = ["dragon", "mega_knight"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="unknown unit 'mega_knight'"):
        load_research_config(root, bad)
    bad.write_text('[research]\npriority = ["dragon", "dragon"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="named twice"):
        load_research_config(root, bad)


def test_the_cli_parses_research_and_the_run_flag():
    args = build_parser().parse_args(["research", "--dry-run"])
    assert (args.command, args.dry_run, args.read) == ("research", True, None)
    assert build_parser().parse_args(["run", "--research"]).research
    assert not build_parser().parse_args(["run"]).research


def test_research_read_prints_the_lab_rows(tmp_path: Path):
    paths = []
    for tab in ("lab", "forge"):
        paths.append(tmp_path / f"{tab}.png")
        cv2.imwrite(str(paths[-1]), rg.panel(tab))
    out = "\n".join(read_lab_files(paths, frames.SIZE))
    assert "tab: lab" in out and "lab: 1/1" in out and "tab: forge" in out
    assert "lightning_spell count=1 badge=9 price=3150000 elixir" in out
    assert out.endswith("lab tab: not open (or dimmed or covered)")


def test_a_locked_session_interrupts_a_call_without_stopping_research():
    class Locked:
        def __call__(self, device):
            raise SessionLocked("the Windows session is locked")

    s = scheduler(Locked())
    with pytest.raises(SessionLocked):
        s.handle(ctx(10.0))
    assert s.stopped is None and s.started == [] and s.not_now(ctx(11.0)) is None


@pytest.mark.parametrize("on", [True, False])
def test_run_research_alone_registers_the_stray_closers(window_config, monkeypatch, on):
    from cocbot import cli, run_cli

    seen: dict[str, object] = {}

    def wrap(args, config, classifier, farm, sleep, clock):
        return (lambda village: village) if on else farm

    def registry(config, classifier, *, sleep, farm, **extra):
        seen.update(extra, farm=farm)
        raise ConfigError("stop")

    monkeypatch.setattr(run_cli, "build_classifier", lambda config: object())
    monkeypatch.setattr(run_cli, "research_village_wrap", wrap)
    monkeypatch.setattr(run_cli, "build_registry", registry)
    args = build_parser().parse_args(["run", "--research"])
    with pytest.raises(ConfigError, match="stop"):
        cli._cmd_run(args, window_config, lambda: None, lambda s: None, lambda: 0.0)
    assert (seen["farm"] is None) is not on
    stray = {Screen.BUILDER_MENU, Screen.PLACEMENT, Screen.TH_BLOCKED} if on else set()
    assert set(seen["closers"]) == stray | set(NIGHT_SCREENS)  # the way home is always there
