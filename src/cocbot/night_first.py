"""Where the troops of the FIRST stage of a night battle go down.

The lower left of the red line is the usual side (``night_ground``). The hull of that line
is wrong where a part of the line was not seen, and a base may stand so far to the left that
nothing is free there (battles 970 and 977 of 27.12.2026: every point lay on a building, not
one troop went down). So every point is checked on the picture: something that stands there
makes it no point. When most of them are gone, the side was judged wrongly as a whole and the
lower right one is used; its points also serve once the game refuses those of the left.

Pure: no input.
"""

import math

import cv2
import numpy as np

from cocbot import scaled
from cocbot.geometry import Frame, Point, Region
from cocbot.night_ground import (
    FIXED,
    MIDDLE,
    SPREAD,
    Outline,
    built,
    drop_points,
    further_out,
    inset,
    upper_inset,
)
from cocbot.night_tap import allowed

# The words "Heroes Boosted" lie over the map and are no building. ("Army Boosted" lies where
# ``built`` does not look.) A 16:9 frame is black there, and the map beside it is seen.
BOOSTED = Region(338, 533, 182, 56)
# "Boost Army" left of it, there as long (seen 157..328 x 538..582). A tap in the gap between
# the two, at 337, 540 and 335, 535, opened its window and cost the battle (1.1.2027).
BOOST_ARMY = Region(150, 533, 188, 56)
# The row of stones along both lower edges of the floor is no building either: small parts
# whose middle is so close to the edge (battles 816, 887 and 918).
RIM_AREA, RIM_PX = 2500, 25
# So far from anything built. All 28 points that the game refused in 970 and 977 have 2 at
# most.
FREE_PX = 8
# On the other side there is a choice.
FAR_PX = 20
# The troops of the right side stay together: no point further from the first one.
TOGETHER_PX = 170
# Fewer places on the left than this are not trusted when there are more on the right.
FEW = 3
# The floor of the map is as wide on both sides of the middle of the picture.
WIDTH = 2 * MIDDLE.x
# The grid of ``elsewhere``: below the names of the players, off the edge of the floor and off
# the red ground around every building: so many pixels, less where that leaves too few.
ROOM_TOP, ROOM_BOTTOM, ROOM_PX, ROOM_FREE = 150, 600, 24, (45, 34, 26)


def _rim(point: Point) -> bool:
    return min(inset(point), inset(_mirror(point))) < RIM_PX


def free(frame: Frame) -> np.ndarray:
    """For every pixel: how far it is from the nearest one built on."""
    dense = built(frame)
    if not scaled.wide():
        BOOSTED.crop(dense)[:] = False
    count, labels, stats, centres = cv2.connectedComponentsWithStats(dense.astype(np.uint8))
    rim = [
        i
        for i in range(1, count)
        if stats[i, cv2.CC_STAT_AREA] < RIM_AREA and _rim(Point(*map(round, centres[i])))
    ]
    dense[np.isin(labels, rim)] = False
    return cv2.distanceTransform((~dense).astype(np.uint8), cv2.DIST_L2, 5)


def _mirror(point: Point) -> Point:
    return Point(WIDTH - point.x, point.y)


def _mirrored(outline: Outline) -> Outline:
    corners = outline.hull.reshape(-1, 2)
    hull = cv2.convexHull(np.stack([WIDTH - corners[:, 0], corners[:, 1]], axis=1).astype(np.int32))
    return Outline(hull, outline.margin, outline.source)


def _distinct(outline: Outline) -> list[Point]:
    return list(dict.fromkeys(drop_points(outline, len(SPREAD))))


def _inside(point: Point, area: Region) -> bool:
    inside_x = area.x <= point.x < area.x + area.w
    return inside_x and area.y <= point.y < area.y + area.h


def _in_words(point: Point) -> bool:
    return not scaled.wide() and _inside(point, BOOSTED)


def on_button(point: Point) -> bool:
    """Under "Boost Army" or "Boost Heroes", which are there until the first troop is on the
    field and take the tap (refused in 16 of 20 battles that began there, 28.12.2026)."""
    return _in_words(point) or (not scaled.wide() and _inside(point, BOOST_ARMY))


def first_places(
    frame: Frame, outline: Outline | None, count: int
) -> tuple[list[Point], list[Point]]:
    """The places for ``count`` troops, the best first, and what else is left when the game
    refuses them. All places are on one side of the base."""
    away = free(frame)

    def clear(point: Point, px: int) -> bool:
        return bool(away[point.y, point.x] >= px)

    # At 16:9 two of them lie under the pills, where nothing is sent.
    may = [p for p in FIXED if allowed("ground", p)]
    if outline is None:
        return [p for p in may if clear(p, FREE_PX)] or may, []
    wanted = _distinct(outline)
    left = [p for p in wanted if clear(p, FREE_PX)]
    right = [
        p
        for p in map(_mirror, _distinct(_mirrored(outline)))
        # Not one of the fixed points, which are given when the side has no room at all.
        if outline.distance(p) >= outline.margin[1] and allowed("ground", p) and clear(p, FAR_PX)
    ]
    # Judged by the points that would be used (the later ones reach around the base), where
    # the picture tells anything: under the words nobody knows.
    known = [p for p in wanted[:count] if not _in_words(p)]
    trusted = bool(known) and 2 * sum(p in left for p in known) >= len(known)
    near = [p for p in right if math.dist((p.x, p.y), (right[0].x, right[0].y)) <= TOGETHER_PX]
    enough = len(left) >= min(FEW, len(near))
    # Hardly any room on the right either: then the usual side.
    narrow = len(near) < FEW and len(left) >= len(near)
    if left and ((trusted and enough) or narrow or not right):
        fixed = [p for p in may if outline.distance(p) >= outline.margin[1] and clear(p, FREE_PX)]
        return left, [*fixed, *right]
    far = [p for p in right if p not in near]
    return (near, [*far, *left]) if right else (wanted, [])


def elsewhere(frame: Frame) -> list[Point]:
    """Places on the largest free part of the floor, the nearest to the base first, for a base
    that leaves no other (battles 1401 and 1464 of 28.12.2026: one place, under the button).
    The outline does not count here: it reaches around every torch far out."""
    away = free(frame)
    best: list[Point] = []
    for px in ROOM_FREE:
        best = _largest(away, px)
        if len(best) >= FEW:
            break
    return sorted(best, key=lambda p: float(away[p.y, p.x]))


def _largest(away: np.ndarray, px: int) -> list[Point]:
    spots: dict[tuple[int, int], Point] = {}
    for row, y in enumerate(range(ROOM_TOP, ROOM_BOTTOM, ROOM_PX)):
        for column, x in enumerate(range(150, WIDTH - 149, ROOM_PX)):
            point = Point(x, y)
            sides = (point, _mirror(point))
            off = min(f(p) for p in sides for f in (inset, upper_inset)) >= px
            fits = off and away[y, x] >= px and not on_button(point)
            if fits and allowed("ground", point):
                spots[row, column] = point
    best: list[Point] = []
    while spots:
        queue, part = [next(iter(spots))], []
        while queue:
            at = queue.pop()
            if at not in spots:
                continue
            part.append(spots.pop(at))
            queue += [(at[0] + dy, at[1] + dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]
        best = max(best, part, key=len)
    return best


def next_out(point: Point) -> Point | None:
    """The next try after a refused point: further away from the base, on either side."""
    if point.x < MIDDLE.x:
        return further_out(point)
    out = further_out(_mirror(point))
    back = None if out is None else _mirror(out)
    return back if back is not None and allowed("ground", back) else None
