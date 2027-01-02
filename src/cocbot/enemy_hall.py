"""The side from which to attack: the one nearest to the enemy's town hall.

An army that starts on the far side often dies before it gets there (24.12.: 91 percent and
one star). The town hall is found by its picture, at any place and on any scenery. The
templates come from villages of town hall 10 to 13 and 17 to 19; the last one also in the
colours it can have, and its roof alone finds one behind heroes. ``th18_guarded`` is what a
guard on the roof leaves of number 18, ``dark_blue`` a hall whose level is not known.
A hall behind the troop bar shows only its top, so the top of every picture is looked for there
with a stricter limit. One in the upper corner has the clock of the battle in front of its
roof: when nothing else is found, the lower part of every picture is looked for below the clock.

On 185 pictures of battles (25.12.) an uncovered hall scored 0.53 or more and everything else
0.49 or less; the tops 0.71 or more against 0.53. Below the clock (30.12.) the halls found
scored 0.54 to 0.69, and the best place in 860 pictures with the hall elsewhere 0.52.

The side at the upper right is taken only when it is clearly nearer than the one at the upper
left (``NE_OVER_NW``): in 35 battles from there without that lead there were no three stars and
12 with none or one, in 32 battles from the left with as small a lead 7 and 5 (24. to 26.12.).

Whether a side that is only a little nearer is better than the first of the plan is not known
(2.1.2027: 38 battles of 158 against town hall 19, all from the lower left; from the right side
the numbers say yes, from the upper left nothing). So both are played: an
even x of the hall takes the nearer side. ``attack_side`` logs the lead and the x.
"""

import logging
import re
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
# Below the clock: the part of the map, and the rows of a picture the clock may cover. What is
# left of a picture must have some rows, or it fits anywhere.
CLOCK_LEFT, CLOCK_RIGHT, CLOCK_TOP, CLOCK_BOTTOM = 515, 690, 52, 150
CLOCK_ROWS = 30
MIN_CLOCK_SCORE = 0.53
MIN_REST_ROWS = 24
# The rest of number 11 looks like many things: the five best wrong places were all its.
NOT_BELOW_CLOCK = ("th11",)
# From the upper edge of a picture to the middle of the town hall.
MIDDLE_ROWS = 33
# The same for a picture that starts further down.
MIDDLE_OF = {"th18_guarded": 15}
# The first search runs at half the size and one scale; its best places are looked at closely.
COARSE = 0.5
COARSE_SCALE = 0.98
PLACES = 2
NEAR = 8
MIDDLE = Point(600, 355)
HALF_WIDTH, HALF_HEIGHT = 435, 326
# How far out from the middle a side lies, and how much nearer (of the way from the middle
# to the side) another one must be than the first of the plan to be taken instead: the upper
# right one without its lead over the upper left one, and every other. Between the two limits
# the x of the hall decides (``_by_turns``).
OUT = {"sw": (-1, 1), "se": (1, 1), "nw": (-1, -1), "ne": (1, -1)}
MUCH_NEARER, NEARER = 0.3, 0.05
# How much nearer the upper right side must be than the upper left one to be taken before it.
NE_OVER_NW = 0.3
# A town hall stands on the village's diamond; a little more for the uncertain middle.
VILLAGE = 1.05


class Hall(NamedTuple):
    at: Point
    score: float
    # The file name of the picture it was found by, as "th19_cyan".
    picture: str = ""

    @property
    def level(self) -> int | None:
        """The town hall level that picture shows."""
        number = re.match(r"th(\d+)", self.picture)
        return None if number is None else int(number[1])


class _Picture(NamedTuple):
    name: str
    coarse: Frame
    sizes: tuple[Frame, ...]


def _scaled(picture: Frame, scale: float) -> Frame:
    return cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def _prepared(name: str, picture: Frame) -> _Picture:
    coarse = _scaled(picture, COARSE * COARSE_SCALE)
    return _Picture(name, coarse, tuple(_scaled(picture, s) for s in SCALES))


@cache
def _pictures() -> tuple[tuple[_Picture, ...], tuple[_Picture, ...]]:
    """The whole pictures and the tops of them."""
    pictures = {path.stem: read_image(path) for path in sorted(HALL_DIR.glob("*.png"))}
    if not pictures or any(picture is None for picture in pictures.values()):
        raise VisionError(f"cannot read the town hall pictures in {HALL_DIR}")
    return (
        tuple(_prepared(name, picture) for name, picture in pictures.items()),
        tuple(_prepared(name, picture[:TOP_ROWS]) for name, picture in pictures.items()),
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


def _search(frame: Frame, top: int, pictures: tuple[_Picture, ...], limit: float) -> Hall | None:
    area = np.ascontiguousarray(frame[top:BOTTOM, LEFT:RIGHT])
    small = _scaled(area, COARSE)
    best: Hall | None = None
    for picture in pictures:
        scores = cv2.matchTemplate(small, picture.coarse, cv2.TM_CCOEFF_NORMED)
        scores[_off_village(scores.shape, picture.coarse.shape[1], top)] = -1
        for _ in range(PLACES):
            _, _, _, (x, y) = cv2.minMaxLoc(scores)
            scores[max(0, y - NEAR) : y + NEAR + 1, max(0, x - NEAR) : x + NEAR + 1] = -1
            point, score = _look_closely(area, picture, int(x / COARSE), int(y / COARSE))
            if score >= limit and (best is None or score > best.score):
                rows = MIDDLE_OF.get(picture.name, MIDDLE_ROWS)
                middle = Point(LEFT + point.x, top + point.y + rows)
                best = Hall(middle, score, picture.name)
    return best


@cache
def _lower_parts() -> tuple[tuple[str, tuple[Frame, ...]], ...]:
    whole = {path.stem: read_image(path) for path in sorted(HALL_DIR.glob("*.png"))}
    return tuple(
        (name, tuple(_scaled(picture[CLOCK_ROWS:], scale) for scale in SCALES))
        for name, picture in whole.items()
        if name not in NOT_BELOW_CLOCK and picture.shape[0] - CLOCK_ROWS >= MIN_REST_ROWS
    )


def _below_clock(frame: Frame) -> Hall | None:
    """A town hall in the upper corner, by what the clock leaves of it."""
    area = np.ascontiguousarray(frame[CLOCK_TOP:CLOCK_BOTTOM, CLOCK_LEFT:CLOCK_RIGHT])
    best: Hall | None = None
    for name, sizes in _lower_parts():
        for size in sizes:
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, size, cv2.TM_CCOEFF_NORMED))
            if score >= MIN_CLOCK_SCORE and (best is None or score > best.score):
                down = CLOCK_TOP + y + MIDDLE_ROWS - CLOCK_ROWS
                middle = Point(CLOCK_LEFT + x + size.shape[1] // 2, down)
                best = Hall(middle, float(score), name)
    return best


def find_hall(frame: Frame) -> Hall | None:
    """The town hall, by the middle of it; None when none is clear."""
    whole, tops = _pictures()
    found = _search(frame, TOP, whole, MIN_SCORE)
    cut = _search(frame, BOTTOM - CUT_ROWS, tops, MIN_TOP_SCORE)
    best = max((hall for hall in (found, cut) if hall), key=lambda hall: hall.score, default=None)
    return best or _below_clock(frame)


def out(edge: str, hall: Point) -> float:
    """How far from the middle ``hall`` lies towards ``edge``: 1 is on the side."""
    dx, dy = OUT[edge]
    return dx * (hall.x - MIDDLE.x) / HALF_WIDTH + dy * (hall.y - MIDDLE.y) / HALF_HEIGHT


def _by_turns(hall: Point) -> bool:
    """Half of all halls, without anything that has to be remembered between two battles."""
    return hall.x % 2 == 0


def nearest_first(edges: list[str], hall: Point) -> list[str]:
    """``edges`` with the side nearest to ``hall`` first, if it is much nearer, or a little
    nearer and its turn. The upper left side goes before the upper right one unless that is
    clearly nearer (``NE_OVER_NW``)."""
    best = max(edges, key=lambda edge: out(edge, hall))
    doubtful = best == "ne" and "nw" in edges and out("ne", hall) - out("nw", hall) < NE_OVER_NW
    needed = NEARER if _by_turns(hall) and not doubtful else MUCH_NEARER
    if out(best, hall) < out(edges[0], hall) + needed:
        return edges
    first = ["nw", "ne"] if doubtful else [best]
    return [*first, *(edge for edge in edges if edge not in first)]


def look_for_hall(frame: Frame) -> Hall | None:
    """``find_hall``; a failure is logged and is as good as no town hall."""
    try:
        return find_hall(frame)
    except (VisionError, cv2.error) as exc:
        log.warning(format_event("attack_side", status="error", error=" ".join(str(exc).split())))
        return None


def side_by_hall(edges: list[str], hall: Hall | None) -> list[str]:
    """The order in which the sides are tried; unchanged when no town hall was found."""
    if len(edges) < 2:
        return edges
    if hall is None:
        log.info(format_event("attack_side", edge=edges[0], hall="not_found"))
        return edges
    at = hall.at
    order = nearest_first(edges, at)
    # The two leads the order hangs on: of the nearest side over the first of the plan, and of
    # the upper right side over the upper left one.
    lead = max(out(edge, at) for edge in edges) - out(edges[0], at)
    log.info(
        format_event(
            "attack_side",
            edge=order[0],
            x=at.x,
            y=at.y,
            score=round(hall.score, 2),
            level=hall.level or "-",
            picture=hall.picture or "-",
            lead=f"{lead:.2f}",
            ne_over_nw=f"{out('ne', at) - out('nw', at):.2f}",
        )
    )
    return order
