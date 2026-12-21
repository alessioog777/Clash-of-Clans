"""``cocbot attack`` with the window backend, against the model of tests/attack_rig.py."""

import logging
import shutil
from pathlib import Path

import frames
import pytest
from attack_rig import AttackSim
from conftest import ATTACK_TOML, DEFAULT_TOML, SCOUT_TOML, SCREENS_TOML, VILLAGE_TOML
from fakes import FakeClock, FakeWindow, FakeWindowApi

from cocbot import cli
from cocbot.attack_cli import loot_rule
from cocbot.geometry import Frame, Point
from cocbot.lock import InputLock
from cocbot.loot import Loot
from cocbot.state import Screen
from cocbot.vision import ScreenClassifier

CONFIG = DEFAULT_TOML.parent
FILES = (
    DEFAULT_TOML,
    SCREENS_TOML,
    VILLAGE_TOML,
    SCOUT_TOML,
    ATTACK_TOML,
    CONFIG / "battle.toml",
    CONFIG / "attack_plan.toml",
    CONFIG / "reward.toml",
)


def _remembering(method):
    seen: dict[tuple, object] = {}

    def remembered(self, frame, *args):
        key = (id(self), frame[::16, ::16].tobytes(), *(frozenset(arg) for arg in args))
        if key not in seen:
            seen[key] = method(self, frame, *args)
        return seen[key]

    return remembered


class GameWindowApi(FakeWindowApi):
    """A fake window whose picture is the game model and whose input is its input."""

    def __init__(self, sim: AttackSim) -> None:
        super().__init__([FakeWindow()])
        self.sim = sim

    def capture_client(self, hwnd: int) -> Frame:
        self.calls.append(("capture_client", hwnd))
        return self.sim.screenshot()

    def mouse_up(self, hwnd: int, point: Point) -> None:
        super().mouse_up(hwnd, point)
        self.sim.tap(point)

    def mouse_wheel(self, hwnd: int, point: Point, delta: int) -> None:
        super().mouse_wheel(hwnd, point, delta)
        self.sim.wheel(point, delta // 120)


@pytest.fixture
def project(tmp_path, monkeypatch) -> Path:
    """A throw-away project root for the window backend that is also the working directory."""
    root = tmp_path / "project"
    (root / "config").mkdir(parents=True)
    (root / "tools").mkdir()
    (root / "tools" / "Bootstrapper.exe").write_bytes(b"")
    for source in FILES:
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


@pytest.fixture
def game(monkeypatch):
    """The model behind a fake window; the troop bar is read from the model."""
    clock = FakeClock()
    sim = AttackSim(clock)
    monkeypatch.setattr("cocbot.attack.read_troop_bar", lambda frame, layout: sim.read_bar(frame))
    # The classifier is the one the command builds from the copied files; it only
    # remembers its answers. The model shows the same few frames thousands of times, and
    # the stamp of the troop bar is not on the grid of the key (see attack_rig).
    # No English capture of the battle screens exists: the command gets the stand-ins.
    monkeypatch.setattr(cli, "_build_classifier", frames.classifier_with_stand_ins)
    for name in ("classify", "shows"):
        monkeypatch.setattr(ScreenClassifier, name, _remembering(getattr(ScreenClassifier, name)))
    return clock, GameWindowApi(sim)


def run(argv, runner, api, clock=None) -> int:
    clock = clock if clock is not None else FakeClock()
    return cli.main(argv, runner=runner, window_api=api, sleep=clock.sleep, clock=clock)


def test_the_parser_knows_the_attack_command():
    args = cli.build_parser().parse_args(["attack", "--max-next", "3", "--dry-run"])
    assert (args.command, args.max_next, args.dry_run) == ("attack", 3, True)
    args = cli.build_parser().parse_args(["attack"])
    assert (args.max_next, args.dry_run, args.edge) == (None, False, None)
    for edge in ("sw", "se", "nw", "ne"):
        assert cli.build_parser().parse_args(["attack", "--edge", edge]).edge == edge


@pytest.mark.parametrize("edge", ["north", "SW", ""])
def test_the_parser_refuses_an_edge_it_does_not_know(edge, capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.build_parser().parse_args(["attack", "--edge", edge])
    assert exit_info.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("loot", "accepted"),
    [
        (Loot(200000, 100000, 0), True),
        (Loot(199999, 100000, 99999), False),
        (Loot(300000, None, None), True),
        (Loot(None, 299999, 5000), False),
        (Loot(None, None, None), False),
    ],
)
def test_the_built_in_rule_counts_gold_and_elixir_and_nothing_for_an_unread_value(loot, accepted):
    assert loot_rule(300000)(loot) is accepted


def test_attack_attacks_the_first_village_with_enough_loot_and_returns_home(
    project, runner, capsys, game
):
    clock, api = game
    assert run(["attack", "--max-next", "2"], runner, api, clock) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "enemy 1: gold=229459 elixir=260081 dark_elixir=4227 -> attack",
        "done: 26 unit(s) deployed, 0 tap(s) without effect, home village: yes",
        "result: stars=3 percent=100 gold=535150 elixir=513161 dark_elixir=3934",
    ]
    sim = api.sim
    assert sim.bad == [] and sim.state == "village"
    assert len(sim.deployed) == 26 and len(sim.wheels) == 9
    assert "event=attack_end status=done committed=True deployed=26" in captured.err
    assert runner.calls == []
    # The window backend sends the wheel as posted messages over the middle of the map.
    wheels = [call for call in api.posted() if call[0] == "mouse_wheel"]
    # One notch in (the view must move), six out, two more that must not move it.
    assert [call[2:] for call in wheels] == [(Point(600, 330), 120)] + [(Point(600, 330), -120)] * 8


def test_attack_skips_villages_below_the_minimum_and_goes_home(project, runner, capsys, game):
    clock, api = game
    local = project / "config" / "local.toml"
    local.write_text(local.read_text(encoding="utf-8") + "\n[attack]\nmin_loot = 490000\n")
    assert run(["attack", "--max-next", "1"], runner, api, clock) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "enemy 1: gold=229459 elixir=260081 dark_elixir=4227 -> skip",
        "enemy 2: gold=247069 elixir=236701 dark_elixir=1671 -> skip",
        "no_target: 0 unit(s) deployed, 0 tap(s) without effect, home village: yes",
    ]
    assert api.sim.map_taps == [] and api.sim.wheels == []
    assert api.sim.pressed == ["attack", "find_match", "start_search", "next", "end_battle"]


def test_attack_dry_run_sends_no_input(project, runner, capsys, game):
    clock, api = game
    assert run(["attack", "--dry-run"], runner, api, clock) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "dry_run: 0 unit(s) deployed, 0 tap(s) without effect, home village: yes",
        "dry run: the button 'attack' would be tapped; nothing was sent",
    ]
    assert api.posted() == [] and api.sim.taps == [] and api.sim.wheels == []


def test_an_attack_that_gives_up_returns_three(project, runner, capsys, game):
    clock, api = game
    api.sim.zoom_needed = 100
    assert run(["attack", "--max-next", "0"], runner, api, clock) == 3
    captured = capsys.readouterr()
    assert captured.out.splitlines()[-1] == (
        "aborted: 0 unit(s) deployed, 0 tap(s) without effect, home village: yes"
    )
    assert "not known to be zoomed out" in captured.err
    assert api.sim.deployed == [] and api.sim.state == "village"


def test_attack_holds_the_input_lock(project, runner, capsys, game):
    clock, api = game
    with InputLock(project / "logs", "testing"):
        assert run(["attack"], runner, api, clock) == 3
    assert "another cocbot command is sending input to the game" in capsys.readouterr().err
    assert api.calls == []


@pytest.mark.parametrize("value", ["-1", "21"])
def test_attack_rejects_a_limit_outside_the_cap(project, runner, capsys, value):
    api = FakeWindowApi([FakeWindow()])
    assert run(["attack", "--max-next", value], runner, api) == 1
    assert "--max-next must be between 0 and 20" in capsys.readouterr().err
    assert api.calls == []


def test_attack_is_refused_without_the_screens_after_the_first_deploy(project, runner, capsys):
    # A screens file without the "Surrender" battle and the result screen: an attack would
    # deploy one unit, see only unknown frames and lose the battle.
    screens = project / "config" / "screens.toml"
    chunks = screens.read_text(encoding="utf-8").split("[[screen]]")
    needed = ('id = "battle_active"', 'id = "battle_result"')
    kept = [chunk for chunk in chunks if not any(screen in chunk for screen in needed)]
    assert len(kept) == len(chunks) - 2
    screens.write_text("[[screen]]".join(kept), encoding="utf-8")
    api = FakeWindowApi([FakeWindow()])
    assert run(["attack"], runner, api) == 1
    err = capsys.readouterr().err
    assert "battle_active" in err and "battle_result" in err
    assert api.calls == []


def test_attack_does_not_start_the_game(project, runner, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_build_classifier", frames.classifier_with_stand_ins)
    api = FakeWindowApi([])
    assert run(["attack"], runner, api) == 3
    assert "cocbot start" in capsys.readouterr().err
    assert runner.calls == []


def test_attack_needs_its_files(project, runner, capsys):
    (project / "config" / "attack_plan.toml").unlink()
    api = FakeWindowApi([FakeWindow()])
    assert run(["attack"], runner, api) == 1
    assert "attack_plan.toml" in capsys.readouterr().err
    assert api.calls == []


@pytest.mark.parametrize("edge", ["se", "nw", "ne"])
def test_attack_puts_the_troops_on_the_edge_it_is_told(project, runner, capsys, game, edge):
    clock, api = game
    assert run(["attack", "--max-next", "2", "--edge", edge], runner, api, clock) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines()[1] == (
        "done: 26 unit(s) deployed, 0 tap(s) without effect, home village: yes"
    )
    sim = api.sim
    assert sim.bad == [] and sim.state == "village"
    spells = {Point(600, 335), Point(520, 375)}
    troops = [point for _, point in sim.deployed if point not in spells]
    assert len(troops) == 20
    assert {sim.edge_of(point) for point in troops} == {edge}
    assert f"event=attack_commit edge={edge}" in captured.err


def test_a_refused_first_edge_falls_back_to_the_plans_order(project, runner, capsys, game):
    clock, api = game
    api.sim.red = {"se"}
    assert run(["attack", "--max-next", "2", "--edge", "se"], runner, api, clock) == 0
    captured = capsys.readouterr()
    assert "event=attack_next_edge edge=sw" in captured.err
    assert "event=attack_commit edge=sw" in captured.err
    assert api.sim.bad == [] and api.sim.state == "village"


def test_run_attack_is_refused_without_the_battle_screens(window_config):
    # make_farm builds the farm of `cocbot run --attack` before the run starts.
    from cocbot.errors import VisionError
    from cocbot.farm import make_farm

    # The shipped definitions without the "Surrender" battle and the result screen.
    needed = {Screen.BATTLE_ACTIVE, Screen.BATTLE_RESULT}
    shipped = frames.shipped_classifier()
    kept = [d for d in shipped._definitions if d.screen not in needed]
    with pytest.raises(VisionError, match="battle_active, battle_result"):
        make_farm(window_config, ScreenClassifier(kept))
