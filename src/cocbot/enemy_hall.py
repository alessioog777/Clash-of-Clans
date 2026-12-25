"""The side from which to attack: the one nearest to the enemy's town hall.

An army that starts on the far side often dies before it gets there (24.12.: 91 percent and
one star). The town hall is found by its picture, at any place and on any scenery. The
templates come from villages of town hall 17 and 19; the roof alone finds one behind heroes.
On ten villages the right ones scored 0.58 or more and everything else 0.45 or less.
"""

import logging
from functools import cache
from pathlib import Path

import cv2
import numpy as np

from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point
from cocbot.images import read_image
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

HALL_DIR = Path(__file__).parent / "assets" / "templates" / "enemy_hall"
MIN_SCORE = 0.52
SCALES = (0.94, 0.97, 1.0, 1.03, 1.06)
# The rows above the troop bar.
MAP_ROWS = 620
MIDDLE = Point(600, 355)
HALF_WIDTH, HALF_HEIGHT = 435, 326
# How far out from the middle a side lies, and how much nearer (of the way from the middle
# to the side) another one must be than the first of the plan to be taken instead.
OUT = {"sw": (-1, 1), "se": (1, 1), "nw": (-1, -1), "ne": (1, -1)}
MUCH_NEARER = 0.3


@cache
def _pictures() -> tuple[Frame, ...]:
    paths = sorted(HALL_DIR.glob("*.png"))
    pictures = [read_image(path) for path in paths]
    if not pictures or any(picture is None for picture in pictures):
        raise VisionError(f"cannot read the town hall pictures in {HALL_DIR}")
    return tuple(
        cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        for picture in pictures
        for scale in SCALES
    )


def find_hall(frame: Frame) -> tuple[Point, float] | None:
    """The middle of the town hall and its score; None when none is clear."""
    area = np.ascontiguousarray(frame[:MAP_ROWS])
    best: tuple[Point, float] | None = None
    for picture in _pictures():
        scores = cv2.matchTemplate(area, picture, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score >= MIN_SCORE and (best is None or score > best[1]):
            height, width = picture.shape[:2]
            best = Point(x + width // 2, y + height // 2), float(score)
    return best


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
