import logging
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fakes import CLOSED_TITLE, FakeRunner, FakeWindow, FakeWindowApi
from supervisor_rig import events

from cocbot.device import Device
from cocbot.errors import (
    GameError,
    GameLaunchTimeout,
    ToolNotFoundError,
    WatchdogGaveUp,
    WindowMinimized,
    WindowNotFound,
    WrongResolutionError,
)
from cocbot.geometry import Size
from cocbot.lock import InputLock
from cocbot.proc import CommandResult
from cocbot.supervisor import Supervisor, default_registry
from cocbot.vision import ScreenClassifier
from cocbot.watchdog import Action
from cocbot.window import GameWindow, WindowDevice
from cocbot.window_game import LAUNCH_URI, STOP_POLL_S, WindowGame, _leave, build_window_session
from cocbot.window_place import Parking

HWND = 0x5A0
URI = "googleplaygames://launch/?id=com.supercell.clashofclans&lid=1&pid=1"


def launcher(config) -> str:
    return str(config.window.launcher_path)


def build(config, clock, *windows: FakeWindow, runner=None):
    api = FakeWindowApi(windows)
    runner = runner if runner is not None else FakeRunner()
    session = build_window_session(config, runner, api, sleep=clock.sleep, clock=clock)
    return api, runner, session, session.game


def test_launch_uri_names_the_package():
    assert LAUNCH_URI.format(package="com.supercell.clashofclans") == URI


def test_is_installed_with_a_window_does_not_need_the_launcher(window_config, clock):
    cfg = replace(window_config.window, launcher_path=window_config.root / "missing.exe")
    _, _, _, game = build(replace(window_config, window=cfg), clock, FakeWindow())
    assert game.is_installed() is True


def test_is_installed_without_a_window_checks_the_launcher(window_config, clock):
    _, _, _, game = build(window_config, clock)
    assert game.is_installed() is True
    window_config.window.launcher_path.unlink()
    assert game.is_installed() is False


def test_is_running_counts_a_minimized_window(window_config, clock):
    api, _, _, game = build(window_config, clock, FakeWindow(minimized=True))
    assert game.is_running() is True
    assert api.count("show_no_activate") == 0
    api.windows[0].visible = False
    assert game.is_running() is False


def test_is_foreground_for_a_normal_and_a_missing_window(window_config, clock):
    api, _, _, game = build(window_config, clock, FakeWindow())
    assert game.is_foreground() is True
    assert api.count("show_no_activate") == 0
    api.windows[0].visible = False
    assert game.is_foreground() is False


def test_is_foreground_does_not_need_the_window_to_be_un_maximized(window_config, clock):
    api, _, _, game = build(window_config, clock, FakeWindow(maximized=True))
    assert game.is_foreground() is True
    assert api.count("show_no_activate") == 0


def test_is_foreground_restores_a_minimized_window(window_config, clock):
    api, _, _, game = build(window_config, clock, FakeWindow(minimized=True))
    assert game.is_foreground() is True
    assert api.count("show_no_activate") == 1
    assert api.windows[0].minimized is False


def test_is_foreground_raises_when_the_restore_fails(window_config, clock):
    api, _, _, game = build(window_config, clock, FakeWindow(minimized=True))
    api.restore_ignored = True
    with pytest.raises(WindowMinimized, match="cannot be restored") as info:
        game.is_foreground()
    assert info.value.transient is True


def test_launch_with_an_existing_window_runs_no_command(window_config, clock):
    api, runner, _, game = build(window_config, clock, FakeWindow(minimized=True))
    game.launch()
    assert runner.calls == []
    assert api.windows[0].minimized is False
    assert api.count("resize_client") == 0


def test_launch_runs_the_launcher_and_waits_for_the_window(window_config, clock):
    api, runner, _, game = build(window_config, clock, FakeWindow(title=CLOSED_TITLE))
    api.appear_after(3)
    runner.script([launcher(window_config), URI])
    game.launch()
    assert runner.calls == [(launcher(window_config), URI)]
    assert runner.timeouts == [window_config.timeouts.command_s]
    # Two polls for the window, then one look whether it went back to minimized.
    assert clock.sleeps == [2, 2, 2]
    assert api.count("resize_client") == 0
    assert game.is_running() is True


def test_launch_fails_when_the_launcher_exits_with_an_error(window_config, clock):
    api, runner, _, game = build(window_config, clock)
    runner.script([launcher(window_config), URI], returncode=3, stderr=b"no such\r\n game")
    with pytest.raises(GameError, match="exited with code 3: no such game") as info:
        game.launch()
    assert not isinstance(info.value, GameLaunchTimeout)
    assert clock.sleeps == []


def test_launch_lets_a_missing_launcher_propagate(window_config, clock):
    _, runner, _, game = build(window_config, clock)
    runner.script([launcher(window_config), URI], raises=ToolNotFoundError("executable not found"))
    with pytest.raises(ToolNotFoundError):
        game.launch()


def test_launch_times_out_when_the_window_never_appears(window_config, clock):
    _, runner, _, game = build(window_config, clock)
    runner.script([launcher(window_config), URI])
    with pytest.raises(GameLaunchTimeout, match="did not appear within 90 s") as info:
        game.launch()
    assert clock.now == 90
    assert info.value.transient is True
    assert "Clash of Clans" in str(info.value)


def test_launch_times_out_when_the_window_stays_minimized(window_config, clock):
    api, runner, _, game = build(window_config, clock, FakeWindow(minimized=True))
    api.appear_after(1)
    api.restore_ignored = True
    runner.script([launcher(window_config), URI])
    with pytest.raises(GameLaunchTimeout, match="is not usable"):
        game.launch()


def test_force_stop_without_a_window_is_a_no_op(window_config, clock):
    api, _, _, game = build(window_config, clock)
    game.force_stop()
    assert api.posted() == []
    assert clock.sleeps == []


def test_force_stop_closes_the_window_and_waits(window_config, clock):
    api, _, _, game = build(window_config, clock, FakeWindow())
    game.force_stop()
    assert api.posted() == [("close", HWND)]
    assert api.windows[0].title == CLOSED_TITLE
    assert game.is_running() is False
    assert clock.sleeps == []


def test_force_stop_times_out_when_the_window_stays_open(window_config, clock):
    api, _, _, game = build(window_config, clock, FakeWindow())
    api.close_ignored = True
    with pytest.raises(GameError, match="still open 10 s after"):
        game.force_stop()
    assert api.count("close") == 1
    assert set(clock.sleeps) == {STOP_POLL_S}
    assert clock.now == 10


def test_restart_closes_and_then_launches(window_config, clock):
    api = FakeWindowApi([FakeWindow()])
    order: list[str] = []

    def runner(argv, timeout_s):
        order.append("launcher")
        assert api.posted() == [("close", HWND)]
        api.appear_after(0)
        return CommandResult(tuple(argv), 0, b"", b"", 0.0)

    game = build_window_session(window_config, runner, api, sleep=clock.sleep, clock=clock).game
    game.restart()
    assert order == ["launcher"]
    assert game.is_foreground() is True


@pytest.mark.parametrize("field", ["poll_interval_s", "command_timeout_s"])
def test_game_rejects_non_positive_timings(window_config, clock, field):
    session = build_window_session(window_config, FakeRunner(), FakeWindowApi())
    arguments = {"poll_interval_s": 1.0, "command_timeout_s": 1.0, field: 0}
    with pytest.raises(ValueError, match=field):
        WindowGame(
            session._window,
            window_config.game,
            window_config.window.launcher_path,
            FakeRunner(),
            **arguments,
        )


def test_session_start_launches_and_stop_closes(window_config, clock):
    api, runner, session, _ = build(window_config, clock, FakeWindow(title=CLOSED_TITLE))
    api.appear_after(1)
    runner.script([launcher(window_config), URI])
    assert session.start() is None
    assert runner.count(launcher(window_config)) == 1
    session.stop()
    assert api.posted() == [("close", HWND)]


def test_session_connect_returns_a_device_of_the_configured_size(window_config, clock):
    api, runner, session, _ = build(window_config, clock, FakeWindow(client=Size(1000, 625)))
    device = session.connect()
    assert isinstance(device, WindowDevice)
    assert isinstance(device, Device)
    assert device.size == Size(1200, 750)
    assert api.count("resize_client") == 1
    assert runner.calls == []


def test_session_connect_never_launches(window_config, clock):
    _, runner, session, _ = build(window_config, clock)
    with pytest.raises(WindowNotFound, match="cocbot start"):
        session.connect()
    assert runner.calls == []


def test_session_connect_reports_a_surface_that_cannot_match(window_config, clock):
    api, _, session, _ = build(window_config, clock, FakeWindow(surface=Size(1147, 645)))
    api.surface_for = lambda _size: Size(1147, 645)
    with pytest.raises(WrongResolutionError, match="16:9 screen, the bot needs 16:10"):
        session.connect()


class WindowRig:
    """The real supervisor on top of the window session, with a fake window API."""

    def __init__(self, config, clock, *, relaunch_works: bool) -> None:
        self.api = FakeWindowApi([FakeWindow()])
        self.clock = clock
        self.launches = 0

        def runner(argv, timeout_s):
            assert list(argv) == [launcher(config), URI]
            self.launches += 1
            if relaunch_works:
                self.api.appear_after(0)
            return CommandResult(tuple(argv), 0, b"", b"", 0.0)

        self.session = build_window_session(
            config, runner, self.api, sleep=clock.sleep, clock=clock
        )
        self.supervisor = Supervisor(
            config,
            self.session,
            ScreenClassifier([]),
            default_registry(),
            game_factory=lambda _device: self.session.game,
            sleep=clock.sleep,
            clock=clock,
        )

    def ticks(self, count: int) -> list[Action]:
        actions = []
        for _ in range(count):
            actions.append(self.supervisor.tick().action)
            self.clock.sleep(2.0)
        return actions


@pytest.fixture
def fast_window(window_config):
    watchdog = replace(
        window_config.watchdog,
        unknown_screen_s=10,
        frozen_s=10,
        not_foreground_s=10,
        device_lost_s=10,
    )
    return replace(window_config, watchdog=watchdog)


def test_supervisor_restarts_the_game_when_the_window_is_closed(
    fast_window, clock, supervisor_logs
):
    rig = WindowRig(fast_window, clock, relaunch_works=True)
    rig.supervisor.startup()
    assert rig.launches == 0
    assert rig.ticks(3) == [Action.NONE] * 3
    rig.api.close(HWND)
    assert rig.ticks(6) == [Action.NONE] * 5 + [Action.RESTART_GAME]
    assert rig.launches == 1
    assert rig.supervisor.state.total_game_restarts == 1
    assert rig.ticks(3) == [Action.NONE] * 3
    (escalation,) = events(supervisor_logs, "escalation")
    assert "symptom=not_foreground" in escalation.getMessage()
    assert "action=restart_game" in escalation.getMessage()


def test_supervisor_keeps_a_minimized_window_alive_without_a_restart(fast_window, clock):
    rig = WindowRig(fast_window, clock, relaunch_works=True)
    rig.supervisor.startup()
    rig.api.windows[0].minimized = True
    assert rig.ticks(8) == [Action.NONE] * 8
    assert rig.api.windows[0].minimized is False
    assert rig.launches == 0


def test_supervisor_climbs_the_whole_ladder_when_the_game_stays_away(
    fast_window, clock, supervisor_logs
):
    rig = WindowRig(fast_window, clock, relaunch_works=False)
    rig.supervisor.startup()
    rig.api.close(HWND)
    assert rig.ticks(5) == [Action.NONE] * 5
    with pytest.raises(WatchdogGaveUp) as info:
        rig.supervisor.tick()
    assert info.value.exit_code == 5
    actions = [
        record.getMessage().split("action=")[1].split()[0]
        for record in events(supervisor_logs, "escalation")
    ]
    assert actions == ["restart_game"] * 3 + ["restart_emulator"] * 2 + ["give_up"]
    assert rig.launches == 5
    # The service behind the window is never touched: only the one close was posted.
    assert rig.api.posted() == [("close", HWND)]


def test_no_log_record_contains_the_rest_of_the_title(fast_window, clock, caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    rig = WindowRig(fast_window, clock, relaunch_works=True)
    rig.supervisor.startup()
    rig.api.windows[0].minimized = True
    rig.ticks(2)
    rig.api.close(HWND)
    rig.ticks(7)
    assert len(caplog.records) > 3
    assert all("Sample Player" not in record.getMessage() for record in caplog.records)


def test_a_short_command_leaves_the_window_to_the_bot_that_plays(tmp_path):
    """Both use the same parked window: minimized by the first the second loses its taps."""
    left = []
    window = SimpleNamespace(leave=lambda: left.append(True))
    with InputLock(tmp_path, "run"):
        _leave(window, tmp_path)
        assert left == []
    _leave(window, tmp_path)
    assert left == [True]


def test_two_game_windows_at_the_end_are_no_error(window_config, clock):
    api = FakeWindowApi([FakeWindow(), FakeWindow(hwnd=9)])
    GameWindow(api, window_config.window, sleep=clock.sleep, parking=Parking(None)).leave()
