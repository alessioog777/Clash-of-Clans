"""Where the own troops are during a battle, told from their health bars, and where a spell
for them goes.

The bar over a hurt own troop is yellow-green, that of every enemy is purple. A bar is
a pale and a green row of at most 40 pixels in a dark frame. A troop
in the air flies ``BAR_TO_GROUND`` pixels under its bar, seen on the ground. A troop that
was not hit yet shows no bar, so a few bars are enough to tell where the army is.
"""

import cv2
import numpy as np
from numpy.typing import NDArray

from cocbot.geometry import Frame, Point

# From the bar to the ground under the troop (dragons and heroes; measured on two battles).
BAR_TO_GROUND = 58
# From the body of a dragon to the ground under it.
BODY_TO_GROUND = 34
# The village as a diamond: its middle and the half of its width and height.
Village = tuple[Point, int, int]
# The search runs on a picture this much smaller.
SCALE = 4
# Less of the army than this under a spell is no army.
MIN_SEEN = 250
# The half axes of a spell's area on the map, and how far apart two spells lie at least.
AREA_X, AREA_Y = 88, 66
APART = 1.25
# A spell lies this much further along the way of the army.
LEAD = 30
# Never on the bar of cards, the counters or the loot.
_TOP, _BOTTOM = 40, 560
_LEFT, _RIGHT = 90, 1110


def _shift(mask: NDArray[np.bool_], rows: int) -> NDArray[np.bool_]:
    """Row y of the result is row y + ``rows`` of ``mask``; False past the edge."""
    result = np.zeros_like(mask)
    if rows > 0:
        result[:-rows] = mask[rows:]
    else:
        result[-rows:] = mask[:rows]
    return result


def own_bars(frame: Frame) -> list[Point]:
    """The centres of the health bars of the own troops."""
    hue, sat, val = cv2.split(cv2.cvtColor(frame, cv2.COLOR_BGR2HSV))
    # Yellow-green to green, or nearly white while the troop is hit or under a spell.
    own = (hue >= 24) & (hue <= 64) & (val >= 185) | (sat <= 60) & (val >= 215)
    # Even along the row.
    step = np.abs(np.diff(frame.astype(np.int16), axis=1)).max(axis=2) <= 16
    even = np.zeros_like(own)
    even[:, 1:-1] = step[:, 1:] & step[:, :-1]
    own &= even
    dark = val <= 140
    # From top to bottom: dark frame, two or three rows of the bar, dark frame.
    bar = own & _shift(own, 1) & _shift(dark, -1) & (_shift(dark, 2) | _shift(dark, 3))
    bar[:_TOP] = False
    bar[_BOTTOM:] = False
    bar[:, :_LEFT] = False
    bar[:, _RIGHT:] = False
    mask = cv2.morphologyEx(bar.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, 5), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    return [
        Point(int(x + w // 2), int(y + 1))
        for x, y, w, h, area in stats[1:count]
        if 6 <= w <= 36 and h <= 2 and area >= 0.8 * w
    ]


def _troops(frame: Frame, before: Frame) -> NDArray[np.float32]:
    """How much of the own army shows at every pixel, moved down to the ground under it."""
    hue, sat, val = cv2.split(cv2.cvtColor(frame, cv2.COLOR_BGR2HSV))
    moved = cv2.absdiff(frame, before).max(axis=2) >= 45
    # The wings of an Electro Dragon, and any troop glowing in a Rage spell.
    wings = (hue >= 100) & (hue <= 128) & (sat >= 25) & (sat <= 130) & (val >= 165)
    raging = (hue >= 136) & (hue <= 162) & (sat >= 90) & (val >= 215)
    seen = ((wings | raging) & moved).astype(np.uint8)
    # Single pixels are sparks, not troops.
    seen = cv2.morphologyEx(seen, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    seen[:, :_LEFT] = 0
    seen[:, _RIGHT:] = 0
    seen[:_TOP] = 0
    seen[_BOTTOM:] = 0
    ground = np.zeros(seen.shape, np.float32)
    ground[BODY_TO_GROUND:] = seen[:-BODY_TO_GROUND]
    for bar in own_bars(frame):
        spot = (bar.x, min(bar.y + BAR_TO_GROUND, frame.shape[0] - 1))
        cv2.circle(ground, spot, 9, 1.5, -1)
    return ground


def spell_point(
    frame: Frame,
    before: Frame,
    village: Village,
    taken: list[Point],
    ahead: tuple[float, float] | None = None,
) -> tuple[Point, int] | None:
    """The place for one spell and how much of the army is under it: the place with the
    most of it, inside the village and away from the spells still working (``taken``).
    None when hardly any troop is to be seen."""
    small = (frame.shape[1] // SCALE, frame.shape[0] // SCALE)
    army = cv2.resize(_troops(frame, before), small, interpolation=cv2.INTER_AREA)
    area = (2 * (AREA_X // SCALE) + 1, 2 * (AREA_Y // SCALE) + 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, area).astype(np.float32)
    under = cv2.filter2D(army, -1, kernel, borderType=cv2.BORDER_CONSTANT) * SCALE * SCALE
    ys, xs = np.mgrid[0 : small[1], 0 : small[0]] * SCALE
    middle, half_x, half_y = village
    under[np.abs(xs - middle.x) / half_x + np.abs(ys - middle.y) / half_y > 1] = 0
    for spell in taken:
        off = ((xs - spell.x) / AREA_X) ** 2 + ((ys - spell.y) / AREA_Y) ** 2
        under[off < APART * APART] = 0
    y, x = np.unravel_index(int(np.argmax(under)), under.shape)
    amount = int(under[y, x])
    if amount < MIN_SEEN:
        return None
    spot = [float(x * SCALE), float(y * SCALE)]
    if ahead is not None:
        # The army flies on while the spell works.
        spot = [spot[0] + ahead[0] * LEAD, spot[1] + ahead[1] * LEAD]
    return Point(round(spot[0]), round(spot[1])), amount
