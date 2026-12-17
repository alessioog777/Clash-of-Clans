"""Closing a builder menu, a placement or a town-hall popup that the supervisor meets.

The builder-menu flow runs inside one village tick and leaves the village behind it.
Should a crash, a restart of the routine or a passing frame leave one of its screens
open, ``cocbot run`` meets it as a screen of its own. ``StrayCloser`` closes it the only
safe way: the menu by its red X, the placement by its red X (nothing is paid), the
"Verbesserung nicht möglich" popup by its X, never "Okay" and never the green check. Every
tap goes through ``MenuTapper`` (frames A and B, the forbidden areas, the budgets). Each
screen is closed at most once per run; a screen that stays is left to the watchdog.
"""

import logging
from collections.abc import Callable, Mapping

from cocbot.errors import UpgradeError
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.upgrade")

# The method of ``MenuTapper`` that closes each screen.
CLOSERS: Mapping[Screen, str] = {
    Screen.BUILDER_MENU: "close_menu",
    Screen.PLACEMENT: "cancel_placement",
    Screen.TH_BLOCKED: "close_th_blocked",
}
# Closing taps per screen and run.
CLOSE_BUDGET = 1


class StrayCloser:
    """The handlers of ``CLOSERS`` for one run (``build_registry(closers=...)``)."""

    def __init__(self, classifier: ScreenClassifier, clock: Callable[[], float]) -> None:
        self._classifier = classifier
        self._clock = clock
        self.closed: dict[Screen, int] = {}

    def handlers(self) -> dict[Screen, Handler]:
        return {screen: self.handle for screen in CLOSERS}

    def handle(self, ctx: TickContext) -> None:
        screen = ctx.classification.screen
        method = CLOSERS.get(screen)
        if method is None:
            return
        if self.closed.get(screen, 0) >= CLOSE_BUDGET:
            log.debug(format_event("menu_stray_left", screen=screen.value, why="budget"))
            return
        tapper = MenuTapper(ctx.device, self._classifier, self._clock)
        try:
            outcome = getattr(tapper, method)()
        except UpgradeError as exc:
            log.warning(format_event("menu_stray_left", screen=screen.value, why=str(exc)))
            return
        if outcome.sent:
            self.closed[screen] = self.closed.get(screen, 0) + 1
            log.info(format_event("menu_stray_closed", screen=screen.value))
        else:
            log.info(format_event("menu_stray_left", screen=screen.value, why=outcome.why))
