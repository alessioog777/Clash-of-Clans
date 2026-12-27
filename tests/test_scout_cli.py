"""``cocbot loot`` and ``cocbot scout`` with the window backend, and the supervisor's view
of the attack screens."""

import logging
import shutil
from dataclasses import replace
from pathlib import Path

import frames
import pytest
from conftest import DEFAULT_TOML, SCOUT_TOML, SCREENS_TOML, VILLAGE_TOML
from fakes import FakeClock, FakeWindow, FakeWindowApi, png_bytes
from scout_rig import GameSim
from supervisor_rig import Rig, events

from cocbot import cli
from cocbot.geometry import Frame, Point
from cocbot.handlers import build_registry
from cocbot.left_open import CLOSE_AT
from cocbot.lock import InputLock
from cocbot.state import Screen
from cocbot.watchdog import Action


class GameWindowApi(FakeWindowApi):
    """A fake window whose picture is the game model and whose clicks are its taps."""

    def __init__(self, sim: GameSim) -> None:
        super().__init__([FakeWindow()])
        self.sim = sim

    def capture_client(self, hwnd: int) -> Frame:
        self.calls.append(("capture_client", hwnd))
        return self.sim.screenshot()

    def mouse_up(self, hwnd: int, point: Point) -> None:
        super().mouse_up(hwnd, point)
        self.sim.tap(point)


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    """A throw-away project root for the window backend that is also the working directory."""
    root = tmp_path / "project"
    (root / "config").mkdir(parents=True)
    (root / "tools").mkdir()
    (root / "tools" / "Bootstrapper.exe").write_bytes(b"")
    for source in (DEFAULT_TOML, SCREENS_TOML, VILLAGE_TOML, SCOUT_TOML):
        shutil.copyfile(source, root / "config" / source.name)
    (root / "config" / "local.toml").write_text(
        '[bot]\nbackend = "window"\n\n'
        "[window]\n"
        f'launcher_path = "{(root / "tools" / "Bootstrapper.exe").as_posix()}"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(root)
    yield root
    logger = logging.getLogger("cocbot")
    for handler in list(logger.handlers):
        if getattr(handler, "_cocbot_handler", False):
            logger.removeHandler(handler)
            handler.close()


def run(argv, runner, api, clock=None) -> int:
    clock = clock if clock is not None else FakeClock()
    return cli.main(argv, runner=runner, window_api=api, sleep=clock.sleep, clock=clock)


def mouse_downs(api) -> list[Point]:
    return [call[2] for call in api.posted() if call[0] == "mouse_down"]


def test_the_parser_knows_the_scout_commands():
    parser = cli.build_parser()
    assert parser.parse_args(["loot"]).image is None
    args = parser.parse_args(["scout"])
    assert (args.max_next, args.dry_run) == (None, False)
    args = parser.parse_args(["scout", "--max-next", "3", "--dry-run"])
    assert (args.max_next, args.dry_run) == (3, True)


def test_loot_from_an_image(project, runner, capsys):
    path = project / "frame.png"
    path.write_bytes(png_bytes(frames.enemy_frame(1, frames.enemy_strips("e5"))))
    assert cli.main(["loot", "--image", str(path)], runner=runner) == 0
    assert capsys.readouterr().out.splitlines() == [
        "gold: 497884",
        "elixir: 473731",
        "dark_elixir: 8285",
    ]
    assert runner.calls == []


def test_loot_live_takes_one_frame_and_taps_nothing(project, runner, capsys):
    api = FakeWindowApi([FakeWindow()])
    api.frames = [frames.enemy_frame(1, {"gold": "gold_unreadable_164328_1"})]
    assert run(["loot"], runner, api) == 0
    assert capsys.readouterr().out.splitlines() == [
        "gold: unknown",
        "elixir: 260081",
        "dark_elixir: 4227",
    ]
    assert api.count("capture_client") == 1
    assert api.posted() == []


def test_loot_on_the_village_is_unknown(project, runner, capsys):
    api = FakeWindowApi([FakeWindow()])
    api.frames = [frames.village_frame(1)]
    assert run(["loot"], runner, api) == 0
    assert capsys.readouterr().out.split() == [
        "gold:",
        "unknown",
        "elixir:",
        "unknown",
        "dark_elixir:",
        "unknown",
    ]


def test_scout_walks_prints_the_loot_and_returns_home(project, runner, capsys):
    clock = FakeClock()
    api = GameWindowApi(GameSim(clock))
    assert run(["scout", "--max-next", "2"], runner, api, clock) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "enemy 1: gold=229459 elixir=260081 dark_elixir=4227 -> skip",
        "enemy 2: gold=247069 elixir=236701 dark_elixir=1671 -> skip",
        "enemy 3: gold=164328 elixir=185784 dark_elixir=2522 -> skip",
        "done: 3 enemy village(s), 2 next tap(s), home village: yes",
    ]
    assert api.sim.pressed == [
        "attack",
        "find_match",
        "start_search",
        "next",
        "next",
        "end_battle",
    ]
    assert mouse_downs(api) == [
        Point(72, 678),
        Point(170, 525),
        Point(1015, 613),
        Point(1100, 570),
        Point(1100, 570),
        Point(80, 590),
    ]
    assert api.sim.map_taps == []
    assert api.sim.state == "village"
    assert "event=scout_end status=done enemies=3 next_taps=2 home=True" in captured.err
    assert runner.calls == []


def test_scout_dry_run_sends_no_input(project, runner, capsys):
    clock = FakeClock()
    api = GameWindowApi(GameSim(clock))
    assert run(["scout", "--dry-run"], runner, api, clock) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "dry_run: 0 enemy village(s), 0 next tap(s), home village: yes",
        "dry run: the button 'attack' would be tapped; nothing was sent",
    ]
    assert api.posted() == []
    assert api.sim.taps == []
    assert "event=dry_tap x=72 y=678" in captured.err


def test_scout_that_gives_up_returns_three(project, runner, capsys):
    clock = FakeClock()
    api = GameWindowApi(GameSim(clock, state="attack_menu"))
    assert run(["scout", "--max-next", "1"], runner, api, clock) == 3
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "aborted: 0 enemy village(s), 0 next tap(s), home village: no"
    ]
    assert "not on the home village (screen: attack_menu)" in captured.err
    assert api.posted() == []


@pytest.mark.parametrize(
    "argv", [["scout"], ["run", "--max-ticks", "1"], ["tap", "600", "300"], ["swipe"] + ["9"] * 4]
)
def test_a_command_that_sends_input_refuses_while_another_one_runs(project, runner, capsys, argv):
    # What another cocbot process (a running `cocbot run`) holds.
    api = FakeWindowApi([FakeWindow()])
    with InputLock(project / "logs", "testing"):
        assert run(argv, runner, api) == 3
    assert "another cocbot command is sending input to the game" in capsys.readouterr().err
    assert api.calls == [] and runner.calls == []


def test_the_input_lock_is_released_when_a_command_ends(project, runner, capsys):
    clock = FakeClock()
    api = GameWindowApi(GameSim(clock))
    assert run(["scout", "--max-next", "0"], runner, api, clock) == 0
    assert (project / "logs" / "input.lock").exists()
    with InputLock(project / "logs", "testing"):
        pass
    # Commands that only look need no lock.
    with InputLock(project / "logs", "testing"):
        assert run(["screen"], runner, api, clock) == 0


def test_a_closed_output_pipe_ends_the_run_at_home(project, runner, monkeypatch):
    clock = FakeClock()
    sim = GameSim(clock)
    real_print = print

    def broken(*args, **kwargs):
        if args and str(args[0]).startswith("enemy "):
            raise BrokenPipeError("the pipe is closed")
        real_print(*args, **kwargs)

    monkeypatch.setattr("builtins.print", broken)
    assert run(["scout", "--max-next", "2"], runner, GameWindowApi(sim), clock) == 3
    assert sim.pressed == ["attack", "find_match", "start_search", "end_battle"]
    assert sim.state == "village"


@pytest.mark.parametrize("value", ["-1", "61"])
def test_scout_rejects_a_limit_outside_the_cap(project, runner, capsys, value):
    api = FakeWindowApi([FakeWindow()])
    assert run(["scout", "--max-next", value], runner, api) == 1
    assert "--max-next must be between 0 and 60" in capsys.readouterr().err
    assert api.calls == []


def test_scout_does_not_start_the_game(project, runner, capsys):
    api = FakeWindowApi([])
    assert run(["scout"], runner, api) == 3
    assert "cocbot start" in capsys.readouterr().err
    assert runner.calls == []


@pytest.mark.parametrize("command", ["loot", "scout"])
def test_the_scout_commands_need_a_layout_for_the_frame_size(project, runner, capsys, command):
    path = project / "config" / "scout.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("frame_size = [1200, 750]", "frame_size = [1280, 720]"), "utf-8")
    api = FakeWindowApi([FakeWindow()])
    api.frames = [frames.village_frame(1)]
    assert run([command], runner, api) == 1
    assert "does not fit 1200x750 frames" in capsys.readouterr().err
    assert api.posted() == []


# --- `cocbot run` has no routine for the attack screens yet ---


@pytest.mark.parametrize(
    ("frame", "screen"),
    [
        (frames.attack_menu_frame(1), Screen.ATTACK_MENU),
        (frames.army_window_frame(1), Screen.ARMY_WINDOW),
        (frames.enemy_frame(1), Screen.SCOUT),
        (frames.enemy_frame(1, battle=True), Screen.BATTLE),
    ],
)
def test_the_supervisor_at_most_closes_an_attack_screen_and_restarts_like_for_an_unknown_one(
    window_config, clock, supervisor_logs, frame, screen
):
    fast = replace(
        window_config, watchdog=replace(window_config.watchdog, unknown_screen_s=10, frozen_s=999)
    )
    classifier = frames.shipped_classifier()
    registry = build_registry(fast, classifier, sleep=clock.sleep)
    rig = Rig(
        fast, clock, frames=[frame], classifier=classifier, registry=registry, size=frames.SIZE
    )
    rig.supervisor.startup()
    assert rig.ticks(6) == [Action.NONE] * 5 + [Action.RESTART_GAME]
    assert rig.supervisor.state.screen is screen
    # Only what ``left_open`` closes is tapped, once here; a battle or a base never.
    closing = [("tap", CLOSE_AT[screen])] if screen in CLOSE_AT else []
    assert [action for action in rig.device.actions if action[0] != "screenshot"] == closing
    (escalation,) = events(supervisor_logs, "escalation")
    assert "symptom=unknown_screen" in escalation.getMessage()
