"""The control terminal: changed minds, leaving, and what a killed run leaves behind."""

import io
import logging
import os
import subprocess
import sys
from dataclasses import replace

import pytest
from test_panel import World, make_panel

from cocbot.control_files import CONTROL_FILE, ControlAction, Phase, read_request
from cocbot.errors import ConfigError
from cocbot.log_setup import setup_logging
from cocbot.panel import NightSwitch, Panel
from cocbot.panel_log import LogTail
from cocbot.panel_run import FOREIGN_AFTER_S, Mode, RunStatus, RunView
from cocbot.panel_view import AnsiPainter
from cocbot.proc import is_alive


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def panel(world):
    return make_panel(world)


def test_the_state_a_killed_run_left_behind_is_not_the_run_that_goes_on(world, tmp_path):
    world.state(attack=False)
    world.alive = False
    world.now += 60
    # The lock is held by another command, e.g. `cocbot scout`.
    assert world.runs.look().pid is None
    assert world.runs.request(ControlAction.STOP) is False
    assert not (tmp_path / CONTROL_FILE).exists()
    world.now += FOREIGN_AFTER_S
    assert world.runs.look().status is RunStatus.FOREIGN


def test_a_new_run_is_not_taken_for_the_killed_one_before_it(world):
    world.state(attack=False)
    world.now += 60
    # It holds the lock some seconds before it writes its own state; the process id of
    # the killed run may be in use again.
    world.runs.start(Mode.FARM)
    assert world.runs.look() == RunView(RunStatus.STARTING, Mode.FARM, False, world.now)
    world.state(pid=78)
    assert world.runs.look().pid == 78


def test_whether_a_process_is_alive():
    child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        assert is_alive(child.pid) is True
    finally:
        child.communicate(b"\n", timeout=60)
    assert is_alive(os.getpid()) is True
    if sys.platform == "win32":  # its handle is still open here
        assert is_alive(child.pid) is False


def test_a_stop_after_a_switch_starts_nothing(panel, world, tmp_path):
    state = world.state(attack=True)
    panel.refresh()
    panel.press("1")
    first = read_request(tmp_path)
    panel.press("s")
    assert read_request(tmp_path) == first
    world.state(Phase.STOPPED, run_id=state.run_id, reason="control")
    panel.refresh()
    assert world.started == []


def test_a_stop_while_the_old_run_ends_starts_nothing(panel, world):
    state = world.state(attack=True)
    panel.refresh()
    panel.press("1")
    world.state(Phase.STOPPED, run_id=state.run_id, reason="control")
    world.locked = True  # its last moment
    panel.refresh()
    panel.press("s")
    world.locked = False
    panel.refresh()
    assert world.started == []


def test_the_bot_goes_on_when_the_user_says_so_while_leaving(panel, world, tmp_path):
    world.state(Phase.PAUSED)
    panel.refresh()
    panel.press("q")
    panel.press("j")
    assert panel.done
    assert read_request(tmp_path).action is ControlAction.RESUME
    assert panel.view.waiting is ControlAction.RESUME


def test_the_terminal_can_be_left_at_once_after_ordering_the_stop(panel, world, tmp_path):
    world.state()
    panel.refresh()
    panel.press("q")
    panel.press("n")
    assert not panel.done
    panel.press("q")
    assert panel.done
    assert read_request(tmp_path).action is ControlAction.STOP


def test_a_quiet_run_prints_errors_only(tmp_path, config, capsys):
    setup_logging(replace(config.logging, dir=tmp_path), quiet=True)
    log = logging.getLogger("cocbot.x")
    log.warning("event=a")
    log.error("event=b")
    assert capsys.readouterr().err == "ERROR cocbot.x: event=b\n"
    assert "event=a" in (tmp_path / "cocbot.log").read_text()


def test_a_window_of_another_size_is_drawn_afresh_and_the_table_still_fits(world):
    # Live 23.12.: a narrower window kept pieces of the old lines.
    size, out = [(80, 40)], io.StringIO()
    panel = Panel(
        world.runs, LogTail(world.directory / "cocbot.log"), AnsiPainter(out), size=lambda: size[0]
    )
    panel.refresh()
    panel.refresh()
    assert "\x1b[2J" not in out.getvalue()
    size[0] = (72, 40)
    panel.refresh()
    panel.refresh()
    assert out.getvalue().count("\x1b[2J") == 1
    rows = [line for line in out.getvalue().splitlines() if "Heute" in line]
    assert len(rows) == 4 and all(len(row.split()) >= 6 for row in rows)


def test_a_config_that_cannot_be_read_is_written_down_once(monkeypatch, caplog):
    """The window asks every second."""
    answers = [ConfigError("bad"), ConfigError("bad"), ConfigError("worse")]

    def night_config(_path):
        raise answers.pop(0)

    monkeypatch.setattr("cocbot.panel.night_config", night_config)
    switch = NightSwitch(None)
    with caplog.at_level(logging.WARNING, logger="cocbot.panel"):
        assert [switch() for _ in range(3)] == [False] * 3
    assert len(caplog.records) == 2
