"""Frames of an enemy village put together from small real crops (tests/data/enemy).

``<village>_<kind>.png`` is one building of a labelled village, 56x56 pixels with the middle
of its picture in the middle, ``<village>_none_<n>.png`` something that is no building the
bot looks for (mortar, laboratory, cannon, builder's hut, walls, grass), ``scenery_*.png``
the edge of the map at x 900 to 1199, y 140 to 509 (``other``: another scenery; v11 and v78
to v82 with the field and its rim painted over). ``w<nn>_*`` and ``scenery_w*`` are the same
from bases of a clan war (war_labels.json); badge and name of the clan are painted over. None
of them shows a name.
"""

from functools import cache

import cv2
import frames
import numpy as np

from cocbot.enemy_buildings import KINDS, EnemyTemplates, load_enemy_templates
from cocbot.enemy_map import EnemyMap
from cocbot.geometry import Frame, Region

ENEMY_DATA = frames.DATA_DIR / "enemy"
SCENERY_AT = Region(900, 140, 300, 370)
GRASS = (62, 158, 142)
PLAIN = EnemyMap(1.0, 600, 29)
CROP_VILLAGES = ("v01", "v02", "v07", "v10", "v29", "v67", "v74", "v77", "v89")


def crop(name: str) -> Frame:
    image = cv2.imread(str(ENEMY_DATA / f"{name}.png"))
    assert image is not None, name
    return image


def building_crops() -> list[str]:
    return sorted(p.stem for p in ENEMY_DATA.glob("v*.png") if "_none_" not in p.stem)


def other_crops() -> list[str]:
    return sorted(p.stem for p in ENEMY_DATA.glob("v*_none_*.png"))


@cache
def shipped_templates() -> EnemyTemplates:
    return load_enemy_templates()


@cache
def foreign_templates() -> EnemyTemplates:
    """The shipped looks without those of the villages the crops come from."""
    templates = shipped_templates()
    for village in CROP_VILLAGES:
        templates = templates.without(village)
    return templates


def grass() -> Frame:
    return np.full((frames.SIZE.height, frames.SIZE.width, 3), GRASS, np.uint8)


def put_building(frame: Frame, name: str, tx: float, ty: float) -> None:
    """The crop at scale 1 with its building on the tiles around ``tx, ty``."""
    image = crop(name)
    kind = KINDS.get(name.split("_", 1)[1])
    x, y = PLAIN.to_pixel(tx, ty)
    left, top = round(x) - 28, round(y - (kind.height if kind else 8)) - 28
    frame[top : top + 56, left : left + 56] = image


def moved(frame: Frame, enemy_map: EnemyMap) -> Frame:
    """``frame``, drawn for ``PLAIN``, as the game would show it on ``enemy_map``."""
    s = enemy_map.scale
    move = np.array(
        [
            [s, 0, enemy_map.top_x - PLAIN.top_x * s],
            [0, s, enemy_map.top_y - PLAIN.top_y * s],
        ]
    )
    size = (frames.SIZE.width, frames.SIZE.height)
    return cv2.warpAffine(frame, move, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def scenery_frame(name: str) -> Frame:
    frame = np.full((frames.SIZE.height, frames.SIZE.width, 3), 90, np.uint8)
    SCENERY_AT.crop(frame)[:] = crop(f"scenery_{name}")
    return frame
