import logging
from dataclasses import replace

import numpy as np
import pytest
from fakes import (
    CLOSED_TITLE,
    MAXIMIZED_CLIENT,
    FakeClock,
    FakeWindow,
    FakeWindowApi,
    make_frame,
    solid_frame,
)

from cocbot.device import Device
from cocbot.errors import (
    InputError,
    ScreenshotError,
    WindowError,
    WindowMinimized,
    WindowNotFound,
    WindowResizing,
    WrongResolutionError,
)
from cocbot.geometry import Point, Size
from cocbot.window import (
    CLASS_PREFIX,
    RESTORED_SETTLE_S,
    SWIPE_END_HOLD_S,
    TAP_HOLD_S,
    TAP_SETTLE_S,
    WHEEL_GAP_S,
    WHEEL_SETTLE_S,
    GameWindow,
    WindowDevice,
)

SIZE = Size(1200, 750)
HWND = 0x5A0


def build(window_config, clock: FakeClock, *windows: FakeWindow, retries: int = 2):
    api = FakeWindowApi(windows)
    game_window = GameWindow(api, window_config.window, sleep=clock.sleep)
    device = WindowDevice(
        game_window, screenshot_retries=retries, retry_backoff_s=0.5, sleep=clock.sleep
    )
    return api, game_window, device


def test_find_returns_the_visible_game_window(window_config, clock):
    api, window, _ = build(window_config, clock, FakeWindow())
    assert window.find() == HWND
    assert api.calls == [("find_windows", CLASS_PREFIX, "Clash of Clans")]


@pytest.mark.parametrize(
    "other",
    [
        FakeWindow(visible=False),
        FakeWindow(class_name="Chrome_WidgetWin_1"),
        FakeWindow(title="Clash Royale - Sample Player"),
        FakeWindow(visible=False, title=CLOSED_TITLE),
        FakeWindow(title="crosvm", visible=False, client=Size(1, 1)),
    ],
)
def test_find_ignores_windows_that_are_not_the_game(window_config, clock, other):
    _, window, _ = build(window_config, clock, other)
    assert window.find() is None


def test_find_picks_the_game_among_other_windows(window_config, clock):
    hidden = FakeWindow(hwnd=1, title="crosvm", visible=False)
    game = FakeWindow(hwnd=2)
    _, window, _ = build(window_config, clock, hidden, game)
    assert window.find() == 2


def test_two_matching_windows_are_an_error(window_config, clock):
    _, window, _ = build(window_config, clock, FakeWindow(hwnd=1), FakeWindow(hwnd=2))
    with pytest.raises(WindowError, match="2 windows match") as info:
        window.find()
    assert not isinstance(info.value, WindowNotFound)


def test_require_raises_window_not_found_with_the_start_hint(window_config, clock):
    _, window, _ = build(window_config, clock)
    with pytest.raises(WindowNotFound) as info:
        window.require()
    message = str(info.value)
    assert "cocbot start" in message
    assert "CROSVM*" in message
    assert "'Clash of Clans'" in message
    assert info.value.transient is True
    assert info.value.exit_code == 3


def test_restore_of_a_normal_window_does_nothing(window_config, clock):
    api, window, _ = build(window_config, clock, FakeWindow())
    assert window.restore(HWND) is True
    assert api.count("show_no_activate") == 0
    assert clock.sleeps == []


def test_restore_of_a_minimized_window_takes_one_step(window_config, clock):
    api, window, _ = build(window_config, clock, FakeWindow(minimized=True))
    assert window.restore(HWND) is True
    assert api.count("show_no_activate") == 1
    assert clock.sleeps == [0.5, RESTORED_SETTLE_S]


def test_restore_of_a_minimized_maximized_window_takes_two_steps(window_config, clock):
    game = FakeWindow(minimized=True, restore_to_maximized=True)
    api, window, _ = build(window_config, clock, game)
    assert window.restore(HWND) is True
    assert api.count("show_no_activate") == 2
    assert (game.minimized, game.maximized) == (False, False)


def test_restore_gives_up_after_three_attempts(window_config, clock):
    api, window, _ = build(window_config, clock, FakeWindow(minimized=True))
    api.restore_ignored = True
    assert window.restore(HWND) is False
    assert api.count("show_no_activate") == 3
    assert clock.sleeps == [0.5, 0.5, 0.5]


def test_prepare_changes_nothing_when_everything_fits(window_config, clock):
    api, window, _ = build(window_config, clock, FakeWindow())
    assert window.prepare() == HWND
    assert api.calls == [("find_windows", CLASS_PREFIX, "Clash of Clans")]
    assert clock.sleeps == []


def test_prepare_resizes_a_wrong_client_size(window_config, clock):
    game = FakeWindow(client=Size(1000, 625), surface=Size(943, 589))
    api, window, _ = build(window_config, clock, game)
    assert window.prepare() == HWND
    assert api.calls[1:] == [("resize_client", HWND, SIZE)]
    assert game.client == SIZE
    assert clock.sleeps == [0.5]


def test_prepare_un_maximizes_and_then_checks_the_size(window_config, clock):
    game = FakeWindow(maximized=True)
    api, window, _ = build(window_config, clock, game)
    assert api.client_size(HWND) == MAXIMIZED_CLIENT
    assert window.prepare() == HWND
    assert api.count("show_no_activate") == 1
    assert api.count("resize_client") == 0


def test_prepare_fails_when_the_window_stays_minimized(window_config, clock):
    api, window, _ = build(window_config, clock, FakeWindow(minimized=True))
    api.restore_ignored = True
    with pytest.raises(WindowMinimized, match="minimized and cannot be restored"):
        window.prepare()
    assert api.count("resize_client") == 0


def test_prepare_fails_when_the_size_does_not_stick(window_config, clock):
    api, window, _ = build(window_config, clock, FakeWindow(client=Size(1000, 625)))
    api.resize_ignored = True
    with pytest.raises(WrongResolutionError, match="client area") as info:
        window.prepare()
    assert info.value.actual == Size(1000, 625)


def test_prepare_fails_when_the_surface_differs(window_config, clock):
    cfg = replace(window_config.window, width=1280, height=720)
    api = FakeWindowApi([FakeWindow()])
    api.surface_for = lambda _size: Size(1200, 750)
    window = GameWindow(api, cfg, sleep=clock.sleep)
    with pytest.raises(WrongResolutionError, match="game surface") as info:
        window.prepare()
    assert info.value.expected == Size(1280, 720)
    assert info.value.actual == Size(1200, 750)
    assert "16:10 screen, the bot needs 16:9" in str(info.value)
    assert "doctor" not in str(info.value)


def test_prepare_accepts_a_window_without_a_surface_child(window_config, clock):
    _, window, _ = build(window_config, clock, FakeWindow(surface=None))
    assert window.prepare() == HWND


def test_device_satisfies_the_device_protocol(window_config, clock):
    _, _, device = build(window_config, clock, FakeWindow())
    assert isinstance(device, Device)
    assert device.size == SIZE


def test_negative_retries_are_rejected(window_config, clock):
    window = GameWindow(FakeWindowApi([FakeWindow()]), window_config.window)
    with pytest.raises(ValueError, match="screenshot_retries"):
        WindowDevice(window, screenshot_retries=-1, retry_backoff_s=0)


def test_screenshot_returns_a_copy_of_the_frame(window_config, clock):
    api, _, device = build(window_config, clock, FakeWindow())
    source = make_frame(SIZE, seed=1)
    api.frames = [source]
    frame = device.screenshot()
    assert np.array_equal(frame, source)
    assert frame is not source
    assert api.count("capture_client") == 1
    assert clock.sleeps == []


def test_screenshot_retries_a_blank_frame(window_config, clock):
    api, _, device = build(window_config, clock, FakeWindow())
    good = make_frame(SIZE, seed=2)
    api.frames = [solid_frame(SIZE, (0, 0, 0)), good]
    assert np.array_equal(device.screenshot(), good)
    assert api.count("capture_client") == 2
    assert clock.sleeps == [0.5]


def test_screenshot_raises_after_the_last_blank_frame(window_config, clock):
    api, _, device = build(window_config, clock, FakeWindow())
    api.frames = [solid_frame(SIZE, (0, 0, 0))]
    with pytest.raises(ScreenshotError, match="blank frame"):
        device.screenshot()
    assert api.count("capture_client") == 3
    assert clock.sleeps == [0.5, 0.5]


def test_screenshot_looks_again_when_the_frame_has_another_size(window_config, clock):
    """The window was resized between the look at its size and the picture."""
    api, _, device = build(window_config, clock, FakeWindow())
    api.frames = [make_frame(Size(1000, 625), seed=3)]
    with pytest.raises(WindowResizing, match="frame size 1000x625 instead of 1200x750"):
        device.screenshot()
    assert api.count("capture_client") == 3


def test_screenshot_does_not_retry_a_non_transient_error(window_config, clock):
    api, _, device = build(window_config, clock, FakeWindow())
    api.frames = [WindowError("GetClientRect failed")]
    with pytest.raises(WindowError):
        device.screenshot()
    assert api.count("capture_client") == 1
    assert clock.sleeps == []


def test_screenshot_retries_a_missing_window_and_then_raises(window_config, clock):
    api, _, device = build(window_config, clock, retries=1)
    with pytest.raises(WindowNotFound):
        device.screenshot()
    assert api.count("find_windows") == 2
    assert api.count("capture_client") == 0


def test_screenshot_restores_a_minimized_window_first(window_config, clock):
    api, _, device = build(window_config, clock, FakeWindow(minimized=True))
    assert device.screenshot().shape == (750, 1200, 3)
    names = [call[0] for call in api.calls]
    assert names == ["find_windows", "show_no_activate", "capture_client"]


def test_tap_posts_move_down_up_in_order(window_config, clock):
    api, _, device = build(window_config, clock, FakeWindow())
    point = Point(337, 708)
    device.tap(point)
    assert api.posted() == [
        ("mouse_move", HWND, point, False),
        ("mouse_down", HWND, point),
        ("mouse_up", HWND, point),
    ]
    assert clock.sleeps == [TAP_SETTLE_S, TAP_HOLD_S] == [0.02, 0.06]


class InterruptingSleep:
    """Sleep that raises ``error`` on the given call (1-based)."""

    def __init__(self, on_call: int, error: BaseException) -> None:
        self.calls = 0
        self._on_call = on_call
        self._error = error

    def __call__(self, _seconds: float) -> None:
        self.calls += 1
        if self.calls == self._on_call:
            raise self._error


def interrupted_device(window_config, on_call: int):
    api = FakeWindowApi([FakeWindow()])
    window = GameWindow(api, window_config.window, sleep=lambda _s: None)
    sleep = InterruptingSleep(on_call, KeyboardInterrupt())
    return api, WindowDevice(window, screenshot_retries=0, retry_backoff_s=0, sleep=sleep)


def test_tap_interrupted_while_pressed_still_releases(window_config):
    api, device = interrupted_device(window_config, on_call=2)
    point = Point(337, 708)
    with pytest.raises(KeyboardInterrupt):
        device.tap(point)
    assert [call[0] for call in api.posted()] == ["mouse_move", "mouse_down", "mouse_up"]
    assert api.posted()[-1] == ("mouse_up", HWND, point)


def test_tap_interrupted_before_the_press_posts_no_button_message(window_config):
    api, device = interrupted_device(window_config, on_call=1)
    with pytest.raises(KeyboardInterrupt):
        device.tap(Point(337, 708))
    assert [call[0] for call in api.posted()] == ["mouse_move"]


@pytest.mark.parametrize(
    ("on_call", "released_at"),
    [(1, Point(600, 400)), (3, Point(640, 400)), (6, Point(700, 400))],
)
def test_swipe_interrupted_releases_at_the_last_posted_point(window_config, on_call, released_at):
    api, device = interrupted_device(window_config, on_call=on_call)
    with pytest.raises(KeyboardInterrupt):
        device.swipe(Point(600, 400), Point(700, 400), 100)
    posted = api.posted()
    assert [call[0] for call in posted].count("mouse_up") == 1
    assert posted[-1] == ("mouse_up", HWND, released_at)
    assert len(posted) == on_call + 2


def test_swipe_releases_when_a_move_cannot_be_posted(window_config, clock):
    api, _, device = build(window_config, clock, FakeWindow())
    moves = 0
    original = api.mouse_move

    def failing_move(hwnd, point, *, pressed):
        nonlocal moves
        moves += 1
        if moves == 3:
            raise WindowError("PostMessageW 0x0200 failed (error 5)")
        original(hwnd, point, pressed=pressed)

    api.mouse_move = failing_move
    with pytest.raises(WindowError, match="PostMessageW"):
        device.swipe(Point(600, 400), Point(700, 400), 100)
    assert api.posted()[-1] == ("mouse_up", HWND, Point(620, 400))


def test_a_failed_release_does_not_hide_the_interruption(window_config):
    api, device = interrupted_device(window_config, on_call=2)

    def failing_up(_hwnd, _point):
        raise WindowError("PostMessageW 0x0202 failed (error 5)")

    api.mouse_up = failing_up
    with pytest.raises(KeyboardInterrupt):
        device.swipe(Point(600, 400), Point(700, 400), 100)


@pytest.mark.parametrize("point", [Point(1200, 0), Point(0, 750), Point(-1, 5), Point(1.5, 2)])
def test_tap_validates_the_point_before_any_api_call(window_config, clock, point):
    api, _, device = build(window_config, clock, FakeWindow())
    with pytest.raises(InputError):
        device.tap(point)
    assert api.calls == []


def test_tap_without_a_window_posts_nothing(window_config, clock):
    api, _, device = build(window_config, clock)
    with pytest.raises(WindowNotFound):
        device.tap(Point(10, 10))
    assert api.posted() == []


def test_tap_resizes_the_window_before_posting(window_config, clock):
    api, _, device = build(window_config, clock, FakeWindow(client=Size(1000, 625)))
    device.tap(Point(1100, 700))
    names = [call[0] for call in api.calls]
    assert names == ["find_windows", "resize_client", "mouse_move", "mouse_down", "mouse_up"]


@pytest.mark.parametrize(("duration_ms", "steps"), [(50, 2), (300, 15), (1000, 50), (70, 3)])
def test_swipe_posts_pressed_moves_that_end_at_the_target(window_config, clock, duration_ms, steps):
    api, _, device = build(window_config, clock, FakeWindow())
    start, end = Point(600, 400), Point(703, 341)
    device.swipe(start, end, duration_ms)
    posted = api.posted()
    assert posted[0] == ("mouse_move", HWND, start, False)
    assert posted[1] == ("mouse_down", HWND, start)
    assert posted[-1] == ("mouse_up", HWND, end)
    moves = posted[2:-1]
    assert len(moves) == steps
    assert all(move[0] == "mouse_move" and move[3] is True for move in moves)
    assert moves[-1][2] == end
    xs = [move[2].x for move in moves]
    ys = [move[2].y for move in moves]
    assert xs == sorted(xs)
    assert ys == sorted(ys, reverse=True)
    assert clock.sleeps[-1] == SWIPE_END_HOLD_S
    assert sum(clock.sleeps) == pytest.approx(duration_ms / 1000 + SWIPE_END_HOLD_S)


def test_swipe_is_deterministic(window_config, clock):
    first_api, _, first = build(window_config, clock, FakeWindow())
    second_api, _, second = build(window_config, FakeClock(), FakeWindow())
    first.swipe(Point(100, 100), Point(180, 40), 200)
    second.swipe(Point(100, 100), Point(180, 40), 200)
    assert first_api.posted() == second_api.posted()


@pytest.mark.parametrize(
    ("start", "end", "duration_ms"),
    [
        (Point(0, 0), Point(1200, 10), 300),
        (Point(0, 750), Point(10, 10), 300),
        (Point(1, 1), Point(10, 10), 49),
        (Point(1, 1), Point(10, 10), 5001),
        (Point(1, 1), Point(10, 10), 300.0),
    ],
)
def test_swipe_validates_before_any_api_call(window_config, clock, start, end, duration_ms):
    api, _, device = build(window_config, clock, FakeWindow())
    with pytest.raises(InputError):
        device.swipe(start, end, duration_ms)
    assert api.calls == []


def test_swipe_without_a_window_posts_nothing(window_config, clock):
    api, _, device = build(window_config, clock)
    with pytest.raises(WindowNotFound):
        device.swipe(Point(1, 1), Point(50, 50))
    assert api.posted() == []


@pytest.mark.parametrize(("notches", "delta"), [(-6, -120), (-1, -120), (1, 120), (3, 120)])
def test_wheel_posts_a_hover_move_and_one_message_per_notch(window_config, clock, notches, delta):
    api, _, device = build(window_config, clock, FakeWindow())
    point = Point(600, 330)
    device.wheel(point, notches)
    assert api.posted() == [
        ("mouse_move", HWND, point, False),
        ("mouse_wheel", HWND, point, delta),
    ] * abs(notches)
    assert clock.sleeps == [WHEEL_SETTLE_S, WHEEL_GAP_S] * abs(notches)
    assert (WHEEL_SETTLE_S, WHEEL_GAP_S) == (0.02, 0.08)
    # No button is ever pressed, and the window keeps its size and place.
    assert {call[0] for call in api.calls} == {"find_windows", "mouse_move", "mouse_wheel"}


@pytest.mark.parametrize(
    ("point", "notches"),
    [
        (Point(1200, 10), -1),
        (Point(10, 750), -1),
        (Point(-1, 10), 1),
        (Point(600, 330), 0),
        (Point(600, 330), 11),
        (Point(600, 330), -11),
        (Point(600, 330), 1.0),
        (Point(600, 330), True),
        (Point(600, 330), "3"),
        (Point(600, 330), None),
    ],
)
def test_wheel_validates_before_any_api_call(window_config, clock, point, notches):
    api, _, device = build(window_config, clock, FakeWindow())
    with pytest.raises(InputError):
        device.wheel(point, notches)
    assert api.calls == []


def test_wheel_without_a_window_posts_nothing(window_config, clock):
    api, _, device = build(window_config, clock)
    with pytest.raises(WindowNotFound):
        device.wheel(Point(600, 330), -6)
    assert api.posted() == []


def test_wheel_resizes_the_window_before_posting(window_config, clock):
    api, _, device = build(window_config, clock, FakeWindow(client=Size(1000, 625)))
    device.wheel(Point(600, 330), -1)
    names = [call[0] for call in api.calls]
    assert names == ["find_windows", "resize_client", "mouse_move", "mouse_wheel"]


def test_an_interrupted_wheel_turn_stops_without_a_button_message(window_config):
    api, device = interrupted_device(window_config, on_call=3)
    with pytest.raises(KeyboardInterrupt):
        device.wheel(Point(600, 330), -6)
    assert [call[0] for call in api.posted()] == ["mouse_move", "mouse_wheel", "mouse_move"]


def test_nothing_logs_the_title_beyond_the_prefix(window_config, clock, caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    api, window, device = build(window_config, clock, FakeWindow(client=Size(1000, 625)))
    api.frames = [solid_frame(SIZE, (0, 0, 0)), make_frame(SIZE, 1)]
    device.screenshot()
    device.tap(Point(5, 5))
    assert caplog.records
    assert all("Sample Player" not in record.getMessage() for record in caplog.records)
