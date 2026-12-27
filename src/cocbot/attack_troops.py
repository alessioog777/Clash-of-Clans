"""Where the own troops are during a battle, told from their health bars, and where a spell
for them goes.

The bar over a hurt own troop is yellow-green, that of every enemy is purple. A bar is
a pale and a green row of at most 40 pixels in a dark frame. A troop
in the air flies ``BAR_TO_GROUND`` pixels under its bar, seen on the ground. A troop that
was not hit yet shows no bar, so a few bars are enough to tell where the army is.

The wings of the Electro Dragons show without a bar, in the colours of ``_troops``. Buildings
take these colours too: the ability of the Minion Prince freezes a group of them ice-blue,
that of the Grand Warden lays gold over all in its circle. But a building keeps its shape in
a new colour, and a troop does not: only what looks different in shape counts (``_reshaped``).

The big star the game shows when one is won ("Awesome!") is white like a protected troop, and moves:
it and the word under it are left out (``_star``).

At 16:9 the map is drawn 1.11 times larger and scaled down again, the bars are not: three rows
of one become two and a part, and the dark frame is mixed with them or gone. They are looked
for by contrast there (``_soft_bars``).
"""

import logging

import cv2
import numpy as np
from numpy.typing import NDArray

from cocbot import scaled
from cocbot.geometry import Frame, Point
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

# In a scaled 16:9 picture the frame of a bar, or the map beside it, has at most this share of the
# brightness of the bar; its ends are looked for so many pixels beside it.
SOFT_DARK, SOFT_ENDS = 0.8, 3
# How far from the middle a troop with such a bar may be, in sizes of the village: the points
# where troops are put down lie up to 1.1 away.
BESIDE = 1.15
# From the bar to the ground under the troop (dragons and heroes; measured on two battles).
BAR_TO_GROUND = 58
# From the body of a dragon to the ground under it.
BODY_TO_GROUND = 34
# The village as a diamond: its middle and the half of its width and height.
Village = tuple[Point, int, int]
# The search runs on a picture this much smaller.
SCALE = 4
# Two looks at one place are alike in shape above this correlation, compared in squares of
# ALIKE_SIDE pixels on pictures half the size.
ALIKE = 0.3
ALIKE_SIDE = 11
# So much variance has a square without any drawing in it.
PLAIN = 20.0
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
# The star appears here, so wide with its dark edge. Then it flies to the lower right, for every
# pixel so many further down and so many smaller (measured on battles of 26.12.2026).
STAR, STAR_WIDE = Point(597, 372), 172
STAR_DOWN, STAR_SHRINK = 0.49, 0.363
# How far beside that way its middle may lie, and how far off its width may be.
STAR_OFF, STAR_OTHER = 18, 0.3
# Only what stays of a white patch without a rim this wide counts, and how much wider the star is.
STAR_CORE, STAR_RIM = 11, 19
# The part of the picture it flies through while it is large enough to matter.
STAR_AREA = (slice(280, 590), slice(500, 970))
# The star and its word around the middle, in widths of the star: to each side, up and down.
STAR_SIDE, STAR_UP, STAR_LOW = 0.7, 0.55, 0.8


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
    if scaled.wide():
        return _soft_bars(frame)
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


def _soft_bars(frame: Frame) -> list[Point]:
    """``own_bars`` for a scaled 16:9 picture."""
    # Only the map: the rows and columns around it are needed for the contrast.
    top, left = _TOP - 4, _LEFT - 4
    area = frame[top : _BOTTOM + 4, left : _RIGHT + 4]
    hue, sat, val = cv2.split(cv2.cvtColor(area, cv2.COLOR_BGR2HSV))
    step = cv2.absdiff(area[:, 1:], area[:, :-1]).max(axis=2) <= 16
    even = np.zeros(hue.shape, np.bool_)
    even[:, 1:-1] = step[:, 1:] & step[:, :-1]
    # The lower rows of every bar are green, also of one that turned pale. The upper one may
    # be mixed with the dark frame, whatever its colour, and so may the lowest: it stays a
    # stronger green than any grass.
    hues = (hue >= 23) & (hue <= 68)
    green = hues & (sat >= 72) & (val >= 185) & even
    lit = ((val >= 160) | hues & (sat >= 180) & (val >= 110)) & even
    light = val.astype(np.float32)
    # Bright green under bright green is a tree, no frame.
    frame_like = np.where(hues & (sat >= 160) & (val >= 150), np.float32(255), light)
    rows = len(light)
    bar = np.zeros(hue.shape, np.bool_)
    here, below = slice(2, rows - 3), slice(3, rows - 2)
    dark = SOFT_DARK * np.maximum(light[here], light[below])
    # The frame over the bar, or one mixed row and then the frame.
    over = np.minimum(frame_like[1 : rows - 4], frame_like[0 : rows - 5]) <= dark
    under = np.minimum(frame_like[4 : rows - 1], frame_like[5:rows]) <= dark
    pair = green[here] & lit[below] | lit[here] & green[below]
    bar[here] = pair & over & under
    bar[:4] = bar[-4:] = False
    bar[:, :4] = bar[:, -4:] = False
    mask = cv2.morphologyEx(bar.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((1, 5), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    found = []
    for x, y, w, h, size in stats[1:count]:
        if not 6 <= w <= 36 or h > 2 or size < 0.8 * w:
            continue
        # A bar ends at its frame; a lightning or the rim of a spell goes on.
        line = light[y + h // 2]
        most = SOFT_DARK * float(np.median(line[x : x + w]))
        ends = line[max(x - SOFT_ENDS, 0) : x], line[x + w : x + w + SOFT_ENDS]
        if all(end.size and end.min() <= most for end in ends):
            found.append(Point(int(left + x + w // 2), int(top + y + 1)))
    return found


def _reshaped(frame: Frame, before: Frame) -> NDArray[np.bool_]:
    """Where another shape is to be seen than before, whatever its colour and brightness."""
    size = (frame.shape[1] // 2, frame.shape[0] // 2)
    now, then = (
        cv2.resize(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), size, interpolation=cv2.INTER_AREA)
        for picture in (frame, before)
    )
    side = (ALIKE_SIDE, ALIKE_SIDE)

    def mean(picture: NDArray[np.uint8], other: NDArray[np.uint8]) -> NDArray[np.float32]:
        product = cv2.multiply(picture, other, dtype=cv2.CV_32F)
        return np.asarray(cv2.blur(product, side), np.float32)

    ones = np.ones_like(now)
    mean_now, mean_then = mean(now, ones), mean(then, ones)
    both = mean(now, then) - mean_now * mean_then
    spread_now = np.maximum(mean(now, now) - mean_now * mean_now, PLAIN)
    spread_then = np.maximum(mean(then, then) - mean_then * mean_then, PLAIN)
    other = (both < ALIKE * np.sqrt(spread_now * spread_then)).astype(np.uint8)
    full = (frame.shape[1], frame.shape[0])
    return cv2.resize(other, full, interpolation=cv2.INTER_NEAREST) > 0


def _star(frame: Frame) -> tuple[slice, slice] | None:
    """The rows and columns the star of the game and its word cover; None without one."""
    _, sat, val = cv2.split(cv2.cvtColor(frame[STAR_AREA], cv2.COLOR_BGR2HSV))
    white = ((sat <= 45) & (val >= 170)).astype(np.uint8)
    core = cv2.erode(white, np.ones((STAR_CORE, STAR_CORE), np.uint8))
    count, _, stats, middles = cv2.connectedComponentsWithStats(core)
    # The largest first: a spark on the way is not the star.
    for patch in sorted(range(1, count), key=lambda i: -stats[i, cv2.CC_STAT_AREA]):
        w, h = stats[patch, cv2.CC_STAT_WIDTH], stats[patch, cv2.CC_STAT_HEIGHT]
        x = middles[patch, 0] + STAR_AREA[1].start
        y = middles[patch, 1] + STAR_AREA[0].start
        wide = STAR_WIDE - (x - STAR.x) * STAR_SHRINK
        beside = y - STAR.y - (x - STAR.x) * STAR_DOWN
        if abs(beside) > STAR_OFF or abs(w + STAR_RIM - wide) > STAR_OTHER * wide or 2 * h < w:
            continue
        log.info(format_event("attack_spell_aim", status="star", x=round(x), y=round(y)))
        side = STAR_SIDE * wide
        rows = slice(round(y - STAR_UP * wide), round(y + STAR_LOW * wide))
        return rows, slice(round(x - side), round(x + side))
    return None


def _near(village: Village, x: int, y: int) -> bool:
    middle, half_x, half_y = village
    return abs(x - middle.x) / half_x + abs(y - middle.y) / half_y <= BESIDE


def _troops(frame: Frame, before: Frame, village: Village) -> NDArray[np.float32]:
    """How much of the own army shows at every pixel, moved down to the ground under it."""
    # Only the map: the rest would be thrown away at the end.
    area = (slice(_TOP, _BOTTOM), slice(_LEFT, _RIGHT))
    now, then = frame[area], before[area]
    hue, sat, val = cv2.split(cv2.cvtColor(now, cv2.COLOR_BGR2HSV))
    moved = cv2.absdiff(now, then).max(axis=2) >= 45
    # The wings of an Electro Dragon, and any troop glowing in a Rage spell.
    wings = (hue >= 100) & (hue <= 128) & (sat >= 25) & (sat <= 130) & (val >= 165)
    raging = (hue >= 136) & (hue <= 162) & (sat >= 90) & (val >= 215)
    # Any troop while the ability of the Grand Warden protects it: nearly white, some gold.
    golden = ((hue <= 34) | (hue >= 172)) & (sat <= 120) & (val >= 225)
    mask = ((wings | raging | golden) & moved & _reshaped(now, then)).astype(np.uint8)
    # Single pixels are sparks, not troops.
    seen = np.zeros(frame.shape[:2], np.uint8)
    seen[area] = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    star = _star(frame)
    for covered in (star, _star(before)):
        if covered is not None:
            seen[covered] = 0
    ground = np.zeros(seen.shape, np.float32)
    ground[BODY_TO_GROUND:] = seen[:-BODY_TO_GROUND]
    for bar in own_bars(frame):
        # A star that is gone by now covers no bar any more.
        if star is not None and star[0].start <= bar.y < star[0].stop:
            if star[1].start <= bar.x < star[1].stop:
                continue
        spot = (bar.x, min(bar.y + BAR_TO_GROUND, frame.shape[0] - 1))
        # Soft trees at the edge of the map can look like a bar.
        if scaled.wide() and not _near(village, *spot):
            continue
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
    army = cv2.resize(_troops(frame, before, village), small, interpolation=cv2.INTER_AREA)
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
