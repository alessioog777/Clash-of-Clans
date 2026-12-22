"""Back to the plain village after the builder menu: nothing selected, no blind tap.

``MenuHome.leave`` closes what the menu left open, each window by its own X through
``MenuTapper`` (a dialog, the menu, the town hall popup, a placement), and waits on any
other screen without input.

An entry tap of the menu moves the camera in and selects the building (s5x_17..19); after
the menu's X the village stays zoomed in with it selected, where the grass point of the
layout cannot be mapped (``view_fit`` needs the zoomed-out view). ``MenuHome.ensure``
therefore turns the wheel out (-10) with the building still selected, waits for the view
to come to rest and taps the grass point mapped onto the zoomed-out view, both through
``UpgradeTapper`` (its home checks, the grass on two looks, the budgets). Where the view
probes find no view (live 21.12.: the camera 93 pixels low, the event arrow over the
shore probe) it taps open grass found on the frame itself instead (``deselect_free``).
Either way the village must then show with nothing selected (the bar gone). When any step
is refused nothing else is sent and the reason is returned: the caller ends as not home,
unless a call that bought nothing then sees the plain village after all
(``home_after_all``, no input): a free abort, backed off, never a stop for the run.
"""

import logging
from collections.abc import Callable

import numpy as np

from cocbot.attack_layout import view_moved, view_signature
from cocbot.errors import UpgradeError
from cocbot.geometry import Size
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_layout import ZOOM_OUT_NOTCHES
from cocbot.upgrade_menu_tap import MenuTapper
from cocbot.upgrade_tap import ANY, KEY_INTERVAL_S, NOTHING, TOO_SOON, UpgradeTapper
from cocbot.upgrade_view import NO_VIEW

log = logging.getLogger("cocbot.upgrade")

# Looks at the view while it comes to rest after the wheel, and how long it may take.
REST_S = 0.5
ZOOM_SETTLE_S = 10.0
# Wait before the second try at the grass when it was not plain.
GRASS_RETRY_S = 1.5
SELECTED = ("a building is selected", "a wall is selected")


class MenuHome:
    def __init__(
        self,
        tapper: UpgradeTapper,
        size: Size,
        *,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        after_tap_s: float,
    ) -> None:
        self.tapper = tapper
        self._size = size
        self._sleep = sleep
        self._clock = clock
        self._after_tap_s = after_tap_s

    def leave(self, menu: MenuTapper, wait_s: float) -> str:
        """Close whatever the menu left open, each by its own X (``menu``'s budgets), then
        ``ensure``; why not when a screen stays for ``wait_s`` (unknown: no input)."""
        closers = {
            Screen.UPGRADE_DIALOG: ("dialog_x", menu.close_dialog),
            Screen.BUILDER_MENU: ("menu_x", menu.close_menu),
            Screen.TH_BLOCKED: ("th_x", menu.close_th_blocked),
            Screen.PLACEMENT: ("place_cancel", menu.cancel_placement),
        }
        deadline = self._clock() + wait_s
        while True:
            screen = menu.screen(menu.shot())
            if screen is Screen.VILLAGE:
                return self.ensure()
            kind, close = closers.get(screen, ("", None))
            if close is not None and menu.remaining(kind) > 0:
                try:
                    sent = close().sent
                except UpgradeError as exc:
                    return f"the {screen.value} stays open: {' '.join(str(exc).split())}"
                if sent:
                    self._sleep(self._after_tap_s)
                    continue
            if self._clock() >= deadline:
                return f"the screen stayed {screen.value}"
            self._sleep(REST_S)

    def plain(self) -> str:
        """ "" when the lit village shows with nothing selected; else why not."""
        return self.tapper.home(self.tapper.shot(), selected=NOTHING, view=False)

    def home_after_all(self, wait_s: float) -> bool:
        """Whether the plain village shows (nothing selected) on a look within ``wait_s``
        after ``leave`` failed; no input."""
        deadline = self._clock() + wait_s
        while True:
            self._sleep(REST_S)
            if not self.plain():
                return True
            if self._clock() >= deadline:
                return False

    def ensure(self) -> str:
        """ "" once the plain village shows with nothing selected; else why not (and what
        was refused)."""
        why = self.plain()
        if why not in SELECTED:
            return why
        outcome = self.tapper.zoom(ZOOM_OUT_NOTCHES, selected=ANY)
        if not outcome.sent:
            return f"{why}; the zoom-out was withheld: {outcome.why}"
        why = self._rest()
        if why:
            return why
        outcome = self.tapper.deselect(selected=ANY)
        if outcome.why == TOO_SOON or "not plain grass" in outcome.why:
            self._sleep(KEY_INTERVAL_S if outcome.why == TOO_SOON else GRASS_RETRY_S)
            outcome = self.tapper.deselect(selected=ANY)
        if not outcome.sent and outcome.why.endswith(NO_VIEW):
            log.info(format_event("menu_deselect_free", why=outcome.why))
            outcome = self.tapper.deselect_free(selected=ANY)
        if not outcome.sent:
            log.warning(format_event("menu_deselect_skipped", why=outcome.why))
            return f"the selection stayed: the deselect was withheld: {outcome.why}"
        self._sleep(self._after_tap_s)
        why = self.plain()
        return f"after the deselect: {why}" if why else ""

    def _rest(self) -> str:
        """ "" once three looks in a row show the same village; else why not."""
        deadline = self._clock() + ZOOM_SETTLE_S
        views: list[np.ndarray | None] = []
        while True:
            self._sleep(REST_S)
            frame = self.tapper.shot()
            screen = self.tapper.screen(frame)
            if screen is not Screen.VILLAGE:
                return f"while zooming out the screen is {screen.value}"
            views.append(view_signature(frame, self._size))
            if len(views) >= 3 and not any(
                view_moved(a, b) is not False
                for a, b in ((views[-3], views[-2]), (views[-2], views[-1]), (views[-3], views[-1]))
            ):
                return ""
            if self._clock() >= deadline:
                return "the view did not come to rest after the zoom-out"
