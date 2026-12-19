"""A minimized game window: restored without the focus, never sent blind input.

A minimized window still returns frames through ``PrintWindow`` while the game ignores
every posted input, so the bot restores it (``ShowWindow(SW_SHOWNOACTIVATE)``) before
any input and pauses while that does not work.
"""

import logging
from dataclasses import replace

import pytest
from fakes import CLOSED_TITLE, FakeRunner, FakeWindow, FakeWindowApi, make_frame
from supervisor_rig import events

from cocbot.doctor import run_checks
from cocbot.errors import WindowMinimized
from cocbot.geometry import Point, Size
from cocbot.state import Screen
from cocbot.supervisor import HandlerRegistry, Supervisor
from cocbot.vision import ScreenClassifier
from cocbot.watchdog import Action
from cocbot.window import RESTORED_SETTLE_S, GameWindow, WindowDevice
from cocbot.window_game import build_window_session

HWND = 0x5A0
SIZE = Size(1200, 750)
URI = "googleplaygames://launch/?id=com.supercell.clashofclans&lid=1&pid=1"
# Everything a minimized window may see from the bot: no activation, move or resize.
ALLOWED_CALLS = {
    "find_windows",
    "show_no_activate",
    "capture_client",
    "mouse_move",
    "mouse_down",
    "mouse_up",
    "mouse_wheel",
}


def device_for(window_config, clock, window: FakeWindow):
    api = FakeWindowApi([window])
    game_window = GameWindow(api, window_config.window, sleep=clock.sleep)
    device = WindowDevice(game_window, screenshot_retries=0, retry_backoff_s=0, sleep=clock.sleep)
    return api, game_window, device


@pytest.fixture
def window_logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def messages(caplog, event: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(f"event={event}")]


def test_a_tap_restores_the_window_first_and_waits(window_config, clock, window_logs):
    api, game_window, device = device_for(window_config, clock, FakeWindow(minimized=True))
    device.tap(Point(600, 375))
    names = [call[0] for call in api.calls]
    assert names.index("show_no_activate") < names.index("mouse_down")
    assert set(names) <= ALLOWED_CALLS
    assert RESTORED_SETTLE_S in clock.sleeps
    assert game_window.restores == 1
    device.tap(Point(600, 375))
    assert messages(window_logs, "window_restored") == ["event=window_restored restores=1"]


@pytest.mark.parametrize(
    "gesture",
    [
        lambda device: device.tap(Point(600, 375)),
        lambda device: device.swipe(Point(500, 300), Point(700, 300)),
        lambda device: device.wheel(Point(600, 375), -2),
    ],
)
def test_no_input_while_the_window_stays_minimized(window_config, clock, gesture):
    api, _, device = device_for(window_config, clock, FakeWindow(minimized=True))
    api.restore_ignored = True
    with pytest.raises(WindowMinimized, match="none is sent"):
        gesture(device)
    assert api.posted() == []
    assert {call[0] for call in api.calls} <= ALLOWED_CALLS


def test_a_window_that_stays_minimized_is_logged_once(window_config, clock, window_logs):
    api, game_window, _ = device_for(window_config, clock, FakeWindow(minimized=True))
    api.restore_ignored = True
    assert game_window.restore(HWND) is False
    assert game_window.restore(HWND) is False
    assert len(messages(window_logs, "window_stays_minimized")) == 1
    api.restore_ignored = False
    assert game_window.restore(HWND) is True
    assert len(messages(window_logs, "window_restored")) == 1


def test_a_relaunched_window_that_comes_up_minimized_is_restored(window_config, clock):
    api = FakeWindowApi([FakeWindow(title=CLOSED_TITLE)])
    runner = FakeRunner()
    runner.script([str(window_config.window.launcher_path), URI])
    session = build_window_session(window_config, runner, api, sleep=clock.sleep, clock=clock)
    api.appear_after(1)
    api.windows[0].minimized = True
    session.game.launch()
    assert api.windows[0].minimized is False
    assert api.count("show_no_activate") == 1
    assert session.game.window_restores == 1


def test_doctor_fails_on_a_minimized_window_and_names_its_handle(window_config):
    api = FakeWindowApi([FakeWindow(minimized=True)])
    results = run_checks(window_config, FakeRunner(), window_api=api)
    state = results[2]
    assert (state.name, state.status) == ("game window", "fail")
    assert state.detail.startswith("minimized (hwnd 0x5A0)")
    assert "ignores input" in state.detail
    assert api.count("show_no_activate") == 0


class TapRig:
    """The real supervisor on the window session; every frame is tapped once."""

    def __init__(self, config, clock) -> None:
        watchdog = replace(config.watchdog, frozen_s=10, not_foreground_s=10, device_lost_s=10)
        config = replace(config, watchdog=watchdog)
        self.api = FakeWindowApi([FakeWindow()])
        self.api.frames = [make_frame(SIZE, seed=7)]  # one frame forever: frozen
        self.clock = clock
        runner = FakeRunner()
        self.session = build_window_session(
            config, runner, self.api, sleep=clock.sleep, clock=clock
        )
        registry = HandlerRegistry()
        registry.register(Screen.UNKNOWN, lambda context: context.device.tap(Point(10, 10)))
        self.supervisor = Supervisor(
            config,
            self.session,
            ScreenClassifier([]),
            registry,
            game_factory=lambda _device: self.session.game,
            sleep=clock.sleep,
            clock=clock,
        )
        self.supervisor.startup()

    def ticks(self, count: int) -> list[Action]:
        actions = []
        for _ in range(count):
            actions.append(self.supervisor.tick().action)
            self.clock.sleep(2.0)
        return actions


def test_supervisor_pauses_while_the_window_stays_minimized(window_config, clock, supervisor_logs):
    rig = TapRig(window_config, clock)
    assert rig.ticks(3) == [Action.NONE] * 3  # frozen for 4 s of the allowed 10 s
    taps = len(rig.api.posted())
    rig.api.windows[0].minimized = True
    rig.api.restore_ignored = True
    assert rig.ticks(30) == [Action.NONE] * 30
    assert len(rig.api.posted()) == taps  # no blind input
    assert rig.supervisor.minimized.active
    assert len(events(supervisor_logs, "window_minimized")) == 1
    assert {call[0] for call in rig.api.calls} <= ALLOWED_CALLS

    rig.api.restore_ignored = False
    # The minute it was minimized does not count: the frozen frame starts afresh.
    assert rig.ticks(4) == [Action.NONE] * 4
    assert rig.api.windows[0].minimized is False
    assert not rig.supervisor.minimized.active
    (back,) = events(supervisor_logs, "window_unminimized")
    assert "minimized_s=" in back.getMessage()
    assert len(rig.api.posted()) > taps
    assert events(supervisor_logs, "escalation") == []


def test_supervisor_restores_a_minimized_window_and_starts_afresh(
    window_config, clock, supervisor_logs
):
    rig = TapRig(window_config, clock)
    assert rig.ticks(4) == [Action.NONE] * 4  # frozen for 6 s of the allowed 10 s
    rig.api.windows[0].minimized = True
    assert rig.ticks(4) == [Action.NONE] * 4
    assert rig.api.windows[0].minimized is False
    assert rig.session.game.window_restores == 1
    assert not rig.supervisor.minimized.active
    assert events(supervisor_logs, "escalation") == []
