"""Typed models for Clash of Clans Home Village game data."""

from dataclasses import dataclass
from typing import Literal

ResourceType = Literal["gold", "elixir", "dark_elixir"]
BuildingCategory = Literal["town_hall", "resource", "defense", "army", "wall"]
TargetType = Literal["ground", "air", "ground_and_air"]
FavoriteTarget = Literal["any", "defenses", "resources", "walls"]


@dataclass(frozen=True, slots=True)
class DefenseStats:
    """Combat properties shared across all levels of a defensive building."""

    range_tiles: float
    min_range_tiles: float
    target_type: TargetType
    splash_damage: bool
    splash_radius_tiles: float | None
    attack_speed_seconds: float


@dataclass(frozen=True, slots=True)
class BuildingLevel:
    """Stats and upgrade requirements for a single building level."""

    level: int
    cost: int
    resource: ResourceType
    build_time_seconds: int
    hitpoints: int
    town_hall_required: int
    dps: float | None = None
    storage_capacity: int | None = None
    dark_elixir_capacity: int | None = None
    production_per_hour: int | None = None
    housing_space: int | None = None
    alt_resource: ResourceType | None = None


@dataclass(frozen=True, slots=True)
class BuildingType:
    """Complete definition of a Home Village building type."""

    id: str
    name: str
    category: BuildingCategory
    footprint: tuple[int, int]
    levels: tuple[BuildingLevel, ...]
    source: str
    fetched_at: str
    defense: DefenseStats | None = None

    def get_level(self, level: int) -> BuildingLevel:
        """Return stats for a 1-based building level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Building '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class TroopLevel:
    """Stats and Laboratory research requirements for a single troop level."""

    level: int
    hitpoints: int
    dps: float
    research_cost: int
    research_resource: ResourceType
    research_time_seconds: int
    laboratory_required: int


@dataclass(frozen=True, slots=True)
class TroopType:
    """Complete definition of a Home Village troop type."""

    id: str
    name: str
    housing_space: int
    movement_speed: int
    favorite_target: FavoriteTarget
    damage_multiplier_vs_favorite: float
    range_tiles: float
    target_type: TargetType
    splash_damage: bool
    attack_speed_seconds: float
    barracks_required: int
    levels: tuple[TroopLevel, ...]
    source: str
    fetched_at: str

    def get_level(self, level: int) -> TroopLevel:
        """Return stats for a 1-based troop level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Troop '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class BuildingLimit:
    """Allowed building count and maximum level at a given Town Hall level."""

    max_count: int
    max_level: int


@dataclass(frozen=True, slots=True)
class TownHallLimits:
    """Per-building unlock counts and level caps for a single Town Hall level."""

    town_hall_level: int
    buildings: dict[str, BuildingLimit]
    source: str
    fetched_at: str


@dataclass(frozen=True, slots=True)
class GameData:
    """Aggregated validated Home Village game data."""

    buildings: dict[str, BuildingType]
    troops: dict[str, TroopType]
    town_hall_limits: dict[int, TownHallLimits]
