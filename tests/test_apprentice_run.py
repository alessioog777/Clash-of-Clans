"""The apprentice in ``cocbot run``, its config section and ``cocbot apprentice --read``."""

import contextlib
import logging
import shutil
import tomllib
from dataclasses import replace

import apprentice_game as ag
import pytest
from conftest import REPO_ROOT
from fakes import png_bytes

from cocbot import cli
from cocbot.apprentice_config import ApprenticeConfig
from cocbot.apprentice_flow import ApprenticeResult, Status
from cocbot.apprentice_run import ApprenticeRoutine, chain, make_apprentice_routine
from cocbot.config import parse_config
from cocbot.errors import ConfigError, ScreenshotError
from cocbot.state import GameState, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification, ScreenClassifier

CFG = ApprenticeConfig(enabled=True, interval_s=3600, backoff_s=7200, wait_s=6.0)


def data() -> dict:
    with (REPO_ROOT / "config" / "default.toml").open("rb") as handle:
        return tomllib.load(handle)


def test_the_shipped_section_is_off():
    cfg = parse_config(data(), REPO_ROOT).apprentice
    assert cfg == ApprenticeConfig(enabled=False, interval_s=3600, backoff_s=7200, wait_s=6.0)


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("enabled", "yes", "apprentice.enabled"),
        ("interval_s", 10, "apprentice.interval_s"),
        ("wait_s", 0, "apprentice.wait_s"),
    ],
)
def test_a_wrong_value_is_named(key, value, message):
    table = data()
    table["apprentice"][key] = value
    with pytest.raises(ConfigError, match=message):
        parse_config(table, REPO_ROOT)


def test_no_routine_while_off(window_config):
    assert make_apprentice_routine(window_config, ScreenClassifier([])) is None
    on = replace(window_config, apprentice=CFG)
    assert make_apprentice_routine(on, ScreenClassifier([])) is not None


def tick(now: float, screen: Screen = Screen.VILLAGE, since: float = 0.0) -> TickContext:
    state = GameState()
    state.update_screen(screen, 1.0, since)
    return TickContext(None, None, state, None, Classification(screen, 1.0, ()), now)  # type: ignore[arg-type]


def routine(results: list[ApprenticeResult]):
    calls = []

    def start(device):
        calls.append(device)
        return results.pop(0)

    return ApprenticeRoutine(CFG, 3.0, start), calls


def test_the_routine_looks_then_waits_its_interval():
    appr, calls = routine([ApprenticeResult(Status.ASSIGNED), ApprenticeResult(Status.NOT_READY)])
    handle = appr.wrap(lambda ctx: None)
    handle(tick(1.0))  # settling
    handle(tick(10.0))
    handle(tick(100.0))
    assert len(calls) == 1
    handle(tick(10.0 + 3600))
    assert len(calls) == 2 and appr.next_at == 10.0 + 2 * 3600


def test_a_refusal_backs_off_and_a_skip_retries_soon():
    appr, calls = routine([ApprenticeResult(Status.REFUSED), ApprenticeResult(Status.SKIPPED)])
    appr.handle(tick(10.0))
    assert appr.next_at == 10.0 + 7200
    appr.handle(tick(10.0 + 7200))
    assert appr.next_at == 10.0 + 7200 + 60 and len(calls) == 2


def test_an_error_out_of_the_call_backs_off():
    calls = []

    def start(device):
        calls.append(device)
        raise ScreenshotError("no frame")

    appr = ApprenticeRoutine(CFG, 3.0, start)
    for now in (10.0, 11.0, 12.0, 10.0 + 7199):
        with contextlib.suppress(ScreenshotError):
            appr.handle(tick(now))
    assert len(calls) == 1 and appr.next_at == 10.0 + 7200
    with pytest.raises(ScreenshotError):
        appr.handle(tick(10.0 + 7200))
    assert len(calls) == 2 and appr.next_at == 10.0 + 2 * 7200


def test_the_routine_waits_away_from_the_village():
    appr, calls = routine([ApprenticeResult(Status.ASSIGNED)])
    appr.handle(tick(10.0, Screen.BUILDER_MENU))
    assert calls == []


def test_danger_stops_the_routine():
    appr, calls = routine([ApprenticeResult(Status.DANGER, "no job")])
    appr.handle(tick(10.0))
    appr.handle(tick(10.0 + 99999))
    assert appr.stopped == "no job" and len(calls) == 1


def test_chain_keeps_the_order():
    seen = []

    def wrap(name):
        def outer(village):
            def handle(ctx):
                village(ctx)
                seen.append(name)

            return handle

        return outer

    chain(wrap("army"), wrap("apprentice"))(lambda ctx: seen.append("village"))(None)
    assert seen == ["village", "army", "apprentice"]
    assert chain(None, wrap("apprentice"))(lambda ctx: None) is not None


@pytest.fixture
def quiet_logging():
    yield
    logger = logging.getLogger("cocbot")
    for handler in list(logger.handlers):
        if getattr(handler, "_cocbot_handler", False):
            logger.removeHandler(handler)
            handler.close()


def test_read_prints_the_rows_and_the_choice(tmp_path, monkeypatch, capsys, quiet_logging):
    root = tmp_path / "project"
    (root / "config").mkdir(parents=True)
    for name in ("default.toml", "screens.toml"):
        shutil.copyfile(REPO_ROOT / "config" / name, root / "config" / name)
    monkeypatch.chdir(root)
    images = []
    for name, frame in (("menu", ag.menu()), ("dialog", ag.dialog()), ("popup", ag.popup())):
        images.append(root / f"{name}.png")
        images[-1].write_bytes(png_bytes(frame))
    assert cli.main(["apprentice", "--read", *map(str, images)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "== menu.png",
        "label Available: True",
        "== dialog.png",
        "label Available: False",
        "dialog: ready=True working=False",
        "  row y=310 minutes=1074",
        "  row y=381 minutes=735",
        "  row y=451 minutes=384",
        "  row y=523 minutes=341  <- soonest",
        "== popup.png",
        "label Available: False",
        "popup: Confirm at (601, 565)",
    ]
