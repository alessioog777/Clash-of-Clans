"""The window "Upgrade to level N?" of a TROOP, opened by a row of the star laboratory.

It is wider than that of a building and does not say the name of the troop. What proves the
offer instead: the panel stays visible, darkened to one half, at the right edge, and the
tapped row has a white frame there. ``troop_dialog`` gives the offer the name of the row only
when that frame stands at the very height the row was tapped at and holds the row's price.

Pure: no input. Measured on the pictures of 24.12.2026 (live: tap at y 275, frame 245..304).
"""

from dataclasses import dataclass

import cv2
import numpy as np

from cocbot import scaled
from cocbot.counters import _candidates, _digits_of, _to_white, read_number
from cocbot.geometry import Frame, Point, Region
from cocbot.night_rows import NightDialog, NightRow, Paid, title_level
from cocbot.night_vision import digits, require, template, troop_window
from cocbot.vision import match_in_region

TITLE = Region(420, 28, 360, 50)
TITLE_SCORE = 0.9
LEVEL_SCALES = (0.6, 0.65)

BUTTON = Region(828, 604, 210, 95)
BUTTON_POINT = Point(932, 652)
# The plain green under the digits; the light that runs over the button turns it yellow.
PLATE = Region(840, 672, 186, 16)
PLATE_GREEN = 0.8
ICON_AREA = Region(976, 620, 56, 60)
DROP_PIXELS = (500, 1600)
PRICE_LEFT, PRICE_Y, PRICE_H = 832, 634, 34
PRICE_SCALES = (0.7, 0.75)

# The list beside the window, between its headline and its tabs.
LIST_Y = (55, 658)
# White at half the light, and how even it must be.
DIMMED = 128
FRAME_COLUMNS = slice(1085, 1180)
FRAME_LIGHT, FRAME_SPREAD, FRAME_SHARE = (112, 146), 12, 0.9
FRAME_HEIGHT = (48, 66)
# From the upper edge of the frame to the line of the price.
PRICE_LINE = (25, 51)
PRICE_COLUMNS = slice(1071, 1168)
# The window may cover the first digit of a price.
TAIL = 6
SAME_ROW_PX = 5


@dataclass(frozen=True)
class FramedRow:
    # The middle of the row.
    y: int
    # The digits of its price that can be seen, without gaps.
    price: str


@dataclass(frozen=True)
class TroopOffer:
    level: int
    price: int
    resource: Paid
    button: Point
    close: Point
    # None: no row, or more than one, is framed white, or its price was not read.
    framed: FramedRow | None


def _lines(frame: Frame) -> list[tuple[int, int]]:
    """(first, last) row of pixels of every dimmed white line across the list."""
    part = frame[LIST_Y[0] : LIST_Y[1], FRAME_COLUMNS].astype(np.int16)
    even = part.max(axis=2) - part.min(axis=2) <= FRAME_SPREAD
    light = (part.min(axis=2) >= FRAME_LIGHT[0]) & (part.max(axis=2) <= FRAME_LIGHT[1])
    hits = (even & light).mean(axis=1) >= FRAME_SHARE
    lines: list[tuple[int, int]] = []
    for y in (int(y) + LIST_Y[0] for y in np.nonzero(hits)[0]):
        if lines and y == lines[-1][1] + 1:
            lines[-1] = lines[-1][0], y
        else:
            lines.append((y, y))
    return lines


def framed_row(frame: Frame) -> FramedRow | None:
    """The one row of the darkened list with a white frame, and the price in it."""
    lines = _lines(require(frame))
    if len(lines) != 2:
        return None
    top, bottom = lines[0][0], lines[1][1]
    if not FRAME_HEIGHT[0] <= bottom - top <= FRAME_HEIGHT[1]:
        return None
    strip = np.ascontiguousarray(frame[top + PRICE_LINE[0] : top + PRICE_LINE[1], PRICE_COLUMNS])
    glyphs = _candidates(_to_white(strip, (DIMMED, DIMMED, DIMMED)))[-TAIL:]
    price = _digits_of(glyphs, digits(), 0.8, 0.05) if glyphs else None
    return FramedRow((top + bottom) // 2, price) if price else None


def _lit(frame: Frame) -> bool:
    """The button is green, not grey and not darkened."""
    pixels = PLATE.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    lit = (green >= 150) & (green >= red + 15) & (green >= blue + 70)
    return float(lit.mean()) >= PLATE_GREEN


def _drop_left(frame: Frame) -> int | None:
    """The left end of the elixir drop on the button; None when there is none. Troops cost
    nothing else, and the light that runs over the button is as yellow as a coin."""
    pixels = ICON_AREA.crop(frame).astype(np.int16)
    blue, green, red = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    drop = (blue >= 150) & (green <= 110) & (red >= 60)
    if not DROP_PIXELS[0] <= int(drop.sum()) <= DROP_PIXELS[1]:
        return None
    return ICON_AREA.x + int(np.nonzero(drop.sum(axis=0) >= 3)[0][0])


def _price(frame: Frame, icon_left: int) -> int | None:
    crop = np.ascontiguousarray(
        frame[PRICE_Y : PRICE_Y + PRICE_H, PRICE_LEFT : max(icon_left - 3, PRICE_LEFT + 20)]
    )
    seen = {
        read_number(
            cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA), digits()
        )
        for scale in PRICE_SCALES
    }
    return seen.pop() if len(seen) == 1 else None


def read_troop_offer(frame: Frame) -> tuple[TroopOffer | None, str]:
    """(what the window says, "") or (None, which part of it was not read for certain)."""
    close = troop_window(frame)
    title = template("troop_title")
    match = match_in_region(frame, title, TITLE)
    if close is None or match.score < TITLE_SCORE:
        return None, "the window is not shown"
    end = match.location.x + scaled.right(match.image, title.image)
    level = title_level(frame, end - 2, match.location.y - 3, LEVEL_SCALES)
    if level is None:
        return None, "the level was not read"
    if not _lit(frame):
        return None, "the button is not green"
    icon_left = _drop_left(frame)
    if icon_left is None:
        return None, "the icon of the price was not recognised"
    price = _price(frame, icon_left)
    if price is None:
        return None, "the price was not read"
    return TroopOffer(level, price, Paid.ELIXIR, BUTTON_POINT, close, framed_row(frame)), ""


def troop_dialog(frame: Frame, row: NightRow, tapped: Point) -> tuple[NightDialog | None, str]:
    """The offer as that of ``row``, which was tapped at ``tapped``; else why it is not."""
    offer, why = read_troop_offer(frame)
    if offer is None:
        return None, why
    framed = offer.framed
    if framed is None:
        return None, "no framed row beside the window"
    if row.name is None or abs(framed.y - tapped.y) > SAME_ROW_PX:
        return None, "another row is framed"
    if framed.price != str(row.price)[-TAIL:]:
        return None, "the framed row has another price"
    return (
        NightDialog(
            row.name, offer.level, offer.price, offer.resource, offer.button, offer.close, BUTTON
        ),
        "",
    )
