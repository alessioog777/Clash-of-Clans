"""Strict loaders for Clash of Clans Builder Base (Nachtwelt) JSON game data."""

import re
from pathlib import Path
from typing import Any

from cocdata._json_utils import (
    optional_bool,
    optional_int,
    optional_number,
    optional_str,
    read_json,
    reject_unknown_keys,
    require_dict,
    require_int,
    require_list,
    require_number,
    require_str,
)
from cocdata._parsers import parse_limit_map
from cocdata.builder_base_models import (
    BuilderBaseData,
    BuilderBuildingLevel,
    BuilderBuildingType,
    BuilderHallLimits,
    BuilderHeroLevel,
    BuilderHeroType,
    BuilderTrapLevel,
    BuilderTrapType,
    BuilderTroopLevel,
    BuilderTroopType,
)
from cocdata.builder_base_validation import (
    validate_builder_building,
    validate_builder_hall_limits,
    validate_builder_hero,
    validate_builder_trap,
    validate_builder_troop,
    validate_unique_builder_german_names,
)
from cocdata.loader import DEFAULT_DATA_DIR
from cocdata.validation import DataValidationError

DEFAULT_BUILDER_BASE_DATA_DIR = DEFAULT_DATA_DIR / "builder_base"

_BB_BUILDING_KEYS = frozenset(
    {
        "id",
        "name",
        "name_de",
        "name_de_verified",
        "name_de_source",
        "category",
        "footprint",
        "levels",
        "source",
        "fetched_at",
    }
)
_BB_BUILDING_LEVEL_KEYS = frozenset(
    {
        "level",
        "cost",
        "resource",
        "build_time_seconds",
        "hitpoints",
        "builder_hall_required",
        "dps",
        "storage_capacity",
        "production_per_hour",
        "alt_resource",
    }
)
_BB_TRAP_KEYS = frozenset(
    {
        "id",
        "name",
        "name_de",
        "name_de_verified",
        "name_de_source",
        "footprint",
        "target_type",
        "levels",
        "source",
        "fetched_at",
    }
)
_BB_TRAP_LEVEL_KEYS = frozenset(
    {
        "level",
        "cost",
        "resource",
        "build_time_seconds",
        "builder_hall_required",
        "damage",
        "spring_capacity",
    }
)
_BB_TROOP_KEYS = frozenset(
    {
        "id",
        "name",
        "name_de",
        "name_de_verified",
        "name_de_source",
        "spring_weight",
        "movement_speed",
        "range_tiles",
        "target_type",
        "attack_speed_seconds",
        "builder_barracks_required",
        "unlock_level",
        "levels",
        "source",
        "fetched_at",
    }
)
_BB_TROOP_LEVEL_KEYS = frozenset(
    {
        "level",
        "hitpoints",
        "dps",
        "units_per_camp",
        "research_cost",
        "research_resource",
        "research_time_seconds",
        "star_laboratory_required",
    }
)
_BB_HERO_KEYS = frozenset(
    {
        "id",
        "name",
        "name_de",
        "name_de_verified",
        "name_de_source",
        "resource",
        "target_type",
        "range_tiles",
        "movement_speed",
        "attack_speed_seconds",
        "unlock_level",
        "levels",
        "source",
        "fetched_at",
    }
)
_BB_HERO_LEVEL_KEYS = frozenset(
    {
        "level",
        "cost",
        "resource",
        "upgrade_time_seconds",
        "hitpoints",
        "dps",
        "builder_hall_required",
    }
)
_BH_LIMITS_KEYS = frozenset(
    {"builder_hall_level", "source", "fetched_at", "buildings", "traps", "heroes"}
)


def _parse_footprint(raw: dict[str, Any], filename: str) -> tuple[int, int]:
    fp = require_list(raw, "footprint", filename)
    if len(fp) != 2 or any(type(dim) is not int for dim in fp):
        raise DataValidationError(f"{filename}: 'footprint' must be a 2-element list of integers")
    return (fp[0], fp[1])


def _parse_builder_building(raw: dict[str, Any], filename: str) -> BuilderBuildingType:
    reject_unknown_keys(raw, _BB_BUILDING_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _BB_BUILDING_LEVEL_KEYS, ctx)
        levels.append(
            BuilderBuildingLevel(
                level=require_int(entry, "level", ctx),
                cost=require_int(entry, "cost", ctx),
                resource=require_str(entry, "resource", ctx),  # type: ignore[arg-type]
                build_time_seconds=require_int(entry, "build_time_seconds", ctx),
                hitpoints=require_int(entry, "hitpoints", ctx),
                builder_hall_required=require_int(entry, "builder_hall_required", ctx),
                dps=optional_number(entry, "dps", ctx),
                storage_capacity=optional_int(entry, "storage_capacity", ctx),
                production_per_hour=optional_int(entry, "production_per_hour", ctx),
                alt_resource=optional_str(entry, "alt_resource", ctx),  # type: ignore[arg-type]
            )
        )
    bldg = BuilderBuildingType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        category=require_str(raw, "category", filename),  # type: ignore[arg-type]
        footprint=_parse_footprint(raw, filename),
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_builder_building(bldg)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return bldg


def _parse_builder_trap(raw: dict[str, Any], filename: str) -> BuilderTrapType:
    reject_unknown_keys(raw, _BB_TRAP_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _BB_TRAP_LEVEL_KEYS, ctx)
        levels.append(
            BuilderTrapLevel(
                level=require_int(entry, "level", ctx),
                cost=require_int(entry, "cost", ctx),
                resource=require_str(entry, "resource", ctx),  # type: ignore[arg-type]
                build_time_seconds=require_int(entry, "build_time_seconds", ctx),
                builder_hall_required=require_int(entry, "builder_hall_required", ctx),
                damage=optional_int(entry, "damage", ctx),
                spring_capacity=optional_int(entry, "spring_capacity", ctx),
            )
        )
    trap = BuilderTrapType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        footprint=_parse_footprint(raw, filename),
        target_type=require_str(raw, "target_type", filename),  # type: ignore[arg-type]
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_builder_trap(trap)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return trap


def _parse_builder_troop(raw: dict[str, Any], filename: str) -> BuilderTroopType:
    reject_unknown_keys(raw, _BB_TROOP_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _BB_TROOP_LEVEL_KEYS, ctx)
        levels.append(
            BuilderTroopLevel(
                level=require_int(entry, "level", ctx),
                hitpoints=require_int(entry, "hitpoints", ctx),
                dps=require_number(entry, "dps", ctx),
                units_per_camp=require_int(entry, "units_per_camp", ctx),
                research_cost=require_int(entry, "research_cost", ctx),
                research_resource=require_str(entry, "research_resource", ctx),  # type: ignore[arg-type]
                research_time_seconds=require_int(entry, "research_time_seconds", ctx),
                star_laboratory_required=require_int(entry, "star_laboratory_required", ctx),
            )
        )
    troop = BuilderTroopType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        spring_weight=require_int(raw, "spring_weight", filename),
        movement_speed=require_int(raw, "movement_speed", filename),
        range_tiles=require_number(raw, "range_tiles", filename),
        target_type=require_str(raw, "target_type", filename),  # type: ignore[arg-type]
        attack_speed_seconds=require_number(raw, "attack_speed_seconds", filename),
        builder_barracks_required=require_int(raw, "builder_barracks_required", filename),
        unlock_level=require_int(raw, "unlock_level", filename),
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_builder_troop(troop)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return troop


def _parse_builder_hero(raw: dict[str, Any], filename: str) -> BuilderHeroType:
    reject_unknown_keys(raw, _BB_HERO_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _BB_HERO_LEVEL_KEYS, ctx)
        levels.append(
            BuilderHeroLevel(
                level=require_int(entry, "level", ctx),
                cost=require_int(entry, "cost", ctx),
                resource=require_str(entry, "resource", ctx),  # type: ignore[arg-type]
                upgrade_time_seconds=require_int(entry, "upgrade_time_seconds", ctx),
                hitpoints=require_int(entry, "hitpoints", ctx),
                dps=require_number(entry, "dps", ctx),
                builder_hall_required=require_int(entry, "builder_hall_required", ctx),
            )
        )
    hero = BuilderHeroType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        resource=require_str(raw, "resource", filename),  # type: ignore[arg-type]
        target_type=require_str(raw, "target_type", filename),  # type: ignore[arg-type]
        range_tiles=require_number(raw, "range_tiles", filename),
        movement_speed=require_int(raw, "movement_speed", filename),
        attack_speed_seconds=require_number(raw, "attack_speed_seconds", filename),
        unlock_level=require_int(raw, "unlock_level", filename),
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_builder_hero(hero)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return hero


def _load_bb_collection(
    data_dir: Path | None, folder: str, label: str, parser: Any
) -> dict[str, Any]:
    base_dir = DEFAULT_BUILDER_BASE_DATA_DIR if data_dir is None else data_dir
    target_dir = base_dir / folder
    if not target_dir.is_dir():
        raise DataValidationError(f"Builder Base {label} directory not found: {target_dir}")
    items: dict[str, Any] = {}
    for path in sorted(target_dir.glob("*.json")):
        item = parser(read_json(path), path.name)
        if item.id in items:
            raise DataValidationError(f"{path.name}: duplicate Builder Base id '{item.id}'")
        items[item.id] = item
    if not items:
        raise DataValidationError(f"No Builder Base {label} JSON files found in {target_dir}")
    return items


def load_builder_buildings(data_dir: Path | None = None) -> dict[str, BuilderBuildingType]:
    """Load and validate all Builder Base buildings from ``builder_base/buildings/*.json``."""
    return _load_bb_collection(data_dir, "buildings", "buildings", _parse_builder_building)


def load_builder_traps(data_dir: Path | None = None) -> dict[str, BuilderTrapType]:
    """Load and validate all Builder Base traps from ``builder_base/traps/*.json``."""
    return _load_bb_collection(data_dir, "traps", "traps", _parse_builder_trap)


def load_builder_troops(data_dir: Path | None = None) -> dict[str, BuilderTroopType]:
    """Load and validate all Builder Base troops from ``builder_base/troops/*.json``."""
    return _load_bb_collection(data_dir, "troops", "troops", _parse_builder_troop)


def load_builder_heroes(data_dir: Path | None = None) -> dict[str, BuilderHeroType]:
    """Load and validate all Builder Base heroes from ``builder_base/heroes/*.json``."""
    return _load_bb_collection(data_dir, "heroes", "heroes", _parse_builder_hero)


def load_builder_hall_limits(
    data_dir: Path | None = None,
    buildings: dict[str, BuilderBuildingType] | None = None,
    *,
    traps: dict[str, BuilderTrapType] | None = None,
    heroes: dict[str, BuilderHeroType] | None = None,
) -> dict[int, BuilderHallLimits]:
    """Load and validate Builder Hall limits from ``builder_base/builder_hall_limits/*.json``."""
    base_dir = DEFAULT_BUILDER_BASE_DATA_DIR if data_dir is None else data_dir
    limits_dir = base_dir / "builder_hall_limits"
    if not limits_dir.is_dir():
        raise DataValidationError(f"Builder Hall limits directory not found: {limits_dir}")

    limits: dict[int, BuilderHallLimits] = {}
    for path in sorted(limits_dir.glob("*.json")):
        raw = read_json(path)
        reject_unknown_keys(raw, _BH_LIMITS_KEYS, path.name)
        bh_level = require_int(raw, "builder_hall_level", path.name)
        match = re.fullmatch(r"bh(\d+)\.json", path.name)
        if match is not None and bh_level != int(match.group(1)):
            raise DataValidationError(
                f"{path.name}: builder_hall_level {bh_level} does not match filename "
                f"(expected {int(match.group(1))})"
            )
        if bh_level in limits:
            raise DataValidationError(f"{path.name}: duplicate Builder Hall level {bh_level}")
        limits[bh_level] = BuilderHallLimits(
            builder_hall_level=bh_level,
            buildings=parse_limit_map(
                require_dict(raw, "buildings", path.name), path.name, "buildings"
            ),
            traps=parse_limit_map(require_dict(raw, "traps", path.name), path.name, "traps")
            if "traps" in raw
            else {},
            heroes=parse_limit_map(require_dict(raw, "heroes", path.name), path.name, "heroes")
            if "heroes" in raw
            else {},
            source=require_str(raw, "source", path.name),
            fetched_at=require_str(raw, "fetched_at", path.name),
        )
    validate_builder_hall_limits(limits, buildings=buildings, traps=traps, heroes=heroes)
    return limits


def load_builder_base_data(data_dir: Path | None = None) -> BuilderBaseData:
    """Load and cross-validate all Builder Base (Nachtwelt) data tables."""
    base_dir = DEFAULT_BUILDER_BASE_DATA_DIR if data_dir is None else data_dir
    buildings = load_builder_buildings(base_dir)
    traps = load_builder_traps(base_dir)
    troops = load_builder_troops(base_dir)
    heroes = load_builder_heroes(base_dir)
    validate_unique_builder_german_names(buildings, traps=traps, troops=troops, heroes=heroes)
    limits = load_builder_hall_limits(base_dir, buildings=buildings, traps=traps, heroes=heroes)
    return BuilderBaseData(
        buildings=buildings,
        traps=traps,
        troops=troops,
        heroes=heroes,
        builder_hall_limits=limits,
    )
