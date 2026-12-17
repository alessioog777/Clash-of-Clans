"""The game window of Google Play Games on PC as a device: frames and touch input.

Google Play Games renders the game only at a fixed aspect ratio and in fixed steps of the
maximized window size. The bot therefore enforces one reference client size; every frame
and every coordinate refers to it.

No window handle is stored anywhere: after the game is closed the same handle lives on as
a hidden window with another title, so every operation looks the window up again.
"""

import logging
import time
from collections.abc import Callable

from cocbot.config import WindowConfig
from cocbot.device import TapMethod, require_swipe, require_wheel
from cocbot.errors import (
    BotError,
    ScreenshotError,
    WindowError,
    WindowNotFound,
    WrongResolutionError,
)
from cocbot.geometry import Frame, Point, Size, require_point
from cocbot.win32 import WHEEL_DELTA, WM_LBUTTONDOWN, WM_MOUSEMOVE, WindowApi

log = logging.getLogger(__name__)

CLASS_PREFIX = "CROSVM"
START_HINT = "run: cocbot start"
RESTORE_ATTEMPTS = 3
RESIZE_ATTEMPTS = 2
TAP_SETTLE_S = 0.02
TAP_HOLD_S = 0.06
TAP_HOLD_LONG_S = 0.12
_APPROACH_OFFSET = 2
SWIPE_STEP_MS = 20
# Holding still before the release makes the pan match the request; without it the map
# keeps gliding.
SWIPE_END_HOLD_S = 0.25
# Each wheel notch follows a pointer move to its place (the game zooms around the pointer)
# and is given time to be handled: six notches sent like this zoomed an enemy village out
# to the limit in under a second.
WHEEL_SETTLE_S = 0.02
WHEEL_GAP_S = 0.08


class GameWindow:
    """Finds the game window and keeps it in the reference geometry. Stores no handle."""

    def __init__(
        self,
        api: WindowApi,
        cfg: WindowConfig,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api = api
        self._cfg = cfg
        self._sleep = sleep
        self.size = Size(cfg.width, cfg.height)

    @property
    def api(self) -> WindowApi:
        return self._api

    @property
    def title_prefix(self) -> str:
        return self._cfg.title_prefix

    def find(self) -> int | None:
        """Return the handle of the visible game window, or ``None`` when there is none."""
        matches = self._api.find_windows(CLASS_PREFIX, self._cfg.title_prefix)
        if not matches:
            return None
        if len(matches) > 1:
            raise WindowError(
                f"{len(matches)} windows match class {CLASS_PREFIX}* and title prefix "
                f"{self._cfg.title_prefix!r}; make window.title_prefix more specific"
            )
        return matches[0]

    def require(self) -> int:
        hwnd = self.find()
        if hwnd is None:
            raise WindowNotFound(
                f"no game window (class {CLASS_PREFIX}*, title starting with "
                f"{self._cfg.title_prefix!r}); {START_HINT}"
            )
        return hwnd

    def _is_normal(self, hwnd: int) -> bool:
        return not (self._api.is_minimized(hwnd) or self._api.is_maximized(hwnd))

    def restore(self, hwnd: int) -> bool:
        """Un-minimize and un-maximize the window without giving it the focus.

        A minimized window that was maximized before comes back maximized first, so this
        may take two steps. Returns whether the window is in its normal state afterwards.
        """
        for _ in range(RESTORE_ATTEMPTS):
            if self._is_normal(hwnd):
                return True
            self._api.show_no_activate(hwnd)
            self._sleep(self._cfg.settle_s)
        return self._is_normal(hwnd)

    def prepare(self) -> int:
        """Return the handle of the game window after putting it into the reference geometry."""
        api = self._api
        hwnd = self.require()
        if not self.restore(hwnd):
            raise WindowError("the game window stays minimized or maximized")
        for _ in range(RESIZE_ATTEMPTS):
            if api.client_size(hwnd) == self.size:
                break
            log.info("resizing the client area of the game window to %s", self.size)
            api.resize_client(hwnd, self.size)
            self._sleep(self._cfg.settle_s)
        actual = api.client_size(hwnd)
        if actual != self.size:
            raise WrongResolutionError(self.size, actual, "client area of the game window")
        surface = api.surface_size(hwnd)
        if surface is not None and surface != self.size:
            raise WrongResolutionError(
                self.size,
                surface,
                "game surface inside the window; Google Play Games renders in fixed steps, "
                f"set window.width/height to {surface}",
            )
        return hwnd

    def close(self, hwnd: int) -> None:
        self._api.close(hwnd)


class WindowDevice:
    """``Device`` implementation on top of the game window. Input is validated first."""

    def __init__(
        self,
        window: GameWindow,
        *,
        screenshot_retries: int,
        retry_backoff_s: float,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if screenshot_retries < 0:
            raise ValueError("screenshot_retries must not be negative")
        self._window = window
        self._api = window.api
        self.size = window.size
        self._screenshot_retries = screenshot_retries
        self._retry_backoff_s = retry_backoff_s
        self._sleep = sleep

    def _capture(self) -> Frame:
        hwnd = self._window.prepare()
        frame = self._api.capture_client(hwnd)
        expected = (self.size.height, self.size.width, 3)
        if frame.shape != expected:
            actual = "x".join(str(n) for n in frame.shape[1::-1]) if frame.ndim >= 2 else "?"
            raise WrongResolutionError(self.size, actual, "frame size")
        if int(frame.max()) == 0:
            raise ScreenshotError("blank frame (all pixels are black)")
        return frame

    def screenshot(self) -> Frame:
        """Take one frame. Transient failures are retried, everything else is raised."""
        attempts = self._screenshot_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                return self._capture()
            except BotError as exc:
                if exc.transient is not True or attempt == attempts:
                    raise
                log.warning("screenshot attempt %d/%d failed: %s", attempt, attempts, exc)
                self._sleep(self._retry_backoff_s)
        raise AssertionError("unreachable")

    def tap(self, point: Point) -> None:
        """Tap exactly at ``point``. Never retried: the event may already be delivered."""
        self.tap_with_method(point, TapMethod.STANDARD)

    def tap_with_method(self, point: Point, method: TapMethod) -> None:
        """Tap ``point`` using a specific background-message sequence. Never retried."""
        require_point(point, self.size)
        try:
            method = TapMethod(method)
        except ValueError as exc:
            raise ValueError(f"method must be a TapMethod, got {method!r}") from exc
        hwnd = self._window.prepare()
        if method is TapMethod.STANDARD:
            self._tap_standard(hwnd, point)
            return
        if method is TapMethod.FULL_CLICK:
            self._tap_full(hwnd, hwnd, point, approach=False, hold_s=TAP_HOLD_S)
            return
        if method is TapMethod.SURFACE_CLICK:
            surface = self._api.surface_hwnd(hwnd)
            if surface is not None:
                target_point = self._api.to_child_point(hwnd, surface, point)
                self._tap_full(surface, hwnd, target_point, approach=True, hold_s=TAP_HOLD_LONG_S)
            else:
                self._tap_full(hwnd, hwnd, point, approach=True, hold_s=TAP_HOLD_LONG_S)
            return
        self._tap_full(hwnd, hwnd, point, approach=True, hold_s=TAP_HOLD_LONG_S)

    def _tap_standard(self, hwnd: int, point: Point) -> None:
        self._api.mouse_move(hwnd, point, pressed=False)
        self._sleep(TAP_SETTLE_S)
        self._api.mouse_down(hwnd, point)
        try:
            self._sleep(TAP_HOLD_S)
        except BaseException:
            self._release(hwnd, point)
            raise
        self._api.mouse_up(hwnd, point)

    def _tap_full(
        self, target: int, top_hwnd: int, point: Point, *, approach: bool, hold_s: float
    ) -> None:
        """Post the full Win32 click message sequence without activating the window."""
        self._api.set_cursor(target, WM_MOUSEMOVE)
        if approach:
            self._api.mouse_move(target, _approach_point(point, self.size), pressed=False)
            self._sleep(TAP_SETTLE_S)
        self._api.mouse_move(target, point, pressed=False)
        self._sleep(TAP_SETTLE_S)
        self._api.mouse_activate(target, top_hwnd)
        self._api.set_cursor(target, WM_LBUTTONDOWN)
        self._api.mouse_down(target, point)
        try:
            self._sleep(hold_s)
        except BaseException:
            self._release(target, point)
            raise
        self._api.mouse_up(target, point)

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        """Drag in a straight line from ``start`` to ``end``. Never retried.

        When the drag is interrupted (Ctrl+C, a failed message) the button is released at
        the last position that was posted, so the game is never left with a held pointer.
        """
        require_swipe(start, end, duration_ms, self.size)
        hwnd = self._window.prepare()
        steps = max(2, duration_ms // SWIPE_STEP_MS)
        step_s = duration_ms / 1000 / steps
        self._api.mouse_move(hwnd, start, pressed=False)
        self._api.mouse_down(hwnd, start)
        last = start
        try:
            for i in range(1, steps + 1):
                self._sleep(step_s)
                point = Point(
                    start.x + round((end.x - start.x) * i / steps),
                    start.y + round((end.y - start.y) * i / steps),
                )
                self._api.mouse_move(hwnd, point, pressed=True)
                last = point
            self._sleep(SWIPE_END_HOLD_S)
        except BaseException:
            self._release(hwnd, last)
            raise
        self._api.mouse_up(hwnd, end)

    def wheel(self, point: Point, notches: int) -> None:
        """Turn the mouse wheel over ``point``, one posted message per notch. Never retried.

        Negative ``notches`` turn towards the user (the game zooms out). No button is
        pressed at any time, so an interruption leaves nothing to release.
        """
        require_wheel(point, notches, self.size)
        hwnd = self._window.prepare()
        delta = WHEEL_DELTA if notches > 0 else -WHEEL_DELTA
        for _ in range(abs(notches)):
            self._api.mouse_move(hwnd, point, pressed=False)
            self._sleep(WHEEL_SETTLE_S)
            self._api.mouse_wheel(hwnd, point, delta)
            self._sleep(WHEEL_GAP_S)

    def _release(self, hwnd: int, point: Point) -> None:
        """Release the button after an interrupted gesture; the original error wins."""
        try:
            self._api.mouse_up(hwnd, point)
        except BotError as exc:
            log.warning("could not release the pointer after an interrupted gesture: %s", exc)


def _approach_point(point: Point, size: Size) -> Point:
    """A point two pixels away from ``point`` inside ``size`` so ``WM_MOUSEMOVE`` changes."""
    dx = _APPROACH_OFFSET if point.x + _APPROACH_OFFSET < size.width else -_APPROACH_OFFSET
    dy = _APPROACH_OFFSET if point.y + _APPROACH_OFFSET < size.height else -_APPROACH_OFFSET
    return Point(max(0, point.x + dx), max(0, point.y + dy))
