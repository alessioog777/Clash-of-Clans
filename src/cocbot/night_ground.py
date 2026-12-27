"""Where the troops of a night battle go down: at the lower left, outside the enemy base.

While the first stage waits, the game draws a red line around the ground on which nothing
may be placed. In the second stage that line is missing, so the base itself is looked for:
what stands out from the plain floor around the middle of the map. Either way the result
is a hull; every point lies a margin outside of it and inside the floor of the map. When
neither is found, fixed points near the lower left edge of the floor are used. The caller
checks the card after every tap and goes ``further_out`` when the game refused the point.
The second stage has its own rules for the edge and the retries: ``night_second``.

Pure: no input. Measured on the scouted and recorded battles of 23.12.2026.
"""

import math
from dataclasses import dataclass

import cv2
import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame, Point
from cocbot.night_tap import allowed
from cocbot.night_vision import require

# --- the red line --------------------------------------------------------------------------
# Red over green, compared with the surroundings: works on the green and on the blue floor.
RED_EXCESS = 0.18
RED_MIN = 70
SLOPE_DEG = (33.0, 41.0)
# 22 to 33 sides on every scouted frame, none on any frame of a running battle.
MIN_SIDES = 12
# --- the base without a line ---------------------------------------------------------------
EDGE_LOW, EDGE_HIGH = 70, 160
# Share of edge pixels around a place that is built on; the floor has next to none.
DENSITY_PX = 25
DENSITY = 0.1
PART_AREA, PART_PX = 3500, 40
MIDDLE = Point(600, 350)
MIDDLE_PX = 170
# Share of the frame a base may cover.
BASE_AREA = (0.02, 0.45)
# --- the points ----------------------------------------------------------------------------
# (wanted, the least where the floor ends early).
LINE_MARGIN = (35, 24)
BASE_MARGIN = (60, 45)
# The lower left edge of the floor, from its left corner on, on the narrowest map seen.
EDGE_FROM, EDGE_TO = Point(100, 375), Point(431, 625)
# For the first stage only: the second one refuses points up to 40 px (``night_second``).
EDGE_INSET = 9
# Away from the base, square to that edge as the map shows it.
OUT = (-0.603, 0.798)
ALONG = (0.798, 0.603)
# Places along the edge around the middle of the base, the first ones for the giant and the
# hero, then the witches to both sides.
SPREAD = (0, 25, -45, 65, -90, 105, -20, 45, -65, 85, -110, 130, -135, 160, -170, 200)
# How deep behind its outermost corner the lower left side of a base reaches.
SIDE_PX = 60
FIXED = (
    Point(295, 460),
    Point(315, 480),
    Point(255, 425),
    Point(345, 505),
    Point(215, 385),
    Point(385, 545),
    Point(275, 440),
    Point(365, 525),
)


@dataclass(frozen=True)
class Outline:
    """A convex hull around the ground on which nothing may be placed."""

    hull: np.ndarray
    # How far outside of it a troop goes down: wanted, and at least.
    margin: tuple[int, int]
    source: str

    def distance(self, point: Point) -> float:
        """Pixels outside the hull; negative inside."""
        return -float(cv2.pointPolygonTest(self.hull, (float(point.x), float(point.y)), True))


def _off_map(mask: np.ndarray) -> None:
    """Clear what lies over the map: names, clock, troop bar and buttons."""
    mask[:75] = 0
    mask[612:] = 0
    mask[530:, :340] = 0
    mask[545:, 1000:] = 0
    mask[400:, 1060:] = 0


def red_line(frame: Frame) -> Outline | None:
    """The red line of the first stage; None when it is not clearly there."""
    soft = cv2.GaussianBlur(require(frame), (3, 3), 0).astype(np.float32)
    ratio = soft[:, :, 2] / (soft[:, :, 1] + 1)
    excess = ratio - cv2.blur(ratio, (15, 15))
    mask = ((excess > RED_EXCESS) & (soft[:, :, 2] > RED_MIN)).astype(np.uint8) * 255
    _off_map(mask)
    lines = cv2.HoughLinesP(mask, 1, np.pi / 180, 40, minLineLength=50, maxLineGap=3)
    if lines is None:
        return None
    sides = [
        (x0, y0, x1, y1)
        for x0, y0, x1, y1 in lines.reshape(-1, 4)
        if SLOPE_DEG[0] <= math.degrees(math.atan2(abs(y1 - y0), abs(x1 - x0))) <= SLOPE_DEG[1]
    ]
    if len(sides) < MIN_SIDES:
        return None
    outline = Outline(cv2.convexHull(np.array(sides).reshape(-1, 2)), LINE_MARGIN, "line")
    return outline if outline.distance(MIDDLE) < 0 else None


def built(frame: Frame, density: float = DENSITY) -> np.ndarray:
    """Every pixel on or right beside something that stands on the floor. A lower ``density``
    also finds walls in the dark."""
    grey = cv2.GaussianBlur(cv2.cvtColor(require(frame), cv2.COLOR_BGR2GRAY), (3, 3), 0)
    edges = cv2.Canny(grey, EDGE_LOW, EDGE_HIGH)
    _off_map(edges)
    return cv2.blur((edges > 0).astype(np.float32), (DENSITY_PX, DENSITY_PX)) >= density


def structures(frame: Frame) -> Outline | None:
    """The base by itself, for the stage without a red line; None when it is not clear."""
    dense = built(frame).astype(np.uint8)
    count, labels, stats, centres = cv2.connectedComponentsWithStats(dense)
    near = [
        i
        for i in range(1, count)
        if abs(centres[i][0] - MIDDLE.x) <= 2 * MIDDLE_PX
        and abs(centres[i][1] - MIDDLE.y) <= MIDDLE_PX
    ]
    if not near:
        return None
    # The base is the largest part; what stands alone counts when it is close to that or
    # large itself (the trees and stones of the map are neither).
    base = max(near, key=lambda i: stats[i, cv2.CC_STAT_AREA])
    away = cv2.distanceTransform((labels != base).astype(np.uint8), cv2.DIST_L2, 3)
    parts = [
        i
        for i in near
        if stats[i, cv2.CC_STAT_AREA] >= PART_AREA or away[labels == i].min() <= PART_PX
    ]
    ys, xs = np.nonzero(np.isin(labels, parts))
    hull = cv2.convexHull(np.stack([xs, ys], axis=1).astype(np.int32))
    share = cv2.contourArea(hull) / (frame.shape[0] * frame.shape[1])
    outline = Outline(hull, BASE_MARGIN, "base")
    if not BASE_AREA[0] <= share <= BASE_AREA[1] or outline.distance(MIDDLE) > 60:
        return None
    return outline


def find_outline(frame: Frame) -> Outline | None:
    return red_line(frame) or structures(frame)


def inset(point: Point) -> float:
    """Pixels inside the lower left edge of the floor."""
    return (point.x - EDGE_FROM.x) * -OUT[0] + (point.y - EDGE_FROM.y) * -OUT[1]


def upper_inset(point: Point) -> float:
    """Pixels inside the upper left edge of the floor, which mirrors the lower one."""
    return (point.x - EDGE_FROM.x) * -OUT[0] + (point.y - EDGE_FROM.y) * OUT[1]


def on_floor(point: Point) -> bool:
    if scaled.wide() and upper_inset(point) < EDGE_INSET:
        # The larger map leaves less room at the lower left, so points move up to the forest.
        return False
    return inset(point) >= EDGE_INSET and allowed("ground", point)


def _step(point: Point, px: float) -> Point:
    return Point(round(point.x + OUT[0] * px), round(point.y + OUT[1] * px))


def further_out(point: Point, step: int = 40) -> Point | None:
    """The next try after a refused point; None when the edge of the floor is reached."""
    for px in (step, step // 2):
        out = _step(point, px)
        if on_floor(out):
            return out
    return None


def _beside(outline: Outline, t: float, margin: int) -> Point | None:
    """The first point outside the hull by ``margin`` at the place ``t`` along the edge."""
    out = outline.hull.reshape(-1, 2) @ np.array(OUT)
    for px in range(int(out.max()) - 2 * SIDE_PX, int(out.max()) + 2 * margin, 2):
        point = Point(round(t * ALONG[0] + px * OUT[0]), round(t * ALONG[1] + px * OUT[1]))
        if outline.distance(point) >= margin:
            return point if on_floor(point) else None
    return None


def drop_points(outline: Outline | None, count: int) -> list[Point]:
    """``count`` points at the lower left, the first ones in the middle of that side. With
    fewer places than that they repeat: squads may go down on one spot."""
    points: list[Point] = []
    if outline is not None:
        corners = outline.hull.reshape(-1, 2).astype(float)
        along, out = corners @ np.array(ALONG), corners @ np.array(OUT)
        side = along[out >= out.max() - SIDE_PX]
        middle = (side.min() + side.max()) / 2
        for offset in SPREAD:
            tries = (_beside(outline, middle + offset, margin) for margin in outline.margin)
            point = next((p for p in tries if p is not None), None)
            if point is not None and point not in points:
                points.append(point)
        if not points:
            points = [p for p in FIXED if outline.distance(p) >= outline.margin[1]]
    points = points or list(FIXED)
    return [points[i % len(points)] for i in range(count)]
