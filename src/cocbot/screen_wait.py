"""A restart of the game that has to wait, because the screen must not be changed now.

The user plays another game in full screen, or has just locked Windows. The game of the bot
stays as it is, no restart is counted, and the run tries again now and then. It ends with that
error only when the screen was not free for ``LIMIT_S``; time in which the run pauses does not
count.
"""

import logging
from collections.abc import Callable

from cocbot.config import Config
from cocbot.errors import BotError, ScreenBusyError, SessionLocked
from cocbot.events import error_text, format_event
from cocbot.session_lock import LockState

log = logging.getLogger("cocbot.supervisor")

RETRY_S = 180.0
LIMIT_S = 3 * 3600.0


class ScreenWait:
    def __init__(self) -> None:
        # How long it has waited, and since when more is added; None while nothing waits.
        self._waited = 0.0
        self._since: float | None = None
        # The last try.
        self._last = 0.0

    def holds(self, now: float) -> bool:
        """Whether it is too early for another try."""
        return self._since is not None and now - self._last < RETRY_S

    def enter(self, now: float, exc: BotError) -> bool:
        """Whether the restart that failed with ``exc`` has to wait. Raises ``exc`` when it has
        waited too long."""
        if isinstance(exc, SessionLocked):
            log.warning(format_event("restart_locked", error=error_text(exc)))
            return True  # the loop pauses until Windows is unlocked
        if not isinstance(exc, ScreenBusyError):
            return False
        if self._since is not None:
            self._waited += now - self._since
        self._since = self._last = now
        log.warning(
            format_event("restart_postponed", why="screen_busy", waited_s=self._waited, error=exc)
        )
        if self._waited >= LIMIT_S:
            raise exc
        return True

    def afresh(self, now: float) -> None:
        """The run has paused since the last try."""
        if self._since is not None:
            self._since = now

    def calm(self, now: float) -> None:
        """Nothing is wrong with the game. Right after a try that means little: the first look
        at a frozen game shows nothing."""
        if not self.holds(now):
            self.leave()

    def leave(self) -> None:
        """The game was restarted."""
        self._since, self._waited = None, 0.0


def require_way_back(session: object) -> None:
    """Raises while the game must not be closed for a restart. Only a game window can tell."""
    if check := getattr(session, "require_way_back", None):
        check()


def start_unlocked(
    start: Callable[[], object],
    lock_state: Callable[[], LockState] | None,
    sleep: Callable[[float], None],
    config: Config,
) -> None:
    """A lock that comes while a run starts the game only pauses the run, as later on."""
    poll_s = config.supervisor.lock_poll_s
    while True:
        try:
            start()
            return
        except SessionLocked as exc:
            if lock_state is None:
                raise
            log.warning(format_event("session_locked", detail=error_text(exc)))
            sleep(poll_s)
            while lock_state().locked:
                sleep(poll_s)
            log.info(format_event("session_unlocked"))
