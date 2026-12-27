"""The brightness the game draws its picture with, found by itself.

For hours the game draws the whole picture about 12 % darker (24.12.), too dark for the
templates, and then normally again. The digits of the resource counters tell: their flat white is
255 in a normal picture and was 224 in the dark one. ``AutoGain`` brings a dark picture back to
normal, once the same dark white was seen for a while: a fade, clouds or a window over the
game never hold still like that, and a dimmed game (about 153) is far below ``DARKEST``.
"""

import logging
import time
from collections.abc import Callable

import cv2
import numpy as np

from cocbot.dimming import COUNTER_AREA, FRAME_SIZE
from cocbot.events import format_event
from cocbot.geometry import Frame

log = logging.getLogger("cocbot.supervisor")

# The white of the digits: below this it is a dimmed game, from NORMAL on nothing is wrong.
DARKEST = 208
NORMAL = 246
# So many pixels have exactly that white (417 in the dark picture; clouds, only a little below
# full white, have 700 and more).
PIXELS = (250, 700)
# Seen alike on so many frames in a row, over so many seconds.
LOOKS = 4
HOLD_S = 3.0


def digit_white(frame: Frame) -> int | None:
    """The flat white of the counter digits; None when the frame does not show them."""
    if frame.shape[:2] != (FRAME_SIZE.height, FRAME_SIZE.width):
        return None
    return strip_white(COUNTER_AREA.crop(frame))


def strip_white(strip: Frame) -> int | None:
    """``digit_white`` for a picture of ``COUNTER_AREA`` alone."""
    counts = np.bincount(strip.min(axis=2).ravel(), minlength=256)
    white = DARKEST + int(counts[DARKEST:].argmax())
    most = PIXELS[1] if white < NORMAL else COUNTER_AREA.w * COUNTER_AREA.h
    return white if PIXELS[0] <= counts[white] <= most else None


class AutoGain:
    """``apply`` every raw frame of one game window, in order."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.gain = 1.0
        self._white: int | None = None
        self._since = 0.0
        self._looks = 0

    def apply(self, frame: Frame, strip: Frame | None = None) -> Frame:
        """``strip``: the counters, when they do not stand at their place in ``frame``."""
        white = digit_white(frame) if strip is None else strip_white(strip)
        if white is not None:
            self._look(white)
        return frame if self.gain == 1.0 else cv2.convertScaleAbs(frame, alpha=self.gain)

    def _look(self, white: int) -> None:
        now = self._clock()
        if self._white is None or abs(white - self._white) > 1:
            self._white, self._since, self._looks = white, now, 0
        self._looks += 1
        if self._looks < LOOKS or now - self._since < HOLD_S:
            return
        gain = 1.0 if white >= NORMAL else round(255 / white, 3)
        if abs(gain - self.gain) > 0.01:
            log.info(format_event("brightness", white=white, gain=gain))
            self.gain = gain
