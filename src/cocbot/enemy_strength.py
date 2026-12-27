"""How hard an enemy village is, from the picture of it before the attack.

Measured on 49 attacks of 23.12.2026 of one account (town hall 12, dragons), 18 of them with
three stars. Two things told the villages apart:

* the eagle artillery is not loaded (its dome is open): 6 of 8 with three stars;
* the air defenses are weak, at most the look of early town hall 11: 7 of 9 more.

Either makes a village GOOD (13 of 17). Without them the walls decide: a village whose
walls are at least half level 13 (blue) is BAD (0 of 16), the others are MIDDLE (5 of 16).
A town hall that is not known makes a village BAD whatever else is seen. No air defense
found beside a known town hall means old ones too (4 of 4, before their looks were stored).

At 16:9 the troop bar hides more of the bottom corner of the field: a town hall there, known at
16:10, is not found (2 of 95 villages). So ``enemy_hall`` is asked as well then. When it sees
none either, the village is no better than MIDDLE, but not BAD for that.

The eagle is compared at whole tiles, like every building of ``enemy_buildings``, with
eagles of both states; an air defense gets the level of the looks nearest to it (median of
``NEAREST``), one found by a look of a low level has ``LOW_LEVEL``. The looks
(assets/enemy/strength.npz) are cut from those villages by
``scripts/build_enemy_strength.py``. The walls are counted by colour. Sends nothing.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt

from cocbot import scaled
from cocbot.enemy_buildings import (
    KINDS,
    EnemyTemplates,
    Floats,
    FoundBuilding,
    cells,
    compare_picture,
    cut_patches,
    find_enemy_buildings,
    normalised,
)
from cocbot.enemy_hall import look_for_hall
from cocbot.enemy_map import ASSET_ERRORS, ENEMY_DIR, EnemyMap
from cocbot.errors import VisionError
from cocbot.geometry import Frame

STRENGTH_FILE = ENEMY_DIR / "strength.npz"
EAGLE = "eagle_artillery"
AIR_DEFENSE = "air_defense"
# An eagle below this score is not told apart (39 of 43 villages above it, none wrong).
MIN_EAGLE_SCORE = 0.75
NEAREST = 5
# Air defenses up to this look are weak (44 of 45 villages right).
WEAK_LEVEL = 10.75
# Lower than every stored look; compared with those it came out as 10 to 12, by its ground.
LOW_LEVEL = 7.0
# The looks of ``enemy_buildings`` hold the town halls 11 and 12. A village whose town hall is
# not among them is taken for a higher one (0 of 6 with three stars, 3 of them level 13).
TOWN_HALL = "town_hall"
KNOWN_HALLS = (11, 12)
# The field without the displays, and the blue of the top of a level 13 wall.
_FIELD = np.array([(170, 355), (600, 45), (1030, 355), (600, 618)], np.int32)
_FIELD_BOTTOM = 632
_BLUE = ((98, 150, 90), (114, 255, 255))
# So many blue pixels are walls of which at least half have level 13.
MANY_BLUE = 3500
# Sceneries whose ground alone has more of it than that.
_BLUE_FLOOR = frozenset({"winter_night"})


class Strength(StrEnum):
    GOOD = "good"
    MIDDLE = "middle"
    BAD = "bad"


@dataclass(frozen=True)
class StrengthLooks:
    """Patches of known villages: eagles as score vectors, air defenses as raw pixels."""

    eagles: Floats
    unloaded: npt.NDArray[np.bool_]
    eagle_villages: npt.NDArray[np.str_]
    defenses: Floats
    levels: Floats
    defense_villages: npt.NDArray[np.str_]

    def without(self, village: str) -> "StrengthLooks":
        """Without the looks of one village, to judge that village by the others."""
        e, d = self.eagle_villages != village, self.defense_villages != village
        return StrengthLooks(
            self.eagles[e],
            self.unloaded[e],
            self.eagle_villages[e],
            self.defenses[d],
            self.levels[d],
            self.defense_villages[d],
        )


@dataclass(frozen=True)
class Judgement:
    strength: Strength
    # True = not loaded / weak; None = not told apart.
    eagle_unloaded: bool | None
    weak_defenses: bool | None
    blue: int
    # Whether the town hall was recognised; None without a map.
    known_town_hall: bool | None = None
    # What was measured on the way, for ``enemy_gaps``.
    map: EnemyMap | None = None
    buildings: tuple[FoundBuilding, ...] = ()


def load_strength_looks(path: Path = STRENGTH_FILE) -> StrengthLooks:
    try:
        with np.load(path, allow_pickle=False) as data:
            eagles, unloaded = data["eagle.patches"], data["eagle.unloaded"]
            defenses, levels = data["defense.patches"], data["defense.levels"]
            of_eagle, of_defense = data["eagle.villages"], data["defense.villages"]
    except ASSET_ERRORS as exc:
        raise VisionError(f"cannot read the enemy looks {path}: {exc}") from exc
    for kind, patches, rows in (
        (EAGLE, eagles, (unloaded, of_eagle)),
        (AIR_DEFENSE, defenses, (levels, of_defense)),
    ):
        hw, hh = KINDS[kind].half
        if (
            patches.dtype != np.uint8
            or len(patches) < NEAREST
            or patches.shape != (len(patches), 2 * hh, 2 * hw, 3)
            or any(row.shape != (len(patches),) for row in rows)
        ):
            raise VisionError(f"{path}: the looks of {kind} are not valid")
    if unloaded.dtype != np.bool_ or unloaded.all() or not unloaded.any():
        raise VisionError(f"{path}: both states of the eagle are needed")
    return StrengthLooks(
        normalised(eagles, EAGLE),
        unloaded,
        of_eagle,
        raw(defenses),
        levels.astype(np.float32),
        of_defense,
    )


def raw(patches: npt.NDArray[np.uint8]) -> Floats:
    pixels = int(np.prod(patches.shape[1:]))  # -1 is not allowed when there is no patch
    return patches.reshape(len(patches), pixels).astype(np.float32) / 255


def eagle_unloaded(picture: npt.NDArray[np.uint8], looks: StrengthLooks) -> bool | None:
    """Whether the best match anywhere on the map is an eagle that is not loaded."""
    scores = normalised(cut_patches(picture, EAGLE, cells(EAGLE)), EAGLE) @ looks.eagles.T
    of_look = scores.max(axis=0)
    empty, loaded = float(of_look[looks.unloaded].max()), float(of_look[~looks.unloaded].max())
    return None if max(empty, loaded) < MIN_EAGLE_SCORE else empty > loaded


def defense_level(patches: npt.NDArray[np.uint8], looks: StrengthLooks, low: int = 0) -> float:
    """The median level of the air defenses of one village, by their nearest looks; ``low``
    more have a low level."""
    levels = [LOW_LEVEL] * low
    for patch in raw(patches):
        apart = ((looks.defenses - patch) ** 2).mean(axis=1)
        levels.append(float(np.median(looks.levels[np.argsort(apart)[:NEAREST]])))
    return float(np.median(levels))


def blue_walls(frame: Frame) -> int:
    """The pixels of level 13 walls: thin and blue; the town hall is a wide blue patch."""
    upper = frame[:_FIELD_BOTTOM]
    field = np.zeros(upper.shape[:2], np.uint8)
    cv2.fillConvexPoly(field, _FIELD, 255)
    blue = cv2.inRange(cv2.cvtColor(upper, cv2.COLOR_BGR2HSV), *_BLUE) & field
    wide = cv2.morphologyEx(blue, cv2.MORPH_OPEN, np.ones((6, 6), np.uint8))
    blue[cv2.dilate(wide, np.ones((25, 25), np.uint8)) > 0] = 0
    return int(np.count_nonzero(blue))


def judge(
    frame: Frame, enemy_map: EnemyMap | None, templates: EnemyTemplates, looks: StrengthLooks
) -> Judgement:
    """The strength of a zoomed out village. Without a map (another scenery) it is MIDDLE:
    not even the walls count then. Nor do they on a blue floor (23.12.: 9432 pixels)."""
    eagle: bool | None = None
    weak: bool | None = None
    known: bool | None = None
    hidden = False  # nobody saw a town hall, and it may be where only 16:9 shows none
    found: list[FoundBuilding] = []
    blue = blue_walls(frame)
    if enemy_map is not None:
        picture = compare_picture(frame, enemy_map)
        eagle = eagle_unloaded(picture, looks)
        found = find_enemy_buildings(frame, enemy_map, templates)
        defenses = [b for b in found if b.kind == AIR_DEFENSE]
        at = np.array([(b.tx, b.ty) for b in defenses if not b.low]).reshape(-1, 2)
        known = any(b.kind == TOWN_HALL for b in found)
        if defenses:
            patches = cut_patches(picture, AIR_DEFENSE, at)
            weak = defense_level(patches, looks, len(defenses) - len(at)) <= WEAK_LEVEL
        elif known:
            weak = True
        if not known and scaled.wide():
            hall = look_for_hall(frame)
            known, hidden = hall is not None and hall.level in KNOWN_HALLS, hall is None
    if enemy_map is None:
        strength = Strength.MIDDLE
    elif not known and not hidden:
        strength = Strength.BAD
    elif known and (eagle or weak):
        strength = Strength.GOOD
    else:
        walls = blue > MANY_BLUE and enemy_map.scenery not in _BLUE_FLOOR
        strength = Strength.BAD if walls else Strength.MIDDLE
    return Judgement(strength, eagle, weak, blue, known, enemy_map, tuple(found))
