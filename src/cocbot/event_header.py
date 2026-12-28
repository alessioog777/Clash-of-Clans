"""The header of an event card (``troop_event``) made as dark as that of a usual one.

It is nearly white (209 of 255), with a white line on top, so that the reader of counts takes
the whole header for one glyph. The digits are pure white with a black outline."""

import numpy as np

from cocbot.geometry import Frame

_WHITE = 225
_DARKER = 0.65
_TOP_ROWS = 4


def dark_header(card: Frame) -> Frame:
    """``card`` with everything darkened that is not nearly as white as the digits."""
    result = card.copy()
    grey = card.min(axis=2) < _WHITE
    result[grey] = (card[grey] * _DARKER).astype(np.uint8)
    result[:_TOP_ROWS] = (card[:_TOP_ROWS] * _DARKER).astype(np.uint8)
    return result
