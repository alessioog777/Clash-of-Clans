"""The wall path's counters in ``cocbot run --upgrade`` (part of ``upgrade_run.Upgrader``).

A call whose selected wall showed no button of any configured resource (``no_button``)
and that ended back home goes on, but the next call waits ``NO_BUTTON_BACKOFF_S``
(doubled for each such call in a row); ``MAX_NO_BUTTON_CALLS`` in a row stop upgrading.
Walls found at the town hall's last level (``maxed``, dead for the run) back off the
same way after ``MAXED_IN_ROW`` in a row (doubled for each further ``MAXED_IN_ROW``, at
most ``MAX_BACKOFF_S``), without stopping: the menu goes on. After a verified menu
purchase the next wall call takes at most the free builders the menu read then.

``MAX_IDLE_ZOOMS`` skipped calls in a row that turned the wheel and tapped no wall (the
zoomed-out view not found, a popup between the turns) make the next call wait
``IDLE_ZOOM_BACKOFF_S``; the ``MAX_IDLE_BACKOFFS``-th such wait in a row, with no wall
tapped in between, stops upgrading. In run 54 (21.12.) one swipe of the menu that panned
the map instead of the list put the camera 78 pixels off and stopped walls for the whole
run after three calls.
"""

import logging

from cocbot.farm import HOUR_S
from cocbot.supervisor import format_event
from cocbot.upgrade import UpgradeResult

log = logging.getLogger("cocbot.upgrade")

# Calls in a row whose wall showed no button: the wait before the next one (doubled for
# each), and how many stop upgrading.
NO_BUTTON_BACKOFF_S = 600.0
MAX_NO_BUTTON_CALLS = 3
# Walls in a row found at the town hall's last level before the wall path backs off.
MAXED_IN_ROW = 4
MAX_BACKOFF_S = 4 * HOUR_S
# Skipped calls in a row that sent wheel turns and no wall tap before a wait, the wait,
# and how many such waits in a row stop upgrading.
MAX_IDLE_ZOOMS = 3
IDLE_ZOOM_BACKOFF_S = 1800.0
MAX_IDLE_BACKOFFS = 3


class WallBackoff:
    """The no-button and maxed-wall counters and the menu's free-builder hint."""

    def _init_backoff(self) -> None:
        # Calls in a row whose selected wall showed no button (and that went on).
        self.no_button_calls = 0
        # Walls in a row found at the town hall's last level.
        self.maxed_in_row = 0
        # The free builders a verified menu purchase left (None: no hint), taken by the
        # next wall call.
        self.free_builders: int | None = None
        # Skipped calls in a row that turned the wheel and tapped no wall, the waits they
        # caused since the last wall tap, and whether the next call waits for them.
        self.idle_zooms = 0
        self.idle_backoffs = 0
        self.idle_wait = False

    def _stop(self, why: str) -> None:
        raise NotImplementedError

    def backoff_s(self) -> float:
        """The wait after the last call while walls showed no button, were at the town
        hall's last level or calls only turned the wheel (0: none)."""
        if self.idle_wait:
            return IDLE_ZOOM_BACKOFF_S
        if self.no_button_calls:
            return NO_BUTTON_BACKOFF_S * 2 ** (self.no_button_calls - 1)
        steps = self.maxed_in_row // MAXED_IN_ROW
        if not steps:
            return 0.0
        return min(NO_BUTTON_BACKOFF_S * 2 ** (steps - 1), MAX_BACKOFF_S)

    def backoff_reason(self) -> str:
        if self.idle_wait:
            return "idle_zoom_backoff"
        return "no_button_backoff" if self.no_button_calls else "maxed_backoff"

    def _count_idle(self, result: UpgradeResult) -> bool:
        """Count a call that turned the wheel and tapped no wall; False once upgrading
        stopped. A wall tap resets every count."""
        self.idle_wait = False
        if "wall" in result.taps:
            self.idle_zooms = self.idle_backoffs = 0
            return True
        if "zoom" not in result.taps:
            return True
        self.idle_zooms += 1
        if self.idle_zooms < MAX_IDLE_ZOOMS:
            return True
        self.idle_backoffs += 1
        why = (
            f"{self.idle_zooms} calls in a row turned the wheel and tapped no wall"
            f" (last: {result.reason or '-'})"
        )
        if self.idle_backoffs >= MAX_IDLE_BACKOFFS:
            self._stop(f"{why}, {self.idle_backoffs} times in a row")
            return False
        self.idle_zooms, self.idle_wait = 0, True
        log.warning(
            format_event(
                "upgrade_idle_backoff",
                waits=self.idle_backoffs,
                wait_s=round(IDLE_ZOOM_BACKOFF_S),
                reason=result.reason or "-",
            )
            + f" - {why}"
        )
        return True

    def take_free_builders(self) -> int | None:
        """The menu's free builders for the next wall call (once)."""
        hint, self.free_builders = self.free_builders, None
        return hint

    def _count_no_button(self, result: UpgradeResult) -> bool:
        """Count a call whose wall showed no button; False once upgrading stopped."""
        if "upgrade_button" in result.taps or not result.no_button:
            self.no_button_calls = 0
            return True
        self.no_button_calls += 1
        if self.no_button_calls >= MAX_NO_BUTTON_CALLS:
            self._stop(f"{self.no_button_calls} calls in a row found no upgrade button")
            return False
        log.warning(
            format_event(
                "upgrade_no_button_backoff",
                calls=self.no_button_calls,
                wait_s=round(self.backoff_s()),
                reason=result.reason or "-",
            )
        )
        return True

    def _count_maxed(self, result: UpgradeResult) -> None:
        """Count walls in a row at the town hall's last level; a wall that was not (a
        confirm, or a button tap in a call that found no maxed wall) resets."""
        if "confirm" in result.taps or (not result.maxed and "upgrade_button" in result.taps):
            self.maxed_in_row = 0
            return
        if not result.maxed:
            return
        self.maxed_in_row += result.maxed
        if self.maxed_in_row >= MAXED_IN_ROW:
            log.warning(
                format_event(
                    "upgrade_maxed_backoff",
                    walls=self.maxed_in_row,
                    wait_s=round(self.backoff_s()),
                    reason=result.reason or "-",
                )
            )
