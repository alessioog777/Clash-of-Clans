"""The game window of Google Play Games on PC as a device: frames and touch input.

Google Play Games renders the game only at a fixed aspect ratio and in fixed steps of the
maximized window size. The bot therefore enforces one reference client size; every frame
and every coordinate refers to it.

No window handle is stored anywhere: after the game is closed the same handle lives on as
a hidden window with another title, so every operation looks the window up again.
"""

import logging
import os
import time
from collections.abc import Callable

import cv2

from cocbot.config import WindowConfig
from cocbot.device import require_swipe, require_wheel
from cocbot.errors import (
    BotError,
    ScreenshotError,
    SessionLocked,
    WindowError,
    WindowMinimized,
    WindowNotFound,
    WrongResolutionError,
)
from cocbot.events import format_event
from cocbot.geometry import Frame, Point, Size, require_point
from cocbot.win32 import WHEEL_DELTA, WindowApi

log = logging.getLogger(__name__)

# The game draws the whole picture of one account about 12 % darker than that of another
# (24.12.): COCBOT_GAIN=1.145 brings it back to the brightness the templates were cut at.
_GAIN = float(os.environ.get("COCBOT_GAIN", "1"))


def _gained(frame: Frame) -> Frame:
    return frame if _GAIN == 1 else cv2.convertScaleAbs(frame, alpha=_GAIN)


CLASS_PREFIX = "CROSVM"
START_HINT = "run: cocbot start"
RESTORE_ATTEMPTS = 3
RESIZE_ATTEMPTS = 2
TAP_SETTLE_S = 0.02
TAP_HOLD_S = 0.06
SWIPE_STEP_MS = 20
# After a minimized window is back the game needs a moment before it takes input again.
RESTORED_SETTLE_S = 1.0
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
        # How often a minimized window was brought back; the supervisor reads it to not
        # count the time it was minimized towards a stuck or frozen screen.
        self.restores = 0
        # Whether the failure to restore a minimized window was logged (once per episode).
        self._stuck_minimized = False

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
        Only ``ShowWindow(SW_SHOWNOACTIVATE)`` is used: the window is never activated,
        brought to the front, moved or resized here.

        A minimized window that comes back is logged once (``window_restored``) and given
        a moment before anything is sent to it; one that stays minimized is logged once
        per episode (``window_stays_minimized``).
        """
        api = self._api
        was_minimized = api.is_minimized(hwnd)
        for _ in range(RESTORE_ATTEMPTS):
            if self._is_normal(hwnd):
                break
            api.show_no_activate(hwnd)
            self._sleep(self._cfg.settle_s)
        if was_minimized:
            if api.is_minimized(hwnd):
                if not self._stuck_minimized:
                    self._stuck_minimized = True
                    log.warning(format_event("window_stays_minimized", attempts=RESTORE_ATTEMPTS))
            else:
                self._stuck_minimized = False
                self.restores += 1
                log.info(format_event("window_restored", restores=self.restores))
                self._sleep(RESTORED_SETTLE_S)
        return self._is_normal(hwnd)

    def prepare(self) -> int:
        """Return the handle of the game window after putting it into the reference geometry."""
        api = self._api
        hwnd = self.require()
        if not self.restore(hwnd):
            if api.is_minimized(hwnd):
                raise WindowMinimized(
                    "the game window is minimized and cannot be restored: the game ignores "
                    "input then, so none is sent"
                )
            raise WindowError("the game window stays maximized")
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

    def require_unlocked(self) -> None:
        """Raise ``SessionLocked`` while the Windows session is locked.

        The game ignores posted input then (frames still arrive), so input sent now would
        be lost without any sign of it.
        """
        state = self._api.lock_state()
        if state.locked:
            raise SessionLocked(
                f"the Windows session is locked ({state.detail}): the game ignores input "
                "then, so none is sent; unlock the session"
            )


class WindowDevice:
    """``Device`` implementation on top of the game window. Input is validated first.

    Every gesture (tap, swipe, wheel turn) is refused with ``SessionLocked`` before its
    first message while the Windows session is locked.
    """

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
                return _gained(self._capture())
            except BotError as exc:
                if exc.transient is not True or attempt == attempts:
                    raise
                log.warning("screenshot attempt %d/%d failed: %s", attempt, attempts, exc)
                self._sleep(self._retry_backoff_s)
        raise AssertionError("unreachable")

    def session_locked(self) -> bool:
        """Whether the Windows session is locked now (input would be ignored)."""
        return self._api.lock_state().locked

    def tap(self, point: Point) -> None:
        """Tap exactly at ``point``. Never retried: the event may already be delivered."""
        require_point(point, self.size)
        self._window.require_unlocked()
        hwnd = self._window.prepare()
        self._api.mouse_move(hwnd, point, pressed=False)
        self._sleep(TAP_SETTLE_S)
        self._api.mouse_down(hwnd, point)
        try:
            self._sleep(TAP_HOLD_S)
        except BaseException:
            self._release(hwnd, point)
            raise
        self._api.mouse_up(hwnd, point)

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        """Drag in a straight line from ``start`` to ``end``. Never retried.

        When the drag is interrupted (Ctrl+C, a failed message) the button is released at
        the last position that was posted, so the game is never left with a held pointer.
        """
        require_swipe(start, end, duration_ms, self.size)
        self._window.require_unlocked()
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
        self._window.require_unlocked()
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
