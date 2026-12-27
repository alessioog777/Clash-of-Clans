"""A short drag of the map when the game ignores every tap (``Drags``, part of ``AttackTapper``).

After turns of the mouse wheel, with which every battle starts, the game sometimes ignores posted
taps, and a short drag of the map ends that (``scout_tap``, which also holds the proofs that no
card is selected: with one the drag could put it down). Only in a battle that counts
(``cocbot run --ranked``): the farm rather loses a few units than tries something new.
"""

import logging

import cv2
import numpy as np

from cocbot.attack_layout import AttackLayout
from cocbot.attack_look import Looks
from cocbot.battle_layout import MAP_SCREENS
from cocbot.device import sends_input
from cocbot.geometry import Frame, MapPoint, Point
from cocbot.scout_tap import UNSTICK_DRAGS, UNSTICK_MS, unsafe_to_drag
from cocbot.supervisor import format_event
from cocbot.troop_bar import CardState

log = logging.getLogger("cocbot.attack")

# The forms of the cards during a battle, but for the selected one.
_NOT_SELECTED = (CardState.READY, CardState.EMPTY, CardState.DEPLOYED, CardState.SPENT)
# The part of a 1200x750 frame that is compared, without buttons and the troop bar.
_ROWS, _COLUMNS = slice(120, 540), slice(260, 940)
# A view that moved less than ``LEAST`` pixels is as good as before; more than ``MOST`` is no
# effect of a drag of 50 pixels, and with less agreement than ``SURE`` nothing is known.
LEAST, MOST = 8, 70
SURE = 0.2


def map_shift(before: Frame, after: Frame) -> Point | None:
    """How far the map moved between the two frames; None when not at all, or not clear."""
    views = [
        cv2.cvtColor(np.ascontiguousarray(frame[_ROWS, _COLUMNS]), cv2.COLOR_BGR2GRAY).astype(
            np.float32
        )
        for frame in (before, after)
    ]
    window = cv2.createHanningWindow(views[0].shape[::-1], cv2.CV_32F)
    (dx, dy), agreement = cv2.phaseCorrelate(views[0], views[1], window)
    shift = Point(round(dx), round(dy))
    size = max(abs(shift.x), abs(shift.y))
    return shift if agreement >= SURE and LEAST <= size <= MOST else None


class Drags(Looks):
    _layout: AttackLayout
    _counted: bool

    def unstick(self, back: Point | None = None) -> bool:
        """Drag the map a little; whether it was sent. ``back``: how far the map moved by the
        last one, to put it back where the points of the plan belong."""
        drag = UNSTICK_DRAGS.get(self._layout.size)
        if drag is None or not self._counted:
            return False
        why = unsafe_to_drag(
            self._device, self._classifier, self._read_bar, MAP_SCREENS, _NOT_SELECTED
        )
        if not why and not self._holds(self._device.screenshot(), MAP_SCREENS, True):
            why = "other_screen"
        if why:
            log.info(format_event("attack_unstick_withheld", why=why))
            return False
        start, end = drag
        if back is not None:
            start, end = end, Point(end.x - back.x, end.y - back.y)
        self.forget()
        self._device.swipe(MapPoint.of(start), end, UNSTICK_MS)
        event = "attack_unstick" if sends_input(self._device) else "attack_would_unstick"
        log.info(format_event(event, x=start.x, y=start.y, to_x=end.x, to_y=end.y))
        return True
