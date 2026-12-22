"""The white price above the hammer of an "Upgrade" button of the village bar. Pure.

The game shrinks the price's font when it has more digits: "250 000" (s5x_10, live 12)
is read by the counters' digit reader at the scales 1.25..1.35, "1 000 000" (live wall
bar of 19.12., captures/en/wall) only at 1.55..1.6. Every scale of PRICE_SCALES is
tried; a price is read when at least one scale reads it and no scale reads another
number. The green tag left of the price is the sale tag; it is no part of the price.

The price is a cross-check only: the dialog's price is what pays (``dialog_verdict``).
A bar price over the cost cap gets no tap at all.
"""

import cv2
import numpy as np

from cocbot.geometry import Frame, Point, Region
from cocbot.upgrade_menu_wall import _number

# The price label relative to the button's tap point (the hammer's centre): the rows of
# the digits, from left of a 7 digit price to the resource icon.
PRICE_LABEL = Region(-50, -44, 88, 20)
PRICE_SCALES = (1.25, 1.3, 1.55, 1.6)
WHITE = 200


def bar_price(frame: Frame, centre: Point) -> int | None:
    """The price of the bar button whose tap point is ``centre``; None when not read."""
    region = Region(
        centre.x + PRICE_LABEL.x, centre.y + PRICE_LABEL.y, PRICE_LABEL.w, PRICE_LABEL.h
    )
    if (
        region.x < 0
        or region.y < 0
        or region.x + region.w > frame.shape[1]
        or region.y + region.h > frame.shape[0]
    ):
        return None
    lowest = region.crop(frame).min(axis=2)
    white = np.where(lowest >= WHITE, 255, 0).astype(np.uint8)
    # The digits' own soft white (with their edge), on black.
    soft = np.where(cv2.dilate(white, np.ones((3, 3), np.uint8)) > 0, lowest, 0)
    soft = soft.astype(np.uint8)
    image = np.dstack([soft, soft, soft])
    read = {_number(image, scale, banner=False) for scale in PRICE_SCALES} - {None}
    return read.pop() if len(read) == 1 else None
