"""The emulator of Google Play Games hangs: it runs, but no game window comes any more.

Seen live on 28.12.: its graphics process stopped in the middle of a battle and the window
was gone. A new start only said "already running". Ending the emulator helped; the start
after that brought the window back within a minute.

An emulator that boots, updates or waits for a sign-in shows no window either. So it is ended
only when the launcher itself said in its log that the game "is already running", and when
all of its processes are far older than any start.
"""

import logging
import os
from collections.abc import Callable
from pathlib import Path

from cocbot.errors import BotError, GameLaunchTimeout
from cocbot.events import error_text, format_event
from cocbot.proc import Runner

log = logging.getLogger(__name__)

EMULATOR = "crosvm"
SERVICE_LOG = Path("Google", "Play Games", "Logs", "Service.log")
ALREADY = b"is already running. Only bringing emulator window to foreground"
LOG_TAIL = 2_000_000
# Older than several starts that ran into their timeout one after the other.
HUNG_AGE_S = 600
QUERY_S = 30.0
# After taskkill: until the processes are gone, and until the launcher has noticed it.
GONE_LOOKS, GONE_LOOK_S, SETTLE_S = 10, 2.0, 5.0
AGES = (
    f"Get-Process -Name {EMULATOR} -ErrorAction SilentlyContinue | ForEach-Object "
    '{ "$($_.Id);$([int]((Get-Date) - $_.StartTime).TotalSeconds)" }'
)


def _system(*parts: str) -> str:
    root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    return str(Path(root, "System32", *parts))


def service_log() -> Path | None:
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / SERVICE_LOG if local else None


class EmulatorHang:
    """Ends an emulator that runs for long and does not show the game any more."""

    def __init__(
        self,
        runner: Runner,
        timeout_s: float,
        windows: Callable[[], list[int]],
        sleep: Callable[[float], None],
        log_path: Path | None,
    ) -> None:
        """``windows``: those the emulator shows, of whatever game."""
        self._runner = runner
        self._timeout_s = timeout_s
        self._windows = windows
        self._sleep = sleep
        self._log_path = log_path
        self._log_from = 0

    def before_start(self) -> None:
        """Only what the launcher writes from here on counts."""
        self._log_from = self._log_size()

    def _log_size(self) -> int:
        try:
            return self._log_path.stat().st_size if self._log_path is not None else 0
        except OSError:
            return 0

    def _launcher_says_it_runs(self) -> bool:
        size = self._log_size()
        start = self._log_from if self._log_from <= size else 0  # a new log was begun
        if self._log_path is None or not size:
            return False
        try:
            with self._log_path.open("rb") as file:
                file.seek(max(start, size - LOG_TAIL))
                return ALREADY in file.read(LOG_TAIL)
        except OSError:
            return False

    def ages(self) -> dict[int, int] | None:
        """Per process of the emulator how many seconds it runs; None: not readable."""
        shell = _system("WindowsPowerShell", "v1.0", "powershell.exe")
        argv = [shell, "-NoProfile", "-NonInteractive", "-Command", AGES]
        try:
            result = self._runner(argv, max(QUERY_S, self._timeout_s))
        except BotError as exc:
            log.warning(format_event("emulator_unread", error=error_text(exc)))
            return None
        rows = [row.split(";") for row in result.stdout.decode("ascii", "replace").split()]
        if any(len(row) != 2 or not all(part.isdigit() for part in row) for row in rows):
            return None
        return {int(pid): int(age) for pid, age in rows}

    def end(self) -> bool:
        """After a start without a window. Returns whether another start is worth it."""
        if self._windows() or not self._launcher_says_it_runs():
            return False
        ages = self.ages()
        if not ages or min(ages.values()) < HUNG_AGE_S:
            return False
        log.warning(format_event("emulator_hangs", processes=len(ages)))
        argv = [_system("taskkill.exe"), "/F"]
        for pid in sorted(ages):
            argv += ["/PID", str(pid)]
        try:
            self._runner(argv, self._timeout_s)
        except BotError as exc:
            log.warning(format_event("emulator_not_ended", error=error_text(exc)))
            return False
        for _ in range(GONE_LOOKS):
            left = self.ages()
            if left is not None and not ages.keys() & left.keys():
                self._sleep(SETTLE_S)
                return True
            self._sleep(GONE_LOOK_S)
        log.warning(format_event("emulator_not_ended", processes=len(ages)))
        return False


def past_a_hang(
    hang: EmulatorHang | None, start: Callable[[], None], again: Callable[[], None]
) -> None:
    """``start``; when no window comes from an emulator that hangs, end it and ``again``."""
    if hang is not None:
        hang.before_start()
    try:
        start()
    except GameLaunchTimeout:
        if hang is None or not hang.end():
            raise
        again()
