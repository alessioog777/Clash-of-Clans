"""Loaders for validated Clash of Clans Home Village JSON game data."""

import json
from pathlib import Path
from typing import Any

from cocdata.models import (
    BuildingLevel,
    BuildingLimit,
    BuildingType,
    DefenseStats,
    GameData,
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

DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        raise DataValidationError(f"{path.name}: top-level JSON value must be an object")
    return raw


def _parse_defense(raw: dict[str, Any] | None) -> DefenseStats | None:
    if raw is None:
        return None
    return DefenseStats(
        range_tiles=float(raw["range_tiles"]),
        min_range_tiles=float(raw.get("min_range_tiles", 0.0)),
        target_type=raw["target_type"],
        splash_damage=bool(raw["splash_damage"]),
        splash_radius_tiles=(
            None if raw.get("splash_radius_tiles") is None else float(raw["splash_radius_tiles"])
        ),
        attack_speed_seconds=float(raw["attack_speed_seconds"]),
    )


def _parse_building(raw: dict[str, Any]) -> BuildingType:
    footprint_raw = raw["footprint"]
    if not isinstance(footprint_raw, list) or len(footprint_raw) != 2:
        raise DataValidationError(f"{raw.get('id', '?')}: footprint must be a 2-element list")

    levels = tuple(
        BuildingLevel(
            level=int(lvl["level"]),
            cost=int(lvl["cost"]),
            resource=lvl["resource"],
            build_time_seconds=int(lvl["build_time_seconds"]),
            hitpoints=int(lvl["hitpoints"]),
            town_hall_required=int(lvl["town_hall_required"]),
            dps=None if lvl.get("dps") is None else float(lvl["dps"]),
            storage_capacity=(
                None if lvl.get("storage_capacity") is None else int(lvl["storage_capacity"])
            ),
            dark_elixir_capacity=(
                None
                if lvl.get("dark_elixir_capacity") is None
                else int(lvl["dark_elixir_capacity"])
            ),
            production_per_hour=(
                None
                if lvl.get("production_per_hour") is None
                else int(lvl["production_per_hour"])
            ),
            housing_space=None if lvl.get("housing_space") is None else int(lvl["housing_space"]),
            alt_resource=lvl.get("alt_resource"),
        )
        for lvl in raw["levels"]
    )

    building = BuildingType(
        id=str(raw["id"]),
        name=str(raw["name"]),
        category=raw["category"],
        footprint=(int(footprint_raw[0]), int(footprint_raw[1])),
        defense=_parse_defense(raw.get("defense")),
        levels=levels,
        source=str(raw["source"]),
        fetched_at=str(raw["fetched_at"]),
    )
    validate_building(building)
    return building


def _parse_troop(raw: dict[str, Any]) -> TroopType:
    levels = tuple(
        TroopLevel(
            level=int(lvl["level"]),
            hitpoints=int(lvl["hitpoints"]),
            dps=float(lvl["dps"]),
            research_cost=int(lvl["research_cost"]),
            research_resource=lvl["research_resource"],
            research_time_seconds=int(lvl["research_time_seconds"]),
            laboratory_required=int(lvl["laboratory_required"]),
        )
        for lvl in raw["levels"]
    )
    troop = TroopType(
        id=str(raw["id"]),
        name=str(raw["name"]),
        housing_space=int(raw["housing_space"]),
        movement_speed=int(raw["movement_speed"]),
        favorite_target=raw["favorite_target"],
        damage_multiplier_vs_favorite=float(raw.get("damage_multiplier_vs_favorite", 1.0)),
        range_tiles=float(raw["range_tiles"]),
        target_type=raw["target_type"],
        splash_damage=bool(raw["splash_damage"]),
        attack_speed_seconds=float(raw["attack_speed_seconds"]),
        barracks_required=int(raw["barracks_required"]),
        levels=levels,
        source=str(raw["source"]),
        fetched_at=str(raw["fetched_at"]),
    )
    validate_troop(troop)
    return troop


def load_buildings(data_dir: Path | None = None) -> dict[str, BuildingType]:
    """Load and validate all building definitions from ``buildings/*.json``."""
    base_dir = DEFAULT_DATA_DIR if data_dir is None else data_dir
    buildings_dir = base_dir / "buildings"
    if not buildings_dir.is_dir():
        raise DataValidationError(f"Buildings directory not found: {buildings_dir}")

    buildings: dict[str, BuildingType] = {}
    for path in sorted(buildings_dir.glob("*.json")):
        try:
            building = _parse_building(_read_json(path))
        except KeyError as exc:
            raise DataValidationError(f"{path.name}: missing required key {exc}") from exc
        if building.id in buildings:
            raise DataValidationError(f"Duplicate building id: {building.id}")
        buildings[building.id] = building

    if not buildings:
        raise DataValidationError(f"No building JSON files found in {buildings_dir}")
    return buildings


def load_troops(data_dir: Path | None = None) -> dict[str, TroopType]:
    """Load and validate all troop definitions from ``troops/*.json``."""
    base_dir = DEFAULT_DATA_DIR if data_dir is None else data_dir
    troops_dir = base_dir / "troops"
    if not troops_dir.is_dir():
        raise DataValidationError(f"Troops directory not found: {troops_dir}")

    troops: dict[str, TroopType] = {}
    for path in sorted(troops_dir.glob("*.json")):
        try:
            troop = _parse_troop(_read_json(path))
        except KeyError as exc:
            raise DataValidationError(f"{path.name}: missing required key {exc}") from exc
        if troop.id in troops:
            raise DataValidationError(f"Duplicate troop id: {troop.id}")
        troops[troop.id] = troop

    if not troops:
        raise DataValidationError(f"No troop JSON files found in {troops_dir}")
    return troops


def load_town_hall_limits(
    data_dir: Path | None = None,
    buildings: dict[str, BuildingType] | None = None,
) -> dict[int, TownHallLimits]:
    """Load and validate Town Hall limits from ``town_hall_limits/*.json``."""
    base_dir = DEFAULT_DATA_DIR if data_dir is None else data_dir
    limits_dir = base_dir / "town_hall_limits"
    if not limits_dir.is_dir():
        raise DataValidationError(f"Town Hall limits directory not found: {limits_dir}")

    limits: dict[int, TownHallLimits] = {}
    for path in sorted(limits_dir.glob("*.json")):
        raw = _read_json(path)
        try:
            th_level = int(raw["town_hall_level"])
            source = str(raw["source"])
            fetched_at = str(raw["fetched_at"])
            buildings_raw = raw["buildings"]
            parsed_buildings = {
                bid: BuildingLimit(
                    max_count=int(entry["max_count"]),
                    max_level=int(entry["max_level"]),
                )
                for bid, entry in buildings_raw.items()
            }
        except KeyError as exc:
            raise DataValidationError(f"{path.name}: missing required key {exc}") from exc

        if th_level in limits:
            raise DataValidationError(f"Duplicate Town Hall level in limits: {th_level}")
        limits[th_level] = TownHallLimits(
            town_hall_level=th_level,
            buildings=parsed_buildings,
            source=source,
            fetched_at=fetched_at,
        )

    validate_town_hall_limits(limits, buildings=buildings)
    return limits


def load_game_data(data_dir: Path | None = None) -> GameData:
    """Load and cross-validate all buildings, troops, and Town Hall limits."""
    base_dir = DEFAULT_DATA_DIR if data_dir is None else data_dir
    buildings = load_buildings(base_dir)
    troops = load_troops(base_dir)
    limits = load_town_hall_limits(base_dir, buildings=buildings)
    return GameData(
        buildings=buildings,
        troops=troops,
        town_hall_limits=limits,
    )
