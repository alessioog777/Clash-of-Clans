"""The wall path's counters in ``cocbot run --upgrade`` (part of ``upgrade_run.Upgrader``).

A call whose selected wall showed no button of any configured resource (``no_button``)
and that ended back home goes on, but the next call waits ``NO_BUTTON_BACKOFF_S``
(doubled for each such call in a row); ``MAX_NO_BUTTON_CALLS`` in a row stop upgrading.
Walls found at the town hall's last level (``maxed``, dead for the run) back off the
same way after ``MAXED_IN_ROW`` in a row (doubled for each further ``MAXED_IN_ROW``, at
most ``MAX_BACKOFF_S``), without stopping: the menu goes on. After a verified menu
purchase the next wall call takes at most the free builders the menu read then.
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

    def _stop(self, why: str) -> None:
        raise NotImplementedError

    def backoff_s(self) -> float:
        """The wait after the last call while walls showed no button or were at the
        town hall's last level (0: none)."""
        if self.no_button_calls:
            return NO_BUTTON_BACKOFF_S * 2 ** (self.no_button_calls - 1)
        steps = self.maxed_in_row // MAXED_IN_ROW
        if not steps:
            return 0.0
        return min(NO_BUTTON_BACKOFF_S * 2 ** (steps - 1), MAX_BACKOFF_S)

    def backoff_reason(self) -> str:
        return "no_button_backoff" if self.no_button_calls else "maxed_backoff"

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
