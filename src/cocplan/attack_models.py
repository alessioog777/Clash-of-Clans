"""Data models for deterministic offline attack planning and battle simulation."""

from collections.abc import Mapping
from dataclasses import dataclass
from math import hypot
from typing import Literal

from coclayout import GRID_SIZE, Layout
from coclayout._scoring_terms import wall_layer_depth_grid

AttackMode = Literal["farm", "war"]
UnitKind = Literal["troop", "spell", "hero", "siege"]

VALID_ATTACK_MODES: frozenset[str] = frozenset({"farm", "war"})
VALID_UNIT_KINDS: frozenset[str] = frozenset({"troop", "spell", "hero", "siege"})


@dataclass(frozen=True, slots=True)
class LootAvailable:
    """Available or looted resources on an enemy village."""

    gold: int = 0
    elixir: int = 0
    dark_elixir: int = 0

    def __post_init__(self) -> None:
        for fname in ("gold", "elixir", "dark_elixir"):
            val = getattr(self, fname)
            if type(val) is not int or val < 0:
                raise ValueError(f"LootAvailable.{fname} must be a non-negative int, got {val!r}")

    @property
    def weighted_total(self) -> int:
        """Combined loot metric weighting Dark Elixir at 100x Gold/Elixir."""
        return self.gold + self.elixir + 100 * self.dark_elixir


@dataclass(frozen=True, slots=True)
class EnemyBase:
    """Enemy Home Village described by a ``coclayout.Layout`` plus available loot."""

    layout: Layout
    loot: LootAvailable
    town_hall_outside_walls: bool | None = None
    attacker_levels: Mapping[str, int] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.layout, Layout):
            raise ValueError(
                f"EnemyBase.layout must be a coclayout.Layout, got {type(self.layout).__name__}"
            )
        if not isinstance(self.loot, LootAvailable):
            raise ValueError(
                f"EnemyBase.loot must be a LootAvailable, got {type(self.loot).__name__}"
            )
        if (
            self.town_hall_outside_walls is not None
            and type(self.town_hall_outside_walls) is not bool
        ):
            raise ValueError("EnemyBase.town_hall_outside_walls must be a bool or None")

    def is_town_hall_outside_walls(self) -> bool:
        """Return whether the enemy Town Hall lies outside closed wall layers."""
        if self.town_hall_outside_walls is not None:
            return self.town_hall_outside_walls
        th_p = next((p for p in self.layout.placements if p.entity_id == "town_hall"), None)
        if th_p is None:
            return True
        depth = wall_layer_depth_grid(set(self.layout.walls))
        return depth[th_p.y][th_p.x] == 0


@dataclass(frozen=True, slots=True)
class AttackStep:
    """A single timed deployment action in an ``AttackPlan``."""

    time_offset_seconds: float
    unit: str
    unit_kind: UnitKind
    count: int
    tile: tuple[int, int]
    reason: str

    def __post_init__(self) -> None:
        if type(self.time_offset_seconds) not in (int, float) or self.time_offset_seconds < 0:
            raise ValueError(
                f"AttackStep.time_offset_seconds must be >= 0, got {self.time_offset_seconds!r}"
            )
        if not isinstance(self.unit, str) or not self.unit:
            raise ValueError(f"AttackStep.unit must be a non-empty str, got {self.unit!r}")
        if self.unit_kind not in VALID_UNIT_KINDS:
            raise ValueError(f"AttackStep.unit_kind invalid: {self.unit_kind!r}")
        if type(self.count) is not int or self.count < 1:
            raise ValueError(f"AttackStep.count must be an int >= 1, got {self.count!r}")
        if len(self.tile) != 2 or type(self.tile[0]) is not int or type(self.tile[1]) is not int:
            raise ValueError(f"AttackStep.tile must be an (int, int) pair, got {self.tile!r}")


@dataclass(frozen=True, slots=True)
class SimulationResult:
    """Deterministic combat simulation summary for an attack plan."""

    stars: int
    destruction_percent: float
    town_hall_destroyed: bool
    loot_taken: LootAvailable
    duration_seconds: float
    surviving_units: int
    buildings_destroyed: int
    total_buildings: int


@dataclass(frozen=True, slots=True)
class RankedAttackPlan:
    """Summary of one evaluated candidate attack plan."""

    plan_id: str
    entry_side: str
    archetype: str
    score: float
    simulation: SimulationResult


@dataclass(frozen=True, slots=True)
class AttackPlan:
    """Best ranked deterministic attack plan with timed deployment steps."""

    mode: AttackMode
    army_id: str
    archetype: str
    entry_side: str
    steps: tuple[AttackStep, ...]
    simulation: SimulationResult
    score: float
    reason: str
    candidates: tuple[RankedAttackPlan, ...]


SIDES = ("north", "south", "east", "west")

AIR_UNITS: frozenset[str] = frozenset(
    {
        "balloon",
        "dragon",
        "baby_dragon",
        "electro_dragon",
        "dragon_rider",
        "minion",
        "lava_hound",
        "healer",
        "rocket_balloon",
        "super_dragon",
        "inferno_dragon",
        "super_minion",
        "ice_hound",
        "battle_blimp",
        "stone_slammer",
        "sky_wagon",
        "minion_prince",
        "dragon_duke",
    }
)
RESOURCE_BUILDING_IDS: frozenset[str] = frozenset(
    {
        "gold_storage",
        "elixir_storage",
        "dark_elixir_storage",
        "gold_mine",
        "elixir_collector",
        "dark_elixir_drill",
        "town_hall",
    }
)
GOLD_LOOT_IDS: frozenset[str] = frozenset({"gold_storage", "gold_mine", "town_hall"})
ELIXIR_LOOT_IDS: frozenset[str] = frozenset({"elixir_storage", "elixir_collector", "town_hall"})
DARK_LOOT_IDS: frozenset[str] = frozenset({"dark_elixir_storage", "dark_elixir_drill", "town_hall"})


def is_outside_red_line(tile: tuple[int, int], red_line: list[list[bool]]) -> bool:
    """Return True iff ``tile`` is a legal troop deployment tile outside the red line."""
    tx, ty = tile
    if 0 <= tx < GRID_SIZE and 0 <= ty < GRID_SIZE:
        return not red_line[ty][tx]
    return -1 <= tx <= GRID_SIZE and -1 <= ty <= GRID_SIZE


def deploy_points_for_side(
    side: str,
    red_line: list[list[bool]],
    count: int = 5,
) -> list[tuple[int, int]]:
    """Return ``count`` spaced legal deploy points outside the red line on ``side``."""
    anchors = [int(round(6 + i * (GRID_SIZE - 13) / max(1, count - 1))) for i in range(count)]
    pts: list[tuple[int, int]] = []
    for a in anchors:
        if side == "north":
            chosen = (a, -1)
            for y in range(GRID_SIZE):
                if not red_line[y][a]:
                    chosen = (a, y)
                else:
                    break
            pts.append(chosen)
        elif side == "south":
            chosen = (a, GRID_SIZE)
            for y in range(GRID_SIZE - 1, -1, -1):
                if not red_line[y][a]:
                    chosen = (a, y)
                else:
                    break
            pts.append(chosen)
        elif side == "west":
            chosen = (-1, a)
            for x in range(GRID_SIZE):
                if not red_line[a][x]:
                    chosen = (x, a)
                else:
                    break
            pts.append(chosen)
        else:
            chosen = (GRID_SIZE, a)
            for x in range(GRID_SIZE - 1, -1, -1):
                if not red_line[a][x]:
                    chosen = (x, a)
                else:
                    break
            pts.append(chosen)
    return pts


def nearest_legal_deploy(
    target_xy: tuple[float, float],
    red_line: list[list[bool]],
) -> tuple[int, int]:
    """Find the closest strictly-outside-red-line tile along the outer rim to ``target_xy``."""
    tx, ty = target_xy
    candidates: list[tuple[int, int]] = []
    for s in SIDES:
        candidates.extend(deploy_points_for_side(s, red_line, count=7))
    return min(candidates, key=lambda pt: (hypot(pt[0] - tx, pt[1] - ty), pt[1], pt[0]))
