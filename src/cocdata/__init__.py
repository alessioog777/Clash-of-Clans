"""Validated Clash of Clans Home Village game data tables and loader."""

from cocdata.loader import (
    DEFAULT_DATA_DIR,
    load_buildings,
    load_game_data,
    load_town_hall_limits,
    load_troops,
)
from cocdata.models import (
    BuildingCategory,
    BuildingLevel,
    BuildingLimit,
    BuildingType,
    DefenseStats,
    FavoriteTarget,
    GameData,
    ResourceType,
    TargetType,
    TownHallLimits,
    TroopLevel,
    TroopType,
)
from cocdata.validation import (
    DataValidationError,
    validate_building,
    validate_town_hall_limits,
    validate_troop,
)

__all__ = [
    "DEFAULT_DATA_DIR",
    "BuildingCategory",
    "BuildingLevel",
    "BuildingLimit",
    "BuildingType",
    "DataValidationError",
    "DefenseStats",
    "FavoriteTarget",
    "GameData",
    "ResourceType",
    "TargetType",
    "TownHallLimits",
    "TroopLevel",
    "TroopType",
    "load_buildings",
    "load_game_data",
    "load_town_hall_limits",
    "load_troops",
    "validate_building",
    "validate_town_hall_limits",
    "validate_troop",
]
