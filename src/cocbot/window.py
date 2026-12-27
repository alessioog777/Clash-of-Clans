"""The game window of Google Play Games on PC as a device: frames and touch input.

Google Play Games renders the game only at a fixed aspect ratio and in fixed steps of the
maximized window size. Every frame and every coordinate refers to one reference size: the
window is given it where that is a step, else a larger one, and is scaled (``window_fit``).

No window handle is stored anywhere: after the game is closed the same handle lives on as
a hidden window with another title, so every operation looks the window up again.
"""

import logging
import time
from collections.abc import Callable

from cocbot import scaled, stray_window
from cocbot.brightness import AutoGain
from cocbot.config import WindowConfig
from cocbot.device import require_swipe, require_wheel
from cocbot.dimming import tell
from cocbot.errors import (
    BotError,
    ScreenshotError,
    SessionLocked,
    WindowError,
    WindowMinimized,
    WindowNotFound,
    WindowResizing,
    WrongResolutionError,
    WrongShapeError,
)
from cocbot.events import error_text, format_event
from cocbot.geometry import Frame, Point, Size, require_point
from cocbot.wide_pick import village_behind
from cocbot.wide_view import WideEye
from cocbot.win32 import WHEEL_DELTA, WindowApi
from cocbot.window_fit import (
    Fit,
    clients_to_try,
    is_wide,
    readable,
    same_shape,
    scale_of,
    shape_name,
    usable,
)
from cocbot.window_place import Parking

log = logging.getLogger(__name__)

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
        parking: Parking | None = None,
        shared: Callable[[], bool] = lambda: False,
        wide: bool = True,
    ) -> None:
        """``wide``: whether a 16:9 picture will do, or the game has to be 16:10."""
        self._api = api
        self._wide = wide
        self._cfg = cfg
        # None: a minimized window comes back where it was, in sight.
        self._parking = parking
        self._sleep = sleep
        self.size = Size(cfg.width, cfg.height)
        # How often a minimized window was brought back; the supervisor reads it to not
        # count the time it was minimized towards a stuck or frozen screen.
        self.restores = 0
        # Whether the failure to restore a minimized window was logged (once per episode).
        self._stuck_minimized = False
        # The size the window has, and how its picture becomes a frame.
        self.fit = Fit(self.size, self.size, self.size)
        self._shared = shared  # whether another cocbot plays in the window now
        self._fitted: int | None = None  # the window that ``fit`` belongs to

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
        if self._parking is not None:
            if not was_minimized:
                self._parking.look(hwnd)
            elif self._parking.park(hwnd):
                self._sleep(self._cfg.settle_s)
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

    def after_wake(self, hwnd: int) -> bool:
        """The window was minimized and opened by ``Waker``: put it where it was before.
        Returns whether it is in its normal state."""
        if self._parking is not None:
            self._parking.again(hwnd)
        return self.restore(hwnd)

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
        if (api.client_size(hwnd), self._surface(hwnd)) != (self.fit.client, self.fit.surface):
            self.fit = self._find_fit(hwnd)
        self._fitted = hwnd
        return hwnd

    def _readable(self, surface: Size) -> bool:
        return readable(surface, self.size) and (self._wide or same_shape(surface, self.size))

    def _surface(self, hwnd: int) -> Size:
        """The size of the game picture; the whole client area when it cannot be told."""
        return self._api.surface_size(hwnd) or self._api.client_size(hwnd)

    def _resize(self, hwnd: int, size: Size) -> bool:
        for _ in range(RESIZE_ATTEMPTS):
            if self._api.client_size(hwnd) == size:
                break
            log.info("resizing the client area of the game window to %s", size)
            self._api.resize_client(hwnd, size)
            self._sleep(self._cfg.settle_s)
        client = self._api.client_size(hwnd)
        if client != size:
            if not self._is_normal(hwnd):  # it has no size now; the next look restores it
                raise WindowResizing("the game window was minimized while it was resized")
            self._sleep(self._cfg.settle_s)
            if self._api.client_size(hwnd) != client:
                raise WindowResizing("the game window is being resized by hand")
        return client == size

    def _find_fit(self, hwnd: int) -> Fit:
        """Give the window the reference size, or the best one Google Play Games offers."""
        client, surface = self._api.client_size(hwnd), self._surface(hwnd)
        wide = is_wide(surface) and self._readable(surface)
        if self._readable(surface) and usable(client, surface, self.size):
            # The best size, or one an earlier command chose, or the user has pulled the
            # window larger while the bot runs.
            chosen = client in clients_to_try(self.size, wide=wide) or self._fitted == hwnd
            if chosen or surface == self.size or self._shared():
                return Fit(self.size, client, surface)
        elif (
            client.height < self.size.height
            and client in clients_to_try(self.size, wide=wide)
            and self._readable(surface)
        ):
            return Fit(self.size, client, surface)  # a small screen has no larger step
        reached = not wide and self._resize(hwnd, self.size)
        surface = self._surface(hwnd)
        picture = self._api.surface_size(hwnd)
        if picture is not None and picture.width > 0 and not self._readable(picture):
            raise WrongShapeError(
                self.size,
                picture,
                f"game surface inside the window; the game was started on a {shape_name(picture)} "
                f"screen, the bot needs {shape_name(self.size)}: cocbot start --fix-screen",
            )
        if reached and surface == self.size:
            return Fit(self.size, self.size, surface)
        wide = is_wide(surface)
        # What Windows gave instead of a size that is too large for the screen. The same twice:
        # it gives no more, and at 16:9 nothing larger is tried (up to 23 s on a small screen).
        given = most = None
        for client in clients_to_try(self.size, wide=wide):
            if most and (client.width > most.width or client.height > most.height):
                continue
            if not self._resize(hwnd, client):
                last, given = given, self._api.client_size(hwnd)
                most = given if wide and given == last else most
                continue  # larger than the screen allows
            reached = True
            surface = self._surface(hwnd)
            larger = scale_of(surface, self.size) >= 1
            if self._readable(surface) and (larger or client.height < self.size.height):
                log.info(format_event("window_scaled", client=client, surface=surface))
                return Fit(self.size, client, surface)
        if not reached:
            actual = self._api.client_size(hwnd)
            raise WrongResolutionError(self.size, actual, "client area of the game window")
        raise WrongResolutionError(self.size, surface, "game surface: no size of it fits")

    def leave(self, *, lost: bool = False) -> None:
        """The bot ends: a window it has parked is minimized again. ``lost``: also one that
        another run has left beside the desktop."""
        if self._parking is None:
            return
        try:
            hwnd = self.find()
            if lost and hwnd is not None:
                if self._api.is_minimized(hwnd):
                    self._parking.repair_minimized(hwnd)
                    return
                self._parking.look(hwnd)
            self._parking.leave(hwnd)
        except BotError as exc:
            log.warning(format_event("window_place_failed", error=error_text(exc)))

    def close(self, hwnd: int) -> None:
        """Close the window; Google Play Games may remember the place it had."""
        if self._parking is not None:
            try:
                if self._api.is_minimized(hwnd):
                    self._parking.repair_minimized(hwnd)
                else:
                    self._parking.bring_back(hwnd)
            except BotError as exc:
                log.warning(format_event("window_place_failed", error=error_text(exc)))
        self._fitted = None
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
        self._gain = AutoGain()
        self._eye = WideEye()

    @property
    def wide(self) -> bool:
        """Whether the game is drawn for a 16:9 screen, as far as was seen."""
        return self._window.fit.wide

    def _picture(self) -> Frame:
        """The client area of the window, as captured."""
        hwnd = self._window.prepare()
        frame = self._api.capture_client(hwnd)
        client = self._window.fit.client
        if frame.shape != (client.height, client.width, 3):
            actual = "x".join(str(n) for n in frame.shape[1::-1]) if frame.ndim >= 2 else "?"
            raise WindowResizing(f"frame size {actual} instead of {client}")
        return frame

    def _capture(self) -> Frame:
        picture, fit = self._picture(), self._window.fit
        scaled.set_active(not fit.exact)
        scaled.set_wide(fit.wide)
        strip = None
        if fit.wide:
            picture = fit.picture(picture)
            frame, strip = self._eye.look(picture)
        else:
            self._eye.forget()
            frame = fit.frame(picture)
        if int(frame.max()) == 0:
            raise ScreenshotError("blank frame (all pixels are black)")
        lit = self._gain.apply(frame, strip)
        if strip is not None and self._eye.asks_strip:
            tell(lit, strip)
        if strip is not None and self._eye.may_hide_village:
            stray_window.tell(lit, village_behind(picture))
        return lit

    def _wide_picture(self) -> Frame:
        return self._window.fit.picture(self._picture())

    def _place(self, point: Point, end: Point | None = None) -> tuple[Point, Point] | None:
        """Where ``point`` (and the ``end`` of a drag) of the last frame lie in the window.
        None: nothing is sent, because at 16:9 something else is there. It is as when the game
        ignores a tap, which every routine has to live with."""
        fit = self._window.fit
        if not fit.wide:
            self._eye.forget()
            return fit.point(point), fit.point(end or point)
        view = self._eye.steady(self._wide_picture, fit.surface)
        if view is not None and view.surface != self._window.fit.surface:
            view = None  # it changed its size once more, by hand
        why = "another screen is shown" if view is None else "a button is there"
        found = None if view is None else view.drag(point, end or point)
        if found is None:
            log.info(format_event("tap_not_sent", x=point.x, y=point.y, why=why))
        return found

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

    def session_locked(self) -> bool:
        """Whether the Windows session is locked now (input would be ignored)."""
        return self._api.lock_state().locked

    def tap(self, point: Point) -> None:
        """Tap exactly at ``point``. Never retried: the event may already be delivered."""
        require_point(point, self.size)
        self._window.require_unlocked()
        hwnd = self._window.prepare()
        place = self._place(point)
        if place is None:
            return
        point = place[0]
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
        place = self._place(start, end)
        if place is None:
            return
        start, end = place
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
        place = self._place(point)
        if place is None:
            return
        point = place[0]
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
