"""Typed models for Clash of Clans Builder Base (Nachtwelt) game data."""

from dataclasses import dataclass, field
from typing import Literal

from cocdata.models import BuildingLimit, TargetType

BuilderResourceType = Literal["builder_gold", "builder_elixir"]
BuilderBuildingCategory = Literal["builder_hall", "resource", "defense", "army", "wall", "other"]


@dataclass(frozen=True, slots=True)
class BuilderBuildingLevel:
    """Stats and upgrade requirements for a single Builder Base building level."""

    level: int
    cost: int
    resource: BuilderResourceType
    build_time_seconds: int
    hitpoints: int
    builder_hall_required: int
    dps: float | None = None
    storage_capacity: int | None = None
    production_per_hour: int | None = None
    alt_resource: BuilderResourceType | None = None


@dataclass(frozen=True, slots=True)
class BuilderBuildingType:
    """Complete definition of a Builder Base building type."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    category: BuilderBuildingCategory
    footprint: tuple[int, int]
    levels: tuple[BuilderBuildingLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> BuilderBuildingLevel:
        """Return stats for a 1-based Builder Base building level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Builder Base building '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class BuilderTrapLevel:
    """Stats and upgrade requirements for a single Builder Base trap level."""

    level: int
    cost: int
    resource: BuilderResourceType
    build_time_seconds: int
    builder_hall_required: int
    damage: int | None = None
    spring_capacity: int | None = None


@dataclass(frozen=True, slots=True)
class BuilderTrapType:
    """Complete definition of a Builder Base trap type."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    footprint: tuple[int, int]
    target_type: TargetType
    levels: tuple[BuilderTrapLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> BuilderTrapLevel:
        """Return stats for a 1-based Builder Base trap level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Builder Base trap '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class BuilderTroopLevel:
    """Stats and Star Laboratory research requirements for a Builder Base troop level."""

    level: int
    hitpoints: int
    dps: float
    units_per_camp: int
    research_cost: int
    research_resource: BuilderResourceType
    research_time_seconds: int
    star_laboratory_required: int


@dataclass(frozen=True, slots=True)
class BuilderTroopType:
    """Complete definition of a Builder Base troop type."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    spring_weight: int
    movement_speed: int
    range_tiles: float
    target_type: TargetType
    attack_speed_seconds: float
    builder_barracks_required: int
    unlock_level: int
    levels: tuple[BuilderTroopLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> BuilderTroopLevel:
        """Return stats for the requested Builder Base troop level."""
        for entry in self.levels:
            if entry.level == level:
                return entry
        raise KeyError(f"Builder Base troop '{self.id}' has no level {level}")


@dataclass(frozen=True, slots=True)
class BuilderHeroLevel:
    """Stats and upgrade requirements for a single Builder Base hero level."""

    level: int
    cost: int
    resource: BuilderResourceType
    upgrade_time_seconds: int
    hitpoints: int
    dps: float
    builder_hall_required: int


@dataclass(frozen=True, slots=True)
class BuilderHeroType:
    """Complete definition of a Builder Base hero (Battle Machine, Battle Copter)."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    resource: BuilderResourceType
    target_type: TargetType
    range_tiles: float
    movement_speed: int
    attack_speed_seconds: float
    unlock_level: int
    levels: tuple[BuilderHeroLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> BuilderHeroLevel:
        """Return stats for the requested Builder Base hero level."""
        for entry in self.levels:
            if entry.level == level:
                return entry
        raise KeyError(f"Builder Base hero '{self.id}' has no level {level}")


@dataclass(frozen=True, slots=True)
class BuilderHallLimits:
    """Per-entity unlock counts and level caps for a single Builder Hall level."""

    builder_hall_level: int
    buildings: dict[str, BuildingLimit]
    source: str
    fetched_at: str
    traps: dict[str, BuildingLimit] = field(default_factory=dict)
    heroes: dict[str, BuildingLimit] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class BuilderBaseData:
    """Aggregated validated Builder Base (Nachtwelt) game data."""

    buildings: dict[str, BuilderBuildingType]
    traps: dict[str, BuilderTrapType]
    troops: dict[str, BuilderTroopType]
    heroes: dict[str, BuilderHeroType]
    builder_hall_limits: dict[int, BuilderHallLimits]
