"""Validation rules for Clash of Clans game data."""

from datetime import date

from cocdata.models import BuildingType, DefenseStats, TownHallLimits, TroopType

VALID_RESOURCES = frozenset({"gold", "elixir", "dark_elixir"})
VALID_CATEGORIES = frozenset({"town_hall", "resource", "defense", "army", "wall"})
VALID_TARGET_TYPES = frozenset({"ground", "air", "ground_and_air"})
VALID_FAVORITE_TARGETS = frozenset({"any", "defenses", "resources", "walls"})

# Upgrades that really cost the same as the level before (building id, level).
# Every other equal cost is treated as a copy/paste error.
EQUAL_COST_ALLOWED = frozenset({("clan_castle", 8)})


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


def _validate_defense_stats(building_id: str, defense: DefenseStats) -> None:
    if defense.range_tiles <= 0:
        raise DataValidationError(f"{building_id}: range_tiles must be positive")
    if defense.min_range_tiles < 0:
        raise DataValidationError(f"{building_id}: min_range_tiles must be non-negative")
    if defense.min_range_tiles >= defense.range_tiles:
        raise DataValidationError(f"{building_id}: min_range_tiles must be less than range_tiles")
    if defense.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{building_id}: invalid target_type {defense.target_type!r}")
    if defense.attack_speed_seconds <= 0:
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
        if building.defense is None:
            raise DataValidationError(f"{bid}: defensive building must define defense stats")
        _validate_defense_stats(bid, building.defense)
    elif building.defense is not None:
        raise DataValidationError(f"{bid}: non-defensive building must not define defense stats")

    if not building.levels:
        raise DataValidationError(f"{bid}: must have at least one level")

    prev_cost: int | None = None
    prev_hp: int | None = None
    prev_th: int | None = None
    for expected_level, lvl in enumerate(building.levels, start=1):
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{bid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.cost < 0:
            raise DataValidationError(f"{bid} L{lvl.level}: cost cannot be negative")
        if lvl.resource not in VALID_RESOURCES:
            raise DataValidationError(f"{bid} L{lvl.level}: invalid resource {lvl.resource!r}")
        if lvl.alt_resource is not None and lvl.alt_resource not in VALID_RESOURCES:
            raise DataValidationError(
                f"{bid} L{lvl.level}: invalid alt_resource {lvl.alt_resource!r}"
            )
        if lvl.build_time_seconds < 0:
            raise DataValidationError(f"{bid} L{lvl.level}: build_time_seconds cannot be negative")
        if lvl.hitpoints <= 0:
            raise DataValidationError(f"{bid} L{lvl.level}: hitpoints must be positive")
        if building.category == "town_hall":
            if lvl.town_hall_required != lvl.level - 1:
                raise DataValidationError(
                    f"{bid} L{lvl.level}: town_hall_required must be {lvl.level - 1}, "
                    f"got {lvl.town_hall_required}"
                )
        elif lvl.town_hall_required < 1:
            raise DataValidationError(f"{bid} L{lvl.level}: town_hall_required must be >= 1")

        if prev_cost is not None:
            equal_ok = (bid, lvl.level) in EQUAL_COST_ALLOWED
            if lvl.cost < prev_cost or (lvl.cost == prev_cost and not equal_ok):
                raise DataValidationError(
                    f"{bid} L{lvl.level}: cost ({lvl.cost}) must increase over "
                    f"previous level ({prev_cost})"
                )
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(
                f"{bid} L{lvl.level}: hitpoints ({lvl.hitpoints}) cannot decrease below {prev_hp}"
            )
        if prev_th is not None and lvl.town_hall_required < prev_th:
            raise DataValidationError(
                f"{bid} L{lvl.level}: town_hall_required ({lvl.town_hall_required}) "
                f"cannot decrease below {prev_th}"
            )

        if building.category == "defense":
            if lvl.dps is None or lvl.dps <= 0:
                raise DataValidationError(f"{bid} L{lvl.level}: defense must have positive dps")
        elif lvl.dps is not None:
            raise DataValidationError(f"{bid} L{lvl.level}: non-defense must not specify dps")

        for field_name, value in (
            ("storage_capacity", lvl.storage_capacity),
            ("dark_elixir_capacity", lvl.dark_elixir_capacity),
            ("production_per_hour", lvl.production_per_hour),
            ("housing_space", lvl.housing_space),
        ):
            if value is not None and value < 0:
                raise DataValidationError(f"{bid} L{lvl.level}: {field_name} cannot be negative")

        prev_cost = lvl.cost
        prev_hp = lvl.hitpoints
        prev_th = lvl.town_hall_required


def validate_troop(troop: TroopType) -> None:
    """Validate a single TroopType definition."""
    tid = troop.id
    if not tid or not troop.name:
        raise DataValidationError("Troop id and name must be non-empty")
    _validate_metadata(tid, troop.source, troop.fetched_at)

    if troop.housing_space <= 0:
        raise DataValidationError(f"{tid}: housing_space must be positive")
    if troop.movement_speed <= 0:
        raise DataValidationError(f"{tid}: movement_speed must be positive")
    if troop.favorite_target not in VALID_FAVORITE_TARGETS:
        raise DataValidationError(f"{tid}: invalid favorite_target {troop.favorite_target!r}")
    if troop.damage_multiplier_vs_favorite < 1.0:
        raise DataValidationError(f"{tid}: damage_multiplier_vs_favorite must be >= 1.0")
    if troop.range_tiles <= 0:
        raise DataValidationError(f"{tid}: range_tiles must be positive")
    if troop.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{tid}: invalid target_type {troop.target_type!r}")
    if troop.attack_speed_seconds <= 0:
        raise DataValidationError(f"{tid}: attack_speed_seconds must be positive")
    if troop.barracks_required < 1:
        raise DataValidationError(f"{tid}: barracks_required must be >= 1")
    if not troop.levels:
        raise DataValidationError(f"{tid}: must have at least one level")

    prev_cost: int | None = None
    prev_hp: int | None = None
    prev_dps: float | None = None
    for expected_level, lvl in enumerate(troop.levels, start=1):
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{tid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.hitpoints <= 0:
            raise DataValidationError(f"{tid} L{lvl.level}: hitpoints must be positive")
        if lvl.dps <= 0:
            raise DataValidationError(f"{tid} L{lvl.level}: dps must be positive")
        if lvl.research_cost < 0:
            raise DataValidationError(f"{tid} L{lvl.level}: research_cost cannot be negative")
        if lvl.research_resource not in VALID_RESOURCES:
            raise DataValidationError(
                f"{tid} L{lvl.level}: invalid research_resource {lvl.research_resource!r}"
            )
        if lvl.research_time_seconds < 0:
            raise DataValidationError(
                f"{tid} L{lvl.level}: research_time_seconds cannot be negative"
            )
        if lvl.laboratory_required < 0:
            raise DataValidationError(f"{tid} L{lvl.level}: laboratory_required cannot be negative")

        if prev_cost is not None and lvl.research_cost <= prev_cost:
            raise DataValidationError(
                f"{tid} L{lvl.level}: research_cost ({lvl.research_cost}) must increase "
                f"over previous level ({prev_cost})"
            )
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(
                f"{tid} L{lvl.level}: hitpoints ({lvl.hitpoints}) cannot decrease below {prev_hp}"
            )
        if prev_dps is not None and lvl.dps < prev_dps:
            raise DataValidationError(
                f"{tid} L{lvl.level}: dps ({lvl.dps}) cannot decrease below {prev_dps}"
            )

        prev_cost = lvl.research_cost
        prev_hp = lvl.hitpoints
        prev_dps = lvl.dps


def validate_town_hall_limits(
    limits: dict[int, TownHallLimits],
    buildings: dict[str, BuildingType] | None = None,
) -> None:
    """Validate Town Hall unlock limits and optional cross-references against buildings."""
    if not limits:
        raise DataValidationError("town_hall_limits must contain at least Town Hall 1")

    sorted_ths = sorted(limits)
    for expected_th, th in enumerate(sorted_ths, start=1):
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
        for bid, limit in th_entry.buildings.items():
            if limit.max_count < 0 or limit.max_level < 0:
                raise DataValidationError(
                    f"TH{th} {bid}: max_count and max_level must be non-negative"
                )
            if (limit.max_count == 0) != (limit.max_level == 0):
                raise DataValidationError(
                    f"TH{th} {bid}: max_count ({limit.max_count}) and max_level "
                    f"({limit.max_level}) must either both be 0 or both be > 0"
                )
            if buildings is not None:
                if bid not in buildings:
                    raise DataValidationError(f"TH{th}: unknown building '{bid}'")
                if limit.max_level > 0:
                    btype = buildings[bid]
                    if limit.max_level > len(btype.levels):
                        raise DataValidationError(
                            f"TH{th} {bid}: max_level {limit.max_level} exceeds defined levels "
                            f"({len(btype.levels)})"
                        )
                    req_th = btype.get_level(limit.max_level).town_hall_required
                    if req_th > th:
                        raise DataValidationError(
                            f"TH{th} {bid}: max_level {limit.max_level} requires TH{req_th}"
                        )
