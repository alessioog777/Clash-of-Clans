"""Regression tests for all 10 review findings on cocplan (PR #13)."""

import pytest

from cocdata import load_game_data
from cocplan import (
    ActiveUpgrade,
    BuildingInstance,
    PlannerConfig,
    VillageState,
    plan_upgrades,
)


def _maxed_buildings(th_level: int, *, skip: set[str] | None = None) -> list[BuildingInstance]:
    gd = load_game_data()
    limits = gd.town_hall_limits[th_level].buildings
    result: list[BuildingInstance] = []
    for btype, limit in limits.items():
        if btype == "town_hall" or limit.max_count == 0:
            continue
        if skip and btype in skip:
            continue
        for idx in range(limit.max_count):
            result.append(BuildingInstance(btype, limit.max_level, f"{btype}_{idx + 1}"))
    return result


def test_1_budget_and_builder_limits() -> None:
    """Two upgrades affordable individually but not together -> only the higher-priority fits."""
    gd = load_game_data()
    # Mortar L2->L3 costs 90,000 Gold; Cannon L4->L5 costs 50,000 Gold (total 140,000 > 100,000).
    buildings = _maxed_buildings(5, skip={"mortar", "cannon"})
    buildings.extend(
        [
            BuildingInstance("mortar", 2, "mortar_1"),
            BuildingInstance("cannon", 4, "cannon_1"),
            BuildingInstance("cannon", 6, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )
    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=100_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=2,
    )

    choices = plan_upgrades(state, gd)
    assert len(choices) == 1
    assert choices[0].building_type == "mortar"
    assert choices[0].current_level == 2
    assert choices[0].target_level == 3
    assert choices[0].cost == 90_000
    assert choices[0].resource == "gold"


def test_1b_timed_upgrades_capped_by_free_builders_while_wall_does_not_consume_builder() -> None:
    """At most free_builders timed upgrades are returned; instant walls do not use a builder."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"mortar", "cannon", "wall"})
    buildings.extend(
        [
            BuildingInstance("mortar", 2, "mortar_1"),
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 6, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 4, f"wall_{i}") for i in range(1, 101))

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=950_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
    )
    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource) for c in choices
    ] == [
        ("wall", 4, 5, 20_000, "gold"),
        ("mortar", 2, 3, 90_000, "gold"),
    ]


def test_2_same_wall_not_suggested_twice_and_uses_fuller_resource() -> None:
    """A wall payable with Gold or Elixir must appear only once, picking the fuller resource."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"wall"})
    buildings.extend(BuildingInstance("wall", 4, f"wall_{i}") for i in range(1, 101))

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=400_000,
        elixir=900_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=2,
    )
    choices = plan_upgrades(state, gd)
    assert len(choices) == 1
    assert choices[0].building_type == "wall"
    assert choices[0].current_level == 4
    assert choices[0].target_level == 5
    assert choices[0].cost == 20_000
    assert choices[0].resource == "elixir"
    instance_ids = [c.instance_id for c in choices if c.instance_id is not None]
    assert len(instance_ids) == len(set(instance_ids))


def test_3_free_new_wall_never_promoted_as_wall_overflow() -> None:
    """Building a free level-1 Wall (cost 0) must not be promoted as wall_overflow."""
    gd = load_game_data()
    # Only 99 of 100 walls placed at TH5 (all existing walls maxed at L5), so only new L1 wall (0g).
    buildings = _maxed_buildings(5, skip={"cannon", "wall"})
    buildings.extend(
        [
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 6, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 5, f"wall_{i}") for i in range(1, 100))

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=1_000_000,
        elixir=500_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
    )
    choices = plan_upgrades(state, gd)
    assert choices[0].building_type == "cannon"
    assert choices[0].current_level == 5
    assert choices[0].target_level == 6
    wall_choices = [c for c in choices if c.building_type == "wall"]
    assert len(wall_choices) == 1
    assert wall_choices[0].cost == 0
    assert wall_choices[0].priority_group == "wall"
    assert "excess" not in wall_choices[0].reason.lower()


def test_4_wall_break_does_not_skip_higher_elixir_affordable_wall() -> None:
    """When lowest wall is unaffordable (Gold=0), a higher wall payable in Elixir is still found."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"wall"})
    buildings.append(BuildingInstance("wall", 2, "wall_low"))
    buildings.append(BuildingInstance("wall", 4, "wall_high"))
    buildings.extend(BuildingInstance("wall", 5, f"wall_{i}") for i in range(3, 101))

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=0,
        elixir=500_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
    )
    choices = plan_upgrades(state, gd)
    assert len(choices) == 1
    assert choices[0].building_type == "wall"
    assert choices[0].instance_id == "wall_high"
    assert choices[0].current_level == 4
    assert choices[0].target_level == 5
    assert choices[0].cost == 20_000
    assert choices[0].resource == "elixir"


def test_5_validate_state_rejects_all_invalid_states() -> None:
    gd = load_game_data()

    # Non-int level (bool or str).
    with pytest.raises(ValueError, match="level"):
        plan_upgrades(
            VillageState(3, (BuildingInstance("cannon", True),), 0, 0, 100_000, 100_000, 1),
            gd,
        )

    # Level above building's max defined level.
    with pytest.raises(ValueError, match="exceeds"):
        plan_upgrades(
            VillageState(8, (BuildingInstance("cannon", 99),), 0, 0, 100_000, 100_000, 1),
            gd,
        )

    # Level above current Town Hall limit (Cannon max at TH3 is 4).
    with pytest.raises(ValueError, match="Town Hall"):
        plan_upgrades(
            VillageState(3, (BuildingInstance("cannon", 5),), 0, 0, 100_000, 100_000, 1),
            gd,
        )

    # More buildings than TH max_count (TH3 allows at most 2 Cannons).
    with pytest.raises(ValueError, match="max_count"):
        plan_upgrades(
            VillageState(
                3,
                (
                    BuildingInstance("cannon", 1, "c1"),
                    BuildingInstance("cannon", 1, "c2"),
                    BuildingInstance("cannon", 1, "c3"),
                ),
                0,
                0,
                100_000,
                100_000,
                1,
            ),
            gd,
        )

    # Resource exceeds storage capacity.
    with pytest.raises(ValueError, match="exceeds capacity"):
        plan_upgrades(
            VillageState(3, (), 200_000, 0, 100_000, 100_000, 1),
            gd,
        )

    # ActiveUpgrade without matching building.
    with pytest.raises(ValueError, match="no matching building"):
        plan_upgrades(
            VillageState(
                3,
                (BuildingInstance("cannon", 1, "c1"),),
                0,
                0,
                100_000,
                100_000,
                1,
                active_upgrades=(ActiveUpgrade("cannon", target_level=4, remaining_seconds=60),),
            ),
            gd,
        )

    # ActiveUpgrade with target_level exceeding TH limit.
    with pytest.raises(ValueError, match="target_level"):
        plan_upgrades(
            VillageState(
                3,
                (BuildingInstance("cannon", 4, "c1"),),
                0,
                0,
                100_000,
                100_000,
                1,
                active_upgrades=(ActiveUpgrade("cannon", target_level=5, remaining_seconds=60),),
            ),
            gd,
        )


def test_6_unknown_building_level_and_unknown_capacities() -> None:
    """Unknown level skips itself and blocks TH; None capacity disables cap rules."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"cannon"})
    buildings.extend(
        [
            BuildingInstance("cannon", None, "cannon_unknown"),
            BuildingInstance("cannon", 6, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=800_000,
        elixir=800_000,
        gold_capacity=None,
        elixir_capacity=None,
        free_builders=2,
    )
    choices = plan_upgrades(state, gd)
    # Unknown cannon cannot be upgraded, and TH6 is blocked because village is not confirmed maxed.
    assert choices == []

    # With another known upgradeable cannon and None capacities, planning works without TypeError.
    buildings[buildings.index(BuildingInstance("cannon", 6, "cannon_2"))] = BuildingInstance(
        "cannon", 5, "cannon_2"
    )
    state_with_known = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=800_000,
        elixir=800_000,
        gold_capacity=None,
        elixir_capacity=None,
        free_builders=1,
    )
    choices2 = plan_upgrades(state_with_known, gd)
    assert len(choices2) == 1
    assert choices2[0].instance_id == "cannon_2"
    assert choices2[0].target_level == 6


def test_7_planner_config_rejects_bad_threshold_and_unknown_buildings() -> None:
    gd = load_game_data()

    with pytest.raises(ValueError, match="last_builder_threshold"):
        PlannerConfig(last_builder_threshold=0)

    state = VillageState(1, (), 500, 500, 2_500, 2_500, 1)
    bad_groups = PlannerConfig(priority_groups=(("offense", ("nonexistent_building",)),))
    with pytest.raises(ValueError, match="nonexistent_building"):
        plan_upgrades(state, gd, bad_groups)

    bad_storage = PlannerConfig(storage_by_resource=(("gold", "fake_storage"),))
    with pytest.raises(ValueError, match="fake_storage"):
        plan_upgrades(state, gd, bad_storage)


def test_8_storage_bottleneck_triggers_only_for_highest_priority_target_per_resource() -> None:
    """If the highest-priority pending Gold target fits in capacity, do not trigger bottleneck."""
    gd = load_game_data()
    # At TH5: Air Defense (priority 0 in defense) L1->L2 costs 90,000 Gold (fits in 100,000 cap).
    # Wizard Tower (priority 1 in defense) L1->L2 costs 150,000 Gold (> 100,000 cap).
    # Highest-priority pending Gold target is Air Defense -> NOT blocked -> Air Defense ranks #1!
    buildings = _maxed_buildings(5, skip={"air_defense", "wizard_tower", "gold_storage"})
    buildings.extend(
        [
            BuildingInstance("air_defense", 1, "ad_1"),
            BuildingInstance("wizard_tower", 1, "wt_1"),
            BuildingInstance("gold_storage", 5, "gs_1"),
            BuildingInstance("gold_storage", 5, "gs_2"),
        ]
    )

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=95_000,
        elixir=50_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=2,
    )
    choices = plan_upgrades(state, gd)
    assert choices[0].building_type == "air_defense"
    assert choices[0].current_level == 1
    assert choices[0].target_level == 2
    assert choices[0].cost == 90_000
    assert choices[0].priority_group == "defense"
    assert all(c.priority_group != "storage_bottleneck" for c in choices)


def test_9_identical_buildings_each_get_own_choice_with_instance_id() -> None:
    """Two idle Cannons of the same level produce two distinct choices with their instance_ids."""
    gd = load_game_data()
    buildings = _maxed_buildings(3, skip={"cannon"})
    buildings.extend(
        [
            BuildingInstance("cannon", 3, "cannon_1"),
            BuildingInstance("cannon", 3, "cannon_2"),
        ]
    )
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=40_000,
        elixir=0,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=2,
    )
    choices = plan_upgrades(state, gd)
    assert len(choices) == 2
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost) for c in choices
    ] == [
        ("cannon", "cannon_1", 3, 4, 16_000),
        ("cannon", "cannon_2", 3, 4, 16_000),
    ]


def test_10_town_hall_ranking_documented_position_when_rushing() -> None:
    """With max_before_town_hall=False, Town Hall ranks after storage and before wall by default."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"cannon", "gold_storage", "wall"})
    buildings.extend(
        [
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 6, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
            BuildingInstance("gold_storage", 8, "gs_1"),
            BuildingInstance("gold_storage", 9, "gs_2"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 4, f"wall_{i}") for i in range(1, 101))

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=700_000,
        elixir=200_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=4,
    )
    cfg = PlannerConfig(max_before_town_hall=False)
    choices = plan_upgrades(state, gd, cfg)
    types_in_order = [c.building_type for c in choices]
    assert types_in_order == ["cannon", "gold_storage", "town_hall", "wall"]
