"""The header of an event card (``troop_event``) made as dark as that of a usual one.

It is nearly white (209 of 255), with a white line on top, so that the reader of counts takes
the whole header for one glyph. The digits are pure white with a black outline."""

import numpy as np

from cocbot.geometry import Frame

_WHITE = 225
_DARKER = 0.65
_TOP_ROWS = 4


# On a 16:9 screen the digits are blurred, by every window size in another way: with one of
# these they are read, and none of them ever read a wrong number.
_WIDE = ((215, 0.5), (215, 0.65), (215, 0.8), (225, 0.8))


def dark_headers(card: Frame) -> list[Frame]:
    """``dark_header`` for a 16:9 screen, in several strengths."""
    return [dark_header(card, white, darker) for white, darker in _WIDE]


def dark_header(card: Frame, white: int = _WHITE, darker: float = _DARKER) -> Frame:
    """``card`` with everything darkened that is not nearly as white as the digits."""
    result = card.copy()
    grey = card.min(axis=2) < white
    result[grey] = (card[grey] * darker).astype(np.uint8)
    result[:_TOP_ROWS] = (card[:_TOP_ROWS] * darker).astype(np.uint8)
    return result
