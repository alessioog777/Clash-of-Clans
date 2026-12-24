"""On which tiles of an enemy village the game takes a troop, read from its red outline.

Before the first troop or spell the game tints all ground it refuses olive and draws a red
line along the tile borders around it. Both are read on the map that ``enemy_map``
measured: the share of red to green of the grass per tile, and the red line per tile edge.

* A tile is ``FREE``, ``REFUSED`` or, when too little of its grass is visible, ``UNKNOWN``.
  Nothing is ever concluded across an ``UNKNOWN`` tile.
* ``outside`` is the free ground that hangs together with the rim of the map.
* A ``Hole`` is free ground inside the base with the red line around it. One that only an
  obstacle parts from the outside counts too; one under a decoration is missed.

Measured on 58 villages of 23.12.2026: free grass has 0.71 to 0.89, refused 0.97 to 1.16;
97.6 % of the borders between the two show the line. A tap on refused ground up to a tile
from the line is mostly taken all the same (``enemy_edge``). Whether the game takes a troop in a
hole was not tried. The tint fades 1 to 5 s after the start of a battle and is missing on
some frames: then there is no outline. Reads a frame, sends nothing.
"""

from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np
import numpy.typing as npt

from cocbot.battle_layout import HUD_AREAS
from cocbot.enemy_map import FRAME_SIZE, TILE_X, TILE_Y, TILES, EnemyMap
from cocbot.geometry import Frame, Region

UNKNOWN, FREE, REFUSED = 0, 1, 2
# The tiles that are read, from FIRST on, along both axes: the field and three around it.
FIRST = -3
COUNT = TILES + 6
_PX = 16  # pixels per tile side of the rectified picture
_RIM = 2  # the outermost tiles lie outside every outline
# Red to green of the grass: below it is free. Night and snow scenes are greener.
_CUT, _CUT_NIGHT, _NIGHT_RIM = 0.945, 0.90, 0.76
# Less visible grass on the rim says nothing about the scene.
_MIN_RIM_PX = 2000
# The share of refused grass of the field below which the tint is not shown.
_MIN_TINT = 0.18
# So much must red to green rise on a line over the redder of its two sides.
_LINE_RISE = 0.10
# The share of an edge that must be red to be a line, and be readable to tell.
LINE_SHARE = 0.5
_LINE_SEEN = 0.25
_NO_LINE_SEEN = 0.5
# The grass of the one is so yellow that free ground reads as refused, the floor of the other
# is blue, and the free grass of a war base has 1.07: nothing is read there.
_OTHER_GROUND = frozenset({"workshop", "winter_night", "war"})
# The countdown, beside the areas of ``battle_layout``.
_CLOCK = Region(480, 0, 240, 75)

Tile = tuple[int, int]
_Floats = npt.NDArray[np.float32]
_Bools = npt.NDArray[np.bool_]


@dataclass(frozen=True)
class Hole:
    """Free tiles inside the base and what the edges around them show."""

    tiles: tuple[Tile, ...]
    line: int  # edges with the red line
    missing: int  # readable edges to refused ground without it
    hidden: int  # the others

    @property
    def proven(self) -> bool:
        """The line is seen on most of the ring and is missing almost nowhere."""
        ring = self.line + self.missing + self.hidden
        if self.line >= 2 and self.missing <= 0.17 * (self.line + self.missing):
            if self.line >= 0.6 * ring or (self.line >= 4 and self.line >= self.hidden):
                return True
        return self.missing == 0 and self.line >= max(2.0, 0.25 * ring)


@dataclass(frozen=True)
class Outline:
    """The arrays are indexed [ty - FIRST, tx - FIRST]."""

    states: npt.NDArray[np.uint8]
    outside: _Bools
    holes: tuple[Hole, ...]
    line_x: _Floats  # the red share of the edge at the smaller tx of every tile
    line_y: _Floats  # and at its smaller ty

    def state(self, tile: Tile) -> int:
        return int(self.states[_at(tile)]) if _known(tile) else UNKNOWN

    def is_outside(self, tile: Tile) -> bool:
        return _known(tile) and bool(self.outside[_at(tile)])

    def has_line(self, one: Tile, other: Tile) -> bool:
        """Whether the red line is seen on the edge between two neighbouring tiles."""
        if not (_known(one) and _known(other)) or (
            abs(one[0] - other[0]) + abs(one[1] - other[1]) != 1
        ):
            return False
        edges = self.line_y if one[0] == other[0] else self.line_x
        return bool(edges[_at(max(one, other))] >= LINE_SHARE)


def _known(tile: Tile) -> bool:
    return all(0 <= v - FIRST < COUNT for v in tile)


def _at(tile: Tile) -> Tile:
    return tile[1] - FIRST, tile[0] - FIRST


@cache
def _covered() -> npt.NDArray[np.uint8]:
    mask = np.zeros((FRAME_SIZE.height, FRAME_SIZE.width), np.uint8)
    for region in (*HUD_AREAS[FRAME_SIZE], _CLOCK):
        region.crop(mask)[:] = 255
    return mask


@cache
def _places() -> tuple[_Floats, _Floats]:
    """Where every pixel of the rectified picture lies from the top corner, at scale 1."""
    line = (np.arange(COUNT * _PX) + 0.5) / _PX + FIRST
    tx, ty = np.meshgrid(line, line)
    return ((tx - ty) * TILE_X).astype(np.float32), ((tx + ty) * TILE_Y).astype(np.float32)


def _rectified(image: np.ndarray, m: EnemyMap, how: int, border: int) -> np.ndarray:
    across, down = _places()
    x, y = across * m.scale + m.top_x, down * m.scale + m.top_y
    return cv2.remap(image, x, y, how, borderMode=cv2.BORDER_CONSTANT, borderValue=(border,) * 3)


def _per_tile(pixels: _Bools) -> npt.NDArray[np.int64]:
    """How many pixels are set in the inner part of every tile."""
    blocks = pixels.reshape(COUNT, _PX, COUNT, _PX)
    return blocks[:, 3:-3, :, 3:-3].sum((1, 3))


def _lines(red: _Floats, grass: _Bools) -> tuple[_Floats, _Floats]:
    """The red and the readable share of the edge left of every tile."""
    share = np.zeros((COUNT, COUNT), np.float32)
    seen = np.zeros_like(share)
    x = np.arange(1, COUNT) * _PX
    peak = np.maximum.reduce([red[:, x + d] for d in (-2, -1, 0, 1)])
    side = np.maximum(
        np.median([red[:, x + d] for d in (-6, -5, -4)], axis=0),
        np.median([red[:, x + d] for d in (3, 4, 5)], axis=0),
    )
    good = grass[:, x - 5] & grass[:, x + 4]

    def count(pixels: _Bools) -> npt.NDArray[np.int64]:
        return pixels.reshape(COUNT, _PX, -1)[:, 2:-2].sum(1)

    readable = count(good)
    share[:, 1:] = count(good & (peak - side > _LINE_RISE)) / np.maximum(readable, 1)
    seen[:, 1:] = readable / (_PX - 4)
    return share, seen


def read_outline(frame: Frame, enemy_map: EnemyMap) -> Outline | None:
    """The outline on ``frame``, zoomed out and before the battle starts; None when the
    tint is not shown or cannot be told."""
    if enemy_map.scenery in _OTHER_GROUND:
        return None
    if frame.shape != (FRAME_SIZE.height, FRAME_SIZE.width, 3) or frame.dtype != np.uint8:
        return None
    picture = _rectified(frame, enemy_map, cv2.INTER_LINEAR, 0).astype(np.float32)
    hidden = _rectified(_covered(), enemy_map, cv2.INTER_NEAREST, 255) > 0
    blue, green, red = cv2.split(cv2.blur(picture, (3, 3)))
    ratio = red / (green + 1)
    grass = (blue < 0.66 * green) & (green > 75) & (green < 215) & ~hidden
    grass &= (ratio > 0.66) & (ratio < 1.16)
    rim = np.ones_like(grass)
    rim[_RIM * _PX : -_RIM * _PX, _RIM * _PX : -_RIM * _PX] = False
    around = ratio[rim & grass]
    if around.size < _MIN_RIM_PX:
        return None
    cut = _CUT if float(np.median(around)) > _NIGHT_RIM else _CUT_NIGHT
    seen, free = _per_tile(grass), _per_tile(grass & (ratio < cut))
    field = slice(-FIRST, -FIRST + TILES)
    if 1 - free[field, field].sum() / max(int(seen[field, field].sum()), 1) < _MIN_TINT:
        return None
    share, full = free / np.maximum(seen, 1), (_PX - 6) ** 2
    states = np.full((COUNT, COUNT), UNKNOWN, np.uint8)
    states[(seen > 0.35 * full) & (share > 0.85)] = FREE
    states[(seen > 0.25 * full) & (share < 0.3)] = REFUSED
    sharp = picture[..., 2] / (picture[..., 1] + 1)
    line_x, seen_x = _lines(sharp, grass)
    line_y, seen_y = (part.T for part in _lines(sharp.T, grass.T))
    outside, inner = _grounds(states)
    holes = [_hole(tiles, states, (line_x, seen_x), (line_y, seen_y)) for tiles in inner]
    return Outline(states, outside, tuple(h for h in holes if h.proven), line_x, line_y)


def _grounds(states: npt.NDArray[np.uint8]) -> tuple[_Bools, list[_Bools]]:
    """The free ground joined to the rim, and every other patch of free ground. Joined are
    only free tiles side by side, never over one that is not known."""
    number, labels = cv2.connectedComponents((states == FREE).astype(np.uint8), connectivity=4)
    rim = np.ones(states.shape, bool)
    rim[_RIM:-_RIM, _RIM:-_RIM] = False
    outer = set(np.unique(labels[rim]).tolist()) - {0}
    outside = np.isin(labels, list(outer))
    return outside, [labels == n for n in range(1, number) if n not in outer]


def _hole(
    tiles: _Bools,
    states: npt.NDArray[np.uint8],
    across: tuple[_Floats, _Floats],
    down: tuple[_Floats, _Floats],
) -> Hole:
    refused = states == REFUSED
    line = missing = ring = 0
    for inside, no, (share, seen) in (
        (tiles, refused, across),
        (tiles.T, refused.T, tuple(part.T for part in down)),
    ):
        border = inside[:, 1:] ^ inside[:, :-1]
        red = border & (share[:, 1:] >= LINE_SHARE) & (seen[:, 1:] >= _LINE_SEEN)
        plain = border & ~red & (no[:, 1:] | no[:, :-1]) & (seen[:, 1:] >= _NO_LINE_SEEN)
        ring += int(border.sum())
        line += int(red.sum())
        missing += int(plain.sum())
    found = tuple((int(x) + FIRST, int(y) + FIRST) for y, x in np.argwhere(tiles))
    return Hole(found, line, missing, ring - line - missing)
