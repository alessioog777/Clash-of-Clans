"""Where the troops of the SECOND stage of a night battle go down.

The game draws no red line there, and it takes nothing close to the edge of the floor: on all
battles up to 24.12.2026 every accepted point lay 50 px or more inside the lower left edge and
every refused one 40 px or less. The rest is kept clear of whatever is built, also of a
building or a wall far away from the base; so a place in a dent of the base is used, too.
``second_places`` gives all of them, the best first: after a refusal the next one is tried,
not one further out. The lower right side is looked at in the same way, mirrored: it is
used when the game refuses all places of the left one, or first when the left one has
hardly any room (battles 1002 to 1004).

Pure: no input.
"""

import math
from collections.abc import Collection, Iterable, Sequence

import cv2
import numpy as np

from cocbot.geometry import Frame, Point
from cocbot.night_ground import (
    ALONG,
    BASE_MARGIN,
    EDGE_FROM,
    FIXED,
    MIDDLE,
    OUT,
    SIDE_PX,
    SPREAD,
    Outline,
    built,
    inset,
    structures,
)
from cocbot.night_tap import allowed

EDGE_INSET = 48
# Steps from the edge of the floor towards the base.
STEP_PX = 2
# The other places: a grid of this width over the lower left half of the floor.
GRID_PX = 40
# The front places do not lie closer together than this.
APART_PX = 12
# A place this close to a refused one is tried only when no other is left.
REFUSED_PX = 40
# At the upper sides a place is no further than this from the base: there the edge of the
# floor is not known.
AROUND_PX = 160
# With fewer places than this on the left the right side goes first when it has more.
FEW = 3
# The floor is about as wide on both sides of the middle of the picture; it differs from map
# to map, so some places at the right may lie beside it (battle 954).
WIDTH = 2 * MIDDLE.x


def on_second_floor(point: Point) -> bool:
    """Far enough inside both left edges of the floor (the upper one mirrors the lower one)."""
    upper = (point.x - EDGE_FROM.x) * -OUT[0] + (point.y - EDGE_FROM.y) * OUT[1]
    return inset(point) >= EDGE_INSET and upper >= EDGE_INSET and allowed("ground", point)


def clearance(frame: Frame) -> np.ndarray:
    """For every pixel: how far it is from the nearest built one."""
    free = (~built(frame)).astype(np.uint8)
    return cv2.distanceTransform(free, cv2.DIST_L2, 5)


def _at(along: float, out: float) -> Point:
    """The point at this place along the lower left edge and this far out."""
    return Point(round(along * ALONG[0] + out * OUT[0]), round(along * ALONG[1] + out * OUT[1]))


# The place (along, out) of the inner border: from here on a point is far enough inside.
BORDER = EDGE_FROM.x * OUT[0] + EDGE_FROM.y * OUT[1] - EDGE_INSET


def _in_front(away: np.ndarray, along: float, deepest: float, margin: int) -> Point | None:
    """From the edge of the floor towards the base: the last place before something built
    comes closer than ``margin``. None when that is so at the edge already."""
    best: Point | None = None
    for out in np.arange(BORDER - 1, deepest, -STEP_PX):
        point = _at(along, float(out))
        if not on_second_floor(point):
            if best is None:
                continue  # under the troop bar: the floor begins further up
            break
        if away[point.y, point.x] < margin:
            break
        best = point
    return best


def _grid(away: np.ndarray, start: Point, deepest: float) -> list[Point]:
    """Every clear place on the lower left half of the floor, the closest to ``start`` first."""
    rows, columns = away.shape
    points = [
        Point(x, y)
        for y in range(GRID_PX, rows, GRID_PX)
        for x in range(GRID_PX, columns, GRID_PX)
        if away[y, x] >= BASE_MARGIN[1]
        and x * OUT[0] + y * OUT[1] >= deepest
        and on_second_floor(Point(x, y))
    ]
    return sorted(points, key=lambda p: math.dist((p.x, p.y), (start.x, start.y)))


def _fixed(away: np.ndarray) -> list[Point]:
    """The fixed points of the first stage, moved to where the second one takes them."""
    points = []
    for point in FIXED:
        short = max(EDGE_INSET + 2 - inset(point), 0)
        moved = Point(round(point.x - OUT[0] * short), round(point.y - OUT[1] * short))
        if away[moved.y, moved.x] >= BASE_MARGIN[1] and on_second_floor(moved):
            points.append(moved)
    return points


def _apart(points: Iterable[Point], others: Sequence[Point], px: int) -> list[Point]:
    """Those ``points`` that keep ``px`` from ``others`` and from each other."""
    kept: list[Point] = []
    for point in points:
        if all(math.dist((point.x, point.y), (q.x, q.y)) >= px for q in (*others, *kept)):
            kept.append(point)
    return kept


def second_places(frame: Frame) -> tuple[list[Point], list[Point]]:
    """The places on one side of the base, the best first, and those on the other side for
    when the game refuses them all. Empty only when nothing is free on either."""
    away, base = clearance(frame), structures(frame)
    left = _side(away, base)
    mirrored = None
    if base is not None:
        corners = np.array([WIDTH, 0]) + base.hull.reshape(-1, 2) * np.array([-1, 1])
        mirrored = Outline(cv2.convexHull(corners.astype(np.int32)), base.margin, base.source)
    others = (Point(WIDTH - p.x, p.y) for p in _side(away[:, ::-1], mirrored))
    right = _apart((p for p in others if p.x > MIDDLE.x and allowed("ground", p)), left, APART_PX)
    places, spare = (right, left) if len(left) < min(FEW, len(right)) else (left, right)
    if base is not None and len(left) + len(right) < FEW:
        # Those few may be wrong, too.
        spare = spare + _around(away, base)
    return (places, spare) if places else (spare, [])


def _around(away: np.ndarray, base: Outline) -> list[Point]:
    """Every clear place close to the upper sides of the base, for one that fills the lower half
    of the floor (battle 1031): the closest one first, then those next to it."""
    points = [
        point
        for y in range(GRID_PX, MIDDLE.y, GRID_PX)
        for x in range(GRID_PX, away.shape[1], GRID_PX)
        if away[y, x] >= BASE_MARGIN[1]
        and allowed("ground", point := Point(x, y))
        and 0 < base.distance(point) <= AROUND_PX
    ]
    if not points:
        return []
    first = min(points, key=base.distance)
    return sorted(points, key=lambda p: math.dist((p.x, p.y), (first.x, first.y)))


def _side(away: np.ndarray, base: Outline | None) -> list[Point]:
    """The places at the lower left: in front of the middle of the base, then to both sides,
    then the rest of that half."""
    front: list[Point] = []
    if base is None:
        front = _fixed(away)
        middle, deepest = MIDDLE, float(MIDDLE.x * OUT[0] + MIDDLE.y * OUT[1])
    else:
        inside = cv2.fillConvexPoly(np.zeros(away.shape, np.uint8), base.hull, 1)
        ys, xs = np.nonzero((away == 0) & (inside > 0))
        middle = Point(round(float(xs.mean())), round(float(ys.mean())))
        # A long wall out at the edge may not push the places away from the base: the
        # deepest one lies level with its middle at most.
        reach = float((base.hull.reshape(-1, 2) @ np.array(OUT)).max()) - 2 * SIDE_PX
        deepest = max(reach, middle.x * OUT[0] + middle.y * OUT[1])
        along = middle.x * ALONG[0] + middle.y * ALONG[1]
        for offset in SPREAD:
            tries = (_in_front(away, along + offset, deepest, m) for m in BASE_MARGIN)
            point = next((p for p in tries if p is not None), None)
            if point is not None:
                front += _apart([point], front, APART_PX)
    start = front[0] if front else _at(middle.x * ALONG[0] + middle.y * ALONG[1], BORDER)
    return front + _apart(_grid(away, start, deepest), front, APART_PX)


def next_place(places: Iterable[Point], refused: Collection[Point]) -> Point | None:
    """The first place the game did not refuse yet, if possible away from those it did."""
    left = [p for p in places if p not in refused]
    far = [p for p in left if all(math.dist((p.x, p.y), (q.x, q.y)) >= REFUSED_PX for q in refused)]
    return next(iter(far or left), None)
