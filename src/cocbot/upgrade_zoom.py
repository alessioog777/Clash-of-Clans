"""Z of ``cocbot upgrade``: zoom the village out as far as the mouse wheel takes it.

On the plain village: wheel -10, +1 (must move the view), -2 (must move it back to where
-10 left it), -2 (must not move it). A turn that did otherwise raises ``NotZoomed`` (the
call ends as aborted); a turn withheld (a popup, a dimmed frame) or a view that does not
come to rest raises ``Passing`` (the call ends as skipped), and so does a disconnect,
system dialog or popup over the game while the view comes to rest (``upgrade_tap.OVERLAYS``;
an unknown screen is looked at again for FADE_S first, ``through_fade``: a window sliding in
dims the village before it shows; any other screen ends the call as stuck). With --dry-run
the four turns are logged and not checked. Kept out of ``upgrade.py`` (its size limit).
"""

import logging
from collections.abc import Callable
from typing import NoReturn

import numpy as np

from cocbot.attack_layout import view_moved, view_signature
from cocbot.device import Device, sends_input
from cocbot.geometry import Frame, Size
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_layout import ZOOM_IN_NOTCHES, ZOOM_OUT_NOTCHES, ZOOM_TEST_NOTCHES
from cocbot.upgrade_tap import KEY_INTERVAL_S, NOTHING, OVERLAYS, TOO_SOON, UpgradeTapper

log = logging.getLogger("cocbot.upgrade")

# The view is at rest when three looks this far apart show the same; it must come to
# rest within ZOOM_SETTLE_S after a wheel turn. ``view_moved`` between village frames at
# rest (snow, walking troops; 559 pairs of captures/*stage4_run*, *fz*): median 1.3,
# at most 2.9, below its threshold of 5.0.
REST_S = 0.5
ZOOM_SETTLE_S = 10.0
ZOOM_SEQUENCE = (ZOOM_OUT_NOTCHES, ZOOM_IN_NOTCHES, ZOOM_TEST_NOTCHES, ZOOM_TEST_NOTCHES)
# A window sliding in over the game dims the village first (it reads unknown): after wheel
# turns only, an unknown screen is looked at again this long (no input) before it counts.
FADE_S = 2.0

# Saves the frame and ends the call as stuck (an unexpected screen).
Stuck = Callable[[Frame, str], NoReturn]


class NotZoomed(Exception):
    """A wheel turn did not do what it must: no more input in this call."""


class Passing(Exception):
    """The zoom-out was interrupted by a passing state (no input was refused for a
    reason that would last): no more input in this call, upgrading may go on."""


def through_fade(
    tapper: UpgradeTapper,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    frame: Frame,
) -> tuple[Frame, Screen]:
    """``frame`` and its screen; when that is unknown, the first look within FADE_S that
    is not (the village again, an overlay), else the last look. No input."""
    screen = tapper.screen(frame)
    deadline = clock() + FADE_S
    while screen is Screen.UNKNOWN and clock() < deadline:
        sleep(REST_S)
        frame = tapper.shot()
        screen = tapper.screen(frame)
    return frame, screen


class ZoomOut:
    """One zoom-out of one call; every input goes through the call's tapper."""

    def __init__(
        self,
        tapper: UpgradeTapper,
        device: Device,
        size: Size,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        stuck: Stuck,
    ) -> None:
        self._tapper = tapper
        self._device = device
        self._size = size
        self._sleep = sleep
        self._clock = clock
        self._stuck = stuck

    def run(self) -> str:
        """Z. "" once the village is proven zoomed out; why not when the village was not
        plain (no input). ``NotZoomed`` when a turn did not do what it must, ``Passing``
        when a turn was withheld or the view did not come to rest."""
        frame = self._tapper.shot()
        why = self._tapper.home(frame, selected=NOTHING, view=False)
        if why:
            return why
        if not sends_input(self._device):
            # Nothing moves on a dry run: the turns are logged, the village is taken as is.
            for notches in ZOOM_SEQUENCE:
                self._turn(notches)
            return ""
        self._turn(ZOOM_OUT_NOTCHES)
        out = self._rest()
        closer = self._rest_after(ZOOM_IN_NOTCHES)
        if view_moved(out, closer) is not True:
            raise NotZoomed("a turn of the mouse wheel (+1) did not move the view")
        back = self._rest_after(ZOOM_TEST_NOTCHES)
        if view_moved(closer, back) is not True or view_moved(out, back) is not False:
            raise NotZoomed("the wheel did not bring the view back to where -10 left it")
        last = self._rest_after(ZOOM_TEST_NOTCHES)
        if view_moved(back, last) is not False:
            raise NotZoomed("the village is not known to be zoomed out")
        log.info(format_event("upgrade_zoomed_out"))
        return ""

    def _turn(self, notches: int) -> None:
        outcome = self._tapper.zoom(notches)
        if outcome.why == TOO_SOON:
            # The same turn less than the limiter's interval ago: wait for it once.
            self._sleep(KEY_INTERVAL_S)
            outcome = self._tapper.zoom(notches)
        if not outcome.sent:
            # Nothing was sent: a popup or a dimmed frame between two turns is no failed
            # proof. The next call starts the whole zoom-out again.
            raise Passing(f"wheel {notches:+d} withheld: {outcome.why}")

    def _rest_after(self, notches: int) -> np.ndarray | None:
        self._turn(notches)
        return self._rest()

    def _rest(self) -> np.ndarray | None:
        """The signature of the view once three looks in a row show the same village."""
        deadline = self._clock() + ZOOM_SETTLE_S
        views: list[np.ndarray | None] = []
        while True:
            self._sleep(REST_S)
            frame, screen = through_fade(
                self._tapper, self._sleep, self._clock, self._tapper.shot()
            )
            if screen in OVERLAYS:
                # A disconnect, system dialog or popup comes and goes (the supervisor taps
                # it away): no reason to stop upgrading for the rest of the run (live
                # 22.12.: a disconnect after -10, +1, -2 stopped walls for hours).
                raise Passing(f"while zooming the screen is {screen.value}")
            if screen is not Screen.VILLAGE:
                self._stuck(frame, f"while zooming the screen is {screen.value}")
            views.append(view_signature(frame, self._size))
            if len(views) >= 3 and not any(
                view_moved(a, b) is not False
                for a, b in ((views[-3], views[-2]), (views[-2], views[-1]), (views[-3], views[-1]))
            ):
                return views[-1]
            if self._clock() >= deadline:
                raise Passing("the view did not come to rest after a wheel turn")
