"""Tests for robust background dialog taps, method rotation and early escalation."""

from dataclasses import replace

import frames
import pytest
from fakes import FakeClock, FakeDevice, FakeGame, FakeWindow, FakeWindowApi, make_frame
from supervisor_rig import Rig, events

from cocbot.device import DIALOG_TAP_METHODS, TapMethod, tap_with_method
from cocbot.errors import InputError
from cocbot.geometry import Point, Size
from cocbot.handlers import TapLimiter, build_registry, make_dialog_tap_handler
from cocbot.state import Screen
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier, load_screens
from cocbot.watchdog import Action
from cocbot.win32 import WM_LBUTTONDOWN, WM_MOUSEMOVE
from cocbot.window import (
    TAP_HOLD_LONG_S,
    TAP_HOLD_S,
    TAP_SETTLE_S,
    GameWindow,
    WindowDevice,
)

HWND = 0x5A0
SURFACE = 0x5A1
SIZE = Size(1200, 750)


def shipped_classifier(config) -> ScreenClassifier:
    vision = config.vision
    definitions = load_screens(vision.screens_file, TEMPLATES_DIR, vision, config.size)
    return ScreenClassifier(definitions, vision.min_score, vision.ambiguity_margin)


def build_window_device(window_config, clock: FakeClock, *windows: FakeWindow):
    api = FakeWindowApi(windows)
    game_window = GameWindow(api, window_config.window, sleep=clock.sleep)
    device = WindowDevice(game_window, screenshot_retries=0, retry_backoff_s=0.0, sleep=clock.sleep)
    return api, device


class SelectiveDialogDevice(FakeDevice):
    """Fake device that starts on ``disconnected`` and only reloads on allowed methods
    or on a game restart."""

    def __init__(self, *, accept_methods: set[TapMethod]) -> None:
        super().__init__([frames.dialog_frame(1)], frames.SIZE)
        self._accept = set(accept_methods)
        self._phase = "disconnected"
        self._seed = 0

    def reload_to_village(self) -> None:
        self._phase = "loading"

    def screenshot(self):
        self._seed += 1
        self.actions.append(("screenshot",))
        if self._phase == "disconnected":
            return frames.dialog_frame(self._seed)
        if self._phase == "loading":
            self._phase = "village"
            return frames.loading_frame(self._seed)
        return frames.village_frame(self._seed)

    def tap_with_method(self, point: Point, method: TapMethod) -> None:
        super().tap_with_method(point, method)
        if self._phase == "disconnected" and point == frames.DIALOG_TAP and method in self._accept:
            self.reload_to_village()


class RestartingGame(FakeGame):
    """Fake game whose ``restart()`` switches ``device`` into the loading -> village sequence."""

    def __init__(self, device: SelectiveDialogDevice) -> None:
        super().__init__()
        self._device = device

    def restart(self) -> None:
        super().restart()
        self._device.reload_to_village()


def test_full_click_posts_real_click_message_sequence(window_config, clock):
    api, device = build_window_device(window_config, clock, FakeWindow())
    point = Point(400, 427)
    device.tap_with_method(point, TapMethod.FULL_CLICK)
    assert api.posted() == [
        ("set_cursor", HWND, WM_MOUSEMOVE),
        ("mouse_move", HWND, point, False),
        ("mouse_activate", HWND, HWND),
        ("set_cursor", HWND, WM_LBUTTONDOWN),
        ("mouse_down", HWND, point),
        ("mouse_up", HWND, point),
    ]
    assert clock.sleeps == [TAP_SETTLE_S, TAP_HOLD_S]


def test_surface_click_targets_child_surface_with_approach_and_long_hold(window_config, clock):
    window = FakeWindow(surface_handle=SURFACE, surface_offset=Point(4, 6))
    api, device = build_window_device(window_config, clock, window)
    device.tap_with_method(Point(400, 427), TapMethod.SURFACE_CLICK)
    child_point = Point(396, 421)
    approach = Point(398, 423)
    assert api.posted() == [
        ("set_cursor", SURFACE, WM_MOUSEMOVE),
        ("mouse_move", SURFACE, approach, False),
        ("mouse_move", SURFACE, child_point, False),
        ("mouse_activate", SURFACE, HWND),
        ("set_cursor", SURFACE, WM_LBUTTONDOWN),
        ("mouse_down", SURFACE, child_point),
        ("mouse_up", SURFACE, child_point),
    ]
    assert clock.sleeps == [TAP_SETTLE_S, TAP_SETTLE_S, TAP_HOLD_LONG_S]


def test_surface_click_without_child_falls_back_to_top_level(window_config, clock):
    api, device = build_window_device(window_config, clock, FakeWindow(surface=None))
    point = Point(400, 427)
    device.tap_with_method(point, TapMethod.SURFACE_CLICK)
    assert api.posted() == [
        ("set_cursor", HWND, WM_MOUSEMOVE),
        ("mouse_move", HWND, Point(402, 429), False),
        ("mouse_move", HWND, point, False),
        ("mouse_activate", HWND, HWND),
        ("set_cursor", HWND, WM_LBUTTONDOWN),
        ("mouse_down", HWND, point),
        ("mouse_up", HWND, point),
    ]
    assert clock.sleeps == [TAP_SETTLE_S, TAP_SETTLE_S, TAP_HOLD_LONG_S]


@pytest.mark.parametrize(
    ("point", "expected_approach"),
    [(Point(0, 0), Point(2, 2)), (Point(1199, 749), Point(1197, 747))],
)
def test_approach_hold_keeps_approach_point_inside_frame(
    window_config, clock, point, expected_approach
):
    api, device = build_window_device(window_config, clock, FakeWindow())
    device.tap_with_method(point, TapMethod.APPROACH_HOLD)
    moves = [call for call in api.posted() if call[0] == "mouse_move"]
    assert moves == [
        ("mouse_move", HWND, expected_approach, False),
        ("mouse_move", HWND, point, False),
    ]
    assert clock.sleeps == [TAP_SETTLE_S, TAP_SETTLE_S, TAP_HOLD_LONG_S]


def test_surface_click_interrupted_while_held_releases_on_surface(window_config):
    api = FakeWindowApi([FakeWindow(surface_handle=SURFACE)])
    window = GameWindow(api, window_config.window, sleep=lambda _s: None)
    sleeps = 0

    def interrupting_sleep(_seconds: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps == 3:  # during TAP_HOLD_LONG_S after mouse_down
            raise KeyboardInterrupt

    device = WindowDevice(window, screenshot_retries=0, retry_backoff_s=0, sleep=interrupting_sleep)
    with pytest.raises(KeyboardInterrupt):
        device.tap_with_method(Point(400, 427), TapMethod.SURFACE_CLICK)
    assert api.posted()[-2:] == [
        ("mouse_down", SURFACE, Point(400, 427)),
        ("mouse_up", SURFACE, Point(400, 427)),
    ]


def test_tap_with_method_validates_point_and_method(window_config, clock):
    api, device = build_window_device(window_config, clock, FakeWindow())
    with pytest.raises(InputError):
        device.tap_with_method(Point(1200, 0), TapMethod.FULL_CLICK)
    with pytest.raises(ValueError, match="method"):
        device.tap_with_method(Point(10, 10), "bogus")
    with pytest.raises(ValueError, match="method"):
        tap_with_method(device, Point(10, 10), "bogus")
    assert api.calls == []


def test_dialog_handler_rejects_bad_max_dropped_taps():
    limiter = TapLimiter(20)
    for bad in (-1, True, 2.0, "2"):
        with pytest.raises(ValueError, match="max_dropped_taps"):
            make_dialog_tap_handler(Screen.DISCONNECTED, limiter, max_dropped_taps=bad)


def test_first_tap_dropped_switches_method_and_reaches_village(
    window_config, clock, supervisor_logs
):
    # First tap (full_click) is ignored; second tap (surface_click) reloads to village.
    device = SelectiveDialogDevice(accept_methods={TapMethod.SURFACE_CLICK})
    classifier = shipped_classifier(window_config)
    quiet = replace(window_config, village=replace(window_config.village, collect_enabled=False))
    rig = Rig(
        quiet,
        clock,
        connects=[device],
        classifier=classifier,
        registry=build_registry(quiet, classifier, sleep=clock.sleep),
        size=frames.SIZE,
    )
    rig.supervisor.startup()

    # Tick 1 (t=0): full_click sent and dropped. Ticks 2..10 (t=2..18): rate limit holds.
    assert rig.ticks(10) == [Action.NONE] * 10
    assert device.tap_methods == [(frames.DIALOG_TAP, TapMethod.FULL_CLICK)]
    assert rig.supervisor.state.screen is Screen.DISCONNECTED

    # Tick 11 (t=20): cooldown elapsed -> rotates to surface_click, which reloads the game.
    assert rig.tick().action is Action.NONE
    assert device.tap_methods == [
        (frames.DIALOG_TAP, TapMethod.FULL_CLICK),
        (frames.DIALOG_TAP, TapMethod.SURFACE_CLICK),
    ]
    # Tick 12: loading; Tick 13: village.
    assert rig.ticks(2) == [Action.NONE, Action.NONE]
    assert rig.supervisor.state.screen is Screen.VILLAGE
    assert rig.game.count("restart") == 0
    assert len(device.tap_methods) == 2


def test_all_taps_dropped_escalates_early_and_reaches_village(
    window_config, clock, supervisor_logs
):
    device = SelectiveDialogDevice(accept_methods=set())
    game = RestartingGame(device)
    cfg = replace(
        window_config,
        supervisor=replace(window_config.supervisor, max_dropped_dialog_taps=2),
        village=replace(window_config.village, collect_enabled=False),
    )
    classifier = shipped_classifier(cfg)
    rig = Rig(
        cfg,
        clock,
        game=game,
        connects=[device],
        classifier=classifier,
        registry=build_registry(cfg, classifier, sleep=clock.sleep),
        size=frames.SIZE,
    )
    rig.supervisor.startup()

    # t=0: full_click (dropped), t=20: surface_click (dropped), t=40: RESTART_GAME (not t=120).
    actions = rig.ticks(21)
    assert actions == [Action.NONE] * 20 + [Action.RESTART_GAME]
    assert device.tap_methods == [
        (frames.DIALOG_TAP, TapMethod.FULL_CLICK),
        (frames.DIALOG_TAP, TapMethod.SURFACE_CLICK),
    ]
    assert game.count("restart") == 1
    (dropped,) = events(supervisor_logs, "dialog_tap_dropped")
    assert dropped.getMessage() == "event=dialog_tap_dropped screen=disconnected taps=2 age_s=40.0"
    (escalation,) = events(supervisor_logs, "escalation")
    assert "symptom=stuck_screen duration_s=40.0 action=restart_game" in escalation.getMessage()
    # After restart: loading -> village.
    assert rig.ticks(2) == [Action.NONE, Action.NONE]
    assert rig.supervisor.state.screen is Screen.VILLAGE


def test_episode_resets_after_recovery_so_new_dialog_starts_with_first_method(window_config, clock):
    cfg = replace(
        window_config,
        supervisor=replace(window_config.supervisor, max_dropped_dialog_taps=2),
    )
    classifier = shipped_classifier(cfg)
    rig = Rig(
        cfg,
        clock,
        frames=[frames.dialog_frame(seed) for seed in range(4)],
        classifier=classifier,
        registry=build_registry(cfg, classifier, sleep=clock.sleep),
        size=frames.SIZE,
    )
    rig.supervisor.startup()
    # First episode: taps at t=0, t=20, restart at t=40.
    assert rig.ticks(21)[-1] is Action.RESTART_GAME
    assert len(rig.device.tap_methods) == 2
    # Immediately after recovery the dialog is still there: episode reset -> fresh full_click.
    assert rig.tick().action is Action.NONE
    assert rig.device.tap_methods[-1] == (frames.DIALOG_TAP, TapMethod.FULL_CLICK)
    assert rig.game.count("restart") == 1


def test_max_dropped_dialog_taps_zero_disables_early_escalation(window_config, clock):
    cfg = replace(
        window_config,
        supervisor=replace(window_config.supervisor, max_dropped_dialog_taps=0),
    )
    classifier = shipped_classifier(cfg)
    rig = Rig(
        cfg,
        clock,
        frames=[frames.dialog_frame(seed) for seed in range(4)],
        classifier=classifier,
        registry=build_registry(cfg, classifier, sleep=clock.sleep),
        size=frames.SIZE,
    )
    rig.supervisor.startup()
    # Taps at t=0, 20, 40, 60, 80, 100 rotate through DIALOG_TAP_METHODS; escalates at t=120.
    assert rig.ticks(61) == [Action.NONE] * 60 + [Action.RESTART_GAME]
    assert [method for _, method in rig.device.tap_methods] == list(DIALOG_TAP_METHODS) * 2


def test_unknown_screen_never_taps_and_rate_limit_holds(window_config, clock):
    unknown_frames = [make_frame(frames.SIZE, seed) for seed in range(10, 20)]
    classifier = shipped_classifier(window_config)
    rig = Rig(
        window_config,
        clock,
        frames=unknown_frames,
        classifier=classifier,
        registry=build_registry(window_config, classifier, sleep=clock.sleep),
        size=frames.SIZE,
    )
    rig.supervisor.startup()
    assert rig.ticks(10) == [Action.NONE] * 10
    assert rig.supervisor.state.screen is Screen.UNKNOWN
    assert rig.device.tap_methods == []
    assert [a for a in rig.device.actions if a[0] == "tap"] == []
