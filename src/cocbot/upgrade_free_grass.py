"""Plain grass found on the frame itself, for a deselect where the view is not found.

After the builder menu's X and the zoom-out the camera may stand where the view probes
are not found (live 21.12. 21:48: 93 pixels below the reference view, the event arrow
over the shore probe), so the layout's deselect point cannot be mapped and the selected
wall stayed. ``free_grass`` looks for a spot that is plain grass on the frame as it is:

* the 40x40 patch around it passes ``upgrade_view.is_grass`` (green hue, little
  variation: no building, obstacle, decoration, bubble or snow in it);
* the 80x80 patch around it is at least ``MIN_AROUND_SHARE`` grass (the spot lies in open
  grass, not in a gap between two buildings);
* every corner and the centre of the 40x40 patch pass ``map_point_problem``: inside the
  collect safe region, outside its exclusions (counters, event arrow, builder boxes), the
  bar row and banner band of a selection and every forbidden rectangle (Build/shop,
  builder counters, Free!, gems, Battle, chat, event arrow).

Of the spots on a grid of ``STEP`` pixels the one with the most grass around it is
taken (then the plainest, then the topmost, leftmost). On the live frame of 21.12. it is
(990, 485), the open grass right of the village.
"""

from collections.abc import Sequence

import cv2
import numpy as np

from cocbot.geometry import Frame, Point, Region
from cocbot.upgrade_layout import FRAME, check_point, map_point_problem
from cocbot.upgrade_view import (
    GRASS_HALF,
    GRASS_HUE,
    GRASS_MAX_STD,
    GRASS_MIN_SATURATION,
    GRASS_MIN_SHARE,
    GRASS_MIN_VALUE,
    is_grass,
)

STEP = 10
AROUND_HALF = 40
MIN_AROUND_SHARE = 0.9


def _green(frame: Frame) -> np.ndarray:
    hsv = cv2.cvtColor(np.ascontiguousarray(frame), cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    green = (
        (hue >= GRASS_HUE[0])
        & (hue <= GRASS_HUE[1])
        & (sat >= GRASS_MIN_SATURATION)
        & (val >= GRASS_MIN_VALUE)
    )
    return green.astype(np.float32)


def _share(green: np.ndarray, half: int) -> np.ndarray:
    side = 2 * half
    return cv2.boxFilter(green, -1, (side, side), normalize=True, borderType=cv2.BORDER_CONSTANT)


def _allowed(point: Point, safe_region: Region, exclusions: Sequence[Region]) -> bool:
    """The patch around ``point`` lies wholly where a map tap may land."""
    for dx in (-GRASS_HALF, 0, GRASS_HALF):
        for dy in (-GRASS_HALF, 0, GRASS_HALF):
            corner = Point(point.x + dx, point.y + dy)
            if map_point_problem(corner, safe_region, exclusions):
                return False
    return True


def free_at(frame: Frame, point: Point) -> bool:
    """Whether ``point`` is still plain grass in open grass on ``frame``."""
    if frame.shape[:2] != (FRAME.height, FRAME.width) or not is_grass(frame, point).ok:
        return False
    around = _share(_green(frame), AROUND_HALF)
    return float(around[point.y, point.x]) >= MIN_AROUND_SHARE


def free_grass(frame: Frame, safe_region: Region, exclusions: Sequence[Region]) -> Point | None:
    """The tap point of the plainest open grass on ``frame`` (see the module), or None."""
    if frame.shape[:2] != (FRAME.height, FRAME.width):
        return None
    green = _green(frame)
    near, around = _share(green, GRASS_HALF), _share(green, AROUND_HALF)
    found: list[tuple[float, float, int, int]] = []
    top, left = safe_region.y + GRASS_HALF, safe_region.x + GRASS_HALF
    for y in range(top, safe_region.y + safe_region.h - GRASS_HALF + 1, STEP):
        for x in range(left, safe_region.x + safe_region.w - GRASS_HALF + 1, STEP):
            if near[y, x] < GRASS_MIN_SHARE or around[y, x] < MIN_AROUND_SHARE:
                continue
            point = Point(x, y)
            if not _allowed(point, safe_region, exclusions):
                continue
            patch = frame[y - GRASS_HALF : y + GRASS_HALF, x - GRASS_HALF : x + GRASS_HALF]
            spread = float(patch.reshape(-1, 3).std(axis=0).max())
            if spread > GRASS_MAX_STD or not is_grass(frame, point).ok:
                continue
            found.append((-round(float(around[y, x]), 2), spread, y, x))
    if not found:
        return None
    _, _, y, x = min(found)
    return check_point("free grass", Point(x, y))
