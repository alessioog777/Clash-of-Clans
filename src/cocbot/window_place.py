"""A minimized game window goes on playing: it is parked beside the desktop.

The game ignores input while its window is minimized, but not while nobody can see it. So
a window the user has minimized comes back outside all screens: for the user it is still
gone, for the bot it is a normal window. A click on it in the taskbar makes it the active
window; then it goes back to where it was. When the bot ends it is minimized again, as the
user left it.
"""

import logging
from typing import Protocol

from cocbot.errors import BotError
from cocbot.events import error_text, format_event
from cocbot.geometry import Point, Region

log = logging.getLogger(__name__)

# Between the parked window and the leftmost screen.
GAP = 200


class PlaceApi(Protocol):
    def is_active(self, hwnd: int) -> bool: ...

    def rect(self, hwnd: int) -> Region: ...

    def desktop(self) -> Region: ...

    def work_area(self) -> Region: ...

    def normal_rect(self, hwnd: int) -> Region: ...

    def restore_at(self, hwnd: int, corner: Point) -> None: ...

    def minimize_at(self, hwnd: int, corner: Point) -> None: ...

    def move(self, hwnd: int, corner: Point, *, behind: bool = False) -> None: ...


def _overlap(a: Region, b: Region) -> bool:
    across = min(a.x + a.w, b.x + b.w) > max(a.x, b.x)
    return across and min(a.y + a.h, b.y + b.h) > max(a.y, b.y)


class Parking:
    def __init__(self, api: PlaceApi) -> None:
        self._api = api
        self._hwnd: int | None = None
        self._home: Point | None = None

    def park(self, hwnd: int) -> bool:
        """Bring the minimized window back beside the desktop. False: it did not work."""
        try:
            desktop, before = self._api.desktop(), self._api.normal_rect(hwnd)
            if _overlap(before, desktop):
                self._home = Point(before.x, before.y)
            corner = Point(desktop.x - before.w - GAP, max(before.y, desktop.y))
            self._api.restore_at(hwnd, corner)
            # Windows puts a restored window back onto the desktop (25.12.); a moved one stays.
            self._api.move(hwnd, corner, behind=True)
        except BotError as exc:
            log.warning(format_event("window_park_failed", error=error_text(exc)))
            return False
        self._hwnd = hwnd
        log.info(format_event("window_parked"))
        return True

    def again(self, hwnd: int) -> None:
        """A parked window that was minimized and opened may be on the desktop: back out."""
        desktop, now = self._api.desktop(), self._api.rect(hwnd)
        if hwnd == self._hwnd and _overlap(now, desktop):
            corner = Point(desktop.x - now.w - GAP, max(now.y, desktop.y))
            self._api.move(hwnd, corner, behind=True)

    def look(self, hwnd: int) -> None:
        """Before every use of the window: does the user want to see it again? Also finds
        a window that a bot which was killed has left out there."""
        try:
            hidden = self._hwnd == hwnd or not _overlap(self._api.rect(hwnd), self._api.desktop())
            if hidden and self._api.is_active(hwnd):
                self.bring_back(hwnd)
                log.info(format_event("window_shown"))
            elif hidden:
                self._hwnd = hwnd
        except BotError as exc:
            log.warning(format_event("window_place_failed", error=error_text(exc)))

    def _place(self, hwnd: int) -> Point:
        """Where the user had the window; the middle of the screen when that is not known."""
        if self._home is not None:
            return self._home
        area, rect = self._api.work_area(), self._api.normal_rect(hwnd)
        return Point(
            area.x + max((area.w - rect.w) // 2, 0), area.y + max((area.h - rect.h) // 2, 0)
        )

    def bring_back(self, hwnd: int) -> None:
        """Move a parked window to where the user had it."""
        if hwnd != self._hwnd and _overlap(self._api.rect(hwnd), self._api.desktop()):
            return
        if not _overlap(self._api.rect(hwnd), self._api.desktop()):  # else the user moved it
            self._api.move(hwnd, self._place(hwnd))
        self._hwnd = None

    def repair_minimized(self, hwnd: int) -> None:
        """A minimized window must not open beside the desktop."""
        if not _overlap(self._api.normal_rect(hwnd), self._api.desktop()):
            self._api.minimize_at(hwnd, self._place(hwnd))
        self._hwnd = None

    def leave(self, hwnd: int | None) -> None:
        """The bot ends: the window is minimized as before, and opens where it was."""
        if hwnd is None or hwnd != self._hwnd:
            return
        if self._api.is_active(hwnd):
            self.bring_back(hwnd)  # the user has just opened it
        else:
            self._api.minimize_at(hwnd, self._place(hwnd))
            self._hwnd = None
