"""The header of an event card (``troop_event``) made as dark as that of a usual one.

It is nearly white (209 of 255), with a white line on top, so that the reader of counts takes
the whole header for one glyph. The digits are pure white with a black outline."""

from collections.abc import Callable

import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame

_WHITE = 225
_DARKER = 0.65
_TOP_ROWS = 4


# On a 16:9 screen the digits are blurred, by every window size in another way: with one of
# these they are read, and none of them ever read a wrong number.
_WIDE = ((210, 0.75), (210, 0.7), (210, 0.65), (212, 0.75))


def event_count(card: Frame, read: Callable[[Frame], int | None]) -> int | None:
    """The count of an event card, as ``read`` finds it in a usual card."""
    count = read(dark_header(card))
    if count is not None or not scaled.wide():
        return count
    found = {read(dark_header(card, white, darker)) for white, darker in _WIDE} - {None}
    return found.pop() if len(found) == 1 else None


def dark_header(card: Frame, white: int = _WHITE, darker: float = _DARKER) -> Frame:
    """``card`` with everything darkened that is not nearly as white as the digits."""
    result = card.copy()
    grey = card.min(axis=2) < white
    result[grey] = (card[grey] * darker).astype(np.uint8)
    result[:_TOP_ROWS] = (card[:_TOP_ROWS] * darker).astype(np.uint8)
    return result
