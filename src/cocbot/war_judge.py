"""What an enemy war base looks like to the war planner: hall, defences found, side to attack.

Uses the looks of ``war_base`` and further ones (assets/enemy/war_plan_looks.npz, built by
``scripts/build_war_plan_looks.py``) and knows a second war scenery, the arena. Two things are
put right on the way:

* The labels of ``war_base`` name the two newest halls one level too low. The black and gold hall
  belongs to a member whose Minion Prince has level 97, which needs town hall 19; the blue stone
  hall to one with guardians, which begin at town hall 18. ``_true_level`` corrects them as long
  as that file knows no 19.
* A town hall 19 has five air defences. Read as an 18 it had one too many, and all were dropped.

Measured on the 15 enemy bases of 25.12.2026: see the table in ``scripts/build_war_plan_looks.py``.
Nothing here knows which way an air sweeper points, what is in the clan castle, where traps are,
or whether a defence is being upgraded. The side is judgement, not a measured success: it was
never compared with the result of an attack. Reads a frame, sends nothing.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np

from cocbot.enemy_buildings import compare_picture, normalised
from cocbot.enemy_map import (
    ASSET_ERRORS,
    ENEMY_DIR,
    TILES,
    WAR_SCENERY,
    EnemyMap,
    Scenery,
    load_scenery,
    measure_enemy_map,
)
from cocbot.enemy_strength import StrengthLooks, eagle_unloaded, load_strength_looks
from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.war_base import (
    AIR_DEFENSE,
    CLAN_CASTLE,
    INFERNO,
    SWEEPER,
    TOWN_HALL,
    WAR_KINDS,
    WarBuilding,
    WarLooks,
    expected_counts,
    find_war_buildings,
    load_war_looks,
)

PLAN_LOOKS_FILE = ENEMY_DIR / "war_plan_looks.npz"
ARENA_SCENERY = "war_arena"
PLAN_SCENERIES = (WAR_SCENERY, ARENA_SCENERY)
# A view that is further out than ``enemy_map`` allows is measured on an enlarged frame: the
# arena was seen at scale 1.05 and 0.91.
ENLARGE = 1.12
# The eagle artillery is a building of its own up to this town hall.
LAST_EAGLE = 16
NEWEST_LABEL, NEWEST_HALL = 18, 19

SIDES = ("sw", "se", "nw", "ne")
SIDE_WORDS = {"sw": "bottom left", "se": "bottom right", "nw": "top left", "ne": "top right"}
OPPOSITE = {"sw": "ne", "ne": "sw", "se": "nw", "nw": "se"}
# A building this deep, from a side, is met early by an army that comes from there.
NEAR_TILES = 18.0
# In points of ``_side_scores``: below it two sides are as good as each other.
CLEAR_LEAD = 0.5


@dataclass(frozen=True)
class SideChoice:
    side: str
    # False: another side is about as good, or too little was found to tell.
    clear: bool
    reason: str


@dataclass(frozen=True)
class EnemyBase:
    """What was read. A kind that is not in ``buildings`` is unknown, never "not there"."""

    map: EnemyMap | None = None
    buildings: tuple[WarBuilding, ...] = ()
    hall: int | None = None
    # None: not told, also from town hall 17 on, where the eagle is part of the hall.
    eagle_unloaded: bool | None = None

    def found(self, kind: str) -> tuple[WarBuilding, ...]:
        return tuple(b for b in self.buildings if b.kind == kind)

    @property
    def air_defenses(self) -> tuple[WarBuilding, ...]:
        """Those that matter for the way in: one of the lowest levels does not count beside
        better ones (on e01 and e07 of 25.12. the fifth was a tiny one in the outer field)."""
        found = self.found(AIR_DEFENSE)
        return tuple(b for b in found if not b.low) or found

    def expected(self, kind: str) -> int | None:
        return None if self.hall is None else expected_counts(self.hall)[kind]

    @property
    def hall_at(self) -> tuple[float, float] | None:
        halls = self.found(TOWN_HALL)
        return (halls[0].tx, halls[0].ty) if len(halls) == 1 else None


# --- the looks ----------------------------------------------------------------------------------
def _true_level(looks: Mapping[str, WarLooks]) -> dict[str, WarLooks]:
    """The levels of the war looks as the profiles of 25.12. prove them, see above."""
    if max(int(k.levels.max(initial=0)) for k in looks.values()) != NEWEST_LABEL:
        return dict(looks)
    fixed = {}
    for kind, known in looks.items():
        levels = known.levels.copy()
        levels[known.levels >= NEWEST_LABEL - 1] += 1
        fixed[kind] = replace(known, levels=levels)
    return fixed


def load_plan_looks(path: Path = PLAN_LOOKS_FILE) -> dict[str, WarLooks]:
    """The looks of ``war_base`` and those of town hall 13 and 15 to 17 beside them."""
    looks = _true_level(load_war_looks())
    try:
        with np.load(path, allow_pickle=False) as data:
            for kind, known in looks.items():
                if f"{kind}.patches" not in data:
                    continue
                patches, *rows = (
                    data[f"{kind}.{part}"]
                    for part in ("patches", "thresholds", "villages", "levels")
                )
                hw, hh = WAR_KINDS[kind].half
                if (
                    patches.dtype != np.uint8
                    or patches.shape != (len(patches), 2 * hh, 2 * hw, 3)
                    or any(row.shape != (len(patches),) for row in rows)
                ):
                    raise VisionError(f"{path}: the looks of {kind} are not valid")
                parts = (normalised(patches, WAR_KINDS[kind]), *rows)
                old = (known.patterns, known.thresholds, known.villages, known.levels)
                looks[kind] = WarLooks(
                    *(np.concatenate(pair) for pair in zip(old, parts, strict=True))
                )
    except ASSET_ERRORS as exc:
        raise VisionError(f"cannot read the war looks {path}: {exc}") from exc
    return looks


def measure_war_map(frame: Frame, sceneries: list[Scenery]) -> EnemyMap | None:
    """As ``measure_enemy_map``, and once more for a view that lies further out."""
    found = measure_enemy_map(frame, sceneries)
    if found is not None:
        return found
    height, width = frame.shape[:2]
    move = np.array(
        [[ENLARGE, 0, width * (1 - ENLARGE) / 2], [0, ENLARGE, height * (1 - ENLARGE) / 2]],
        np.float32,
    )
    found = measure_enemy_map(
        cv2.warpAffine(frame, move, (width, height), flags=cv2.INTER_CUBIC), sceneries
    )
    if found is None:
        return None
    return replace(
        found,
        scale=found.scale / ENLARGE,
        top_x=(found.top_x - float(move[0, 2])) / ENLARGE,
        top_y=(found.top_y - float(move[1, 2])) / ENLARGE,
    )


@dataclass(frozen=True)
class EnemyReader:
    sceneries: list[Scenery]
    looks: Mapping[str, WarLooks]
    strength: StrengthLooks

    def read(self, frame: Frame) -> EnemyBase | None:
        """None when it is no zoomed out war base for certain."""
        enemy_map = measure_war_map(frame, self.sceneries)
        return None if enemy_map is None else self.read_at(frame, enemy_map)

    def read_at(self, frame: Frame, enemy_map: EnemyMap) -> EnemyBase:
        picture = compare_picture(frame, enemy_map)
        found = find_war_buildings(picture, self.looks)
        halls = sorted((b for b in found if b.kind == TOWN_HALL), key=lambda b: -b.confidence)
        hall = halls[0].level if len(halls) == 1 and halls[0].level else None
        kept = _believable(found, hall)
        eagle = None
        if hall is not None and hall <= LAST_EAGLE:
            eagle = eagle_unloaded(picture, self.strength)
        return EnemyBase(enemy_map, kept, hall, eagle)


def _believable(found: tuple[WarBuilding, ...], hall: int | None) -> tuple[WarBuilding, ...]:
    """At most as many of a kind as this hall can have, the surest ones; when the last kept and
    the first dropped are about as sure, none can be told from the other and all are left out."""
    kept: list[WarBuilding] = []
    for kind, most in expected_counts(hall).items():
        ranked = sorted((b for b in found if b.kind == kind), key=lambda b: -b.confidence)
        if len(ranked) > most > 0 and ranked[most - 1].confidence - ranked[most].confidence < 0.05:
            ranked = []
        kept += ranked[:most]
    return tuple(kept)


def load_enemy_reader() -> EnemyReader:
    return EnemyReader(
        [load_scenery(ENEMY_DIR / f"scenery_{name}.npz") for name in PLAN_SCENERIES],
        load_plan_looks(),
        load_strength_looks(),
    )


# --- the side -----------------------------------------------------------------------------------
def depth(side: str, at: tuple[float, float]) -> float:
    """How far a place lies from the edge ``side`` of the field, in tiles."""
    tx, ty = at
    return {"sw": TILES - ty, "ne": ty, "se": TILES - tx, "nw": tx}[side]


def across(side: str, at: tuple[float, float]) -> float:
    """Where along that edge a place lies, in tiles from its one end."""
    return at[0] if side in ("sw", "ne") else at[1]


def _side_scores(base: EnemyBase) -> dict[str, tuple[float, int, int]]:
    """Points per side with the air defences and sweepers met early. A hall that is near counts
    most (24.12.: an army that starts on its far side died before it got there), then the air
    defences that an air army meets with full health."""
    hall = base.hall_at
    scores = {}
    for side in SIDES:
        points = 0.0
        if hall is not None:
            points += 2.0 * (TILES / 2 - depth(side, hall)) / (TILES / 2)
        early = [
            sum(depth(side, (b.tx, b.ty)) <= NEAR_TILES for b in found)
            for found in (base.air_defenses, base.found(SWEEPER))
        ]
        # Reaching defences early is good for heroes and bad for an army in the air; only what
        # stands out from half of them counts.
        points -= 0.25 * early[0] + 0.15 * early[1]
        scores[side] = points, early[0], early[1]
    return scores


def choose_side(base: EnemyBase) -> SideChoice | None:
    """None when not even the town hall was found: then no side is better than another."""
    hall = base.hall_at
    if hall is None:
        return None
    scores = _side_scores(base)
    ranked = sorted(SIDES, key=lambda side: -scores[side][0])
    best, second = ranked[:2]
    lead = scores[best][0] - scores[second][0]
    away = round(depth(best, hall))
    reason = f"the Town Hall stands {away} tiles from this edge"
    seen, expected = len(base.found(AIR_DEFENSE)), base.expected(AIR_DEFENSE)
    if seen and seen == expected:
        strong = len(base.air_defenses)
        reason += f", {scores[best][1]} of {strong} Air Defenses are met early"
        if strong < seen:
            reason += f" ({seen - strong} of a very low level not counted)"
    else:
        reason += f"; only {seen} of {expected or '?'} Air Defenses were recognised"
    clear = lead >= CLEAR_LEAD and seen == expected
    if lead < CLEAR_LEAD:
        reason += f"; the {SIDE_WORDS[second]} side is about as good"
    return SideChoice(best, clear, reason)


def flank_word(side: str, at: tuple[float, float]) -> str:
    """Where along the attacked edge a place lies, as somebody who looks at the screen says it."""
    part = across(side, at) / TILES
    if 0.38 <= part <= 0.62:
        return "the middle of that edge"
    # The ends of the four edges are the corners left, right, top and bottom of the screen.
    ends = {
        "sw": ("left", "bottom"),
        "ne": ("top", "right"),
        "se": ("right", "bottom"),
        "nw": ("top", "left"),
    }
    return f"the {ends[side][math.floor(part + 0.5)]} end of that edge"


KIND_WORDS = {
    AIR_DEFENSE: "Air Defenses",
    INFERNO: "Inferno Towers",
    SWEEPER: "Air Sweepers",
    CLAN_CASTLE: "Clan Castle",
}


def describe(base: EnemyBase | None) -> list[str]:
    """What was recognised, in words. What was not is called "not recognised"."""
    if base is None:
        return ["The base was not recognised (unknown scenery, covered, or not zoomed out)."]
    lines = [f"Town Hall: {base.hall or 'not recognised'}"]
    for kind, word in KIND_WORDS.items():
        found, expected = len(base.found(kind)), base.expected(kind)
        of = "" if expected is None else f" of {expected}"
        low = sum(b.low for b in base.found(kind))
        said = f"{found}{of} found" + (f", {low} of a very low level" if low else "")
        lines.append(f"{word}: {said if found else 'not recognised'}")
    if base.eagle_unloaded is not None:
        lines.append(f"Eagle Artillery: {'not loaded' if base.eagle_unloaded else 'loaded'}")
    return lines
