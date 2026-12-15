"""Parametrized validation matrix covering every invalid VillageState rule."""

import pytest

from cocdata import load_game_data
from cocplan import ActiveUpgrade, BuildingInstance, PlannerConfig, VillageState, plan_upgrades

_INVALID_STATE_CASES: list[tuple[str, VillageState, str]] = [
    (
        "unsupported_town_hall_level",
        VillageState(99, (), 0, 0, 100, 100, 1),
        r"Unsupported town_hall_level",
    ),
    (
        "bool_town_hall_level",
        VillageState(True, (), 0, 0, 100, 100, 1),  # type: ignore[arg-type]
        r"Unsupported town_hall_level",
    ),
    (
        "negative_gold",
        VillageState(1, (), -1, 0, 100, 100, 1),
        r"gold must be a non-negative integer",
    ),
    (
        "bool_elixir",
        VillageState(1, (), 0, True, 100, 100, 1),  # type: ignore[arg-type]
        r"elixir must be a non-negative integer",
    ),
    (
        "negative_dark_elixir",
        VillageState(1, (), 0, 0, 100, 100, 1, dark_elixir=-5),
        r"dark_elixir must be a non-negative integer",
    ),
    (
        "negative_free_builders",
        VillageState(1, (), 0, 0, 100, 100, -1),
        r"free_builders must be a non-negative integer",
    ),
    (
        "negative_gold_capacity",
        VillageState(1, (), 0, 0, -10, 100, 1),
        r"gold_capacity must be a non-negative integer or None",
    ),
    (
        "negative_elixir_capacity",
        VillageState(1, (), 0, 0, 100, -10, 1),
        r"elixir_capacity must be a non-negative integer or None",
    ),
    (
        "bool_elixir_capacity",
        VillageState(1, (), 0, 0, 100, True, 1),  # type: ignore[arg-type]
        r"elixir_capacity must be a non-negative integer or None",
    ),
    (
        "negative_dark_elixir_capacity",
        VillageState(7, (), 0, 0, 100, 100, 1, dark_elixir_capacity=-5),
        r"dark_elixir_capacity must be a non-negative integer or None",
    ),
    (
        "bool_dark_elixir_capacity",
        VillageState(7, (), 0, 0, 100, 100, 1, dark_elixir_capacity=False),  # type: ignore[arg-type]
        r"dark_elixir_capacity must be a non-negative integer or None",
    ),
    (
        "gold_exceeds_capacity",
        VillageState(1, (), 200, 0, 100, 100, 1),
        r"gold \(200\) exceeds capacity \(100\)",
    ),
    (
        "elixir_exceeds_capacity",
        VillageState(1, (), 0, 200, 100, 100, 1),
        r"elixir \(200\) exceeds capacity \(100\)",
    ),
    (
        "dark_elixir_exceeds_capacity",
        VillageState(7, (), 0, 0, 100, 100, 1, dark_elixir=500, dark_elixir_capacity=100),
        r"dark_elixir \(500\) exceeds capacity \(100\)",
    ),
    (
        "building_instance_id_not_str",
        VillageState(3, (BuildingInstance("cannon", 1, 123),), 0, 0, 100, 100, 1),  # type: ignore[arg-type]
        r"BuildingInstance\.instance_id must be a str or None",
    ),
    (
        "duplicate_building_instance_id",
        VillageState(
            3,
            (
                BuildingInstance("cannon", 1, "dup_1"),
                BuildingInstance("cannon", 2, "dup_1"),
            ),
            0,
            0,
            100,
            100,
            1,
        ),
        r"Duplicate instance_id in village buildings: 'dup_1'",
    ),
    (
        "unknown_building_type",
        VillageState(3, (BuildingInstance("not_a_building", 1),), 0, 0, 100, 100, 1),
        r"Unknown building_type in village: 'not_a_building'",
    ),
    (
        "building_level_not_int_bool",
        VillageState(3, (BuildingInstance("cannon", True),), 0, 0, 100, 100, 1),  # type: ignore[arg-type]
        r"Building level for 'cannon' must be an int or None",
    ),
    (
        "building_level_not_int_str",
        VillageState(3, (BuildingInstance("cannon", "2"),), 0, 0, 100, 100, 1),  # type: ignore[arg-type]
        r"Building level for 'cannon' must be an int or None",
    ),
    (
        "building_level_below_one",
        VillageState(3, (BuildingInstance("cannon", 0),), 0, 0, 100, 100, 1),
        r"Building level for 'cannon' must be >= 1",
    ),
    (
        "building_level_above_defined_max",
        VillageState(5, (BuildingInstance("cannon", 99),), 0, 0, 100, 100, 1),
        r"exceeds maximum defined level",
    ),
    (
        "building_level_above_th_limit",
        VillageState(3, (BuildingInstance("cannon", 5),), 0, 0, 100, 100, 1),
        r"exceeds Town Hall 3 max_level 4",
    ),
    (
        "town_hall_building_level_mismatch",
        VillageState(5, (BuildingInstance("town_hall", 4, "th_1"),), 0, 0, 100, 100, 1),
        r"town_hall building level \(4\) does not match town_hall_level \(5\)",
    ),
    (
        "multiple_town_hall_buildings",
        VillageState(
            3,
            (
                BuildingInstance("town_hall", 3, "th_1"),
                BuildingInstance("town_hall", 3, "th_2"),
            ),
            0,
            0,
            100,
            100,
            1,
        ),
        r"more than 1 'town_hall' building",
    ),
    (
        "building_count_exceeds_max_count",
        VillageState(
            3,
            (
                BuildingInstance("cannon", 1, "c1"),
                BuildingInstance("cannon", 1, "c2"),
                BuildingInstance("cannon", 1, "c3"),
            ),
            0,
            0,
            100,
            100,
            1,
        ),
        r"exceeding Town Hall 3 max_count 2",
    ),
    (
        "active_upgrade_instance_id_not_str",
        VillageState(
            3,
            (BuildingInstance("cannon", 1, "c1"),),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("cannon", 2, 60, instance_id=42),),  # type: ignore[arg-type]
        ),
        r"ActiveUpgrade\.instance_id must be a str or None",
    ),
    (
        "active_upgrade_unknown_building",
        VillageState(
            3,
            (),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("not_a_building", 1, 60),),
        ),
        r"Unknown building_type in active_upgrades: 'not_a_building'",
    ),
    (
        "active_upgrade_invalid_target_level",
        VillageState(
            3,
            (),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("cannon", 0, 60),),
        ),
        r"ActiveUpgrade target_level must be an int >= 1",
    ),
    (
        "active_upgrade_negative_remaining_seconds",
        VillageState(
            3,
            (),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("cannon", 1, -10),),
        ),
        r"ActiveUpgrade\.remaining_seconds must be a non-negative integer",
    ),
    (
        "active_upgrade_target_exceeds_defined_max",
        VillageState(
            5,
            (),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("cannon", 99, 60),),
        ),
        r"ActiveUpgrade target_level 99 exceeds max level",
    ),
    (
        "active_upgrade_target_exceeds_th_limit",
        VillageState(
            3,
            (BuildingInstance("cannon", 4, "c1"),),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("cannon", 5, 60, instance_id="c1"),),
        ),
        r"exceeds Town Hall 3 max_level 4",
    ),
    (
        "active_upgrade_town_hall_wrong_target",
        VillageState(
            3,
            (),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("town_hall", 5, 60),),
        ),
        r"ActiveUpgrade Town Hall target_level must be 4, got 5",
    ),
    (
        "multiple_active_town_hall_upgrades",
        VillageState(
            3,
            (),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(
                ActiveUpgrade("town_hall", 4, 60),
                ActiveUpgrade("town_hall", 4, 120),
            ),
        ),
        r"Multiple active Town Hall upgrades",
    ),
    (
        "active_new_build_reuses_existing_instance_id",
        VillageState(
            3,
            (BuildingInstance("cannon", 1, "c1"),),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("cannon", 1, 60, instance_id="c1"),),
        ),
        r"cannot reuse existing instance_id 'c1'",
    ),
    (
        "active_upgrade_without_matching_building",
        VillageState(
            3,
            (BuildingInstance("cannon", 1, "c1"),),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("cannon", 4, 60),),
        ),
        r"has no matching building in village",
    ),
    (
        "active_new_build_pushes_count_over_max_count",
        VillageState(
            3,
            (
                BuildingInstance("cannon", 1, "c1"),
                BuildingInstance("cannon", 1, "c2"),
            ),
            0,
            0,
            100,
            100,
            1,
            active_upgrades=(ActiveUpgrade("cannon", 1, 60),),
        ),
        r"exceeding Town Hall 3 max_count 2",
    ),
]


@pytest.mark.parametrize(
    ("case_id", "invalid_state", "expected_pattern"),
    _INVALID_STATE_CASES,
    ids=[case[0] for case in _INVALID_STATE_CASES],
)
def test_invalid_village_state_rejected(
    case_id: str,
    invalid_state: VillageState,
    expected_pattern: str,
) -> None:
    gd = load_game_data()
    with pytest.raises(ValueError, match=expected_pattern):
        plan_upgrades(invalid_state, gd)


_INVALID_CONFIG_CASES: list[tuple[str, dict[str, object], str]] = [
    (
        "empty_priority_groups",
        {"priority_groups": ()},
        r"priority_groups must not be empty",
    ),
    (
        "empty_group_name",
        {"priority_groups": (("", ("cannon",)),)},
        r"priority group name must be a non-empty string",
    ),
]


@pytest.mark.parametrize(
    ("case_id", "kwargs", "expected_pattern"),
    _INVALID_CONFIG_CASES,
    ids=[case[0] for case in _INVALID_CONFIG_CASES],
)
def test_invalid_planner_config_rejected(
    case_id: str,
    kwargs: dict[str, object],
    expected_pattern: str,
) -> None:
    with pytest.raises(ValueError, match=expected_pattern):
        PlannerConfig(**kwargs)  # type: ignore[arg-type]
