"""Lifecycle of the game in its Google Play Games window: launch, usable, close, restart.

The game is started through the Google Play Games launcher with the launch link that the
game's own Start-menu shortcut uses. It is stopped by asking its window to close. The
Google Play Games service itself is never stopped.
"""

import atexit
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path

from cocbot.config import Config, GameConfig
from cocbot.errors import GameError, GameLaunchTimeout, WindowMinimized
from cocbot.lock import held_by_another, is_held
from cocbot.proc import Runner, run_command
from cocbot.session_lock import LockState
from cocbot.win32 import Win32Api, WindowApi
from cocbot.win32_place import Win32Place
from cocbot.window import CLASS_PREFIX, GameWindow, WindowDevice
from cocbot.window_place import Parking

log = logging.getLogger(__name__)

LAUNCH_URI = "googleplaygames://launch/?id={package}&lid=1&pid=1"
STOP_POLL_S = 0.5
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
        argv = [str(self._launcher_path), LAUNCH_URI.format(package=self.package)]
        result = self._runner(argv, self._command_timeout_s)
        if result.returncode != 0:
            detail = " ".join(result.stderr.decode("utf-8", errors="replace").split())[:300]
            message = (
                f"{self.package} could not be launched: the Google Play Games launcher "
                f"exited with code {result.returncode}"
            )
            raise GameError(f"{message}: {detail}" if detail else message)
        timeout_s = self._cfg.launch_timeout_s
        deadline = self._clock() + timeout_s
        while True:
            hwnd = self._window.find()
            if hwnd is not None and self._window.restore(hwnd):
                self._restore_again(hwnd)
                return
            if self._clock() >= deadline:
                state = "is not usable" if hwnd is not None else "did not appear"
                raise GameLaunchTimeout(
                    f"the game window (class {CLASS_PREFIX}*, title starting with "
                    f"{self._window.title_prefix!r}) {state} within {timeout_s:g} s"
                )
            self._sleep(self._poll_interval_s)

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
                return
            if self._clock() >= deadline:
                raise GameError(
                    f"the game window is still open {timeout_s:g} s after it was asked to close"
                )
            self._sleep(STOP_POLL_S)

    def restart(self) -> None:
        log.info("restarting %s", self.package)
        self.force_stop()
        self.launch()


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
        self.game.launch()

    def stop(self) -> None:
        """Close the game window. Google Play Games itself keeps running."""
        self.game.force_stop()

    def lock_state(self) -> LockState:
        """Whether the Windows session is locked; the supervisor pauses while it is."""
        return self._window.api.lock_state()

    def connect(self) -> WindowDevice:
        """Return a device for the existing game window. Never launches anything."""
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
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> WindowSession:
    if api is None:
        window = GameWindow(
            Win32Api(),
            config.window,
            sleep=sleep,
            parking=Parking(Win32Place()),
            shared=lambda: held_by_another(config.logging.dir),
        )
        atexit.register(_leave, window, config.logging.dir)
    else:
        window = GameWindow(api, config.window, sleep=sleep)
    game = WindowGame(
        window,
        config.game,
        config.window.launcher_path,
        runner,
        command_timeout_s=config.timeouts.command_s,
        poll_interval_s=config.timeouts.poll_interval_s,
        sleep=sleep,
        clock=clock,
    )
    return WindowSession(
        window,
        game,
        screenshot_retries=config.capture.screenshot_retries,
        retry_backoff_s=config.capture.retry_backoff_s,
        sleep=sleep,
    )
