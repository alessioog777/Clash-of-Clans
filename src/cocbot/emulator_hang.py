"""The emulator of Google Play Games hangs: it runs, but no game window comes any more.

Seen live on 28.12.: its graphics process stopped in the middle of a battle and the window
was gone. A new start only said "already running". Ending the emulator helped; the start
after that brought the window back within a minute.
"""

import csv
import logging
import os
from collections.abc import Callable
from pathlib import Path

from cocbot.errors import BotError, GameLaunchTimeout
from cocbot.events import error_text, format_event
from cocbot.proc import Runner

log = logging.getLogger(__name__)

EMULATOR = "crosvm.exe"


def _tool(name: str) -> str:
    return str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / name)


class EmulatorHang:
    """Ends an emulator that was there before a start of the game and showed no window."""

    def __init__(self, runner: Runner, timeout_s: float, windows: Callable[[], list[int]]) -> None:
        """``windows``: those the emulator shows, of whatever game."""
        self._runner = runner
        self._timeout_s = timeout_s
        self._windows = windows

    def running(self) -> frozenset[int]:
        """The processes of the emulator; none when they cannot be read."""
        argv = [_tool("tasklist.exe"), "/FI", f"IMAGENAME eq {EMULATOR}", "/FO", "CSV", "/NH"]
        try:
            result = self._runner(argv, self._timeout_s)
        except BotError as exc:
            log.warning(format_event("emulator_unread", error=error_text(exc)))
            return frozenset()
        rows = csv.reader(result.stdout.decode("utf-8", errors="replace").splitlines())
        return frozenset(
            int(row[1])
            for row in rows
            if len(row) > 1 and row[0].lower() == EMULATOR and row[1].isdigit()
        )

    def end(self, before: frozenset[int]) -> bool:
        """After a start without a window. ``before``: what ran ahead of it. An emulator that
        has only just come up is slow, not hung, and one with a window is in use: both stay.
        Returns whether another start is worth it."""
        hung = before & self.running()
        if not hung or self._windows():
            return False
        log.warning(format_event("emulator_hangs", processes=len(hung)))
        argv = [_tool("taskkill.exe"), "/F"]
        for pid in sorted(hung):
            argv += ["/PID", str(pid)]
        try:
            self._runner(argv, self._timeout_s)
        except BotError as exc:
            log.warning(format_event("emulator_not_ended", error=error_text(exc)))
            return False
        left = hung & self.running()
        if left:
            log.warning(format_event("emulator_not_ended", processes=len(left)))
        return not left


def past_a_hang(
    hang: EmulatorHang | None, start: Callable[[], None], again: Callable[[], None]
) -> None:
    """``start``; when no window comes from an emulator that hangs, end it and ``again``."""
    before = hang.running() if hang is not None else frozenset()
    try:
        start()
    except GameLaunchTimeout:
        if hang is None or not hang.end(before):
            raise
        again()
