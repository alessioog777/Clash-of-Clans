"""The buildings of an enemy base of a clan war, from its scout picture.

Works like ``enemy_buildings`` (whole tiles on a measured map, one threshold per look) with
looks and labels of its own (assets/enemy/war_buildings.npz, ``scripts/build_war_looks.py``),
so that nothing here changes how a farm village is read. Beside the looks of town hall 14, 17
and 18 cut from ten bases of one war it holds those of the farm villages (town hall 10 to 12)
with thresholds raised for the ground of a war base.

Every base read by the looks of the others, on 15 pictures of the ten: 15 of 15 town halls, 60
of 60 air defenses, 43 of 44 infernos, 23 of 28 sweepers, 11 of 15 clan castles. No wrong
building was reported, but one base has a small object that looks just like an old air defense
(up to 0.97, no threshold tells them apart). As a fifth one it is dropped because the four real
ones are found; beside a missed one it would complete the number. A look that is not stored is
not found: with all bases of a level left out no town hall was read and 16 air defenses were
missed. So a kind is "found n" or unknown, never "there is none". The levels of the war bases
are read by eye, no picture says them. Reads a frame, sends nothing.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
import numpy.typing as npt

from cocbot.enemy_buildings import (
    KINDS,
    MIN_CONFIDENCE,
    Floats,
    Kind,
    cells,
    compare_picture,
    cut_patches,
    normalised,
    patch_weight,
)
from cocbot.enemy_map import (
    ASSET_ERRORS,
    ENEMY_DIR,
    WAR_SCENERY,
    EnemyMap,
    Scenery,
    load_scenery,
    measure_enemy_map,
)
from cocbot.enemy_strength import (
    LOW_LEVEL,
    StrengthLooks,
    blue_walls,
    defense_level,
    load_strength_looks,
)
from cocbot.errors import VisionError
from cocbot.geometry import Frame

WAR_LOOKS_FILE = ENEMY_DIR / "war_buildings.npz"
TOWN_HALL = "town_hall"
AIR_DEFENSE = "air_defense"
LOW_AIR_DEFENSE = "low_air_defense"
INFERNO = "inferno_tower"
SWEEPER = "air_sweeper"
CLAN_CASTLE = "clan_castle"
WAR_KINDS: Mapping[str, Kind] = {
    **{k: KINDS[k] for k in (TOWN_HALL, AIR_DEFENSE, LOW_AIR_DEFENSE, INFERNO, SWEEPER)},
    CLAN_CASTLE: Kind(3, 10.0, (12, 10), 1),
}
# What is reported, in this order.
REPORTED = (TOWN_HALL, AIR_DEFENSE, INFERNO, SWEEPER, CLAN_CASTLE)
_OVERLAP_SLACK = 0.6
# So much confidence less makes a surplus hit the false one. The false air defense that was seen
# had 0.61 beside four real ones of 0.95 and more; the weakest real building had 0.76.
_CLEARLY_WEAKER = 0.2
# The badge and the name of the clan hang over its castle and differ per clan: neither compared
# nor stored. (rows, columns) of its patch.
_CLAN = ((slice(0, 11), slice(5, 20)), (slice(10, 15), slice(None)))


@dataclass(frozen=True)
class WarLooks:
    """The stored looks of one kind."""

    patterns: Floats  # (n, pixels), normalised
    thresholds: Floats  # (n,)
    villages: npt.NDArray[np.str_]  # (n,) "w..": a war base, "v..": a farm village
    # (n,) the town hall of that base; 0: not known (farm villages, but for their town halls)
    levels: npt.NDArray[np.int64]


@dataclass(frozen=True)
class WarBuilding:
    kind: str
    tx: float
    ty: float
    confidence: float  # 0.6 to 1
    level: int = 0  # of the look, see ``WarLooks.levels``
    low: bool = False  # a look of ``low_air_defense``


@dataclass(frozen=True)
class WarBase:
    """What was read of one base. A kind with no building is unknown, not missing."""

    map: EnemyMap
    buildings: tuple[WarBuilding, ...]
    # The level of its town hall, None when no stored look fits.
    town_hall: int | None
    # The look of its air defenses as a town hall level (median), None without any.
    defense_level: float | None
    blue: int  # pixels of level 13 walls

    def found(self, kind: str) -> int | None:
        """How many are seen; None, never 0, when there is nothing to say."""
        return sum(b.kind == kind for b in self.buildings) or None

    def expected(self, kind: str) -> int | None:
        """How many a village of this town hall can have; None without a town hall."""
        return None if self.town_hall is None else expected_counts(self.town_hall)[kind]


@cache
def expected_counts(town_hall: int | None) -> Mapping[str, int]:
    """The most a village of this town hall can have; None: of the newest one."""
    from cocdata import load_town_hall_limits

    of_level = load_town_hall_limits()
    limits = of_level[max(of_level) if town_hall is None else town_hall].buildings
    return {kind: 1 if kind == TOWN_HALL else limits[kind].max_count for kind in REPORTED}


def reported(kind: str) -> str:
    return WAR_KINDS[kind].of or kind


def load_war_looks(path: Path = WAR_LOOKS_FILE) -> Mapping[str, WarLooks]:
    looks = {}
    try:
        with np.load(path, allow_pickle=False) as data:
            for kind, rule in WAR_KINDS.items():
                patches, *rows = (
                    data[f"{kind}.{part}"]
                    for part in ("patches", "thresholds", "villages", "levels")
                )
                hw, hh = rule.half
                if (
                    patches.dtype != np.uint8
                    or patches.shape != (len(patches), 2 * hh, 2 * hw, 3)
                    or any(row.shape != (len(patches),) for row in rows)
                    or not np.all((rows[0] > 0) & (rows[0] < 1))
                ):
                    raise VisionError(f"{path}: the looks of {kind} are not valid")
                looks[kind] = WarLooks(normalised(patches, rule), *rows)
    except ASSET_ERRORS as exc:
        raise VisionError(f"cannot read the war looks {path}: {exc}") from exc
    return looks


def war_patches(
    picture: npt.NDArray[np.uint8], kind: str, at: npt.NDArray[np.float64]
) -> npt.NDArray[np.uint8]:
    """The raw patches of ``kind`` for the middles ``at``, without what belongs to a clan."""
    patches = cut_patches(picture, WAR_KINDS[kind], at)
    if kind == CLAN_CASTLE and len(patches):
        # The mean of the rest: ``normalised`` makes 0 of it, which counts for nothing.
        weight = patch_weight(WAR_KINDS[kind]).reshape(patches.shape[1:]).copy()
        for rows, columns in _CLAN:
            weight[rows, columns] = 0
        mean = np.tensordot(patches.astype(np.float32), weight, 3) / weight.sum()
        for rows, columns in _CLAN:
            patches[:, rows, columns] = np.rint(mean)[:, None, None, None]
    return patches


def find_war_buildings(
    picture: npt.NDArray[np.uint8], looks: Mapping[str, WarLooks]
) -> tuple[WarBuilding, ...]:
    """The buildings that are clear on a ``compare_picture``, the best score first."""
    hits: list[tuple[float, WarBuilding]] = []
    for kind, known in looks.items():
        if len(known.thresholds) == 0:
            continue
        rule = WAR_KINDS[kind]
        at = cells(rule)
        scores = normalised(war_patches(picture, kind, at), rule) @ known.patterns.T
        above = scores - known.thresholds
        for cell in np.flatnonzero(above.max(axis=1) >= 0):
            look = int(above[cell].argmax())
            score = float(scores[cell, look])
            clear = min(1.0, float(above[cell, look] / (1 - known.thresholds[look])))
            hits.append(
                (
                    score,
                    WarBuilding(
                        reported(kind),
                        *(float(v) for v in at[cell]),
                        MIN_CONFIDENCE + (1 - MIN_CONFIDENCE) * clear,
                        int(known.levels[look]),
                        rule.of is not None,
                    ),
                )
            )
    hits.sort(key=lambda hit: hit[0], reverse=True)
    found: list[WarBuilding] = []
    for _, hit in hits:
        if not any(_overlap(hit, other) for other in found):
            found.append(hit)
    return tuple(found)


def _overlap(a: WarBuilding, b: WarBuilding) -> bool:
    apart = max(abs(a.tx - b.tx), abs(a.ty - b.ty))
    return apart < (WAR_KINDS[a.kind].size + WAR_KINDS[b.kind].size) / 2 - _OVERLAP_SLACK


def _town_hall(found: tuple[WarBuilding, ...]) -> int | None:
    halls = [b.level for b in found if b.kind == TOWN_HALL]
    return halls[0] if len(halls) == 1 and halls[0] > 0 else None


def _without_too_many(
    found: tuple[WarBuilding, ...], town_hall: int | None
) -> tuple[WarBuilding, ...]:
    """At most as many of a kind as a village can have. Surplus hits that are clearly the false
    ones are dropped; when they cannot be told apart the kind is left out."""
    drop: set[WarBuilding] = set()
    for kind, most in expected_counts(town_hall).items():
        ranked = sorted((b for b in found if b.kind == kind), key=lambda b: -b.confidence)
        if len(ranked) <= most:
            continue
        # The looks of farm villages were cut on another ground: those of war bases go first.
        of_war = [b for b in ranked if b.level]
        if most and len(of_war) == most:
            keep = of_war
        elif most and ranked[most - 1].confidence - ranked[most].confidence >= _CLEARLY_WEAKER:
            keep = ranked[:most]
        else:
            keep = []
        drop.update(b for b in ranked if b not in keep)
    return tuple(b for b in found if b not in drop)


def _defense_level(
    picture: npt.NDArray[np.uint8], found: tuple[WarBuilding, ...], strength: StrengthLooks
) -> float | None:
    """A look of a war base has the level of that base. The farm looks have none: there the
    nearest looks of ``enemy_strength`` tell it."""
    levels = []
    for b in found:
        if b.kind != AIR_DEFENSE:
            continue
        if b.low:
            levels.append(LOW_LEVEL)
        elif b.level:
            levels.append(float(b.level))
        else:
            patch = war_patches(picture, AIR_DEFENSE, np.array([(b.tx, b.ty)]))
            levels.append(defense_level(patch, strength))
    return float(np.median(levels)) if levels else None


@dataclass(frozen=True)
class WarBaseReader:
    scenery: Scenery
    looks: Mapping[str, WarLooks]
    strength: StrengthLooks

    def read(self, frame: Frame) -> WarBase | None:
        """The base on a zoomed out scout picture; None when it is none for certain (the map
        of the war, a menu, a home village, zoomed in, another war scenery)."""
        enemy_map = measure_enemy_map(frame, [self.scenery])
        return None if enemy_map is None else self.read_at(frame, enemy_map)

    def read_at(self, frame: Frame, enemy_map: EnemyMap) -> WarBase:
        picture = compare_picture(frame, enemy_map)
        found = find_war_buildings(picture, self.looks)
        # Every village has one town hall: a borderline second one is dropped before its level is
        # asked for.
        found = _without_too_many(found, None)
        town_hall = _town_hall(found)
        found = _without_too_many(found, town_hall)
        level = _defense_level(picture, found, self.strength)
        return WarBase(enemy_map, found, town_hall, level, blue_walls(frame))


def load_war_reader() -> WarBaseReader:
    scenery = load_scenery(ENEMY_DIR / f"scenery_{WAR_SCENERY}.npz")
    return WarBaseReader(scenery, load_war_looks(), load_strength_looks())
