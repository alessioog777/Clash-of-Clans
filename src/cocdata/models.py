"""Typed models for Clash of Clans Home Village game data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from cocdata.army_models import (
        ArmyMetaCatalog,
        HeroEquipmentType,
        PetType,
        SiegeMachineType,
        SpellType,
    )

ResourceType = Literal["gold", "elixir", "dark_elixir", "gems"]
BuildingCategory = Literal["town_hall", "resource", "defense", "army", "wall", "other"]
TargetType = Literal["ground", "air", "ground_and_air"]
FavoriteTarget = Literal["any", "defenses", "resources", "walls", "heroes"]
TroopKind = Literal["elixir", "dark_elixir", "super"]


@dataclass(frozen=True, slots=True)
class DefenseStats:
    """Combat properties shared across all levels of a defensive building."""

    range_tiles: float
    min_range_tiles: float
    target_type: TargetType
    splash_damage: bool
    splash_radius_tiles: float | None
    attack_speed_seconds: float | None


@dataclass(frozen=True, slots=True)
class TownHallWeaponLevel:
    """Stats and upgrade requirements for a single Town Hall weapon level."""

    level: int
    cost: int
    resource: ResourceType
    build_time_seconds: int
    hitpoints: int
    dps: float
    death_damage: int = 0


@dataclass(frozen=True, slots=True)
class TownHallWeapon:
    """Built-in Town Hall weapon (Giga Tesla, Giga Inferno, Inferno Artillery)."""

    town_hall_level: int
    id: str
    name: str
    name_de: str
    name_de_verified: bool
    dps: float
    range_tiles: float
    target_type: TargetType
    targets: int
    death_damage: int
    source: str
    fetched_at: str
    name_de_source: str | None = None
    levels: tuple[TownHallWeaponLevel, ...] = ()

    def get_level(self, level: int) -> TownHallWeaponLevel:
        """Return stats for a 1-based Town Hall weapon level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"TownHallWeapon '{self.id}' has no level {level}")
        return self.levels[level - 1]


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
    unlocked_hero: str | None = None
    hero_slots: int | None = None
    hero_level_caps: dict[str, int] | None = None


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
    name_de: str = ""
    name_de_verified: bool = False
    name_de_source: str | None = None
    gem_priced: bool = False
    weapons: tuple[TownHallWeapon, ...] = ()

    def get_level(self, level: int) -> BuildingLevel:
        """Return stats for a 1-based building level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Building '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class TrapLevel:
    """Stats and upgrade requirements for a single Home Village trap level."""

    level: int
    cost: int
    resource: ResourceType
    build_time_seconds: int
    town_hall_required: int
    damage: int | None = None
    spring_capacity: int | None = None
    spawned_units: int | None = None
    duration_seconds: float | None = None


@dataclass(frozen=True, slots=True)
class TrapType:
    """Complete definition of a Home Village trap type."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    footprint: tuple[int, int]
    target_type: TargetType
    trigger_radius_tiles: float
    levels: tuple[TrapLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> TrapLevel:
        """Return stats for a 1-based trap level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Trap '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class HeroLevel:
    """Stats and upgrade requirements for a single Home Village hero level."""

    level: int
    cost: int
    resource: ResourceType
    upgrade_time_seconds: int
    hitpoints: int
    dps: float
    hero_hall_required: int
    town_hall_required: int


@dataclass(frozen=True, slots=True)
class HeroType:
    """Complete definition of a Home Village hero."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    resource: ResourceType
    target_type: TargetType
    range_tiles: float
    movement_speed: int
    attack_speed_seconds: float
    levels: tuple[HeroLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> HeroLevel:
        """Return stats for a 1-based hero level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Hero '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class TroopLevel:
    """Stats and Laboratory research requirements for a single troop level.

    Training is instant and free since the March 2025 "Clash Anytime" update,
    so training cost and time fields are intentionally omitted.
    """

    level: int
    hitpoints: int
    dps: float
    research_cost: int
    research_resource: ResourceType
    research_time_seconds: int
    laboratory_required: int
    healing_per_second: float | None = None


@dataclass(frozen=True, slots=True)
class TroopType:
    """Complete definition of a Home Village troop (Elixir, Dark Elixir, or Super)."""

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
    name_de: str = ""
    name_de_verified: bool = False
    name_de_source: str | None = None
    troop_kind: TroopKind = "elixir"
    is_super: bool = False
    base_troop: str | None = None
    min_base_level: int | None = None
    boost_cost: int | None = None
    boost_resource: ResourceType | None = None
    unlock_town_hall: int = 1
    dark_barracks_required: int | None = None

    def get_level(self, level: int) -> TroopLevel:
        """Return stats for the requested troop level."""
        for entry in self.levels:
            if entry.level == level:
                return entry
        raise KeyError(f"Troop '{self.id}' has no level {level}")


@dataclass(frozen=True, slots=True)
class BuildingLimit:
    """Allowed count and maximum level at a given Town Hall level."""

    max_count: int
    max_level: int


@dataclass(frozen=True, slots=True)
class TownHallLimits:
    """Per-entity unlock counts and level caps for a single Town Hall level."""

    town_hall_level: int
    buildings: dict[str, BuildingLimit]
    source: str
    fetched_at: str
    traps: dict[str, BuildingLimit] = field(default_factory=dict)
    heroes: dict[str, BuildingLimit] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class GameData:
    """Aggregated validated Home Village game data."""

    buildings: dict[str, BuildingType]
    troops: dict[str, TroopType]
    town_hall_limits: dict[int, TownHallLimits]
    traps: dict[str, TrapType] = field(default_factory=dict)
    heroes: dict[str, HeroType] = field(default_factory=dict)
    siege_machines: dict[str, SiegeMachineType] = field(default_factory=dict)
    spells: dict[str, SpellType] = field(default_factory=dict)
    pets: dict[str, PetType] = field(default_factory=dict)
    hero_equipment: dict[str, HeroEquipmentType] = field(default_factory=dict)
    army_meta: ArmyMetaCatalog | None = None
