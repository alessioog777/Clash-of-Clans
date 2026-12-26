"""Typed models for Clash of Clans Home Village army entities and meta presets.

Note on the March 2025 "Clash Anytime" update: troop, spell, and siege training
is instant and free in the live game, so training cost and training time fields
are intentionally omitted (only Laboratory / Pet House / Blacksmith upgrade
costs and times are modeled).
"""

from dataclasses import dataclass
from typing import Literal

from cocdata.models import FavoriteTarget, ResourceType, TargetType

TroopKind = Literal["elixir", "dark_elixir", "super"]
SpellKind = Literal["elixir", "dark_elixir"]
EquipmentRarity = Literal["common", "epic", "legendary"]
EquipmentAbilityType = Literal["active", "passive"]
ArmyPurpose = Literal["farming", "war"]


@dataclass(frozen=True, slots=True)
class SiegeMachineLevel:
    """Stats and Laboratory research requirements for a single Siege Machine level."""

    level: int
    hitpoints: int
    dps: float
    research_cost: int
    research_resource: ResourceType
    research_time_seconds: int
    laboratory_required: int
    death_damage: int | None = None


@dataclass(frozen=True, slots=True)
class SiegeMachineType:
    """Complete definition of a Home Village Siege Machine."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    housing_space: int
    movement_speed: int
    favorite_target: FavoriteTarget
    target_type: TargetType
    workshop_required: int
    unlock_town_hall: int
    levels: tuple[SiegeMachineLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> SiegeMachineLevel:
        """Return stats for a 1-based Siege Machine level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Siege Machine '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class SpellLevel:
    """Stats and Laboratory research requirements for a single Spell level."""

    level: int
    research_cost: int
    research_resource: ResourceType
    research_time_seconds: int
    laboratory_required: int
    damage: float | None = None
    total_healing: float | None = None
    duration_seconds: float | None = None
    hitpoints: int | None = None


@dataclass(frozen=True, slots=True)
class SpellType:
    """Complete definition of a Home Village Spell (Elixir or Dark Elixir)."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    spell_kind: SpellKind
    housing_space: int
    radius_tiles: float
    spell_factory_required: int
    unlock_town_hall: int
    levels: tuple[SpellLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> SpellLevel:
        """Return stats for a 1-based Spell level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Spell '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class PetLevel:
    """Stats and Pet House upgrade requirements for a single Hero Pet level."""

    level: int
    hitpoints: int
    dps: float
    upgrade_cost: int
    upgrade_resource: ResourceType
    upgrade_time_seconds: int
    pet_house_required: int
    healing_per_second: float | None = None


@dataclass(frozen=True, slots=True)
class PetType:
    """Complete definition of a Home Village Hero Pet."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    movement_speed: int
    target_type: TargetType
    range_tiles: float
    attack_speed_seconds: float
    pet_house_required: int
    unlock_town_hall: int
    levels: tuple[PetLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> PetLevel:
        """Return stats for a 1-based Pet level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Pet '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class HeroEquipmentLevel:
    """Ore upgrade costs and Blacksmith requirement for a single Hero Equipment level."""

    level: int
    shiny_ore: int
    glowy_ore: int
    starry_ore: int
    blacksmith_required: int


@dataclass(frozen=True, slots=True)
class HeroEquipmentType:
    """Complete definition of a Home Village Hero Equipment item."""

    id: str
    name: str
    name_de: str
    name_de_verified: bool
    hero_id: str
    rarity: EquipmentRarity
    ability_type: EquipmentAbilityType
    blacksmith_required: int
    unlock_town_hall: int
    levels: tuple[HeroEquipmentLevel, ...]
    source: str
    fetched_at: str
    name_de_source: str | None = None

    def get_level(self, level: int) -> HeroEquipmentLevel:
        """Return ore costs and Blacksmith requirement for a 1-based Equipment level."""
        if level < 1 or level > len(self.levels):
            raise KeyError(f"Hero Equipment '{self.id}' has no level {level}")
        return self.levels[level - 1]


@dataclass(frozen=True, slots=True)
class ArmyMetaComposition:
    """A community-recommended farming or war army composition for a Town Hall."""

    id: str
    name: str
    town_hall_level: int
    purpose: ArmyPurpose
    is_community_recommendation: bool
    troops: dict[str, int]
    spells: dict[str, int]
    siege_machine: str | None
    heroes: dict[str, tuple[str, ...]]
    notes: str
    source: str
    fetched_at: str


@dataclass(frozen=True, slots=True)
class ArmyMetaCatalog:
    """Curated collection of community-recommended meta armies."""

    disclaimer: str
    armies: tuple[ArmyMetaComposition, ...]
