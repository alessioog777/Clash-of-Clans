"""Strict loaders for validated Clash of Clans Home Village JSON game data."""

import json
import math
import re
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

_BUILDING_KEYS = frozenset(
    {"id", "name", "category", "footprint", "defense", "levels", "source", "fetched_at"}
)
_DEFENSE_KEYS = frozenset(
    {
        "range_tiles",
        "min_range_tiles",
        "target_type",
        "splash_damage",
        "splash_radius_tiles",
        "attack_speed_seconds",
    }
)
_BUILDING_LEVEL_KEYS = frozenset(
    {
        "level",
        "cost",
        "resource",
        "build_time_seconds",
        "hitpoints",
        "town_hall_required",
        "dps",
        "storage_capacity",
        "dark_elixir_capacity",
        "production_per_hour",
        "housing_space",
        "alt_resource",
    }
)
_TROOP_KEYS = frozenset(
    {
        "id",
        "name",
        "housing_space",
        "movement_speed",
        "favorite_target",
        "damage_multiplier_vs_favorite",
        "range_tiles",
        "target_type",
        "splash_damage",
        "attack_speed_seconds",
        "barracks_required",
        "levels",
        "source",
        "fetched_at",
    }
)
_TROOP_LEVEL_KEYS = frozenset(
    {
        "level",
        "hitpoints",
        "dps",
        "research_cost",
        "research_resource",
        "research_time_seconds",
        "laboratory_required",
    }
)
_TH_LIMITS_KEYS = frozenset({"town_hall_level", "source", "fetched_at", "buildings"})
_BUILDING_LIMIT_KEYS = frozenset({"max_count", "max_level"})


def _read_json(path: Path) -> dict[str, Any]:
    def _reject_constant(value: str) -> Any:
        raise DataValidationError(f"{path.name}: invalid JSON constant '{value}'")

    def _parse_finite_float(raw_value: str) -> float:
        value = float(raw_value)
        if not math.isfinite(value):
            raise DataValidationError(f"{path.name}: non-finite JSON number '{raw_value}'")
        return value

    def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise DataValidationError(f"{path.name}: duplicate JSON key '{key}'")
            result[key] = value
        return result

    try:
        with path.open("r", encoding="utf-8") as handle:
            raw = json.load(
                handle,
                parse_constant=_reject_constant,
                parse_float=_parse_finite_float,
                object_pairs_hook=_reject_duplicate_keys,
            )
    except UnicodeDecodeError as exc:
        raise DataValidationError(f"{path.name}: file is not valid UTF-8: {exc.reason}") from exc
    except RecursionError as exc:
        raise DataValidationError(f"{path.name}: JSON nesting depth exceeded") from exc
    except json.JSONDecodeError as exc:
        raise DataValidationError(f"{path.name}: invalid JSON: {exc.msg}") from exc
    if not isinstance(raw, dict):
        raise DataValidationError(f"{path.name}: top-level JSON value must be an object")
    return raw


def _reject_unknown_keys(raw: dict[str, Any], allowed: frozenset[str], ctx: str) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise DataValidationError(f"{ctx}: unknown key(s): {', '.join(unknown)}")


def _require_key(raw: dict[str, Any], key: str, ctx: str) -> Any:
    if key not in raw:
        raise DataValidationError(f"{ctx}: missing required key '{key}'")
    return raw[key]


def _require_str(raw: dict[str, Any], key: str, ctx: str) -> str:
    val = _require_key(raw, key, ctx)
    if not isinstance(val, str):
        raise DataValidationError(f"{ctx}: '{key}' must be a string, got {type(val).__name__}")
    return val


def _optional_str(raw: dict[str, Any], key: str, ctx: str) -> str | None:
    val = raw.get(key)
    if val is None:
        return None
    if not isinstance(val, str):
        raise DataValidationError(
            f"{ctx}: '{key}' must be a string or null, got {type(val).__name__}"
        )
    return val


def _require_int(raw: dict[str, Any], key: str, ctx: str) -> int:
    val = _require_key(raw, key, ctx)
    if type(val) is not int:
        raise DataValidationError(f"{ctx}: '{key}' must be an integer, got {type(val).__name__}")
    return val


def _optional_int(raw: dict[str, Any], key: str, ctx: str) -> int | None:
    val = raw.get(key)
    if val is None:
        return None
    if type(val) is not int:
        raise DataValidationError(
            f"{ctx}: '{key}' must be an integer or null, got {type(val).__name__}"
        )
    return val


def _require_number(raw: dict[str, Any], key: str, ctx: str) -> float:
    val = _require_key(raw, key, ctx)
    if type(val) not in (int, float):
        raise DataValidationError(f"{ctx}: '{key}' must be a number, got {type(val).__name__}")
    return float(val)


def _optional_number(
    raw: dict[str, Any],
    key: str,
    ctx: str,
    default: float | None = None,
) -> float | None:
    if key not in raw or raw[key] is None:
        return default
    val = raw[key]
    if type(val) not in (int, float):
        raise DataValidationError(
            f"{ctx}: '{key}' must be a number or null, got {type(val).__name__}"
        )
    return float(val)


def _require_bool(raw: dict[str, Any], key: str, ctx: str) -> bool:
    val = _require_key(raw, key, ctx)
    if type(val) is not bool:
        raise DataValidationError(f"{ctx}: '{key}' must be a boolean, got {type(val).__name__}")
    return val


def _require_list(raw: dict[str, Any], key: str, ctx: str) -> list[Any]:
    val = _require_key(raw, key, ctx)
    if not isinstance(val, list):
        raise DataValidationError(f"{ctx}: '{key}' must be a list, got {type(val).__name__}")
    return val


def _require_dict(raw: dict[str, Any], key: str, ctx: str) -> dict[str, Any]:
    val = _require_key(raw, key, ctx)
    if not isinstance(val, dict):
        raise DataValidationError(f"{ctx}: '{key}' must be an object, got {type(val).__name__}")
    return val


def _parse_defense(raw: Any, ctx: str) -> DefenseStats | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise DataValidationError(
            f"{ctx}: 'defense' must be an object or null, got {type(raw).__name__}"
        )
    def_ctx = f"{ctx}.defense"
    _reject_unknown_keys(raw, _DEFENSE_KEYS, def_ctx)
    min_range = _optional_number(raw, "min_range_tiles", def_ctx, default=0.0)
    assert min_range is not None
    return DefenseStats(
        range_tiles=_require_number(raw, "range_tiles", def_ctx),
        min_range_tiles=min_range,
        target_type=_require_str(raw, "target_type", def_ctx),  # type: ignore[arg-type]
        splash_damage=_require_bool(raw, "splash_damage", def_ctx),
        splash_radius_tiles=_optional_number(raw, "splash_radius_tiles", def_ctx),
        attack_speed_seconds=_require_number(raw, "attack_speed_seconds", def_ctx),
    )


def _parse_building_level(raw: Any, ctx: str) -> BuildingLevel:
    if not isinstance(raw, dict):
        raise DataValidationError(f"{ctx}: level entry must be an object, got {type(raw).__name__}")
    _reject_unknown_keys(raw, _BUILDING_LEVEL_KEYS, ctx)
    return BuildingLevel(
        level=_require_int(raw, "level", ctx),
        cost=_require_int(raw, "cost", ctx),
        resource=_require_str(raw, "resource", ctx),  # type: ignore[arg-type]
        build_time_seconds=_require_int(raw, "build_time_seconds", ctx),
        hitpoints=_require_int(raw, "hitpoints", ctx),
        town_hall_required=_require_int(raw, "town_hall_required", ctx),
        dps=_optional_number(raw, "dps", ctx),
        storage_capacity=_optional_int(raw, "storage_capacity", ctx),
        dark_elixir_capacity=_optional_int(raw, "dark_elixir_capacity", ctx),
        production_per_hour=_optional_int(raw, "production_per_hour", ctx),
        housing_space=_optional_int(raw, "housing_space", ctx),
        alt_resource=_optional_str(raw, "alt_resource", ctx),  # type: ignore[arg-type]
    )


def _parse_building(raw: dict[str, Any], filename: str) -> BuildingType:
    _reject_unknown_keys(raw, _BUILDING_KEYS, filename)
    footprint_raw = _require_list(raw, "footprint", filename)
    if len(footprint_raw) != 2 or any(type(dim) is not int for dim in footprint_raw):
        raise DataValidationError(f"{filename}: 'footprint' must be a 2-element list of integers")

    levels_raw = _require_list(raw, "levels", filename)
    levels = tuple(
        _parse_building_level(entry, f"{filename}.levels[{idx}]")
        for idx, entry in enumerate(levels_raw)
    )

    building = BuildingType(
        id=_require_str(raw, "id", filename),
        name=_require_str(raw, "name", filename),
        category=_require_str(raw, "category", filename),  # type: ignore[arg-type]
        footprint=(footprint_raw[0], footprint_raw[1]),
        defense=_parse_defense(raw.get("defense"), filename),
        levels=levels,
        source=_require_str(raw, "source", filename),
        fetched_at=_require_str(raw, "fetched_at", filename),
    )
    try:
        validate_building(building)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return building


def _parse_troop_level(raw: Any, ctx: str) -> TroopLevel:
    if not isinstance(raw, dict):
        raise DataValidationError(f"{ctx}: level entry must be an object, got {type(raw).__name__}")
    _reject_unknown_keys(raw, _TROOP_LEVEL_KEYS, ctx)
    return TroopLevel(
        level=_require_int(raw, "level", ctx),
        hitpoints=_require_int(raw, "hitpoints", ctx),
        dps=_require_number(raw, "dps", ctx),
        research_cost=_require_int(raw, "research_cost", ctx),
        research_resource=_require_str(raw, "research_resource", ctx),  # type: ignore[arg-type]
        research_time_seconds=_require_int(raw, "research_time_seconds", ctx),
        laboratory_required=_require_int(raw, "laboratory_required", ctx),
    )


def _parse_troop(raw: dict[str, Any], filename: str) -> TroopType:
    _reject_unknown_keys(raw, _TROOP_KEYS, filename)
    levels_raw = _require_list(raw, "levels", filename)
    levels = tuple(
        _parse_troop_level(entry, f"{filename}.levels[{idx}]")
        for idx, entry in enumerate(levels_raw)
    )
    mult = _optional_number(raw, "damage_multiplier_vs_favorite", filename, default=1.0)
    assert mult is not None
    troop = TroopType(
        id=_require_str(raw, "id", filename),
        name=_require_str(raw, "name", filename),
        housing_space=_require_int(raw, "housing_space", filename),
        movement_speed=_require_int(raw, "movement_speed", filename),
        favorite_target=_require_str(raw, "favorite_target", filename),  # type: ignore[arg-type]
        damage_multiplier_vs_favorite=mult,
        range_tiles=_require_number(raw, "range_tiles", filename),
        target_type=_require_str(raw, "target_type", filename),  # type: ignore[arg-type]
        splash_damage=_require_bool(raw, "splash_damage", filename),
        attack_speed_seconds=_require_number(raw, "attack_speed_seconds", filename),
        barracks_required=_require_int(raw, "barracks_required", filename),
        levels=levels,
        source=_require_str(raw, "source", filename),
        fetched_at=_require_str(raw, "fetched_at", filename),
    )
    try:
        validate_troop(troop)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return troop


def load_buildings(data_dir: Path | None = None) -> dict[str, BuildingType]:
    """Load and validate all building definitions from ``buildings/*.json``."""
    base_dir = DEFAULT_DATA_DIR if data_dir is None else data_dir
    buildings_dir = base_dir / "buildings"
    if not buildings_dir.is_dir():
        raise DataValidationError(f"Buildings directory not found: {buildings_dir}")

    buildings: dict[str, BuildingType] = {}
    for path in sorted(buildings_dir.glob("*.json")):
        building = _parse_building(_read_json(path), path.name)
        if building.id in buildings:
            raise DataValidationError(f"{path.name}: duplicate building id '{building.id}'")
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
        troop = _parse_troop(_read_json(path), path.name)
        if troop.id in troops:
            raise DataValidationError(f"{path.name}: duplicate troop id '{troop.id}'")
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
    filenames_by_th: dict[int, str] = {}
    for path in sorted(limits_dir.glob("*.json")):
        raw = _read_json(path)
        _reject_unknown_keys(raw, _TH_LIMITS_KEYS, path.name)
        th_level = _require_int(raw, "town_hall_level", path.name)
        name_match = re.fullmatch(r"th(\d+)\.json", path.name)
        if name_match is not None:
            expected_from_name = int(name_match.group(1))
            if th_level != expected_from_name:
                raise DataValidationError(
                    f"{path.name}: town_hall_level {th_level} does not match filename "
                    f"(expected {expected_from_name})"
                )
        source = _require_str(raw, "source", path.name)
        fetched_at = _require_str(raw, "fetched_at", path.name)
        buildings_raw = _require_dict(raw, "buildings", path.name)

        parsed_buildings: dict[str, BuildingLimit] = {}
        for bid, entry in buildings_raw.items():
            entry_ctx = f"{path.name}.buildings.{bid}"
            if not isinstance(entry, dict):
                raise DataValidationError(
                    f"{entry_ctx}: building limit must be an object, got {type(entry).__name__}"
                )
            _reject_unknown_keys(entry, _BUILDING_LIMIT_KEYS, entry_ctx)
            parsed_buildings[bid] = BuildingLimit(
                max_count=_require_int(entry, "max_count", entry_ctx),
                max_level=_require_int(entry, "max_level", entry_ctx),
            )

        if th_level in limits:
            raise DataValidationError(f"{path.name}: duplicate Town Hall level {th_level}")
        filenames_by_th[th_level] = path.name
        limits[th_level] = TownHallLimits(
            town_hall_level=th_level,
            buildings=parsed_buildings,
            source=source,
            fetched_at=fetched_at,
        )

    try:
        validate_town_hall_limits(limits, buildings=buildings)
    except DataValidationError as exc:
        message = str(exc)
        match = re.match(r"^TH(\d+)\b(.*)$", message)
        if match:
            filename = filenames_by_th.get(int(match.group(1)))
            if filename is not None:
                raise DataValidationError(f"{filename}{match.group(2)}") from exc
        gap_match = re.search(r"got (\d+)\)$", message)
        if gap_match:
            filename = filenames_by_th.get(int(gap_match.group(1)))
            if filename is not None:
                raise DataValidationError(f"{filename}: {message}") from exc
        raise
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
