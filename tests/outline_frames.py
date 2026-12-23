"""Frames with a red outline: grass painted as the game shows it, free and refused tiles
with the red line between them, and small real crops (tests/data/enemy/outline_*.png, 150
by 112 pixels of a village of 23.12.2026, no names) put where they were taken."""

from collections.abc import Collection

import cv2
import enemy_frames as ef
import frames
import numpy as np

from cocbot.enemy_map import EnemyMap
from cocbot.geometry import Frame

FREE_GRASS = (50, 165, 135)
REFUSED_GRASS = (45, 140, 146)
RED = (40, 75, 200)
STONE = (120, 120, 120)
# Painted this much larger, then made small: soft lines, as in the game.
FINE = 3

Tile = tuple[int, int]
# The base most tests use: tiles 5 to 38 along both axes.
BASE = frozenset((x, y) for x in range(5, 39) for y in range(5, 39))

# Where a real crop was taken: the map of its frame and the top left corner of the crop.
REAL = {
    "013039": (EnemyMap(0.973466, 599.627, 15.824), (630, 198)),
    "090606": (EnemyMap(1.044706, 594.978, 25.023), (654, 387)),
    "115907": (EnemyMap(0.967357, 591.921, 35.154), (804, 352)),
}


def _corners(enemy_map: EnemyMap, *tiles: Tile) -> np.ndarray:
    return np.array(
        [[round(v * FINE) for v in enemy_map.to_pixel(*tile)] for tile in tiles], np.int32
    )


def village(
    refused: Collection[Tile] = BASE,
    hidden: Collection[Tile] = (),
    enemy_map: EnemyMap = ef.PLAIN,
    line: bool = True,
) -> Frame:
    """``hidden`` tiles show no grass, ``line`` False leaves the red line out."""
    frame = np.full((frames.SIZE.height * FINE, frames.SIZE.width * FINE, 3), FREE_GRASS, np.uint8)
    for colour, tiles in ((REFUSED_GRASS, refused), (STONE, hidden)):
        for x, y in tiles:
            square = _corners(enemy_map, (x, y), (x + 1, y), (x + 1, y + 1), (x, y + 1))
            cv2.fillConvexPoly(frame, square, colour)
    for x, y in refused if line else ():
        for other, one, two in (
            ((x - 1, y), (x, y), (x, y + 1)),
            ((x + 1, y), (x + 1, y), (x + 1, y + 1)),
            ((x, y - 1), (x, y), (x + 1, y)),
            ((x, y + 1), (x, y + 1), (x + 1, y + 1)),
        ):
            if other not in refused and other not in hidden and (x, y) not in hidden:
                start, end = _corners(enemy_map, one, two).tolist()
                cv2.line(frame, start, end, RED, 4)
    size = (frames.SIZE.width, frames.SIZE.height)
    return cv2.resize(frame, size, interpolation=cv2.INTER_AREA)


def real(name: str) -> tuple[Frame, EnemyMap]:
    """The crop in the middle of a painted base, on the map of its village."""
    enemy_map, (left, top) = REAL[name]
    base = {(x, y) for x in range(2, 44) for y in range(2, 44)}
    frame = village(base, enemy_map=enemy_map)
    image = ef.crop(f"outline_{name}")
    frame[top : top + image.shape[0], left : left + image.shape[1]] = image
    return frame, enemy_map
