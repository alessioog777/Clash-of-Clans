"""Whether somebody still has the window open. Pure: only times and numbers.

Every window has a number; the newest counts and older ones are told to close. A page says it
is there with every look at the state (once a second, but only once a minute or not at all
while Windows lets a covered window sleep) and says goodbye when it is closed or loaded again.
So a goodbye counts only when no look follows, and silence counts only when the browser with
our own profile has ended, or after a long time when there is no browser to ask.
"""

import threading

# A page that is loaded again is back after about half a second, on a busy PC after some more.
# When the window was closed its browser ends soon, and then the shorter time is enough.
BYE_S, BYE_BUSY_S = 3.0, 12.0
# The browser of our profile is gone: as long for a last look that is still on its way.
BROWSER_GONE_S = 3.0
# Nothing known about the browser (the user's own one), which may let a page in the background
# sleep for long. A page that is closed says goodbye, so this is only for one that crashed.
SILENT_S = 1800.0
# An older window that is hidden looks only once a minute.
OLDER_S = 90.0
# Nobody asked for so long: the PC slept, and the pages with it.
SLEPT_S = 30.0


class Presence:
    """The web server's threads report, the loop of the panel asks."""

    def __init__(self, window: int = 0) -> None:
        self._lock = threading.Lock()
        self.window = window
        self._opened_at = 0.0
        self._seen_at: float | None = None
        self._bye_at: float | None = None
        # The last look of a window that waits for the newest one: its number and when.
        self._older: tuple[int, float] | None = None
        self._asked_at: float | None = None

    def opened(self, at: float) -> int:
        """A new window is about to open; returns its number."""
        with self._lock:
            self.window += 1
            self._opened_at, self._seen_at, self._bye_at = at, None, None
            return self.window

    def expected(self, at: float) -> None:
        """The window of before an update may come back."""
        with self._lock:
            self._opened_at = at

    def seen(self, window: int, at: float) -> bool:
        """False: this window is out of date and should close. Not before the new one is
        there: with its last window the browser would end and take the new one along."""
        with self._lock:
            if window < self.window:
                self._older = (window, at)
                return self._seen_at is None
            self._seen_at, self._bye_at = at, None
            return True

    def bye(self, window: int, at: float) -> None:
        with self._lock:
            if window >= self.window:
                self._bye_at = at
            elif self._older is not None and self._older[0] == window:
                self._older = None

    def keep_older(self, at: float) -> bool:
        """The newest window never came: the one before it counts again, if it is still open."""
        with self._lock:
            if self._seen_at is not None or self._older is None or at - self._older[1] > OLDER_S:
                return False
            self.window, self._seen_at = self._older
            self._older = self._bye_at = None
            return True

    @property
    def arrived(self) -> bool:
        return self._seen_at is not None

    def waiting(self, at: float) -> float:
        """How long the newest window has been opening without a look so far."""
        with self._lock:
            return 0.0 if self._seen_at is not None else at - self._opened_at

    def gone(self, at: float, browser: bool | None) -> bool:
        """``browser``: whether the one with our profile runs; None: not known."""
        with self._lock:
            slept = self._asked_at is not None and at - self._asked_at > SLEPT_S
            self._asked_at = at
            if self._seen_at is None:
                return False
            if slept:
                self._seen_at = at  # the page gets its time once more
            if self._bye_at is not None:
                return at - self._bye_at >= (BYE_BUSY_S if browser else BYE_S)
            silent = at - self._seen_at
            if browser is None:
                return silent >= SILENT_S
            return not browser and silent >= BROWSER_GONE_S
