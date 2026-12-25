"""The side from which to attack: the one nearest to the enemy's town hall.

An army that starts on the far side often dies before it gets there (24.12.: 91 percent and
one star). The town hall is found by its picture, at any place and on any scenery. The
templates come from villages of town hall 10 to 13 and 17 to 19; the last one also in the
colours it can have, and its roof alone finds one behind heroes. A hall behind the troop bar
shows only its top, so the top of every picture is looked for there with a stricter limit.

On 185 pictures of battles (25.12.) an uncovered hall scored 0.53 or more and everything else
0.49 or less; the tops 0.71 or more against 0.53.
"""

import logging
from functools import cache
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np

from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point
from cocbot.images import read_image
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

HALL_DIR = Path(__file__).parent / "assets" / "templates" / "enemy_hall"
MIN_SCORE = 0.52
MIN_TOP_SCORE = 0.62
SCALES = (0.94, 0.97, 1.0, 1.03, 1.06)
# The map without the bars: columns and rows above the troop bar.
LEFT, RIGHT, TOP, BOTTOM = 120, 1080, 40, 630
# The rows of a picture that make its top, and those of the map where a hall can be cut off.
TOP_ROWS = 34
CUT_ROWS = 80
# From the upper edge of a picture to the middle of the town hall.
MIDDLE_ROWS = 33
# The first search runs at half the size and one scale; its best places are looked at closely.
COARSE = 0.5
COARSE_SCALE = 0.98
PLACES = 2
NEAR = 8
MIDDLE = Point(600, 355)
HALF_WIDTH, HALF_HEIGHT = 435, 326
# How far out from the middle a side lies, and how much nearer (of the way from the middle
# to the side) another one must be than the first of the plan to be taken instead.
OUT = {"sw": (-1, 1), "se": (1, 1), "nw": (-1, -1), "ne": (1, -1)}
MUCH_NEARER = 0.3
# A town hall stands on the village's diamond; a little more for the uncertain middle.
VILLAGE = 1.05


class _Picture(NamedTuple):
    coarse: Frame
    sizes: tuple[Frame, ...]


def _scaled(picture: Frame, scale: float) -> Frame:
    return cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def _prepared(picture: Frame) -> _Picture:
    return _Picture(
        _scaled(picture, COARSE * COARSE_SCALE), tuple(_scaled(picture, s) for s in SCALES)
    )


@cache
def _pictures() -> tuple[tuple[_Picture, ...], tuple[_Picture, ...]]:
    """The whole pictures and the tops of them."""
    pictures = [read_image(path) for path in sorted(HALL_DIR.glob("*.png"))]
    if not pictures or any(picture is None for picture in pictures):
        raise VisionError(f"cannot read the town hall pictures in {HALL_DIR}")
    return (
        tuple(_prepared(picture) for picture in pictures),
        tuple(_prepared(picture[:TOP_ROWS]) for picture in pictures),
    )


def _off_village(shape: tuple[int, ...], width: int, top: int) -> np.ndarray:
    """Where in the coarse scores a town hall would stand outside the village."""
    rows, columns = np.ogrid[: shape[0], : shape[1]]
    x = LEFT + (columns + width / 2) / COARSE
    y = top + rows / COARSE + MIDDLE_ROWS
    out = abs(x - MIDDLE.x) / HALF_WIDTH + abs(y - MIDDLE.y) / HALF_HEIGHT
    return out > VILLAGE


def _look_closely(area: Frame, picture: _Picture, x: int, y: int) -> tuple[Point, float]:
    """The best place near x, y in full size: middle of the upper edge and score."""
    height, width = picture.sizes[-1].shape[:2]
    left, top = max(0, x - NEAR), max(0, y - NEAR)
    window = area[top : y + height + NEAR, left : x + width + NEAR]
    best = Point(x, y), 0.0
    for size in picture.sizes:
        if size.shape[0] > window.shape[0] or size.shape[1] > window.shape[1]:
            continue
        scores = cv2.matchTemplate(window, size, cv2.TM_CCOEFF_NORMED)
        _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
        if score > best[1]:
            best = Point(left + dx + size.shape[1] // 2, top + dy), float(score)
    return best


def _search(
    frame: Frame, top: int, pictures: tuple[_Picture, ...], limit: float
) -> tuple[Point, float] | None:
    area = np.ascontiguousarray(frame[top:BOTTOM, LEFT:RIGHT])
    small = _scaled(area, COARSE)
    best: tuple[Point, float] | None = None
    for picture in pictures:
        scores = cv2.matchTemplate(small, picture.coarse, cv2.TM_CCOEFF_NORMED)
        scores[_off_village(scores.shape, picture.coarse.shape[1], top)] = -1
        for _ in range(PLACES):
            _, _, _, (x, y) = cv2.minMaxLoc(scores)
            scores[max(0, y - NEAR) : y + NEAR + 1, max(0, x - NEAR) : x + NEAR + 1] = -1
            point, score = _look_closely(area, picture, int(x / COARSE), int(y / COARSE))
            if score >= limit and (best is None or score > best[1]):
                best = Point(LEFT + point.x, top + point.y + MIDDLE_ROWS), score
    return best


def find_hall(frame: Frame) -> tuple[Point, float] | None:
    """The middle of the town hall and its score; None when none is clear."""
    whole, tops = _pictures()
    found = _search(frame, TOP, whole, MIN_SCORE)
    cut = _search(frame, BOTTOM - CUT_ROWS, tops, MIN_TOP_SCORE)
    return max((hall for hall in (found, cut) if hall), key=lambda hall: hall[1], default=None)


def nearest_first(edges: list[str], hall: Point) -> list[str]:
    """``edges`` with the side nearest to ``hall`` first, if it is much nearer."""

    def out(edge: str) -> float:
        dx, dy = OUT[edge]
        return dx * (hall.x - MIDDLE.x) / HALF_WIDTH + dy * (hall.y - MIDDLE.y) / HALF_HEIGHT

    best = max(edges, key=out)
    if out(best) < out(edges[0]) + MUCH_NEARER:
        return edges
    return [best, *(edge for edge in edges if edge != best)]


def side_by_hall(edges: list[str], frame: Frame) -> list[str]:
    """The order in which the sides are tried; unchanged when no town hall is found."""
    if len(edges) < 2:
        return edges
    try:
        found = find_hall(frame)
    except (VisionError, cv2.error) as exc:
        log.warning(format_event("attack_side", status="error", error=" ".join(str(exc).split())))
        return edges
    if found is None:
        log.info(format_event("attack_side", edge=edges[0], hall="not_found"))
        return edges
    hall, score = found
    order = nearest_first(edges, hall)
    log.info(format_event("attack_side", edge=order[0], x=hall.x, y=hall.y, score=round(score, 2)))
    return order
