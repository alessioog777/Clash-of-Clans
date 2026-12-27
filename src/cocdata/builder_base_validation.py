"""Validation rules for Clash of Clans Builder Base (Nachtwelt) game data."""

from cocdata.builder_base_models import (
    BuilderBuildingType,
    BuilderHallLimits,
    BuilderHeroType,
    BuilderTrapType,
    BuilderTroopType,
)
from cocdata.validation import (
    VALID_TARGET_TYPES,
    DataValidationError,
    _validate_metadata,
)

VALID_BUILDER_RESOURCES = frozenset({"builder_gold", "builder_elixir"})
VALID_BUILDER_CATEGORIES = frozenset(
    {"builder_hall", "resource", "defense", "army", "wall", "other"}
)
FREE_LEVEL1_BB_BUILDINGS = frozenset(
    {
        "builder_hall",
        "ottos_outpost",
        "wall",
        "army_camp",
        "reinforcement_camp",
        "battle_machine_altar",
        "battle_copter_altar",
    }
)
TASK_UPGRADED_BB_BUILDINGS = frozenset({"bob_control"})
NON_DAMAGING_BB_TROOPS = frozenset({"drop_ship"})


def _validate_bb_resource(ctx: str, field_name: str, resource: str) -> None:
    if resource not in VALID_BUILDER_RESOURCES:
        raise DataValidationError(f"{ctx}: invalid {field_name} {resource!r}")


def validate_builder_building(building: BuilderBuildingType) -> None:
    """Validate a single Builder Base building definition."""
    bid = building.id
    if not bid or not building.name:
        raise DataValidationError("Builder Base building id and name must be non-empty")
    if building.category not in VALID_BUILDER_CATEGORIES:
        raise DataValidationError(f"{bid}: invalid category {building.category!r}")
    _validate_metadata(bid, building.source, building.fetched_at)
    w, h = building.footprint
    if w <= 0 or h <= 0:
        raise DataValidationError(f"{bid}: footprint dimensions must be positive")
    if not building.levels:
        raise DataValidationError(f"{bid}: must have at least one level")

    prev_cost: int | None = None
    prev_hp: int | None = None
    prev_bh: int | None = None
    for expected_level, lvl in enumerate(building.levels, start=1):
        ctx = f"{bid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{bid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.cost < 0:
            raise DataValidationError(f"{ctx}: cost cannot be negative")
        if (
            lvl.cost == 0
            and bid not in TASK_UPGRADED_BB_BUILDINGS
            and not (lvl.level == 1 and bid in FREE_LEVEL1_BB_BUILDINGS)
        ):
            raise DataValidationError(f"{ctx}: cost must be positive")
        _validate_bb_resource(ctx, "resource", lvl.resource)
        if lvl.alt_resource is not None:
            _validate_bb_resource(ctx, "alt_resource", lvl.alt_resource)
        if lvl.build_time_seconds < 0:
            raise DataValidationError(f"{ctx}: build_time_seconds cannot be negative")
        if lvl.hitpoints <= 0:
            raise DataValidationError(f"{ctx}: hitpoints must be positive")
        if building.category == "builder_hall":
            if lvl.builder_hall_required != lvl.level - 1:
                raise DataValidationError(
                    f"{ctx}: builder_hall_required must be {lvl.level - 1}, "
                    f"got {lvl.builder_hall_required}"
                )
        elif lvl.builder_hall_required < 1:
            raise DataValidationError(f"{ctx}: builder_hall_required must be >= 1")
        if prev_cost is not None and bid not in TASK_UPGRADED_BB_BUILDINGS and lvl.cost < prev_cost:
            raise DataValidationError(f"{ctx}: cost ({lvl.cost}) cannot decrease below {prev_cost}")
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(
                f"{ctx}: hitpoints ({lvl.hitpoints}) cannot decrease below {prev_hp}"
            )
        if prev_bh is not None and lvl.builder_hall_required < prev_bh:
            raise DataValidationError(
                f"{ctx}: builder_hall_required ({lvl.builder_hall_required}) "
                f"cannot decrease below {prev_bh}"
            )
        if lvl.dps is not None and lvl.dps < 0:
            raise DataValidationError(f"{ctx}: dps cannot be negative")
        prev_cost, prev_hp, prev_bh = lvl.cost, lvl.hitpoints, lvl.builder_hall_required


def validate_builder_trap(trap: BuilderTrapType) -> None:
    """Validate a single Builder Base trap definition."""
    tid = trap.id
    if not tid or not trap.name:
        raise DataValidationError("Builder Base trap id and name must be non-empty")
    _validate_metadata(tid, trap.source, trap.fetched_at)
    w, h = trap.footprint
    if w <= 0 or h <= 0:
        raise DataValidationError(f"{tid}: footprint dimensions must be positive")
    if trap.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{tid}: invalid target_type {trap.target_type!r}")
    if not trap.levels:
        raise DataValidationError(f"{tid}: must have at least one level")

    prev_cost: int | None = None
    prev_bh: int | None = None
    for expected_level, lvl in enumerate(trap.levels, start=1):
        ctx = f"{tid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{tid}: levels must be contiguous starting at 1 "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.cost <= 0:
            raise DataValidationError(f"{ctx}: cost must be positive")
        _validate_bb_resource(ctx, "resource", lvl.resource)
        if lvl.build_time_seconds < 0:
            raise DataValidationError(f"{ctx}: build_time_seconds cannot be negative")
        if lvl.builder_hall_required < 1:
            raise DataValidationError(f"{ctx}: builder_hall_required must be >= 1")
        if prev_cost is not None and lvl.cost < prev_cost:
            raise DataValidationError(f"{ctx}: cost ({lvl.cost}) cannot decrease below {prev_cost}")
        if prev_bh is not None and lvl.builder_hall_required < prev_bh:
            raise DataValidationError(
                f"{ctx}: builder_hall_required cannot decrease below {prev_bh}"
            )
        prev_cost, prev_bh = lvl.cost, lvl.builder_hall_required


def validate_builder_troop(troop: BuilderTroopType) -> None:
    """Validate a single Builder Base troop definition."""
    tid = troop.id
    if not tid or not troop.name:
        raise DataValidationError("Builder Base troop id and name must be non-empty")
    _validate_metadata(tid, troop.source, troop.fetched_at)
    if troop.spring_weight <= 0 or troop.movement_speed <= 0:
        raise DataValidationError(f"{tid}: spring_weight and movement_speed must be positive")
    if troop.range_tiles <= 0 or troop.attack_speed_seconds <= 0:
        raise DataValidationError(f"{tid}: range_tiles and attack_speed_seconds must be positive")
    if troop.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{tid}: invalid target_type {troop.target_type!r}")
    if troop.builder_barracks_required < 1 or troop.unlock_level < 1:
        raise DataValidationError(f"{tid}: builder_barracks_required and unlock_level must be >= 1")
    if not troop.levels:
        raise DataValidationError(f"{tid}: must have at least one level")

    prev_cost: int | None = None
    prev_hp: int | None = None
    prev_lab: int | None = None
    for expected_level, lvl in enumerate(troop.levels, start=troop.unlock_level):
        ctx = f"{tid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{tid}: levels must be contiguous starting at {troop.unlock_level} "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.hitpoints <= 0 or lvl.units_per_camp <= 0:
            raise DataValidationError(f"{ctx}: hitpoints and units_per_camp must be positive")
        if tid in NON_DAMAGING_BB_TROOPS:
            if lvl.dps < 0:
                raise DataValidationError(f"{ctx}: dps cannot be negative")
        elif lvl.dps <= 0:
            raise DataValidationError(f"{ctx}: dps must be positive")
        if (
            lvl.research_cost < 0
            or lvl.research_time_seconds < 0
            or lvl.star_laboratory_required < 0
        ):
            raise DataValidationError(f"{ctx}: research fields cannot be negative")
        _validate_bb_resource(ctx, "research_resource", lvl.research_resource)
        if prev_cost is not None and lvl.research_cost <= prev_cost:
            raise DataValidationError(
                f"{ctx}: research_cost ({lvl.research_cost}) must increase over {prev_cost}"
            )
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(f"{ctx}: hitpoints cannot decrease below {prev_hp}")
        if prev_lab is not None and lvl.star_laboratory_required < prev_lab:
            raise DataValidationError(
                f"{ctx}: star_laboratory_required cannot decrease below {prev_lab}"
            )
        prev_cost, prev_hp, prev_lab = (
            lvl.research_cost,
            lvl.hitpoints,
            lvl.star_laboratory_required,
        )


def validate_builder_hero(hero: BuilderHeroType) -> None:
    """Validate a single Builder Base hero definition."""
    hid = hero.id
    if not hid or not hero.name:
        raise DataValidationError("Builder Base hero id and name must be non-empty")
    _validate_metadata(hid, hero.source, hero.fetched_at)
    _validate_bb_resource(hid, "resource", hero.resource)
    if hero.target_type not in VALID_TARGET_TYPES:
        raise DataValidationError(f"{hid}: invalid target_type {hero.target_type!r}")
    if hero.range_tiles <= 0 or hero.movement_speed <= 0 or hero.attack_speed_seconds <= 0:
        raise DataValidationError(
            f"{hid}: range_tiles, movement_speed and attack_speed_seconds must be positive"
        )
    if hero.unlock_level < 1 or not hero.levels:
        raise DataValidationError(f"{hid}: unlock_level must be >= 1 and levels non-empty")

    prev_cost: int | None = None
    prev_hp: int | None = None
    prev_bh: int | None = None
    for expected_level, lvl in enumerate(hero.levels, start=hero.unlock_level):
        ctx = f"{hid} L{lvl.level}"
        if lvl.level != expected_level:
            raise DataValidationError(
                f"{hid}: levels must be contiguous starting at {hero.unlock_level} "
                f"(expected {expected_level}, got {lvl.level})"
            )
        if lvl.cost <= 0:
            raise DataValidationError(f"{ctx}: cost must be positive")
        _validate_bb_resource(ctx, "resource", lvl.resource)
        if lvl.upgrade_time_seconds < 0:
            raise DataValidationError(f"{ctx}: upgrade_time_seconds cannot be negative")
        if lvl.hitpoints <= 0 or lvl.dps <= 0:
            raise DataValidationError(f"{ctx}: hitpoints and dps must be positive")
        if lvl.builder_hall_required < 1:
            raise DataValidationError(f"{ctx}: builder_hall_required must be >= 1")
        if prev_cost is not None and lvl.cost < prev_cost:
            raise DataValidationError(f"{ctx}: cost ({lvl.cost}) cannot decrease below {prev_cost}")
        if prev_hp is not None and lvl.hitpoints < prev_hp:
            raise DataValidationError(f"{ctx}: hitpoints cannot decrease below {prev_hp}")
        if prev_bh is not None and lvl.builder_hall_required < prev_bh:
            raise DataValidationError(
                f"{ctx}: builder_hall_required cannot decrease below {prev_bh}"
            )
        prev_cost, prev_hp, prev_bh = lvl.cost, lvl.hitpoints, lvl.builder_hall_required


def _validate_bh_section(
    bh: int,
    section: str,
    entries: dict[str, object],
    catalog: dict[str, object] | None,
) -> None:
    singular = section[:-1] if section.endswith("s") else section
    for eid, limit in entries.items():
        if limit.max_count < 0 or limit.max_level < 0:  # type: ignore[attr-defined]
            raise DataValidationError(f"BH{bh} {eid}: max_count and max_level must be non-negative")
        if (limit.max_count == 0) != (limit.max_level == 0):  # type: ignore[attr-defined]
            raise DataValidationError(
                f"BH{bh} {eid}: max_count and max_level must either both be 0 or both be > 0"
            )
        if catalog is not None:
            if eid not in catalog:
                raise DataValidationError(f"BH{bh}: unknown Builder Base {singular} '{eid}'")
            if limit.max_level > 0:  # type: ignore[attr-defined]
                entity = catalog[eid]
                try:
                    lvl_obj = entity.get_level(limit.max_level)  # type: ignore[attr-defined]
                except KeyError as exc:
                    raise DataValidationError(
                        f"BH{bh} {eid}: max_level {limit.max_level} is not defined"  # type: ignore[attr-defined]
                    ) from exc
                if lvl_obj.builder_hall_required > bh:
                    raise DataValidationError(
                        f"BH{bh} {eid}: max_level {limit.max_level} requires "  # type: ignore[attr-defined]
                        f"BH{lvl_obj.builder_hall_required}"
                    )


def validate_builder_hall_limits(
    limits: dict[int, BuilderHallLimits],
    buildings: dict[str, BuilderBuildingType] | None = None,
    *,
    traps: dict[str, BuilderTrapType] | None = None,
    heroes: dict[str, BuilderHeroType] | None = None,
) -> None:
    """Validate Builder Hall unlock limits and optional cross-references."""
    if not limits:
        raise DataValidationError("builder_hall_limits must contain at least Builder Hall 1")
    for expected_bh, bh in enumerate(sorted(limits), start=1):
        if bh != expected_bh:
            raise DataValidationError(
                f"builder_hall_limits: Builder Hall levels must be contiguous starting at 1 "
                f"(expected {expected_bh}, got {bh})"
            )
        entry = limits[bh]
        _validate_metadata(f"BH{bh}", entry.source, entry.fetched_at)
        if entry.builder_hall_level != bh:
            raise DataValidationError(
                f"builder_hall_limits: key {bh} mismatches builder_hall_level "
                f"{entry.builder_hall_level}"
            )
        _validate_bh_section(bh, "buildings", entry.buildings, buildings)
        _validate_bh_section(bh, "traps", entry.traps, traps)
        _validate_bh_section(bh, "heroes", entry.heroes, heroes)


def validate_unique_builder_german_names(
    buildings: dict[str, BuilderBuildingType],
    traps: dict[str, BuilderTrapType] | None = None,
    troops: dict[str, BuilderTroopType] | None = None,
    heroes: dict[str, BuilderHeroType] | None = None,
) -> None:
    """Ensure every non-empty German display name is unique across all Builder Base entities."""
    seen: dict[str, str] = {}
    groups: list[tuple[str, dict[str, object]]] = [("building", buildings)]
    if traps:
        groups.append(("trap", traps))
    if troops:
        groups.append(("troop", troops))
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
                    f"duplicate Builder Base name_de {name_de!r} shared by "
                    f"{seen[key]} and {kind}:{eid}"
                )
            seen[key] = f"{kind}:{eid}"
