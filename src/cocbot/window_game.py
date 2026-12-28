"""Lifecycle of the game in its Google Play Games window: launch, usable, close, restart.

The game is started through the Google Play Games launcher with the launch link that the
game's own Start-menu shortcut uses. It is stopped by asking its window to close. The
Google Play Games service itself is never stopped.
"""

import atexit
import logging
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from cocbot.config import Config, GameConfig
from cocbot.emulator_hang import EmulatorHang, past_a_hang, service_log
from cocbot.errors import (
    BotError,
    GameError,
    GameLaunchTimeout,
    ScreenFixError,
    ToolNotFoundError,
    WindowMinimized,
    WrongResolutionError,
    WrongShapeError,
)
from cocbot.events import error_text, format_event
from cocbot.geometry import Size
from cocbot.lock import held_by_another, is_held
from cocbot.proc import Runner, run_command
from cocbot.screen_modes import user_folder
from cocbot.session_lock import LockState
from cocbot.win32 import Win32Api, WindowApi
from cocbot.win32_place import Win32Place, Win32Screens
from cocbot.window import CLASS_PREFIX, GameWindow, WindowDevice
from cocbot.window_format import Plan, ScreenFormat, Waker
from cocbot.window_place import Parking

log = logging.getLogger(__name__)

LAUNCH_URI = "googleplaygames://launch/?id={package}&lid=1&pid=1"
STOP_POLL_S = 0.5
# The screen is put back as soon as the window is there.
APPEAR_POLL_S = 0.25
# A picture of the wrong shape right after a start: the game may still be setting it up.
SHAPE_WAIT_S = 10.0
# Waking takes the focus for a moment: at most once in this time, or once per start.
WAKE_GAP_S = 600.0
_PACKAGE_RE = re.compile(r"[A-Za-z0-9_.]+")


class WindowGame:
    """``GameApp`` implementation for the game window of one package."""

    def __init__(
        self,
        window: GameWindow,
        game_cfg: GameConfig,
        launcher_path: Path,
        runner: Runner,
        *,
        command_timeout_s: float,
        poll_interval_s: float,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        shape: tuple[ScreenFormat, Waker] | None = None,
        waker: Waker | None = None,
        hang: EmulatorHang | None = None,
    ) -> None:
        if not isinstance(game_cfg.package, str) or not _PACKAGE_RE.fullmatch(game_cfg.package):
            raise ValueError(f"invalid package name: {game_cfg.package!r}")
        if poll_interval_s <= 0:
            raise ValueError("poll_interval_s must be positive")
        if command_timeout_s <= 0:
            raise ValueError("command_timeout_s must be positive")
        self._window = window
        self._cfg = game_cfg
        self._launcher_path = launcher_path
        self._runner = runner
        self._command_timeout_s = command_timeout_s
        self._poll_interval_s = poll_interval_s
        self._sleep = sleep
        self._clock = clock
        # None: the user has not allowed to change the screen.
        self._shape = shape
        self._hang = hang
        self._waker = shape[1] if waker is None and shape is not None else waker
        # When ``wake_up`` last did something since the game was started.
        self._woken_at: float | None = None
        # The game was closed here and not started again yet.
        self._closed = False
        self.package = game_cfg.package

    def is_installed(self) -> bool:
        """Whether the game can be started.

        Google Play Games offers no cheap "is this game installed" query, so without a
        game window only the launcher executable is checked.
        """
        if self._window.find() is not None:
            return True
        return self._launcher_path.is_file()

    def is_running(self) -> bool:
        """Whether the game window exists. A minimized window counts."""
        return self._window.find() is not None

    def is_foreground(self) -> bool:
        """Whether the game window is usable: it exists and is not minimized.

        The window does not have to be the active one. A minimized window is restored
        here without activating it. When that fails ``WindowMinimized`` is raised: the
        game is not lost (a restart would bring the window back minimized), the window
        has to be restored first, and until then nothing may be sent to it.
        """
        self.finish_start()
        hwnd = self._window.find()
        if hwnd is None:
            return False
        if self._window.api.is_minimized(hwnd) and not self._window.restore(hwnd):
            if self._window.api.is_minimized(hwnd):
                raise WindowMinimized(
                    "the game window is minimized and cannot be restored without "
                    "activating it; restore it by hand (not with the focus)"
                )
        return True

    @property
    def window_restores(self) -> int:
        """How often a minimized game window was brought back so far."""
        return self._window.restores

    def launch(self) -> None:
        """Make the game window exist and usable, starting the game when needed. Idempotent.

        The window is not resized here: the next device operation does that. A window
        that comes up minimized (Google Play Games keeps the state of the window it
        reuses) is restored without activating it, and checked once more after a moment.
        """
        hwnd = self._window.find()
        if hwnd is not None:
            minimized = self._window.api.is_minimized(hwnd)
            self._window.restore(hwnd)
            if minimized:
                self._restore_again(hwnd)
            return
        if self._shape is None:
            self._launch_plain()
        else:
            self._start_shaped(None)

    def _launch_plain(self) -> None:
        def start() -> None:
            self._run_launcher()
            self._wait_usable(self._clock() + self._cfg.launch_timeout_s)

        past_a_hang(self._hang, start, start)
        self._closed = False

    def wake_up(self) -> bool:
        """The game shows pictures but ignores taps, as it sometimes does after a plain start
        (25.12.: a new start, then no tap arrived until the window was woken by hand). Not
        done after every start: most need none, and it takes the focus from the user for
        about a second. Returns whether the window was woken, so that a new try is worth it."""
        waker, now = self._waker, self._clock()
        if waker is None or self._window.api.lock_state().locked:
            return False
        if self._woken_at is not None and now - self._woken_at < WAKE_GAP_S:
            log.info(format_event("window_not_woken", why="it was woken a short time ago"))
            return False
        try:
            hwnd = self._window.find()
            if hwnd is None:
                return False
            self._woken_at = now
            waker.wake(hwnd, waker.former(), after_s=0.0)
            return self._window.after_wake(hwnd)
        except BotError as exc:
            log.warning(format_event("window_wake_failed", error=error_text(exc)))
            return False

    def _plan(self, hwnd: int | None) -> Plan:
        """What has to be right before the game is closed. Changes nothing."""
        assert self._shape is not None
        if not self._launcher_path.is_file():
            raise ToolNotFoundError(f"executable not found: {self._launcher_path}")
        with self._lock_only_pauses():
            plan = self._shape[0].plan(hwnd)
        if plan.changes:
            self._window.require_unlocked()
        return plan

    @contextmanager
    def _lock_only_pauses(self) -> Iterator[None]:
        """A locked Windows refuses to change a screen, there and back. That is no failure: the
        run goes on after the unlock, and the helper watches the screen meanwhile."""
        try:
            yield
        except ScreenFixError:
            self._window.require_unlocked()
            raise

    def finish_start(self) -> None:
        """After the unlock: the rest of a start that a lock has interrupted."""
        if self._shape is None or not self._shape[0].left:
            return
        screens, waker = self._shape
        with self._lock_only_pauses():
            screens.finish()
        if (hwnd := self._window.find()) is not None:
            waker.wake(hwnd, waker.former())

    def require_way_back(self) -> None:
        """Before the game is closed to be started again: raises while that cannot work."""
        if self._shape is not None and (hwnd := self._window.find()) is not None:
            self._plan(hwnd)

    def _start_shaped(self, hwnd: int | None) -> None:
        """``hwnd``: the window of the game that has to be closed first."""

        def again() -> None:
            self._closed = True  # the bot has just ended it
            self._launch_shaped(self._plan(None), close=False)

        def start() -> None:
            self._launch_shaped(self._plan(hwnd), close=hwnd is not None)

        try:
            with self._lock_only_pauses():
                past_a_hang(self._hang, start, again)
        except ScreenFixError:
            if self._closed:
                self._open_anyway()
            raise

    def _open_anyway(self) -> None:
        """The bot ends now: it does not leave the user without the game it has closed."""
        try:
            self._launch_plain()
        except BotError as exc:
            log.warning(format_event("game_stays_closed", error=error_text(exc)))
        else:
            log.info(format_event("game_opened_as_before"))

    def _launch_shaped(self, plan: Plan, *, close: bool) -> None:
        """Start the game with the screens as ``plan`` says; they are back as before once its
        window exists."""
        assert self._shape is not None
        screens, waker = self._shape
        former = waker.former()
        with screens.guarded(plan) as switch:
            if close:
                self.force_stop()
            switch()
            started = self._clock()
            self._run_launcher()
            deadline = self._clock() + self._cfg.launch_timeout_s
            while self._window.find() is None:
                if self._clock() >= deadline:
                    raise self._too_late(None)
                self._sleep(APPEAR_POLL_S)
            self._closed = False
            log.info(format_event("game_window_there", after_s=float(self._clock() - started)))
        hwnd = self._wait_usable(deadline)
        if plan.changes:
            waker.wake(hwnd, former)
        else:
            log.info(format_event("window_not_woken", why="the screen was not changed"))

    def _run_launcher(self) -> None:
        self._woken_at = None
        argv = [str(self._launcher_path), LAUNCH_URI.format(package=self.package)]
        result = self._runner(argv, self._command_timeout_s)
        if result.returncode != 0:
            detail = " ".join(result.stderr.decode("utf-8", errors="replace").split())[:300]
            message = (
                f"{self.package} could not be launched: the Google Play Games launcher "
                f"exited with code {result.returncode}"
            )
            raise GameError(f"{message}: {detail}" if detail else message)

    def _wait_usable(self, deadline: float) -> int:
        """The window it is in the end: Google Play Games may have made a new one."""
        while True:
            hwnd = self._window.find()
            if hwnd is not None and self._window.restore(hwnd):
                self._restore_again(hwnd)
                return hwnd
            if self._clock() >= deadline:
                raise self._too_late(hwnd)
            self._sleep(self._poll_interval_s)

    def _too_late(self, hwnd: int | None) -> GameLaunchTimeout:
        state = "is not usable" if hwnd is not None else "did not appear"
        return GameLaunchTimeout(
            f"the game window (class {CLASS_PREFIX}*, title starting with "
            f"{self._window.title_prefix!r}) {state} within {self._cfg.launch_timeout_s:g} s"
        )

    def _restore_again(self, hwnd: int) -> None:
        """Restore the window once more if it went (back) to minimized after a moment."""
        self._sleep(self._poll_interval_s)
        if self._window.api.is_minimized(hwnd) and not self._window.restore(hwnd):
            if self._window.api.is_minimized(hwnd):
                raise WindowMinimized(
                    "the game window came up minimized and cannot be restored without activating it"
                )

    def force_stop(self) -> None:
        """Close the game window and wait until it is gone."""
        hwnd = self._window.find()
        if hwnd is None:
            return
        self._window.close(hwnd)
        timeout_s = self._cfg.stop_timeout_s
        deadline = self._clock() + timeout_s
        while True:
            if self._window.find() is None:
                self._closed = True
                return
            if self._clock() >= deadline:
                raise GameError(
                    f"the game window is still open {timeout_s:g} s after it was asked to close"
                )
            self._sleep(STOP_POLL_S)

    def restart(self) -> None:
        log.info("restarting %s", self.package)
        if self._shape is None:
            self.force_stop()
            self.launch()
            return
        self._start_shaped(self._window.find())
        try:
            self.ensure_shape()  # or every later look would ask for one more restart
        except WrongResolutionError as exc:  # no size fits: may pass, the loop looks again
            log.warning(format_event("game_size_unclear", error=error_text(exc)))

    def ensure_shape(self) -> None:
        """Start the game anew while its picture has the wrong shape, if that is allowed.
        Raises ``ScreenFixError`` when it does not help."""
        if self._shape is None:
            return
        screens = self._shape[0]
        patience = self._clock() + SHAPE_WAIT_S
        while True:
            try:
                screens.good(self._window.prepare())
                return
            except WrongShapeError as exc:
                if not screens.may_help(self._window.find()):
                    if self._clock() < patience:
                        self._sleep(self._poll_interval_s)
                        continue
                    raise ScreenFixError(
                        "the game was not brought into the 16:10 shape: a new start did not "
                        f"change it ({exc.actual})"
                    ) from exc
            log.info("restarting %s for another shape", self.package)
            self._start_shaped(self._window.find())
            patience = self._clock() + SHAPE_WAIT_S


class WindowSession:
    """Session control for the window backend, with the interface of the emulator session.

    ``stop`` closes the game window and ``start`` brings it back, so a session restart is
    a full close, relaunch and re-check of the window geometry. It also works when no
    window exists at all, which a plain game restart of the supervisor cannot handle.
    """

    def __init__(
        self,
        window: GameWindow,
        game: WindowGame,
        *,
        screenshot_retries: int,
        retry_backoff_s: float,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._window = window
        self.game = game
        self._screenshot_retries = screenshot_retries
        self._retry_backoff_s = retry_backoff_s
        self._sleep = sleep

    def start(self) -> None:
        """Start the game when its window does not exist and wait for the window."""
        self.game.finish_start()
        self.game.launch()
        self.game.ensure_shape()

    def require_way_back(self) -> None:
        self.game.require_way_back()

    def stop(self) -> None:
        """Close the game window. Google Play Games itself keeps running. A run does that only
        to start the game again, so it stays open while that is not possible."""
        self.game.require_way_back()
        self.game.force_stop()

    def lock_state(self) -> LockState:
        """Whether the Windows session is locked; the supervisor pauses while it is."""
        return self._window.api.lock_state()

    def connect(self) -> WindowDevice:
        """Return a device for the existing game window. Never launches anything."""
        self.game.finish_start()
        self._window.prepare()
        return WindowDevice(
            self._window,
            screenshot_retries=self._screenshot_retries,
            retry_backoff_s=self._retry_backoff_s,
            sleep=self._sleep,
        )


def _leave(window: GameWindow, locks: Path) -> None:
    """At the end of a command: a window it has parked is minimized again, unless another
    cocbot still plays in it."""
    if not is_held(locks):
        window.leave()


def minimize_lost_window(config: Config) -> None:
    """After a run was ended by force: it had no chance to bring its window back."""
    window = GameWindow(Win32Api(), config.window, parking=Parking(Win32Place()))
    window.leave(lost=True)


def build_window_session(
    config: Config,
    runner: Runner = run_command,
    api: WindowApi | None = None,
    *,
    fix_screen: bool = False,
    must_be_right: bool = False,
    end_hung: bool = True,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> WindowSession:
    """``fix_screen``: the game has to be 16:10, and the size of the screen may be changed for a
    start of it. Without, a game drawn for a 16:9 screen is played as it is. So it is on a 16:9
    screen that has no 16:10 mode, unless ``must_be_right``: then the start says so."""
    screens = None
    if fix_screen:
        start_s = config.game.stop_timeout_s + config.game.launch_timeout_s
        start_s += config.timeouts.command_s
        size = Size(config.window.width, config.window.height)
        screens = ScreenFormat(
            Win32Screens(), size, user_folder(), config.root, start_s, sleep=sleep
        )
        if not must_be_right and screens.only_wide():
            log.warning(format_event("screen_has_no_16_10_mode", then="16:9 is played as it is"))
            screens = None
    if api is None:
        window = GameWindow(
            Win32Api(),
            config.window,
            sleep=sleep,
            parking=Parking(Win32Place()),
            shared=lambda: held_by_another(config.logging.dir),
            wide=screens is None,
        )
        atexit.register(_leave, window, config.logging.dir)
    else:
        window = GameWindow(api, config.window, sleep=sleep, wide=screens is None)
    waker = Waker(Win32Place(), sleep) if api is None or fix_screen else None
    shape = None if screens is None or waker is None else (screens, waker)
    hang = None
    if api is None:
        win32 = Win32Api()
        if end_hung:
            seconds = config.timeouts.command_s
            shown = lambda: win32.windows_of(CLASS_PREFIX)  # noqa: E731
            hang = EmulatorHang(runner, seconds, shown, sleep, service_log())
    game = WindowGame(
        window,
        config.game,
        config.window.launcher_path,
        runner,
        command_timeout_s=config.timeouts.command_s,
        poll_interval_s=config.timeouts.poll_interval_s,
        sleep=sleep,
        clock=clock,
        shape=shape,
        waker=waker,
        hang=hang,
    )
    return WindowSession(
        window,
        game,
        screenshot_retries=config.capture.screenshot_retries,
        retry_backoff_s=config.capture.retry_backoff_s,
        sleep=sleep,
    )
