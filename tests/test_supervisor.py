import logging

import pytest
from fakes import (
    FakeGame,
    make_frame,
    paste,
)
from supervisor_rig import SIZE, Rig, events

from cocbot.errors import (
    AdbError,
    CommandTimeout,
    DeviceNotFound,
    DeviceOffline,
    DeviceUnauthorized,
    EmulatorBootTimeout,
    GameError,
    GameLaunchTimeout,
    GameNotInstalled,
    InputError,
    InstanceNotFound,
    ScreenshotError,
    WatchdogGaveUp,
    WrongResolutionError,
)
from cocbot.geometry import Point
from cocbot.state import Screen
from cocbot.supervisor import (
    HandlerRegistry,
    Supervisor,
    default_registry,
    format_event,
    handle_unknown,
    is_fatal,
)
from cocbot.vision import ScreenClassifier
from cocbot.watchdog import Action


def test_format_event_formats_and_quotes():
    line = format_event(
        "escalation", symptom="frozen", duration_s=181.24, action="restart_game", count=3
    )
    assert line == "event=escalation symptom=frozen duration_s=181.2 action=restart_game count=3"
    assert format_event("stop") == "event=stop"
    assert (
        format_event("x", ratio="1/3", none=None, flag=True)
        == "event=x ratio=1/3 none=None flag=True"
    )
    assert format_event("x", error="adb device not found") == 'event=x error="adb device not found"'
    assert format_event("x", a="k=v", b='say "hi"', c="") == 'event=x a="k=v" b="say \\"hi\\"" c=""'
    assert format_event("x", text="line1\nline2") == 'event=x text="line1\\nline2"'


def test_is_fatal():
    fatal = [
        DeviceUnauthorized("x"),
        GameNotInstalled("x"),
        InstanceNotFound("x"),
        WrongResolutionError("a", "b"),
        InputError("x"),
        WatchdogGaveUp("x"),
    ]
    recoverable = [
        DeviceNotFound("x"),
        DeviceOffline("x"),
        AdbError("x"),
        CommandTimeout(["adb"], 15),
        ScreenshotError("x"),
        GameError("x"),
        GameLaunchTimeout("x"),
        EmulatorBootTimeout("x"),
    ]
    assert all(is_fatal(exc) for exc in fatal)
    assert not any(is_fatal(exc) for exc in recoverable)


def test_registry_default_register_and_duplicates():
    def village(ctx):
        return None

    registry = HandlerRegistry()
    assert registry.get(Screen.VILLAGE) is handle_unknown
    registry.register(Screen.VILLAGE, village)
    assert registry.get(Screen.VILLAGE) is village
    assert registry.get("village") is village
    assert registry.get(Screen.BATTLE) is handle_unknown
    with pytest.raises(ValueError, match="already has a handler"):
        registry.register(Screen.VILLAGE, village)
    with pytest.raises(ValueError, match="callable"):
        registry.register(Screen.BATTLE, "not callable")
    with pytest.raises(ValueError):
        registry.register("castle", village)
    custom = HandlerRegistry(default=village)
    assert custom.get(Screen.LOADING) is village


def test_default_registry_handles_only_the_unknown_screen():
    registry = default_registry()
    assert registry.get(Screen.UNKNOWN) is handle_unknown
    with pytest.raises(ValueError):
        registry.register(Screen.UNKNOWN, handle_unknown)
    registry.register(Screen.VILLAGE, lambda ctx: None)


def test_startup_raises_when_the_game_is_not_installed(config, clock):
    rig = Rig(config, clock, game=FakeGame(installed=False))
    with pytest.raises(GameNotInstalled, match="com.supercell.clashofclans") as info:
        rig.supervisor.startup()
    assert info.value.exit_code == 3
    assert rig.session.calls == ["start", "connect"]
    assert rig.game.calls == ["is_installed"]


def test_startup_launches_only_when_the_game_is_not_in_front(config, clock, supervisor_logs):
    rig = Rig(config, clock)
    rig.supervisor.startup()
    assert rig.game.calls == ["is_installed", "is_foreground"]
    assert rig.games_built == [rig.device]

    background = Rig(config, clock, game=FakeGame(foreground=False))
    background.supervisor.startup()
    assert background.game.calls == ["is_installed", "is_foreground", "launch"]
    (start, _) = events(supervisor_logs, "start")
    assert start.getMessage() == (
        "event=start package=com.supercell.clashofclans serial=emulator-5556"
    )
    assert start.levelno == logging.INFO


def test_startup_errors_propagate_without_escalation(config, clock, supervisor_logs):
    game = FakeGame(foreground=False)
    game.launch_error = GameLaunchTimeout("too slow")
    rig = Rig(config, clock, game=game)
    with pytest.raises(GameLaunchTimeout):
        rig.supervisor.startup()
    assert rig.game.count("restart") == 0
    assert events(supervisor_logs, "escalation") == []


def test_healthy_ticks_dispatch_the_handler_and_update_the_state(
    config, clock, patch, village_classifier
):
    background = make_frame(SIZE, seed=11)
    village_a = paste(background, patch, Point(40, 600))
    village_b = paste(make_frame(SIZE, seed=12), patch, Point(60, 610))
    contexts = []
    rig = Rig(
        config, clock, frames=[village_a, village_b, background], classifier=village_classifier
    )
    rig.registry.register(Screen.VILLAGE, contexts.append)
    rig.supervisor.startup()
    assert rig.ticks(3) == [Action.NONE, Action.NONE, Action.NONE]

    assert len(contexts) == 2  # the third frame is unknown and goes to the default handler
    first, second = contexts
    assert first.device is rig.device
    assert first.game is rig.game
    assert first.state is rig.supervisor.state
    assert (first.frame == village_a).all()
    assert first.classification.screen is Screen.VILLAGE
    assert (first.now, second.now) == (0.0, 2.0)
    state = rig.supervisor.state
    assert state.screen is Screen.UNKNOWN
    assert state.observed_at == 4.0
    assert state.screen_since == 4.0
    assert state.foreground is True
    assert state.town_hall_level is None
    assert (state.total_game_restarts, state.total_emulator_restarts) == (0, 0)


def test_screen_since_is_stable_and_screen_changes_are_logged_once(
    config, clock, patch, village_classifier, supervisor_logs
):
    frames = [paste(make_frame(SIZE, seed), patch, Point(40, 600)) for seed in (1, 2, 3)]
    rig = Rig(config, clock, frames=[*frames, make_frame(SIZE, 4)], classifier=village_classifier)
    rig.supervisor.startup()
    rig.ticks(3)
    assert rig.supervisor.state.screen is Screen.VILLAGE
    assert rig.supervisor.state.screen_since == 0.0
    assert rig.supervisor.state.screen_age(clock.now) == 6.0
    rig.tick()
    messages = [record.getMessage() for record in events(supervisor_logs, "screen")]
    assert len(messages) == 2
    assert messages[0].startswith("event=screen screen=village score=1.0")
    assert messages[1].startswith("event=screen screen=unknown")


def test_handler_errors(config, clock, supervisor_logs):
    def failing(ctx):
        raise ScreenshotError("could not read the screen")

    rig = Rig(config, clock)
    rig.supervisor = Supervisor(
        config,
        rig.session,
        ScreenClassifier([]),
        HandlerRegistry(default=failing),
        game_factory=lambda device: rig.game,
        sleep=clock.sleep,
        clock=clock,
    )
    rig.supervisor.startup()
    assert rig.tick().action is Action.NONE
    (record,) = events(supervisor_logs, "handler_error")
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        'event=handler_error screen=unknown error="could not read the screen"'
    )

    def fatal(ctx):
        raise InputError("point outside the screen")

    rig.supervisor._registry = HandlerRegistry(default=fatal)
    with pytest.raises(InputError):
        rig.tick()


def test_run_sleeps_between_ticks_and_logs_the_stop(config, clock, supervisor_logs):
    rig = Rig(config, clock)
    rig.supervisor.run(max_ticks=3)
    assert clock.sleeps == [2, 2, 2]
    assert rig.supervisor.ticks == 3
    assert len(rig.device.actions) == 3
    (stop,) = events(supervisor_logs, "stop")
    assert stop.getMessage() == "event=stop reason=max_ticks ticks=3"


def test_run_does_not_catch_keyboard_interrupt(config, clock):
    rig = Rig(config, clock)

    def interrupted(seconds):
        raise KeyboardInterrupt

    rig.supervisor._sleep = interrupted
    with pytest.raises(KeyboardInterrupt):
        rig.supervisor.run()
    assert rig.supervisor.ticks == 1
    assert rig.game.count("force_stop") == 0
