"""The terminal's part of the automatic update, and the files of a release."""

import io
import json
import time
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from test_panel import World

from cocbot.attack_zap import LIGHTNING, ZapTarget, plan_zaps
from cocbot.control_files import ControlAction, Phase, read_request
from cocbot.geometry import Point
from cocbot.panel import Panel, resume
from cocbot.panel_log import LogTail
from cocbot.panel_run import Earlier, Mode, RunStatus, RunView
from cocbot.panel_view import PlainPainter
from cocbot.updates import RESUME_FILE, RESUME_MAX_S, Updater, make_updater, take_resume

ROOT = Path(__file__).parents[1]
FLAGS = ("--attack", "--upgrade")
STOPPED = RunView(RunStatus.STOPPED)
RUNNING = RunView(RunStatus.RUNNING, Mode.FARM)


class FakeRuns:
    def __init__(self) -> None:
        self.view = RUNNING
        self.requests: list[ControlAction] = []

    def look(self):
        return self.view

    def earlier(self):
        return Earlier(FLAGS, False, "x")

    def request(self, action):
        self.requests.append(action)
        return True


@pytest.fixture
def runs():
    return FakeRuns()


@pytest.fixture
def updater(runs, tmp_path):
    answers = iter([OSError("offline"), "1.0.0", "1.0.1"])

    def latest():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return Updater(runs, tmp_path, "1.0.0", latest=latest, clock=lambda: 100.0)


def ready(updater):
    for _ in range(3):
        updater.check()


def test_nothing_happens_without_a_newer_release(updater, runs):
    updater.check()
    updater.check()
    assert updater.tick(STOPPED, busy=False) is False
    assert updater.tick(RUNNING, busy=False) is False
    assert runs.requests == []


def test_a_running_bot_finishes_and_goes_on_afterwards(updater, runs, tmp_path):
    ready(updater)
    assert updater.tick(RUNNING, busy=True) is False
    assert runs.requests == []
    assert updater.tick(RUNNING, busy=False) is False
    assert updater.tick(RUNNING, busy=False) is False
    assert runs.requests == [ControlAction.STOP]
    assert "Neue Version" in updater.message
    assert updater.tick(STOPPED, busy=False) is True
    assert take_resume(tmp_path, 130.0) == Earlier(FLAGS, False, "")
    assert take_resume(tmp_path, 130.0) is None


def test_a_stopped_bot_stays_stopped(updater, tmp_path):
    ready(updater)
    assert updater.tick(STOPPED, busy=False) is True
    assert not (tmp_path / RESUME_FILE).exists()


@pytest.mark.parametrize(
    "view",
    [
        RunView(RunStatus.PAUSED, Mode.FARM),
        RunView(RunStatus.FOREIGN),
        RunView(RunStatus.STARTING, Mode.FARM),
        RunView(RunStatus.RUNNING, Mode.WAR),
        RunView(RunStatus.RUNNING, Mode.FARM, waiting=ControlAction.PAUSE),
    ],
)
def test_other_runs_are_not_stopped(updater, runs, view):
    ready(updater)
    assert updater.tick(view, busy=False) is False
    assert runs.requests == []


def test_the_users_own_order_wins(updater, runs, tmp_path):
    ready(updater)
    updater.tick(RUNNING, busy=False)
    updater.user_acted()
    assert updater.tick(STOPPED, busy=False) is True
    assert not (tmp_path / RESUME_FILE).exists()


def test_closing_the_terminal_lets_the_bot_go_on(updater, runs):
    ready(updater)
    updater.tick(RUNNING, busy=False)
    runs.view = RunView(RunStatus.RUNNING, Mode.FARM, waiting=ControlAction.STOP)
    updater.user_acted(leaving=True)
    assert runs.requests == [ControlAction.STOP, ControlAction.RESUME]


def test_a_version_that_did_not_start_is_not_fetched_again(runs, tmp_path):
    updater = Updater(runs, tmp_path, "1.0.0", skip="1.0.1", latest=lambda: "1.0.1")
    updater.check()
    assert updater.tick(STOPPED, busy=False) is False


@pytest.mark.parametrize(
    "note",
    [
        "no json",
        "[]",
        "[" * 100_000,
        json.dumps({"at": 100, "flags": [["--attack"]], "dry_run": False}),
        json.dumps({"at": 100, "flags": ["--rm"], "dry_run": False}),
        json.dumps({"at": 100, "flags": ["--attack"], "dry_run": 1}),
        json.dumps({"at": 130 - RESUME_MAX_S - 1, "flags": ["--attack"], "dry_run": False}),
    ],
)
def test_a_strange_or_old_note_starts_nothing(tmp_path, note):
    (tmp_path / RESUME_FILE).write_text(note, encoding="utf-8")
    assert take_resume(tmp_path, 130.0) is None
    assert not (tmp_path / RESUME_FILE).exists()


def test_only_the_exe_updates(runs, tmp_path):
    (tmp_path / "version.txt").write_text("1.0.0\n", encoding="utf-8")
    assert make_updater(runs, tmp_path, tmp_path, {}) is None
    assert make_updater(runs, tmp_path, tmp_path, {"COCBOT_LAUNCHER": "1"}) is not None
    assert make_updater(runs, tmp_path, tmp_path / "x", {"COCBOT_LAUNCHER": "1"}) is None


# -- the files of a release ----------------------------------------------------------------


@pytest.fixture
def build(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import build_release

    return build_release


def test_the_settings_of_the_exe_reach_every_file(build):
    files = build.app_files(ROOT)
    assert "config/local.toml" not in files and "src/cocbot/cli.py" in files
    for name, settings in build.SETTINGS.items():
        data = tomllib.loads(files[f"config/{name}"].decode("utf-8"))
        for table, keys in settings.items():
            part = data
            for step in filter(None, table.split(".")):
                part = part[step]
            for key, value in keys.items():
                assert part[key] == tomllib.loads(f"v = {value}")["v"], (name, table, key)


def test_a_setting_that_is_gone_stops_the_build(build):
    with pytest.raises(SystemExit):
        build.with_settings("[a]\nx = 1\n", {"b": {"x": "2"}})
    assert build.with_settings("[a]\nx = 1\n[b]\nx = 1\n", {"b": {"x": "2"}}) == (
        "[a]\nx = 1\n[b]\nx = 2\n"
    )


def test_the_configuration_of_the_exe_loads(build, tmp_path):
    from cocbot.config import load_config

    for name, data in build.app_files(ROOT).items():
        if name.startswith("config/"):
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    config = load_config(root=tmp_path)
    assert config.bot.detect_account is True
    assert config.upgrade.menu.enabled and not config.upgrade.menu.decide_only
    assert config.edge_points.step_out == config.edge_points.anchor == "use"
    assert config.castle.enabled is False  # the whole clan sees it: the user decides


def test_the_spells_of_the_exe_take_two_air_defenses_of_town_hall_12_and_14(build):
    settings = build.SETTINGS["default.toml"]["zap"]
    assert settings["mode"] == '"use"'
    places = [ZapTarget(Point(500 + n, 300), 1.0) for n in range(4)]
    for hitpoints in (1400, int(settings["air_defense_hitpoints"])):
        targets = [replace(place, hitpoints=hitpoints) for place in places]
        zaps = plan_zaps(targets, bolts=6, damage=480, quakes=3, first=0.25)
        assert len({zap.point for zap in zaps}) == 2
        assert [zap.count for zap in zaps if zap.unit == LIGHTNING] == [3, 3]


# -- a new version -------------------------------------------------------------------------


def test_the_panel_ends_for_a_new_version_and_the_next_one_goes_on(tmp_path):
    world = World(tmp_path)
    state = world.state()
    updater = Updater(world.runs, tmp_path, "1", latest=lambda: "2", clock=time.time)
    updater.check()
    panel = Panel(world.runs, LogTail(tmp_path / "cocbot.log"), PlainPainter(io.StringIO()),
                  updater=updater)  # fmt: skip
    panel.refresh()
    assert read_request(tmp_path).action is ControlAction.STOP
    assert not panel.done
    world.state(Phase.STOPPED, run_id=state.run_id, reason="control")
    panel.refresh()
    assert panel.done and panel.updating

    after = Panel(world.runs, LogTail(tmp_path / "cocbot.log"), PlainPainter(io.StringIO()))
    resume(after, world.runs, tmp_path)
    assert len(world.started) == 1 and "--attack" in world.started[0]


def test_a_run_of_before_night_farm_gets_what_its_mode_has_today(tmp_path):
    world = World(tmp_path)
    note = {"at": time.time(), "flags": ["--upgrade", "--night"], "dry_run": False}
    (tmp_path / RESUME_FILE).write_text(json.dumps(note), encoding="utf-8")
    panel = Panel(world.runs, LogTail(tmp_path / "cocbot.log"), PlainPainter(io.StringIO()))
    resume(panel, world.runs, tmp_path)
    assert world.started[0][4:] == ["run", "--upgrade", "--night", "--night-farm"]


def test_the_note_is_there_before_the_bot_has_stopped(updater, tmp_path):
    ready(updater)
    updater.tick(RUNNING, busy=False)
    assert take_resume(tmp_path, 130.0) == Earlier(FLAGS, False, "")
