"""Strict validation of VillageState and PlannerConfig against cocdata."""

from cocdata import GameData
from cocplan.config import PlannerConfig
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


def validate_config(config: PlannerConfig, game_data: GameData) -> None:
    """Ensure all building types referenced by ``config`` exist in ``game_data``."""
    for group_name, building_types in config.priority_groups:
        for btype in building_types:
            if btype not in game_data.buildings:
                raise ValueError(
                    f"Unknown building type {btype!r} in priority_groups[{group_name!r}]"
                )
    for resource, btype in config.storage_by_resource:
        if btype not in game_data.buildings:
            raise ValueError(
                f"Unknown building type {btype!r} in storage_by_resource[{resource!r}]"
            )


def _match_active_upgrades(
    state: VillageState,
    game_data: GameData,
) -> tuple[set[int], dict[str, int]]:
    """Validate active upgrades and match them to existing buildings or new builds."""
    th_limits = game_data.town_hall_limits[state.town_hall_level].buildings
    busy_indices: set[int] = set()
    active_new_builds: dict[str, int] = {}
    th_active_count = 0

    for active in state.active_upgrades:
        _validate_active_entry(active, state, game_data, th_limits)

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

        matched_index = _find_matching_building(state.buildings, active, busy_indices)
        if matched_index is None:
            raise ValueError(
                f"ActiveUpgrade for {active.building_type!r} -> level {active.target_level} "
                f"has no matching building in village"
            )
        busy_indices.add(matched_index)

    return busy_indices, active_new_builds


def _validate_active_entry(
    active: ActiveUpgrade,
    state: VillageState,
    game_data: GameData,
    th_limits: dict[str, object],
) -> None:
    if active.building_type not in game_data.buildings:
        raise ValueError(f"Unknown building_type in active_upgrades: {active.building_type!r}")
    if type(active.target_level) is not int or active.target_level < 1:
        raise ValueError(
            f"ActiveUpgrade target_level must be an int >= 1, got {active.target_level!r}"
        )
    _require_non_negative_int(active.remaining_seconds, "ActiveUpgrade.remaining_seconds")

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
    expected_level = active.target_level - 1
    if active.instance_id is not None:
        for idx, inst in enumerate(buildings):
            if (
                idx not in busy_indices
                and inst.building_type == active.building_type
                and inst.instance_id == active.instance_id
                and inst.level == expected_level
            ):
                return idx
        return None

    for idx, inst in enumerate(buildings):
        if (
            idx not in busy_indices
            and inst.building_type == active.building_type
            and inst.level == expected_level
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
    counts_by_type: dict[str, int] = {}

    for building in state.buildings:
        btype = building.building_type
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
            if building.level > limit.max_level:
                raise ValueError(
                    f"Building level {building.level} for {btype!r} exceeds Town Hall "
                    f"{state.town_hall_level} max_level {limit.max_level}"
                )

    busy_indices, active_new_builds = _match_active_upgrades(state, game_data)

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
