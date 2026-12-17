"""Whether the game has dimmed the frame, told from absolute brightness alone.

A window or a reward popup over the game darkens everything behind it to about 0.6 of
its brightness. Templates cannot tell: normalised correlation ignores brightness. What
tells is the pure white digits of the resource counters in the upper right corner, which
the village, an enemy village and a battle all show: lit they reach 255, dimmed about
153. A frame without those digits gets no answer; the white clouds count as lit.
"""

import numpy as np

from cocbot.geometry import Frame, Region, Size

# The frames the numbers below were measured on.
FRAME_SIZE = Size(1200, 750)
# The digits of the gold and the elixir counter. The area ends above the dark elixir
# counter, which the close button of the army window covers.
COUNTER_AREA = Region(1030, 18, 120, 74)
# Lit digits: 255 in every frame seen. Dimmed digits: 150 to 170.
LIT_MIN = 245
DIMMED_MAX = 175
# Pixels at least as light as dimmed digits: 800 and more with the counters on screen,
# none in a scene without them (a loading screen, the chest scene).
DIGIT_FLOOR = 120
MIN_DIGIT_PIXELS = 400
DARK_MAX = 60
# Pixels of full brightness that lit digits have at the very least (seen: 100 and more).
MIN_LIT_PIXELS = 50


def is_dimmed(frame: Frame) -> bool | None:
    """True for a dimmed frame, False for a lit one, None when the frame does not say.

    None means: not a frame of ``FRAME_SIZE``, no resource counters in it, or a
    brightness in between (a frame caught while the game fades). Nothing is matched
    against a template, so the answer does not depend on which screen it is.
    """
    if frame.ndim != 3 or frame.shape[:2] != (FRAME_SIZE.height, FRAME_SIZE.width):
        return None
    darkest_channel = COUNTER_AREA.crop(frame).min(axis=2)
    light = int(np.count_nonzero(darkest_channel >= DIGIT_FLOOR))
    if light < MIN_DIGIT_PIXELS:
        return None
    peak = int(darkest_channel.max())
    if peak <= DIMMED_MAX:
        # Dimmed digits stand on dimmed counter bars: most of the area is nearly black
        # then (seen: 62 % and more at 40 and below). Grey without that is something else.
        dark = int(np.count_nonzero(darkest_channel <= DARK_MAX))
        return True if dark * 2 >= darkest_channel.size else None
    if peak >= LIT_MIN and int(np.count_nonzero(darkest_channel >= LIT_MIN)) >= MIN_LIT_PIXELS:
        return False
    return None
