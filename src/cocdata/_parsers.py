"""Internal JSON-to-dataclass parsers for cocdata."""

from typing import Any

from cocdata._json_utils import (
    optional_bool,
    optional_int,
    optional_int_dict,
    optional_number,
    optional_str,
    reject_unknown_keys,
    require_bool,
    require_int,
    require_list,
    require_number,
    require_str,
)
from cocdata.models import (
    BuildingLevel,
    BuildingLimit,
    BuildingType,
    DefenseStats,
    HeroLevel,
    HeroType,
    TownHallWeapon,
    TownHallWeaponLevel,
    TrapLevel,
    TrapType,
    TroopLevel,
    TroopType,
)
from cocdata.validation import (
    DataValidationError,
    validate_building,
    validate_hero,
    validate_trap,
    validate_troop,
)

_BUILDING_KEYS = frozenset(
    "id name name_de name_de_verified name_de_source category footprint defense "
    "gem_priced weapons levels source fetched_at".split()
)
_DEFENSE_KEYS = frozenset(
    "range_tiles min_range_tiles target_type splash_damage splash_radius_tiles "
    "attack_speed_seconds".split()
)
_WEAPON_KEYS = frozenset(
    "town_hall_level id name name_de name_de_verified name_de_source dps range_tiles "
    "target_type targets death_damage levels source fetched_at".split()
)
_WEAPON_LEVEL_KEYS = frozenset(
    "level cost resource build_time_seconds hitpoints dps death_damage".split()
)
_BUILDING_LEVEL_KEYS = frozenset(
    "level cost resource build_time_seconds hitpoints town_hall_required dps "
    "storage_capacity dark_elixir_capacity production_per_hour housing_space "
    "alt_resource unlocked_hero hero_slots hero_level_caps".split()
)
_TRAP_KEYS = frozenset(
    "id name name_de name_de_verified name_de_source footprint target_type "
    "trigger_radius_tiles levels source fetched_at".split()
)
_TRAP_LEVEL_KEYS = frozenset(
    "level cost resource build_time_seconds town_hall_required damage "
    "spring_capacity spawned_units duration_seconds".split()
)
_HERO_KEYS = frozenset(
    "id name name_de name_de_verified name_de_source resource target_type "
    "range_tiles movement_speed attack_speed_seconds levels source fetched_at".split()
)
_HERO_LEVEL_KEYS = frozenset(
    "level cost resource upgrade_time_seconds hitpoints dps "
    "hero_hall_required town_hall_required".split()
)
_TROOP_KEYS = frozenset(
    "id name name_de name_de_verified name_de_source troop_kind is_super base_troop "
    "min_base_level boost_cost boost_resource unlock_town_hall dark_barracks_required "
    "housing_space movement_speed favorite_target damage_multiplier_vs_favorite "
    "range_tiles target_type splash_damage attack_speed_seconds barracks_required "
    "levels source fetched_at".split()
)
_TROOP_LEVEL_KEYS = frozenset(
    "level hitpoints dps research_cost research_resource research_time_seconds "
    "laboratory_required healing_per_second".split()
)
_BUILDING_LIMIT_KEYS = frozenset({"max_count", "max_level"})


def _parse_footprint(raw: dict[str, Any], filename: str) -> tuple[int, int]:
    fp = require_list(raw, "footprint", filename)
    if len(fp) != 2 or any(type(dim) is not int for dim in fp):
        raise DataValidationError(f"{filename}: 'footprint' must be a 2-element list of integers")
    return (fp[0], fp[1])


def _parse_defense(raw: Any, ctx: str) -> DefenseStats | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise DataValidationError(
            f"{ctx}: 'defense' must be an object or null, got {type(raw).__name__}"
        )
    def_ctx = f"{ctx}.defense"
    reject_unknown_keys(raw, _DEFENSE_KEYS, def_ctx)
    min_range = optional_number(raw, "min_range_tiles", def_ctx, default=0.0)
    assert min_range is not None
    return DefenseStats(
        range_tiles=require_number(raw, "range_tiles", def_ctx),
        min_range_tiles=min_range,
        target_type=require_str(raw, "target_type", def_ctx),  # type: ignore[arg-type]
        splash_damage=require_bool(raw, "splash_damage", def_ctx),
        splash_radius_tiles=optional_number(raw, "splash_radius_tiles", def_ctx),
        attack_speed_seconds=optional_number(raw, "attack_speed_seconds", def_ctx),
    )


def _parse_weapon_level(raw: Any, ctx: str) -> TownHallWeaponLevel:
    if not isinstance(raw, dict):
        raise DataValidationError(
            f"{ctx}: weapon level must be an object, got {type(raw).__name__}"
        )
    reject_unknown_keys(raw, _WEAPON_LEVEL_KEYS, ctx)
    dd = optional_int(raw, "death_damage", ctx)
    return TownHallWeaponLevel(
        level=require_int(raw, "level", ctx),
        cost=require_int(raw, "cost", ctx),
        resource=require_str(raw, "resource", ctx),  # type: ignore[arg-type]
        build_time_seconds=require_int(raw, "build_time_seconds", ctx),
        hitpoints=require_int(raw, "hitpoints", ctx),
        dps=require_number(raw, "dps", ctx),
        death_damage=0 if dd is None else dd,
    )


def _parse_weapon(raw: Any, ctx: str) -> TownHallWeapon:
    if not isinstance(raw, dict):
        raise DataValidationError(
            f"{ctx}: weapon entry must be an object, got {type(raw).__name__}"
        )
    reject_unknown_keys(raw, _WEAPON_KEYS, ctx)
    levels_raw = raw.get("levels")
    levels: tuple[TownHallWeaponLevel, ...] = ()
    if levels_raw is not None:
        if not isinstance(levels_raw, list):
            raise DataValidationError(f"{ctx}: 'levels' must be a list")
        levels = tuple(
            _parse_weapon_level(entry, f"{ctx}.levels[{idx}]")
            for idx, entry in enumerate(levels_raw)
        )
    return TownHallWeapon(
        town_hall_level=require_int(raw, "town_hall_level", ctx),
        id=require_str(raw, "id", ctx),
        name=require_str(raw, "name", ctx),
        name_de=optional_str(raw, "name_de", ctx) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", ctx, default=False),
        name_de_source=optional_str(raw, "name_de_source", ctx),
        dps=require_number(raw, "dps", ctx),
        range_tiles=require_number(raw, "range_tiles", ctx),
        target_type=require_str(raw, "target_type", ctx),  # type: ignore[arg-type]
        targets=require_int(raw, "targets", ctx),
        death_damage=require_int(raw, "death_damage", ctx),
        source=require_str(raw, "source", ctx),
        fetched_at=require_str(raw, "fetched_at", ctx),
        levels=levels,
    )


def _parse_building_level(raw: Any, ctx: str) -> BuildingLevel:
    if not isinstance(raw, dict):
        raise DataValidationError(f"{ctx}: level entry must be an object, got {type(raw).__name__}")
    reject_unknown_keys(raw, _BUILDING_LEVEL_KEYS, ctx)
    return BuildingLevel(
        level=require_int(raw, "level", ctx),
        cost=require_int(raw, "cost", ctx),
        resource=require_str(raw, "resource", ctx),  # type: ignore[arg-type]
        build_time_seconds=require_int(raw, "build_time_seconds", ctx),
        hitpoints=require_int(raw, "hitpoints", ctx),
        town_hall_required=require_int(raw, "town_hall_required", ctx),
        dps=optional_number(raw, "dps", ctx),
        storage_capacity=optional_int(raw, "storage_capacity", ctx),
        dark_elixir_capacity=optional_int(raw, "dark_elixir_capacity", ctx),
        production_per_hour=optional_int(raw, "production_per_hour", ctx),
        housing_space=optional_int(raw, "housing_space", ctx),
        alt_resource=optional_str(raw, "alt_resource", ctx),  # type: ignore[arg-type]
        unlocked_hero=optional_str(raw, "unlocked_hero", ctx),
        hero_slots=optional_int(raw, "hero_slots", ctx),
        hero_level_caps=optional_int_dict(raw, "hero_level_caps", ctx),
    )


def parse_building(raw: dict[str, Any], filename: str) -> BuildingType:
    """Parse and validate a BuildingType JSON object."""
    reject_unknown_keys(raw, _BUILDING_KEYS, filename)
    footprint = _parse_footprint(raw, filename)
    levels = tuple(
        _parse_building_level(entry, f"{filename}.levels[{idx}]")
        for idx, entry in enumerate(require_list(raw, "levels", filename))
    )
    weapons_raw = raw.get("weapons")
    weapons: tuple[TownHallWeapon, ...] = ()
    if weapons_raw is not None:
        if not isinstance(weapons_raw, list):
            raise DataValidationError(f"{filename}: 'weapons' must be a list")
        weapons = tuple(
            _parse_weapon(entry, f"{filename}.weapons[{idx}]")
            for idx, entry in enumerate(weapons_raw)
        )
    building = BuildingType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        category=require_str(raw, "category", filename),  # type: ignore[arg-type]
        footprint=footprint,
        defense=_parse_defense(raw.get("defense"), filename),
        gem_priced=optional_bool(raw, "gem_priced", filename, default=False),
        weapons=weapons,
        levels=levels,
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_building(building)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return building


def parse_trap(raw: dict[str, Any], filename: str) -> TrapType:
    """Parse and validate a TrapType JSON object."""
    reject_unknown_keys(raw, _TRAP_KEYS, filename)
    footprint = _parse_footprint(raw, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _TRAP_LEVEL_KEYS, ctx)
        levels.append(
            TrapLevel(
                level=require_int(entry, "level", ctx),
                cost=require_int(entry, "cost", ctx),
                resource=require_str(entry, "resource", ctx),  # type: ignore[arg-type]
                build_time_seconds=require_int(entry, "build_time_seconds", ctx),
                town_hall_required=require_int(entry, "town_hall_required", ctx),
                damage=optional_int(entry, "damage", ctx),
                spring_capacity=optional_int(entry, "spring_capacity", ctx),
                spawned_units=optional_int(entry, "spawned_units", ctx),
                duration_seconds=optional_number(entry, "duration_seconds", ctx),
            )
        )
    trap = TrapType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        footprint=footprint,
        target_type=require_str(raw, "target_type", filename),  # type: ignore[arg-type]
        trigger_radius_tiles=require_number(raw, "trigger_radius_tiles", filename),
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_trap(trap)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return trap


def parse_hero(raw: dict[str, Any], filename: str) -> HeroType:
    """Parse and validate a HeroType JSON object."""
    reject_unknown_keys(raw, _HERO_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _HERO_LEVEL_KEYS, ctx)
        levels.append(
            HeroLevel(
                level=require_int(entry, "level", ctx),
                cost=require_int(entry, "cost", ctx),
                resource=require_str(entry, "resource", ctx),  # type: ignore[arg-type]
                upgrade_time_seconds=require_int(entry, "upgrade_time_seconds", ctx),
                hitpoints=require_int(entry, "hitpoints", ctx),
                dps=require_number(entry, "dps", ctx),
                hero_hall_required=require_int(entry, "hero_hall_required", ctx),
                town_hall_required=require_int(entry, "town_hall_required", ctx),
            )
        )
    hero = HeroType(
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
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_hero(hero)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return hero


def parse_troop(raw: dict[str, Any], filename: str) -> TroopType:
    """Parse and validate a TroopType JSON object."""
    reject_unknown_keys(raw, _TROOP_KEYS, filename)
    levels = []
    for idx, entry in enumerate(require_list(raw, "levels", filename)):
        ctx = f"{filename}.levels[{idx}]"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: level entry must be an object")
        reject_unknown_keys(entry, _TROOP_LEVEL_KEYS, ctx)
        levels.append(
            TroopLevel(
                level=require_int(entry, "level", ctx),
                hitpoints=require_int(entry, "hitpoints", ctx),
                dps=require_number(entry, "dps", ctx),
                research_cost=require_int(entry, "research_cost", ctx),
                research_resource=require_str(entry, "research_resource", ctx),  # type: ignore[arg-type]
                research_time_seconds=require_int(entry, "research_time_seconds", ctx),
                laboratory_required=require_int(entry, "laboratory_required", ctx),
                healing_per_second=optional_number(entry, "healing_per_second", ctx),
            )
        )
    mult = optional_number(raw, "damage_multiplier_vs_favorite", filename, default=1.0)
    assert mult is not None
    troop_kind = optional_str(raw, "troop_kind", filename) or "elixir"
    is_super = optional_bool(raw, "is_super", filename, default=(troop_kind == "super"))
    unlock_th = optional_int(raw, "unlock_town_hall", filename)
    troop = TroopType(
        id=require_str(raw, "id", filename),
        name=require_str(raw, "name", filename),
        name_de=optional_str(raw, "name_de", filename) or "",
        name_de_verified=optional_bool(raw, "name_de_verified", filename, default=False),
        name_de_source=optional_str(raw, "name_de_source", filename),
        troop_kind=troop_kind,  # type: ignore[arg-type]
        is_super=is_super,
        base_troop=optional_str(raw, "base_troop", filename),
        min_base_level=optional_int(raw, "min_base_level", filename),
        boost_cost=optional_int(raw, "boost_cost", filename),
        boost_resource=optional_str(raw, "boost_resource", filename),  # type: ignore[arg-type]
        unlock_town_hall=1 if unlock_th is None else unlock_th,
        dark_barracks_required=optional_int(raw, "dark_barracks_required", filename),
        housing_space=require_int(raw, "housing_space", filename),
        movement_speed=require_int(raw, "movement_speed", filename),
        favorite_target=require_str(raw, "favorite_target", filename),  # type: ignore[arg-type]
        damage_multiplier_vs_favorite=mult,
        range_tiles=require_number(raw, "range_tiles", filename),
        target_type=require_str(raw, "target_type", filename),  # type: ignore[arg-type]
        splash_damage=require_bool(raw, "splash_damage", filename),
        attack_speed_seconds=require_number(raw, "attack_speed_seconds", filename),
        barracks_required=require_int(raw, "barracks_required", filename),
        levels=tuple(levels),
        source=require_str(raw, "source", filename),
        fetched_at=require_str(raw, "fetched_at", filename),
    )
    try:
        validate_troop(troop)
    except DataValidationError as exc:
        raise DataValidationError(f"{filename}: {exc}") from exc
    return troop


def parse_limit_map(raw: dict[str, Any], path_name: str, key: str) -> dict[str, BuildingLimit]:
    """Parse a per-entity max_count/max_level mapping from a Town Hall limits file."""
    parsed: dict[str, BuildingLimit] = {}
    for eid, entry in raw.items():
        ctx = f"{path_name}.{key}.{eid}"
        if not isinstance(entry, dict):
            raise DataValidationError(f"{ctx}: limit must be an object, got {type(entry).__name__}")
        reject_unknown_keys(entry, _BUILDING_LIMIT_KEYS, ctx)
        parsed[eid] = BuildingLimit(
            max_count=require_int(entry, "max_count", ctx),
            max_level=require_int(entry, "max_level", ctx),
        )
    return parsed
