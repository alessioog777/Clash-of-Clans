"""Pause, resume and stop of ``cocbot run``: the files, the rules and the main loop."""

import json
import logging
import os

import pytest
from fakes import make_frame
from supervisor_rig import SIZE, Rig, events
from test_supervisor_lock import Lock

from cocbot import control, control_files
from cocbot.control import GRACE_S, RunControl, Step
from cocbot.control_files import (
    CONTROL_FILE,
    STATE_FILE,
    ControlAction,
    Phase,
    read_request,
    read_state,
    write_request,
)
from cocbot.errors import WatchdogGaveUp
from cocbot.state import Screen
from cocbot.supervisor import HandlerRegistry
from cocbot.vision import Classification


@pytest.fixture
def ctl(tmp_path):
    return RunControl(tmp_path, attack=True, wall_clock=lambda: 1000.0)


def ask(ctl, tmp_path, action):
    return write_request(tmp_path, ctl.state.run_id, action, 1001.0)


class Screens:
    """Classifier: one screen per tick, the last one stays."""

    has_definitions = True

    def __init__(self, *screens: Screen) -> None:
        self.screens = list(screens)

    def classify(self, frame) -> Classification:
        screen = self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]
        return Classification(screen, 1.0, ())


# -- the files -----------------------------------------------------------------------------


def test_a_run_introduces_itself_and_says_how_it_ended(ctl, tmp_path):
    with ctl:
        state = read_state(tmp_path)
        assert (state.pid, state.since, state.attack) == (os.getpid(), 1000.0, True)
        assert (state.phase, state.run_id) == (Phase.STARTING, ctl.state.run_id)
        ctl.step(0.0)
        assert read_state(tmp_path).phase is Phase.RUNNING
    ended = read_state(tmp_path)
    assert (ended.phase, ended.reason) == (Phase.STOPPED, "max_ticks")
    assert [p.name for p in tmp_path.iterdir()] == [STATE_FILE]


@pytest.mark.parametrize(
    ("error", "reason"),
    [(KeyboardInterrupt(), "interrupt"), (WatchdogGaveUp("it hung"), "WatchdogGaveUp: it hung")],
)
def test_the_reason_of_an_error_is_kept(ctl, tmp_path, error, reason):
    with pytest.raises(type(error)), ctl:
        raise error
    assert read_state(tmp_path).reason == reason


@pytest.mark.parametrize(
    "change",
    [
        {"version": 2},
        {"action": "restart"},
        {"id": "../x"},
        {"run_id": 5},
        {"at": "now"},
        {"at": True},
        {"at": float("nan")},
        {"at": 1e30},
        {"extra": 1},
    ],
)
def test_a_request_that_is_not_exactly_as_expected_counts_as_none(ctl, tmp_path, change):
    ask(ctl, tmp_path, ControlAction.STOP)
    path = tmp_path / CONTROL_FILE
    assert read_request(tmp_path).action is ControlAction.STOP
    path.write_text(json.dumps(json.loads(path.read_text()) | change))
    assert read_request(tmp_path) is None


@pytest.mark.parametrize("since", [float("inf"), float("nan"), 1e30, -5])
def test_a_state_with_an_impossible_time_counts_as_none(ctl, tmp_path, since):
    with ctl:
        path = tmp_path / STATE_FILE
        path.write_text(json.dumps(json.loads(path.read_text()) | {"since": since}))
        assert read_state(tmp_path) is None


@pytest.mark.parametrize("raw", [b"", b"[]", b"{", b"\xff\xfe{", b"[" * 5000, b" " * 9000 + b"{}"])
def test_garbage_in_the_files_counts_as_nothing(tmp_path, raw):
    (tmp_path / CONTROL_FILE).write_bytes(raw)
    (tmp_path / STATE_FILE).write_bytes(raw)
    assert read_request(tmp_path) is None
    assert read_state(tmp_path) is None


def test_a_file_that_is_being_read_is_replaced_a_moment_later(tmp_path, monkeypatch):
    real, refused = os.replace, []

    def replace(src, dst):
        if len(refused) < 2:
            refused.append(dst)
            raise PermissionError(13, "in use")
        real(src, dst)

    monkeypatch.setattr(control_files.os, "replace", replace)
    monkeypatch.setattr(control_files.time, "sleep", lambda s: None)
    control_files.write_json(tmp_path / "a.json", {"x": 1})
    assert len(refused) == 2
    assert json.loads((tmp_path / "a.json").read_text()) == {"x": 1}


def test_a_state_that_cannot_be_written_never_ends_the_run(ctl, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    failing = [True]
    real = control.write_state

    def write(directory, state):
        if failing[0]:
            raise OSError("disk full")
        real(directory, state)

    monkeypatch.setattr(control, "write_state", write)
    with ctl:
        assert ctl.step(0.0) is Step.TICK
        assert ctl.step(1.0) is Step.TICK
        # By identity: pytest may hang its handler on two loggers and see a record twice.
        found = {id(r) for r in caplog.records if "control_state_failed" in r.getMessage()}
        assert len(found) == 1
        failing[0] = False
        ctl.step(2.0)
        assert read_state(tmp_path).phase is Phase.RUNNING


# -- the rules -----------------------------------------------------------------------------


def test_a_request_for_another_run_is_ignored(ctl, tmp_path):
    write_request(tmp_path, control_files.new_id(), ControlAction.STOP, 1.0)
    assert ctl.step(0.0) is Step.TICK
    assert ctl.holds(Screen.VILLAGE) is False
    assert ctl.state.request_id == ""


def test_a_request_waits_for_a_screen_on_which_nothing_is_open(ctl, tmp_path):
    request = ask(ctl, tmp_path, ControlAction.STOP)
    assert ctl.step(0.0) is Step.TICK
    heard = read_state(tmp_path)
    assert (heard.request_id, heard.request_done) == (request.id, False)
    for screen in (Screen.BATTLE, Screen.BUILDER_MENU, Screen.UPGRADE_DIALOG, Screen.UNKNOWN):
        assert ctl.holds(screen) is False
    assert ctl.step(GRACE_S - 1) is Step.TICK
    assert ctl.holds(Screen.VILLAGE) is True
    assert read_state(tmp_path).request_done is True
    assert ctl.step(GRACE_S) is Step.STOP


def test_a_stuck_screen_does_not_keep_a_request_waiting_for_ever(ctl, tmp_path):
    ask(ctl, tmp_path, ControlAction.STOP)
    ctl.step(10.0)
    assert ctl.step(10.0 + GRACE_S - 0.1) is Step.TICK
    assert ctl.step(10.0 + GRACE_S) is Step.STOP


def test_without_input_a_request_is_carried_out_at_once(ctl, tmp_path):
    ask(ctl, tmp_path, ControlAction.PAUSE)
    assert ctl.step(0.0, idle=True) is Step.PAUSED


def test_pause_resume_and_stop_while_paused(ctl, tmp_path):
    ask(ctl, tmp_path, ControlAction.PAUSE)
    ctl.step(0.0)
    assert ctl.holds(Screen.VILLAGE) is True
    assert [ctl.step(1.0), ctl.step(2.0)] == [Step.PAUSED, Step.PAUSED]
    assert read_state(tmp_path).phase is Phase.PAUSED
    ask(ctl, tmp_path, ControlAction.RESUME)
    assert [ctl.step(3.0), ctl.step(4.0)] == [Step.RESUMED, Step.TICK]
    assert ctl.holds(Screen.VILLAGE) is False
    ask(ctl, tmp_path, ControlAction.PAUSE)
    ctl.step(5.0, idle=True)
    ask(ctl, tmp_path, ControlAction.STOP)
    assert ctl.step(6.0) is Step.STOP


def test_resume_takes_back_a_stop_that_still_waits(ctl, tmp_path):
    ask(ctl, tmp_path, ControlAction.STOP)
    ctl.step(0.0)
    ask(ctl, tmp_path, ControlAction.RESUME)
    assert ctl.step(1.0) is Step.TICK
    assert ctl.holds(Screen.VILLAGE) is False
    assert ctl.step(GRACE_S * 2) is Step.TICK


# -- the main loop -------------------------------------------------------------------------


def controlled(config, clock, ctl, classifier, handler, **kwargs):
    rig = Rig(
        config, clock, classifier=classifier, registry=HandlerRegistry(default=handler), **kwargs
    )
    rig.supervisor._control = ctl
    return rig


def test_the_loop_stops_before_the_next_village_handler(
    fast, clock, ctl, tmp_path, supervisor_logs
):
    screens = Screens(Screen.VILLAGE, Screen.BATTLE, Screen.BATTLE, Screen.VILLAGE)
    seen = []

    def handler(ctx):
        seen.append(ctx.classification.screen)
        if len(seen) == 1:  # the request comes in the middle of a routine
            ask(ctl, tmp_path, ControlAction.STOP)

    rig = controlled(fast, clock, ctl, screens, handler)
    with ctl:
        rig.supervisor.run(max_ticks=50)
    assert seen == [Screen.VILLAGE, Screen.BATTLE, Screen.BATTLE]
    assert rig.supervisor.ticks == 4
    (record,) = events(supervisor_logs, "stop")
    assert record.getMessage() == "event=stop reason=control ticks=4"
    assert read_state(tmp_path).reason == "control"


def test_a_long_pause_sends_nothing_and_does_not_wake_the_watchdog(fast, clock, ctl, tmp_path):
    seen = []
    # Always the same frame: without the pause it counts as frozen after 10 s.
    rig = controlled(fast, clock, ctl, Screens(Screen.VILLAGE), seen.append,
                     frames=[make_frame(SIZE, seed=5)])  # fmt: skip
    shots = []
    real = rig.device.screenshot
    rig.device.screenshot = lambda: (shots.append(clock()), real())[1]
    ask(ctl, tmp_path, ControlAction.PAUSE)
    sleeps = []

    def sleep(seconds):
        clock.sleep(seconds)
        sleeps.append(seconds)
        if len(sleeps) == 1000:
            ask(ctl, tmp_path, ControlAction.RESUME)

    rig.supervisor._sleep = sleep
    rig.supervisor.startup()
    calls = list(rig.game.calls)
    rig.supervisor.startup = lambda: None
    rig.supervisor.run(max_ticks=3)
    assert len(sleeps) == 1000 + 2
    assert len(shots) == 3  # one before the pause, two after it
    assert len(seen) == 2  # the first village frame was held back
    assert rig.supervisor.state.total_game_restarts == 0
    assert [c for c in rig.game.calls[len(calls) :] if "restart" in str(c)] == []


def test_a_locked_session_does_not_keep_the_run_from_stopping(fast, clock, ctl, tmp_path):
    rig = controlled(fast, clock, ctl, Screens(Screen.VILLAGE), lambda ctx: None,
                     lock_state=Lock(locked=True))  # fmt: skip
    rig.supervisor._sleep = lambda s: ask(ctl, tmp_path, ControlAction.STOP)
    rig.supervisor.run(max_ticks=9)
    assert rig.supervisor.ticks == 1
