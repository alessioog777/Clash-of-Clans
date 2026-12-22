"""Pause of the main loop while the game window is minimized (window backend).

A minimized game window still returns normal frames through ``PrintWindow``, but the
game ignores every posted input then. The window is restored without activating it
before every input and on every tick; only when that fails does the loop pause: nothing
is sent, captured or restarted, and no symptom ages, until the window is back.
"""

import logging

from cocbot.errors import BotError
from cocbot.events import format_event

log = logging.getLogger("cocbot.supervisor")


class MinimizedPause:
    """Tracks whether the loop is paused for a minimized window. Logs each change once."""

    def __init__(self) -> None:
        # When the window was found minimized beyond repair; None while it is not.
        self.since: float | None = None
        # The game's count of restored minimized windows when it was last looked at.
        self._restores = 0

    @property
    def active(self) -> bool:
        return self.since is not None

    def enter(self, now: float, exc: BotError) -> None:
        if self.since is None:
            self.since = now
            error = " ".join(str(exc).split())[:300]
            log.warning(format_event("window_minimized", error=error))

    def leave(self, now: float, restores: int) -> bool:
        """Note that the window is usable; return whether the observation starts afresh.

        It does after a pause and after any restore since the last look (``restores`` is
        the game's ``window_restores``): neither the time the window was minimized nor
        the frames taken meanwhile count towards a stuck or frozen screen.
        """
        restored = restores != self._restores
        self._restores = restores
        if self.since is not None:
            log.info(format_event("window_unminimized", minimized_s=float(now - self.since)))
            self.since = None
            return True
        return restored
