"""Validation rules for Clash of Clans game data."""

from datetime import date

from cocdata.models import (
    BuildingType,
    DefenseStats,
    HeroType,
    TownHallLimits,
    TownHallWeapon,
    TrapType,
    TroopType,
)

STANDARD_RESOURCES = frozenset({"gold", "elixir", "dark_elixir"})
VALID_RESOURCES = STANDARD_RESOURCES | frozenset({"gems"})
VALID_CATEGORIES = frozenset({"town_hall", "resource", "defense", "army", "wall", "other"})
VALID_TARGET_TYPES = frozenset({"ground", "air", "ground_and_air"})
VALID_FAVORITE_TARGETS = frozenset({"any", "defenses", "resources", "walls", "heroes"})
VALID_TROOP_KINDS = frozenset({"elixir", "dark_elixir", "super"})
STATIONARY_TROOPS = frozenset({"furnace"})
NON_DAMAGING_TROOPS = frozenset({"healer", "druid", "furnace"})

# Upgrades that genuinely cost the same as the level before (entity id, level).
# Every other equal cost is treated as a copy/paste error.
EQUAL_COST_ALLOWED = frozenset(
    {
        ("clan_castle", 8),
        ("archer_tower", 21),
    }
)

# Buildings allowed to have cost == 0 on level 1 (genuinely free in the game).
FREE_LEVEL1_BUILDINGS = frozenset(
    {"town_hall", "wall", "builder_hut", "bobs_hut", "crafting_station", "guardian_shrine"}
)


class DataValidationError(ValueError):
    """Raised when loaded game data violates schema or domain invariants."""


def _validate_metadata(entity_id: str, source: str, fetched_at: str) -> None:
    if not source.startswith(("http://", "https://")):
        raise DataValidationError(f"{entity_id}: source must be a valid HTTP(S) URL")
    try:
        date.fromisoformat(fetched_at)
    except ValueError as exc:
        raise DataValidationError(
            f"{entity_id}: fetched_at must be an ISO date (YYYY-MM-DD), got {fetched_at!r}"
        ) from exc


def _validate_resource(
    ctx: str, field_name: str, resource: str, *, allow_gems: bool = False
) -> None:
    allowed = VALID_RESOURCES if allow_gems else STANDARD_RESOURCES
    if resource not in allowed:
        raise DataValidationError(f"{ctx}: invalid {field_name} {resource!r}")


def _validate_defense_stats(building_id: str, defense: DefenseStats) -> None:
    if defense.range_tiles <= 0:
        raise DataValidationError(f"{building_id}: range_tiles must be positive")
    if defense.min_range_tiles < 0:
        raise DataValidationError(f"{building_id}: min_range_tiles must be non-negative")
    if defense.min_range_tiles >= defense.range_tiles:
        raise DataValidationError(f"{building_id}: min_range_tiles must be less than range_tiles")
    if defense.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{building_id}: invalid target_type {defense.target_type!r}")
    if defense.attack_speed_seconds is not None and defense.attack_speed_seconds <= 0:
        raise DataValidationError(f"{building_id}: attack_speed_seconds must be positive")
    if defense.splash_damage:
        if defense.splash_radius_tiles is None or defense.splash_radius_tiles <= 0:
            raise DataValidationError(
                f"{building_id}: splash_damage=True requires positive splash_radius_tiles"
            )
    elif defense.splash_radius_tiles is not None:
        raise DataValidationError(
            f"{building_id}: splash_damage=False must not specify splash_radius_tiles"
        )


def _validate_weapon(bid: str, weapon: TownHallWeapon, max_th: int) -> None:
    ctx = f"{bid}.weapons[{weapon.id}]"
    if not weapon.id or not weapon.name:
        raise DataValidationError(f"{ctx}: weapon id and name must be non-empty")
    _validate_metadata(ctx, weapon.source, weapon.fetched_at)
    if weapon.town_hall_level < 1 or weapon.town_hall_level > max_th:
        raise DataValidationError(f"{ctx}: town_hall_level {weapon.town_hall_level} out of range")
    if weapon.dps <= 0 or weapon.range_tiles <= 0 or weapon.targets <= 0:
        raise DataValidationError(f"{ctx}: dps, range_tiles and targets must be positive")
    if weapon.death_damage < 0:
        raise DataValidationError(f"{ctx}: death_damage cannot be negative")
    if weapon.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{ctx}: invalid target_type {weapon.target_type!r}")


def validate_building(building: BuildingType) -> None:
    """Validate a single BuildingType definition."""
    bid = building.id
    if not bid or not building.name:
        raise DataValidationError("Building id and name must be non-empty")
    if building.category not in VALID_CATEGORIES:
        raise DataValidationError(f"{bid}: invalid category {building.category!r}")
    _validate_metadata(bid, building.source, building.fetched_at)

    width, height = building.footprint
    if width <= 0 or height <= 0:
        raise DataValidationError(f"{bid}: footprint dimensions must be positive")

    if building.category == "defense":
        if building.defense is None and bid != "crafting_station":
            raise DataValidationError(f"{bid}: defensive building must define defense stats")
        if building.defense is not None:
            _validate_defense_stats(bid, building.defense)
    elif building.defense is not None:
        raise DataValidationError(f"{bid}: non-defensive building must not define defense stats")

    if building.weapons and building.category != "town_hall":
        raise DataValidationError(f"{bid}: only town_hall may define weapons")

    if not building.levels:
        raise DataValidationError(f"{bid}: must have at least one level")

    prev_cost: int | None = None
    prev_hp: int | None = None
    prev_th: int | None = None
    for expected_level, lvl in enumerate(building.levels, start=1):
        ctx = f"{bid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{bid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.cost < 0:
            raise DataValidationError(f"{ctx}: cost cannot be negative")
        if lvl.cost == 0 and not (lvl.level == 1 and bid in FREE_LEVEL1_BUILDINGS):
            raise DataValidationError(f"{ctx}: cost must be positive")
        _validate_resource(ctx, "resource", lvl.resource, allow_gems=building.gem_priced)
        if lvl.alt_resource is not None:
            _validate_resource(ctx, "alt_resource", lvl.alt_resource, allow_gems=False)
        if lvl.build_time_seconds < 0:
            raise DataValidationError(f"{ctx}: build_time_seconds cannot be negative")
        if lvl.hitpoints <= 0:
            raise DataValidationError(f"{ctx}: hitpoints must be positive")
        if building.category == "town_hall":
            if lvl.town_hall_required != lvl.level - 1:
                raise DataValidationError(
                    f"{ctx}: town_hall_required must be {lvl.level - 1}, "
                    f"got {lvl.town_hall_required}"
                )
        elif lvl.town_hall_required < 1:
            raise DataValidationError(f"{ctx}: town_hall_required must be >= 1")

        if prev_cost is not None:
            equal_ok = (bid, lvl.level) in EQUAL_COST_ALLOWED
            if lvl.cost < prev_cost or (lvl.cost == prev_cost and not equal_ok):
                raise DataValidationError(
                    f"{ctx}: cost ({lvl.cost}) must increase over previous level ({prev_cost})"
                )
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(
                f"{ctx}: hitpoints ({lvl.hitpoints}) cannot decrease below {prev_hp}"
            )
        if prev_th is not None and lvl.town_hall_required < prev_th:
            raise DataValidationError(
                f"{ctx}: town_hall_required ({lvl.town_hall_required}) "
                f"cannot decrease below {prev_th}"
            )

        if building.category == "defense":
            if lvl.dps is not None and lvl.dps < 0:
                raise DataValidationError(f"{ctx}: defense dps cannot be negative")
        elif lvl.dps is not None:
            raise DataValidationError(f"{ctx}: non-defense must not specify dps")

        for field_name, value in (
            ("storage_capacity", lvl.storage_capacity),
            ("dark_elixir_capacity", lvl.dark_elixir_capacity),
            ("production_per_hour", lvl.production_per_hour),
            ("housing_space", lvl.housing_space),
            ("hero_slots", lvl.hero_slots),
        ):
            if value is not None and value < 0:
                raise DataValidationError(f"{ctx}: {field_name} cannot be negative")

        if lvl.hero_level_caps is not None:
            for hero_id, cap in lvl.hero_level_caps.items():
                if not hero_id or cap < 1:
                    raise DataValidationError(
                        f"{ctx}: hero_level_caps[{hero_id!r}] must be positive"
                    )

        prev_cost = lvl.cost
        prev_hp = lvl.hitpoints
        prev_th = lvl.town_hall_required

    seen_weapon_ths: set[int] = set()
    for weapon in building.weapons:
        _validate_weapon(bid, weapon, len(building.levels))
        if weapon.town_hall_level in seen_weapon_ths:
            raise DataValidationError(f"{bid}: duplicate weapon for TH{weapon.town_hall_level}")
        seen_weapon_ths.add(weapon.town_hall_level)


def validate_trap(trap: TrapType) -> None:
    """Validate a single TrapType definition."""
    tid = trap.id
    if not tid or not trap.name:
        raise DataValidationError("Trap id and name must be non-empty")
    _validate_metadata(tid, trap.source, trap.fetched_at)
    width, height = trap.footprint
    if width <= 0 or height <= 0:
        raise DataValidationError(f"{tid}: footprint dimensions must be positive")
    if trap.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{tid}: invalid target_type {trap.target_type!r}")
    if trap.trigger_radius_tiles <= 0:
        raise DataValidationError(f"{tid}: trigger_radius_tiles must be positive")
    if not trap.levels:
        raise DataValidationError(f"{tid}: must have at least one level")

    prev_cost: int | None = None
    prev_th: int | None = None
    for expected_level, lvl in enumerate(trap.levels, start=1):
        ctx = f"{tid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{tid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.cost <= 0:
            raise DataValidationError(f"{ctx}: cost must be positive")
        _validate_resource(ctx, "resource", lvl.resource)
        if lvl.build_time_seconds < 0:
            raise DataValidationError(f"{ctx}: build_time_seconds cannot be negative")
        if lvl.town_hall_required < 1:
            raise DataValidationError(f"{ctx}: town_hall_required must be >= 1")
        if prev_cost is not None and lvl.cost < prev_cost:
            raise DataValidationError(f"{ctx}: cost ({lvl.cost}) cannot decrease below {prev_cost}")
        if prev_th is not None and lvl.town_hall_required < prev_th:
            raise DataValidationError(
                f"{ctx}: town_hall_required ({lvl.town_hall_required}) "
                f"cannot decrease below {prev_th}"
            )
        for field_name, val in (
            ("damage", lvl.damage),
            ("spring_capacity", lvl.spring_capacity),
            ("spawned_units", lvl.spawned_units),
            ("duration_seconds", lvl.duration_seconds),
        ):
            if val is not None and val < 0:
                raise DataValidationError(f"{ctx}: {field_name} cannot be negative")
        prev_cost = lvl.cost
        prev_th = lvl.town_hall_required


def validate_hero(hero: HeroType) -> None:
    """Validate a single HeroType definition."""
    hid = hero.id
    if not hid or not hero.name:
        raise DataValidationError("Hero id and name must be non-empty")
    _validate_metadata(hid, hero.source, hero.fetched_at)
    _validate_resource(hid, "resource", hero.resource)
    if hero.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{hid}: invalid target_type {hero.target_type!r}")
    if hero.range_tiles <= 0 or hero.movement_speed <= 0 or hero.attack_speed_seconds <= 0:
        raise DataValidationError(
            f"{hid}: range_tiles, movement_speed and attack_speed_seconds must be positive"
        )
    if not hero.levels:
        raise DataValidationError(f"{hid}: must have at least one level")

    prev_cost: int | None = None
    prev_hh: int | None = None
    prev_th: int | None = None
    prev_hp: int | None = None
    for expected_level, lvl in enumerate(hero.levels, start=1):
        ctx = f"{hid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{hid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.cost < 0 or (lvl.level > 1 and lvl.cost <= 0):
            raise DataValidationError(f"{ctx}: cost must be positive for level > 1")
        _validate_resource(ctx, "resource", lvl.resource)
        if lvl.upgrade_time_seconds < 0:
            raise DataValidationError(f"{ctx}: upgrade_time_seconds cannot be negative")
        if lvl.hitpoints <= 0 or lvl.dps <= 0:
            raise DataValidationError(f"{ctx}: hitpoints and dps must be positive")
        if lvl.hero_hall_required < 1:
            raise DataValidationError(f"{ctx}: hero_hall_required must be >= 1")
        if lvl.town_hall_required < 1:
            raise DataValidationError(f"{ctx}: town_hall_required must be >= 1")
        if prev_cost is not None and lvl.cost < prev_cost:
            raise DataValidationError(f"{ctx}: cost ({lvl.cost}) cannot decrease below {prev_cost}")
        if prev_hh is not None and lvl.hero_hall_required < prev_hh:
            raise DataValidationError(
                f"{ctx}: hero_hall_required ({lvl.hero_hall_required}) "
                f"cannot decrease below {prev_hh}"
            )
        if prev_th is not None and lvl.town_hall_required < prev_th:
            raise DataValidationError(
                f"{ctx}: town_hall_required ({lvl.town_hall_required}) "
                f"cannot decrease below {prev_th}"
            )
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(
                f"{ctx}: hitpoints ({lvl.hitpoints}) cannot decrease below {prev_hp}"
            )
        prev_cost = lvl.cost
        prev_hh = lvl.hero_hall_required
        prev_th = lvl.town_hall_required
        prev_hp = lvl.hitpoints


def validate_troop(troop: TroopType) -> None:
    """Validate a single TroopType definition (Elixir, Dark Elixir, or Super)."""
    tid = troop.id
    if not tid or not troop.name:
        raise DataValidationError("Troop id and name must be non-empty")
    _validate_metadata(tid, troop.source, troop.fetched_at)
    if troop.troop_kind not in VALID_TROOP_KINDS:
        raise DataValidationError(f"{tid}: invalid troop_kind {troop.troop_kind!r}")
    if troop.is_super != (troop.troop_kind == "super"):
        raise DataValidationError(f"{tid}: is_super must match troop_kind == 'super'")
    if troop.housing_space <= 0:
        raise DataValidationError(f"{tid}: housing_space must be positive")
    if tid in STATIONARY_TROOPS:
        if troop.movement_speed < 0:
            raise DataValidationError(f"{tid}: movement_speed cannot be negative")
    elif troop.movement_speed <= 0:
        raise DataValidationError(f"{tid}: movement_speed must be positive")
    if troop.favorite_target not in VALID_FAVORITE_TARGETS:
        raise DataValidationError(f"{tid}: invalid favorite_target {troop.favorite_target!r}")
    if troop.damage_multiplier_vs_favorite < 1.0:
        raise DataValidationError(f"{tid}: damage_multiplier_vs_favorite must be >= 1.0")
    if troop.range_tiles <= 0 or troop.attack_speed_seconds <= 0:
        raise DataValidationError(f"{tid}: range_tiles and attack_speed_seconds must be positive")
    if troop.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{tid}: invalid target_type {troop.target_type!r}")
    if troop.troop_kind == "elixir" and troop.barracks_required < 1:
        raise DataValidationError(f"{tid}: barracks_required must be >= 1")
    if troop.troop_kind == "dark_elixir" and (
        troop.dark_barracks_required is None or troop.dark_barracks_required < 1
    ):
        raise DataValidationError(f"{tid}: dark_barracks_required must be >= 1")
    if troop.is_super:
        if not troop.base_troop or troop.min_base_level is None or troop.min_base_level < 1:
            raise DataValidationError(
                f"{tid}: super troop must specify base_troop and min_base_level"
            )
        if troop.boost_cost is None or troop.boost_cost <= 0 or troop.boost_resource is None:
            raise DataValidationError(
                f"{tid}: super troop must specify boost_cost and boost_resource"
            )
        _validate_resource(tid, "boost_resource", troop.boost_resource)
    elif troop.base_troop is not None:
        raise DataValidationError(f"{tid}: non-super troop must not set base_troop")
    if not troop.levels:
        raise DataValidationError(f"{tid}: must have at least one level")

    start_level = troop.levels[0].level if troop.is_super else 1
    prev_cost: int | None = None
    prev_hp: int | None = None
    for expected_level, lvl in enumerate(troop.levels, start=start_level):
        ctx = f"{tid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{tid}: levels must be contiguous starting at {start_level} "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.hitpoints <= 0:
            raise DataValidationError(f"{ctx}: hitpoints must be positive")
        if tid in NON_DAMAGING_TROOPS:
            if lvl.dps < 0:
                raise DataValidationError(f"{ctx}: dps cannot be negative")
        elif lvl.dps <= 0:
            raise DataValidationError(f"{ctx}: dps must be positive")
        for fname, fval in (
            ("research_cost", lvl.research_cost),
            ("research_time_seconds", lvl.research_time_seconds),
            ("laboratory_required", lvl.laboratory_required),
        ):
            if fval < 0:
                raise DataValidationError(f"{ctx}: {fname} cannot be negative")
        _validate_resource(ctx, "research_resource", lvl.research_resource)
        if not troop.is_super and prev_cost is not None and lvl.research_cost <= prev_cost:
            raise DataValidationError(
                f"{ctx}: research_cost ({lvl.research_cost}) must increase over "
                f"previous level ({prev_cost})"
            )
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(
                f"{ctx}: hitpoints ({lvl.hitpoints}) cannot decrease below {prev_hp}"
            )
        prev_cost, prev_hp = lvl.research_cost, lvl.hitpoints


def _validate_limit_section(
    th: int,
    section: str,
    entries: dict[str, object],
    catalog: dict[str, object] | None,
) -> None:
    singular = section[:-1] if section.endswith("s") else section
    for eid, limit in entries.items():
        if limit.max_count < 0 or limit.max_level < 0:  # type: ignore[attr-defined]
            raise DataValidationError(f"TH{th} {eid}: max_count and max_level must be non-negative")
        if (limit.max_count == 0) != (limit.max_level == 0):  # type: ignore[attr-defined]
            raise DataValidationError(
                f"TH{th} {eid}: max_count ({limit.max_count}) and max_level "  # type: ignore[attr-defined]
                f"({limit.max_level}) must either both be 0 or both be > 0"  # type: ignore[attr-defined]
            )
        if catalog is not None:
            if eid not in catalog:
                raise DataValidationError(f"TH{th}: unknown {singular} '{eid}'")
            if limit.max_level > 0:  # type: ignore[attr-defined]
                entity = catalog[eid]
                levels = entity.levels  # type: ignore[attr-defined]
                if limit.max_level > len(levels):  # type: ignore[attr-defined]
                    raise DataValidationError(
                        f"TH{th} {eid}: max_level {limit.max_level} exceeds defined levels "  # type: ignore[attr-defined]
                        f"({len(levels)})"
                    )
                req_th = entity.get_level(limit.max_level).town_hall_required  # type: ignore[attr-defined]
                if req_th > th:
                    raise DataValidationError(
                        f"TH{th} {eid}: max_level {limit.max_level} requires TH{req_th}"  # type: ignore[attr-defined]
                    )


def validate_town_hall_limits(
    limits: dict[int, TownHallLimits],
    buildings: dict[str, BuildingType] | None = None,
    *,
    traps: dict[str, TrapType] | None = None,
    heroes: dict[str, HeroType] | None = None,
) -> None:
    """Validate Town Hall unlock limits and optional cross-references."""
    if not limits:
        raise DataValidationError("town_hall_limits must contain at least Town Hall 1")

    for expected_th, th in enumerate(sorted(limits), start=1):
        if th != expected_th:
            raise DataValidationError(
                f"town_hall_limits: Town Hall levels must be contiguous starting at 1 "
                f"(expected {expected_th}, got {th})"
            )
        th_entry = limits[th]
        _validate_metadata(f"TH{th}", th_entry.source, th_entry.fetched_at)
        if th_entry.town_hall_level != th:
            raise DataValidationError(
                f"town_hall_limits: key {th} mismatches town_hall_level {th_entry.town_hall_level}"
            )
        _validate_limit_section(th, "buildings", th_entry.buildings, buildings)
        _validate_limit_section(th, "traps", th_entry.traps, traps)
        _validate_limit_section(th, "heroes", th_entry.heroes, heroes)

    if buildings and heroes and "hero_hall" in buildings:
        for hh_lvl in buildings["hero_hall"].levels:
            if hh_lvl.hero_level_caps is None:
                continue
            for hid, cap in hh_lvl.hero_level_caps.items():
                if hid not in heroes:
                    raise DataValidationError(
                        f"hero_hall L{hh_lvl.level}: unknown hero '{hid}' in hero_level_caps"
                    )
                if cap > len(heroes[hid].levels):
                    raise DataValidationError(
                        f"hero_hall L{hh_lvl.level}: cap {cap} for '{hid}' exceeds defined levels"
                    )


def validate_unique_german_names(
    buildings: dict[str, BuildingType],
    traps: dict[str, TrapType] | None = None,
    heroes: dict[str, HeroType] | None = None,
) -> None:
    """Ensure every non-empty German display name ``name_de`` is unique across all entities."""
    seen: dict[str, str] = {}
    groups: list[tuple[str, dict[str, object]]] = [("building", buildings)]
    if traps:
        groups.append(("trap", traps))
    if heroes:
        groups.append(("hero", heroes))
    for kind, catalog in groups:
        for eid, entity in catalog.items():
            name_de = getattr(entity, "name_de", "")
            if not name_de:
                continue
            key = name_de.casefold()
            if key in seen:
                raise DataValidationError(
                    f"duplicate name_de {name_de!r} shared by {seen[key]} and {kind}:{eid}"
                )
            seen[key] = f"{kind}:{eid}"
