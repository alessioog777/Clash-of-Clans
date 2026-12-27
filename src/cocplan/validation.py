"""Strict validation of VillageState and PlannerConfig against cocdata."""

from cocdata import GameData
from cocplan.config import VALID_RESOURCES, PlannerConfig
from cocplan.models import ActiveUpgrade, BuildingInstance, VillageState


def _require_non_negative_int(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer, got {value!r}")
    return value


def _require_optional_non_negative_int(value: object, name: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer or None, got {value!r}")
    return value


def _require_optional_str(value: object, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a str or None, got {type(value).__name__}")
    return value


def validate_config(config: PlannerConfig, game_data: GameData) -> None:
    """Ensure ``config`` rules and building references are valid for ``game_data``."""
    seen_groups: set[str] = set()
    for group_name, building_types in config.priority_groups:
        if not isinstance(group_name, str) or not group_name:
            raise ValueError("priority group name must be a non-empty string")
        if group_name in seen_groups:
            raise ValueError(f"Duplicate group name in priority_groups: {group_name!r}")
        seen_groups.add(group_name)
        if not building_types:
            raise ValueError(f"Priority group {group_name!r} must not be empty")
        for btype in building_types:
            if btype not in game_data.buildings:
                raise ValueError(
                    f"Unknown building type {btype!r} in priority_groups[{group_name!r}]"
                )
    for resource, btype in config.storage_by_resource:
        if resource not in VALID_RESOURCES:
            raise ValueError(f"Invalid resource key in storage_by_resource: {resource!r}")
        if btype not in game_data.buildings:
            raise ValueError(
                f"Unknown building type {btype!r} in storage_by_resource[{resource!r}]"
            )


def _match_active_upgrades(
    state: VillageState,
    game_data: GameData,
    existing_instance_ids: set[str],
) -> tuple[set[int], dict[str, int]]:
    """Validate active upgrades and match them in two order-independent passes.

    Pass 1 assigns all ``ActiveUpgrade`` entries with an explicit ``instance_id``;
    Pass 2 assigns remaining ``ActiveUpgrade`` entries without ``instance_id``.
    """
    busy_indices: set[int] = set()
    active_new_builds: dict[str, int] = {}
    th_active_count = 0
    upgrades_with_id: list[ActiveUpgrade] = []
    upgrades_without_id: list[ActiveUpgrade] = []

    for active in state.active_upgrades:
        _validate_active_entry(active, state, game_data, existing_instance_ids)

        if active.building_type == "town_hall":
            th_active_count += 1
            if th_active_count > 1:
                raise ValueError("Multiple active Town Hall upgrades are not allowed")
            continue

        if active.target_level == 1:
            active_new_builds[active.building_type] = (
                active_new_builds.get(active.building_type, 0) + 1
            )
            continue

        if active.instance_id is not None:
            upgrades_with_id.append(active)
        else:
            upgrades_without_id.append(active)

    for active in (*upgrades_with_id, *upgrades_without_id):
        matched_index = _find_matching_building(state.buildings, active, busy_indices)
        if matched_index is None:
            raise ValueError(
                f"ActiveUpgrade for {active.building_type!r} -> level {active.target_level} "
                f"has no matching building in village"
            )
        busy_indices.add(matched_index)

    return busy_indices, active_new_builds


def _th_weapons(game_data: GameData) -> dict[str, object]:
    th_def = game_data.buildings.get("town_hall")
    return {} if th_def is None else {w.id: w for w in th_def.weapons}


def _validate_active_entry(
    active: ActiveUpgrade,
    state: VillageState,
    game_data: GameData,
    existing_instance_ids: set[str],
) -> None:
    _require_optional_str(active.instance_id, "ActiveUpgrade.instance_id")
    if type(active.target_level) is not int or active.target_level < 1:
        raise ValueError(
            f"ActiveUpgrade target_level must be an int >= 1, got {active.target_level!r}"
        )
    _require_non_negative_int(active.remaining_seconds, "ActiveUpgrade.remaining_seconds")

    weapons = _th_weapons(game_data)
    if active.building_type in weapons:
        weapon = weapons[active.building_type]
        if weapon.town_hall_level != state.town_hall_level:
            raise ValueError(
                f"ActiveUpgrade Town Hall weapon {active.building_type!r} is not valid for "
                f"Town Hall {state.town_hall_level}"
            )
        if active.target_level > len(weapon.levels):
            raise ValueError(
                f"ActiveUpgrade target_level {active.target_level} exceeds max level "
                f"{len(weapon.levels)} for {active.building_type!r}"
            )
        return

    if active.building_type not in game_data.buildings:
        raise ValueError(f"Unknown building_type in active_upgrades: {active.building_type!r}")

    bdef = game_data.buildings[active.building_type]
    if active.target_level > len(bdef.levels):
        raise ValueError(
            f"ActiveUpgrade target_level {active.target_level} exceeds max level "
            f"{len(bdef.levels)} for {active.building_type!r}"
        )

    if active.building_type == "town_hall":
        if active.target_level != state.town_hall_level + 1:
            raise ValueError(
                f"ActiveUpgrade Town Hall target_level must be {state.town_hall_level + 1}, "
                f"got {active.target_level}"
            )
        return

    if active.target_level == 1 and active.instance_id in existing_instance_ids:
        raise ValueError(
            f"ActiveUpgrade new build (target_level=1) cannot reuse existing instance_id "
            f"{active.instance_id!r}"
        )

    limit = game_data.town_hall_limits[state.town_hall_level].buildings[active.building_type]
    if active.target_level > limit.max_level:
        raise ValueError(
            f"ActiveUpgrade target_level {active.target_level} for {active.building_type!r} "
            f"exceeds Town Hall {state.town_hall_level} max_level {limit.max_level}"
        )


def _find_matching_building(
    buildings: tuple[BuildingInstance, ...],
    active: ActiveUpgrade,
    busy_indices: set[int],
) -> int | None:
    """Find an unmatched building matching ``active`` (exact level first, then ``level=None``)."""
    expected_level = active.target_level - 1
    if active.instance_id is not None:
        for idx, inst in enumerate(buildings):
            if (
                idx not in busy_indices
                and inst.building_type == active.building_type
                and inst.instance_id == active.instance_id
                and (inst.level == expected_level or inst.level is None)
            ):
                return idx
        return None

    # Pass 1: exact level match.
    for idx, inst in enumerate(buildings):
        if (
            idx not in busy_indices
            and inst.building_type == active.building_type
            and inst.level == expected_level
        ):
            return idx

    # Pass 2: fallback to a building of the same type with unknown level (level=None).
    for idx, inst in enumerate(buildings):
        if (
            idx not in busy_indices
            and inst.building_type == active.building_type
            and inst.level is None
        ):
            return idx
    return None


def validate_state(
    state: VillageState,
    game_data: GameData,
) -> tuple[set[int], dict[str, int]]:
    """Validate ``state`` against ``game_data`` and return busy indices & active new builds."""
    if (
        type(state.town_hall_level) is not int
        or state.town_hall_level not in game_data.town_hall_limits
    ):
        raise ValueError(f"Unsupported town_hall_level: {state.town_hall_level!r}")

    gold = _require_non_negative_int(state.gold, "gold")
    elixir = _require_non_negative_int(state.elixir, "elixir")
    dark_elixir = _require_non_negative_int(state.dark_elixir, "dark_elixir")
    _require_non_negative_int(state.free_builders, "free_builders")

    gold_cap = _require_optional_non_negative_int(state.gold_capacity, "gold_capacity")
    elixir_cap = _require_optional_non_negative_int(state.elixir_capacity, "elixir_capacity")
    dark_cap = _require_optional_non_negative_int(
        state.dark_elixir_capacity, "dark_elixir_capacity"
    )

    for res_name, amount, cap in (
        ("gold", gold, gold_cap),
        ("elixir", elixir, elixir_cap),
        ("dark_elixir", dark_elixir, dark_cap),
    ):
        if cap is not None and amount > cap:
            raise ValueError(f"{res_name} ({amount}) exceeds capacity ({cap})")

    th_limits = game_data.town_hall_limits[state.town_hall_level].buildings
    weapons = _th_weapons(game_data)
    counts_by_type: dict[str, int] = {}
    existing_instance_ids: set[str] = set()

    for building in state.buildings:
        instance_id = _require_optional_str(building.instance_id, "BuildingInstance.instance_id")
        if instance_id is not None:
            if instance_id in existing_instance_ids:
                raise ValueError(f"Duplicate instance_id in village buildings: {instance_id!r}")
            existing_instance_ids.add(instance_id)

        btype = building.building_type
        if btype in weapons:
            weapon = weapons[btype]
            if weapon.town_hall_level != state.town_hall_level:
                raise ValueError(
                    f"Town Hall weapon {btype!r} is not valid for Town Hall {state.town_hall_level}"
                )
            counts_by_type[btype] = counts_by_type.get(btype, 0) + 1
            if counts_by_type[btype] > 1:
                raise ValueError(f"Village cannot contain more than 1 {btype!r} weapon")
            if building.level is not None:
                if type(building.level) is not int:
                    raise ValueError(
                        f"Building level for {btype!r} must be an int or None, "
                        f"got {building.level!r}"
                    )
                if building.level < 1 or building.level > len(weapon.levels):
                    raise ValueError(
                        f"Building level {building.level} for {btype!r} exceeds maximum defined "
                        f"level {len(weapon.levels)}"
                    )
            continue
        if btype not in game_data.buildings:
            raise ValueError(f"Unknown building_type in village: {btype!r}")
        bdef = game_data.buildings[btype]
        limit = th_limits[btype]
        counts_by_type[btype] = counts_by_type.get(btype, 0) + 1

        if building.level is not None:
            if type(building.level) is not int:
                raise ValueError(
                    f"Building level for {btype!r} must be an int or None, got {building.level!r}"
                )
            if building.level < 1:
                raise ValueError(f"Building level for {btype!r} must be >= 1, got {building.level}")
            if building.level > len(bdef.levels):
                raise ValueError(
                    f"Building level {building.level} for {btype!r} exceeds maximum defined "
                    f"level {len(bdef.levels)}"
                )
            if btype == "town_hall" and building.level != state.town_hall_level:
                raise ValueError(
                    f"town_hall building level ({building.level}) does not match "
                    f"town_hall_level ({state.town_hall_level})"
                )
            if building.level > limit.max_level:
                raise ValueError(
                    f"Building level {building.level} for {btype!r} exceeds Town Hall "
                    f"{state.town_hall_level} max_level {limit.max_level}"
                )

    busy_indices, active_new_builds = _match_active_upgrades(
        state, game_data, existing_instance_ids
    )

    for btype, limit in th_limits.items():
        if btype == "town_hall":
            if counts_by_type.get("town_hall", 0) > 1:
                raise ValueError("Village cannot contain more than 1 'town_hall' building")
            continue
        total = counts_by_type.get(btype, 0) + active_new_builds.get(btype, 0)
        if total > limit.max_count:
            raise ValueError(
                f"Village has {total} {btype!r} building(s), exceeding Town Hall "
                f"{state.town_hall_level} max_count {limit.max_count}"
            )

    return busy_indices, active_new_builds
