import logging
from dataclasses import replace

import pytest
from fakes import (
    FakeDevice,
    FakeGame,
    make_frame,
)
from supervisor_rig import SIZE, Rig, events, moving_frames

from cocbot.errors import (
    CommandTimeout,
    DeviceNotFound,
    DeviceOffline,
    DeviceUnauthorized,
    EmulatorBootTimeout,
    GameError,
    GameLaunchTimeout,
    GameNotInstalled,
    InstanceNotFound,
    ScreenshotError,
    WatchdogGaveUp,
    WrongResolutionError,
)
from cocbot.geometry import Size
from cocbot.state import Screen
from cocbot.supervisor import (
    HandlerRegistry,
    Supervisor,
)
from cocbot.vision import ScreenClassifier
from cocbot.watchdog import Action


def test_identical_frames_restart_the_game_once(fast, clock, supervisor_logs):
    frozen = make_frame(SIZE, seed=5)
    rig = Rig(fast, clock, frames=[make_frame(SIZE, seed=4), frozen])
    rig.supervisor.startup()
    # Tick 3 is the first repeat (t=4); the threshold of 10 s is reached at t=14 (tick 8).
    actions = rig.ticks(8)
    assert actions == [Action.NONE] * 7 + [Action.RESTART_GAME]
    assert rig.game.count("restart") == 1
    assert rig.session.calls == ["start", "connect"]

    (escalation,) = events(supervisor_logs, "escalation")
    assert escalation.levelno == logging.WARNING
    assert escalation.getMessage() == (
        "event=escalation symptom=frozen duration_s=10.0 action=restart_game "
        "game_restarts=1/3 emulator_restarts=0/2"
    )
    (recovered,) = events(supervisor_logs, "recovered")
    assert recovered.levelno == logging.INFO
    assert recovered.getMessage() == "event=recovered action=restart_game took_s=0.0"
    state = rig.supervisor.state
    assert (state.total_game_restarts, state.consecutive_game_restarts) == (1, 1)
    assert state.last_recovery_at == 14.0
    # After the restart the same frame is not "frozen" at once: the timer starts again.
    assert rig.ticks(6) == [Action.NONE] * 6
    assert rig.tick().action is Action.RESTART_GAME


def test_no_handler_runs_on_the_tick_that_recovers(fast, clock):
    seen = []
    rig = Rig(fast, clock, frames=[make_frame(SIZE, seed=5)])
    rig.supervisor = Supervisor(
        fast,
        rig.session,
        ScreenClassifier([]),
        HandlerRegistry(default=seen.append),
        game_factory=lambda device: rig.game,
        sleep=clock.sleep,
        clock=clock,
    )
    rig.supervisor.startup()
    actions = rig.ticks(7)
    assert actions[-1] is Action.RESTART_GAME
    assert len(seen) == 6


def test_blank_frames_count_as_no_frame(fast, clock, supervisor_logs):
    blank = ScreenshotError("blank frame (all pixels are black)")
    rig = Rig(fast, clock, frames=[blank])
    rig.supervisor.startup()
    assert rig.ticks(6) == [Action.NONE] * 5 + [Action.RESTART_GAME]
    (escalation,) = events(supervisor_logs, "escalation")
    assert "symptom=no_frame" in escalation.getMessage()
    assert events(supervisor_logs, "device_error") == []
    assert rig.session.calls == ["start", "connect"]


def test_a_rotated_frame_is_no_frame_not_a_fatal_error(fast, clock):
    rotated = WrongResolutionError(SIZE, Size(720, 1280), "frame is rotated (portrait)")
    rig = Rig(fast, clock, frames=[rotated, rotated, make_frame(SIZE, 1), make_frame(SIZE, 2)])
    rig.supervisor.startup()
    assert rig.ticks(8) == [Action.NONE] * 8
    assert rig.game.count("restart") == 0


def test_not_in_foreground_takes_no_screenshot_and_restarts(fast, clock, supervisor_logs):
    # Start-up sees the game in front; from the first tick on it is in the background.
    rig = Rig(fast, clock, game=FakeGame(foreground=[True, False]))
    rig.supervisor.startup()
    assert rig.ticks(6) == [Action.NONE] * 5 + [Action.RESTART_GAME]
    assert rig.device.actions == []
    assert rig.supervisor.state.foreground is False
    assert rig.game.count("restart") == 1
    (escalation,) = events(supervisor_logs, "escalation")
    assert "symptom=not_foreground duration_s=10.0 action=restart_game" in escalation.getMessage()


def test_adb_error_drops_the_device_and_reconnects_without_a_restart(fast, clock, supervisor_logs):
    flaky = FakeGame(foreground=[True, True, DeviceOffline("adb device is offline"), True])
    device = FakeDevice(moving_frames(), SIZE)
    connects = [device, DeviceNotFound("not ready"), DeviceNotFound("not ready"), device]
    rig = Rig(fast, clock, game=flaky, connects=connects)
    rig.supervisor.startup()
    assert rig.ticks(5) == [Action.NONE] * 5
    # Tick 2 lost the device, ticks 3 and 4 failed to reconnect, tick 5 succeeded.
    assert rig.session.calls == ["start", "connect", "connect", "connect", "connect"]
    (error,) = events(supervisor_logs, "device_error")
    assert error.levelno == logging.WARNING
    assert error.getMessage() == 'event=device_error error="adb device is offline"'
    (reconnected,) = events(supervisor_logs, "device_reconnected")
    assert reconnected.levelno == logging.INFO
    assert events(supervisor_logs, "escalation") == []
    assert rig.game.count("restart") == 0
    assert len(rig.games_built) == 2
    assert rig.supervisor.state.foreground is True


def test_a_failing_screenshot_command_is_a_device_error(fast, clock, supervisor_logs):
    timeout = CommandTimeout(["adb", "exec-out", "screencap", "-p"], 20)
    rig = Rig(fast, clock, frames=[timeout, make_frame(SIZE, 1)])
    rig.supervisor.startup()
    assert rig.ticks(2) == [Action.NONE, Action.NONE]
    assert len(events(supervisor_logs, "device_error")) == 1
    assert len(events(supervisor_logs, "device_reconnected")) == 1


def test_device_lost_for_too_long_restarts_the_emulator(fast, clock, supervisor_logs):
    device = FakeDevice(moving_frames(), SIZE)
    lost = DeviceNotFound("adb device not found")
    game = FakeGame(foreground=[True, lost, True])
    # connect: start-up, five failed reconnects, then the one after the emulator restart.
    rig = Rig(fast, clock, game=game, connects=[device, lost, lost, lost, lost, lost, device])
    rig.supervisor.startup()
    actions = rig.ticks(6)
    assert actions == [Action.NONE] * 5 + [Action.RESTART_EMULATOR]
    assert rig.session.calls[-4:] == ["connect", "stop", "start", "connect"]
    assert rig.game.calls[-1] == "launch"
    assert rig.game.count("restart") == 0
    (escalation,) = events(supervisor_logs, "escalation")
    assert escalation.getMessage() == (
        "event=escalation symptom=device_lost duration_s=10.0 action=restart_emulator "
        "game_restarts=0/3 emulator_restarts=1/2"
    )
    assert "action=restart_emulator" in events(supervisor_logs, "recovered")[0].getMessage()
    state = rig.supervisor.state
    assert (state.total_emulator_restarts, state.consecutive_emulator_restarts) == (1, 1)
    assert rig.tick().action is Action.NONE


def test_a_failing_restart_escalates_at_once_up_the_ladder(fast, clock, supervisor_logs):
    game = FakeGame(foreground=[True, False])
    game.restart_errors.extend([GameError("still running"), GameLaunchTimeout("slow"), None])
    rig = Rig(fast, clock, game=game)
    rig.supervisor.startup()
    assert rig.ticks(6)[-1] is Action.RESTART_GAME
    assert game.count("restart") == 3
    assert rig.session.calls == ["start", "connect"]
    assert len(events(supervisor_logs, "escalation")) == 3
    failed = events(supervisor_logs, "recovery_failed")
    assert [record.getMessage() for record in failed] == [
        'event=recovery_failed action=restart_game error="still running"',
        "event=recovery_failed action=restart_game error=slow",
    ]
    assert len(events(supervisor_logs, "recovered")) == 1
    state = rig.supervisor.state
    assert (state.total_game_restarts, state.consecutive_game_restarts) == (1, 3)


def test_failing_game_restarts_reach_the_emulator_restart(fast, clock, supervisor_logs):
    game = FakeGame(foreground=[True, False])
    game.restart_errors.extend([GameError("no")] * 3)
    rig = Rig(fast, clock, game=game)
    rig.supervisor.startup()
    rig.ticks(6)
    assert game.count("restart") == 3
    assert rig.session.calls == ["start", "connect", "stop", "start", "connect"]
    assert game.calls[-1] == "launch"
    actions = [
        record.getMessage().split("action=")[1].split()[0]
        for record in events(supervisor_logs, "escalation")
    ]
    assert actions == ["restart_game"] * 3 + ["restart_emulator"]
    assert rig.supervisor.state.total_emulator_restarts == 1


def test_ladder_exhaustion_gives_up_with_exit_code_five(fast, clock, supervisor_logs):
    limits = replace(fast.watchdog, max_game_restarts=1, max_emulator_restarts=1)
    game = FakeGame(foreground=[True, False])
    game.restart_errors.extend([GameError("no"), GameError("no")])
    rig = Rig(replace(fast, watchdog=limits), clock, game=game)
    rig.supervisor.startup()
    # Start-up has to work, so the boot error is armed only now.
    rig.session.start_error = EmulatorBootTimeout("did not boot")
    with pytest.raises(WatchdogGaveUp) as info:
        rig.ticks(6)
    assert info.value.exit_code == 5
    assert str(info.value) == (
        "watchdog gave up: device_lost persisted after 1 game restart(s) and 1 emulator restart(s)"
    )
    (give_up,) = events(supervisor_logs, "give_up")
    assert give_up.levelno == logging.ERROR
    assert supervisor_logs.records[-1] is give_up
    # Giving up touches nothing: one stop/start attempt, no further command afterwards.
    assert rig.session.calls == ["start", "connect", "stop", "start"]
    assert game.calls[-1] == "restart"


def test_give_up_without_any_restart_allowed(fast, clock):
    limits = replace(fast.watchdog, max_game_restarts=0, max_emulator_restarts=0)
    rig = Rig(replace(fast, watchdog=limits), clock, frames=[make_frame(SIZE, 1)])
    rig.supervisor.startup()
    with pytest.raises(WatchdogGaveUp, match="frozen persisted after 0 game restart"):
        rig.ticks(10)
    assert rig.game.count("restart") == 0
    assert rig.session.calls == ["start", "connect"]


def test_a_fatal_error_propagates_at_once(fast, clock, supervisor_logs):
    game = FakeGame(foreground=[True, DeviceUnauthorized("adb device is unauthorized")])
    rig = Rig(fast, clock, game=game)
    rig.supervisor.startup()
    with pytest.raises(DeviceUnauthorized):
        rig.tick()
    assert events(supervisor_logs, "escalation") == []

    reconnect = Rig(
        fast,
        clock,
        game=FakeGame(foreground=[True, DeviceOffline("offline")]),
        connects=[FakeDevice(moving_frames(), SIZE), InstanceNotFound("gone")],
    )
    reconnect.supervisor.startup()
    reconnect.tick()
    with pytest.raises(InstanceNotFound):
        reconnect.tick()


def test_a_fatal_error_during_recovery_propagates(fast, clock):
    game = FakeGame(foreground=[True, False])
    game.restart_errors.append(GameNotInstalled("gone"))
    rig = Rig(fast, clock, game=game)
    rig.supervisor.startup()
    with pytest.raises(GameNotInstalled):
        rig.ticks(6)


def test_without_definitions_unknown_frames_never_escalate(fast, clock, supervisor_logs):
    rig = Rig(fast, clock)
    rig.supervisor.startup()
    assert rig.ticks(50) == [Action.NONE] * 50
    assert rig.supervisor.state.screen is Screen.UNKNOWN
    (warning,) = events(supervisor_logs, "unknown_check_disabled")
    assert warning.levelno == logging.WARNING
    assert events(supervisor_logs, "escalation") == []


def test_with_definitions_unknown_frames_escalate(fast, clock, village_classifier, supervisor_logs):
    frames = [make_frame(SIZE, seed) for seed in range(20, 32)]
    rig = Rig(fast, clock, frames=frames, classifier=village_classifier)
    rig.supervisor.startup()
    assert rig.ticks(6) == [Action.NONE] * 5 + [Action.RESTART_GAME]
    assert events(supervisor_logs, "unknown_check_disabled") == []
    (escalation,) = events(supervisor_logs, "escalation")
    assert "symptom=unknown_screen duration_s=10.0" in escalation.getMessage()


def test_counters_reset_after_a_healthy_period(fast, clock, supervisor_logs):
    limits = replace(fast.watchdog, healthy_reset_s=20)
    frames = [make_frame(SIZE, 1)] * 7 + moving_frames()
    rig = Rig(replace(fast, watchdog=limits), clock, frames=frames)
    rig.supervisor.startup()
    assert rig.ticks(7)[-1] is Action.RESTART_GAME
    assert rig.supervisor.state.consecutive_game_restarts == 1
    rig.ticks(9)
    assert events(supervisor_logs, "counters_reset") == []
    decision = rig.tick()
    assert decision.counters_reset is True
    assert len(events(supervisor_logs, "counters_reset")) == 1
    state = rig.supervisor.state
    assert (state.consecutive_game_restarts, state.total_game_restarts) == (0, 1)


def test_a_failed_launch_after_an_emulator_restart_is_left_to_a_game_restart(
    fast, clock, supervisor_logs
):
    device = FakeDevice(moving_frames(), SIZE)
    lost = DeviceNotFound("adb device not found")
    game = FakeGame(foreground=[True, lost, True])
    rig = Rig(fast, clock, game=game, connects=[device, lost, lost, lost, lost, lost, device])
    rig.supervisor.startup()
    # The emulator comes back and adb connects, only the game is too slow to come up.
    game.launch_error = GameLaunchTimeout("game did not reach the foreground within 90 s")
    assert rig.ticks(6)[-1] is Action.RESTART_EMULATOR
    assert [record.getMessage() for record in events(supervisor_logs, "escalation")] == [
        "event=escalation symptom=device_lost duration_s=10.0 action=restart_emulator "
        "game_restarts=0/3 emulator_restarts=1/2",
        "event=escalation symptom=not_foreground duration_s=10.0 action=restart_game "
        "game_restarts=1/3 emulator_restarts=1/2",
    ]
    # The reachable emulator is not restarted a second time.
    assert rig.session.calls[-4:] == ["connect", "stop", "start", "connect"]
    assert rig.session.calls.count("stop") == 1
    assert game.calls[-2:] == ["launch", "restart"]
    (recovered,) = events(supervisor_logs, "recovered")
    assert "action=restart_game" in recovered.getMessage()
    assert rig.tick().action is Action.NONE


def test_an_emulator_restart_that_brings_no_device_stays_device_lost(fast, clock, supervisor_logs):
    lost = DeviceNotFound("adb device not found")
    game = FakeGame(foreground=[True, lost])
    rig = Rig(fast, clock, game=game, connects=[FakeDevice(moving_frames(), SIZE), lost])
    rig.supervisor.startup()
    with pytest.raises(WatchdogGaveUp, match="device_lost persisted after 0 game restart"):
        rig.ticks(6)
    symptoms = [
        record.getMessage().split("symptom=")[1].split()[0]
        for record in events(supervisor_logs, "escalation")
    ]
    assert symptoms == ["device_lost"] * 3
    assert game.count("restart") == 0


def test_the_time_a_recovery_takes_is_not_healthy_time(fast, clock, supervisor_logs):
    limits = replace(fast.watchdog, healthy_reset_s=20)
    game = FakeGame()
    game.clock, game.restart_s = clock, 30.0
    frames = [make_frame(SIZE, 1)] * 7 + moving_frames()
    rig = Rig(replace(fast, watchdog=limits), clock, frames=frames, game=game)
    rig.supervisor.startup()
    assert rig.ticks(7)[-1] is Action.RESTART_GAME
    # The restart began at t=12 and took 30 s.
    (recovered,) = events(supervisor_logs, "recovered")
    assert recovered.getMessage() == "event=recovered action=restart_game took_s=30.0"
    assert rig.supervisor.state.last_recovery_at == 42.0
    assert clock.now == 44.0
    # 30 s of restarting are more than healthy_reset_s, but they are not healthy time:
    # the reset comes 20 s after the end of the recovery (t=62), not on the next tick.
    resets = [rig.tick().counters_reset for _ in range(10)]
    assert resets == [False] * 9 + [True]
    assert clock.now == 64.0
    assert rig.supervisor.state.consecutive_game_restarts == 0


def test_the_give_up_message_counts_the_restarts_since_the_last_reset(fast, clock):
    limits = replace(
        fast.watchdog, max_game_restarts=1, max_emulator_restarts=0, healthy_reset_s=20
    )
    frames = [make_frame(SIZE, 1)] * 7 + moving_frames(20) + [make_frame(SIZE, 2)]
    rig = Rig(replace(fast, watchdog=limits), clock, frames=frames)
    rig.supervisor.startup()
    assert rig.ticks(7)[-1] is Action.RESTART_GAME
    assert any(rig.tick().counters_reset for _ in range(12))
    with pytest.raises(WatchdogGaveUp) as info:
        rig.ticks(40)
    # Two game restarts happened in total, but only one since the healthy period.
    assert rig.game.count("restart") == 2
    assert rig.supervisor.state.total_game_restarts == 2
    assert str(info.value) == (
        "watchdog gave up: frozen persisted after 1 game restart(s) and 0 emulator restart(s)"
    )
