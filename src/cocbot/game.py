"""Lifecycle of the game app over adb: installed, launch, foreground, force-stop, restart.

No activity name is used anywhere: the app is started with a MAIN/LAUNCHER intent that is
restricted to the package, so Android resolves the launcher activity itself.

"In the foreground" means that the focused task is the game's task. An activity of another
package on top of that task (account sign-in, a permission prompt, in-app billing) is part
of the game session and no reason to restart the game.
"""

import logging
import re
import time
from collections.abc import Callable
from typing import Protocol

from cocbot.adb import Adb
from cocbot.config import GameConfig
from cocbot.errors import AdbError, CommandFailed, GameError, GameLaunchTimeout, GameNotInstalled

log = logging.getLogger(__name__)

LAUNCH_ARGS = (
    "am",
    "start",
    "-a",
    "android.intent.action.MAIN",
    "-c",
    "android.intent.category.LAUNCHER",
)
STOP_POLL_S = 0.5
_PACKAGE_RE = re.compile(r"[A-Za-z0-9_.]+")
_FOCUSED_APP_RE = re.compile(r"mFocusedApp=ActivityRecord\{\S+ \S+ ([A-Za-z0-9_.]+)/")
_CURRENT_FOCUS_RE = re.compile(r"mCurrentFocus=Window\{\S+ \S+ ([A-Za-z0-9_.]+)/[^\s}]+\}")
_FOCUSED_TASK_RE = re.compile(r"mFocusedApp=ActivityRecord\{[^}\n]*? t(\d+)[ }]")
_FOCUS_KEYS = ("mCurrentFocus=", "mFocusedApp=")
# One activity of a task in 'dumpsys activity activities', e.g.
# "* Hist  #1: ActivityRecord{2b89332 u0 com.google.android.gms/.auth.SignIn t11}".
_HIST_RE = re.compile(r"Hist\s+#\d+: ActivityRecord\{\S+ \S+ ([A-Za-z0-9_.]+)/[^\s}]+ t(\d+)[ }]")
_UNRESOLVED = "unable to resolve Intent"


def parse_foreground_package(text: str) -> str | None:
    """Return the package that owns the focused app in ``dumpsys window`` output.

    ``None`` means that nothing with a component is focused (both entries are ``null`` or
    the focused window is a system dialog). Output without any focus entry is an error.
    """
    for pattern in (_FOCUSED_APP_RE, _CURRENT_FOCUS_RE):
        match = pattern.search(text)
        if match is not None:
            return match.group(1)
    if any(key in text for key in _FOCUS_KEYS):
        return None
    raise AdbError(f"unexpected 'dumpsys window' output: {' '.join(text.split())[:200]!r}")


def parse_focused_task(text: str) -> int | None:
    """Return the id of the task of the focused app in ``dumpsys window`` output, if any."""
    match = _FOCUSED_TASK_RE.search(text)
    return int(match.group(1)) if match is not None else None


def task_contains_package(text: str, task_id: int, package: str) -> bool:
    """Whether task ``task_id`` in ``dumpsys activity activities`` holds an activity of
    ``package``."""
    return any(
        int(match.group(2)) == task_id and match.group(1) == package
        for match in _HIST_RE.finditer(text)
    )


class GameApp(Protocol):
    """What the supervisor needs from the game app. Tests use a fake implementation."""

    package: str

    def is_installed(self) -> bool: ...

    def is_running(self) -> bool: ...

    def is_foreground(self) -> bool: ...

    def launch(self) -> None: ...

    def force_stop(self) -> None: ...

    def restart(self) -> None: ...


class AdbGame:
    """``GameApp`` implementation on top of adb for one package."""

    def __init__(
        self,
        adb: Adb,
        cfg: GameConfig,
        *,
        poll_interval_s: float,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if adb.serial is None:
            raise ValueError("AdbGame needs an adb client that is bound to a serial")
        if not isinstance(cfg.package, str) or not _PACKAGE_RE.fullmatch(cfg.package):
            raise ValueError(f"invalid package name: {cfg.package!r}")
        if poll_interval_s <= 0:
            raise ValueError("poll_interval_s must be positive")
        self._adb = adb
        self._cfg = cfg
        self._poll_interval_s = poll_interval_s
        self._sleep = sleep
        self._clock = clock
        self.package = cfg.package

    def is_installed(self) -> bool:
        # 'pm list packages <name>' is a substring filter, so only the exact line counts.
        output = self._adb.shell("pm", "list", "packages", self.package)
        return any(line.strip() == f"package:{self.package}" for line in output.splitlines())

    def is_running(self) -> bool:
        """Whether a process of the package exists (``pidof``)."""
        try:
            output = self._adb.shell("pidof", self.package)
        except CommandFailed as exc:
            # pidof prints nothing and exits with 1 when there is no such process.
            if exc.returncode == 1 and not exc.stderr.strip():
                return False
            raise
        return any(token.isdigit() for token in output.split())

    def foreground_package(self) -> str | None:
        return parse_foreground_package(self._adb.shell("dumpsys", "window"))

    def _focus(self) -> tuple[bool, str | None]:
        """Return ``(game task is focused, package of the focused activity)``."""
        window = self._adb.shell("dumpsys", "window")
        focused = parse_foreground_package(window)
        if focused == self.package:
            return True, focused
        task_id = parse_focused_task(window)
        if task_id is None:
            return False, focused
        # Another package is in front: it still counts when it sits on the game's task.
        activities = self._adb.shell("dumpsys", "activity", "activities")
        return task_contains_package(activities, task_id, self.package), focused

    def is_foreground(self) -> bool:
        """Whether the focused task is the game's, whatever activity is on top of it."""
        return self._focus()[0]

    def launch(self) -> None:
        """Bring the game to the foreground, starting it when needed. Idempotent."""
        stdout, stderr = self._adb.shell_streams(*LAUNCH_ARGS, self.package)
        # 'am start' exits with 0 even when nothing was started; "Warning:" lines are fine.
        for line in (*stderr.splitlines(), *stdout.splitlines()):
            line = line.strip()
            if not line.startswith("Error:"):
                continue
            if _UNRESOLVED in line:
                raise GameNotInstalled(
                    f"{self.package} is not installed in the instance; install the game by hand"
                )
            raise GameError(f"{self.package} could not be launched: {line[:300]}")
        timeout_s = self._cfg.launch_timeout_s
        deadline = self._clock() + timeout_s
        while True:
            in_front, foreground = self._focus()
            if in_front:
                return
            if self._clock() >= deadline:
                raise GameLaunchTimeout(
                    f"{self.package} did not reach the foreground within {timeout_s:g} s "
                    f"(foreground: {foreground or 'none'})"
                )
            self._sleep(self._poll_interval_s)

    def force_stop(self) -> None:
        """Kill the game and wait until its process is gone."""
        self._adb.shell("am", "force-stop", self.package)
        timeout_s = self._cfg.stop_timeout_s
        deadline = self._clock() + timeout_s
        while True:
            if not self.is_running():
                return
            if self._clock() >= deadline:
                raise GameError(
                    f"{self.package} is still running {timeout_s:g} s after a force-stop"
                )
            self._sleep(STOP_POLL_S)

    def restart(self) -> None:
        log.info("restarting %s", self.package)
        self.force_stop()
        self.launch()
