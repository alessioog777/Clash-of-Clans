"""Rule, configuration, and edge-case tests for cocplan."""

import pytest

from cocdata import load_game_data
from cocplan import (
    ActiveUpgrade,
    BuildingInstance,
    PlannerConfig,
    VillageState,
    next_upgrades,
    plan_upgrades,
)


def test_never_suggests_upgrades_disallowed_by_town_hall_level() -> None:
    gd = load_game_data()
    # At TH4, Wizard Tower is not unlocked yet and Cannon maxes at level 5.
    state = VillageState(
        town_hall_level=4,
        buildings=(
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 5, "cannon_2"),
        ),
        gold=500_000,
        elixir=500_000,
        gold_capacity=500_000,
        elixir_capacity=500_000,
        free_builders=2,
    )

    choices = plan_upgrades(state, gd)
    assert all(c.building_type != "wizard_tower" for c in choices)
    assert all(c.building_type != "cannon" for c in choices)


def test_idle_builder_receives_affordable_fallback_when_top_priority_unaffordable() -> None:
    gd = load_game_data()
    # Army Camp L4 -> L5 costs 250,000 Elixir (unaffordable with 5,000 Elixir),
    # while Gold Mine L1 -> L2 costs only 300 Elixir (affordable).
    state = VillageState(
        town_hall_level=5,
        buildings=(
            BuildingInstance("army_camp", 4, "camp_1"),
            BuildingInstance("army_camp", 4, "camp_2"),
            BuildingInstance("army_camp", 4, "camp_3"),
            BuildingInstance("gold_mine", 1, "mine_1"),
        ),
        gold=0,
        elixir=5_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
    )

    choices = plan_upgrades(state, gd)
    assert choices
    # Army camp L5 is unaffordable, so an affordable upgrade is still recommended.
    assert all(c.cost <= state.resource_amount(c.resource) for c in choices)
    assert any(c.building_type == "gold_mine" for c in choices)


def test_active_upgrades_exclude_busy_buildings_and_in_progress_new_builds() -> None:
    gd = load_game_data()
    # TH3 allows 1 Mortar. If a Mortar (0 -> 1) is already under construction,
    # planner must not propose building another Mortar.
    state = VillageState(
        town_hall_level=3,
        buildings=(BuildingInstance("cannon", 3, "cannon_1"),),
        gold=50_000,
        elixir=50_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=1,
        active_upgrades=(
            ActiveUpgrade("mortar", target_level=1, remaining_seconds=900),
            ActiveUpgrade("cannon", target_level=4, remaining_seconds=600, instance_id="cannon_1"),
        ),
    )

    choices = plan_upgrades(state, gd)
    assert all(c.building_type != "mortar" for c in choices)
    assert all(c.instance_id != "cannon_1" for c in choices)


def test_custom_priority_groups_config_changes_ranking() -> None:
    gd = load_game_data()
    state = VillageState(
        town_hall_level=3,
        buildings=(
            BuildingInstance("army_camp", 2, "camp_1"),
            BuildingInstance("army_camp", 2, "camp_2"),
            BuildingInstance("cannon", 3, "cannon_1"),
            BuildingInstance("cannon", 3, "cannon_2"),
        ),
        gold=50_000,
        elixir=50_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=2,
    )

    defense_first = PlannerConfig(
        priority_groups=(
            ("defense", ("cannon", "mortar", "archer_tower", "air_defense", "wizard_tower")),
            ("offense", ("army_camp", "barracks", "laboratory", "clan_castle")),
            ("resource", ("gold_mine", "elixir_collector", "dark_elixir_drill")),
            ("storage", ("gold_storage", "elixir_storage", "dark_elixir_storage")),
            ("wall", ("wall",)),
        )
    )
    choices = plan_upgrades(state, gd, defense_first)
    assert choices[0].priority_group == "defense"
    assert choices[0].building_type == "cannon"


def test_require_max_walls_toggle_allows_town_hall_with_low_walls() -> None:
    gd = load_game_data()
    limits = gd.town_hall_limits[4].buildings
    buildings = []
    for btype, limit in limits.items():
        if btype == "town_hall" or limit.max_count == 0:
            continue
        lvl = 1 if btype == "wall" else limit.max_level
        for idx in range(limit.max_count):
            buildings.append(BuildingInstance(btype, lvl, f"{btype}_{idx + 1}"))

    state = VillageState(
        town_hall_level=4,
        buildings=tuple(buildings),
        gold=200_000,
        elixir=200_000,
        gold_capacity=500_000,
        elixir_capacity=500_000,
        free_builders=2,
    )

    # Default config requires walls maxed before TH5.
    default_choices = plan_upgrades(state, gd)
    assert all(c.building_type != "town_hall" for c in default_choices)

    # Turning off wall requirement unlocks TH5 immediately.
    cfg = PlannerConfig(require_max_walls_before_town_hall=False)
    relaxed_choices = plan_upgrades(state, gd, cfg)
    assert any(c.building_type == "town_hall" and c.target_level == 5 for c in relaxed_choices)


def test_wall_level_5_can_be_upgraded_with_elixir_when_gold_is_empty() -> None:
    gd = load_game_data()
    limits = gd.town_hall_limits[5].buildings
    buildings = []
    for btype, limit in limits.items():
        if btype == "town_hall" or limit.max_count == 0:
            continue
        lvl = 4 if btype == "wall" else limit.max_level
        for idx in range(limit.max_count):
            buildings.append(BuildingInstance(btype, lvl, f"{btype}_{idx + 1}"))

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=0,
        elixir=900_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
    )

    choices = plan_upgrades(state, gd)
    assert len(choices) == 1
    assert choices[0].building_type == "wall"
    assert choices[0].target_level == 5
    assert choices[0].resource == "elixir"


def test_wall_overflow_does_not_starve_top_timed_upgrade() -> None:
    gd = load_game_data()
    # Gold is 90% full (18,000 / 20,000), Mortar L1->L2 costs 25,000 (unaffordable),
    # Cannon L3->L4 costs 16,000, Wall L2->L3 costs 5,000.
    # Spending 5,000 on Wall would drop Gold to 13,000 (< 16,000 for Cannon),
    # so Cannon must stay ahead of Wall.
    limits = gd.town_hall_limits[3].buildings
    buildings = []
    for btype, limit in limits.items():
        if btype == "town_hall" or limit.max_count == 0:
            continue
        if btype == "cannon":
            lvl = 3
        elif btype == "wall":
            lvl = 2
        else:
            lvl = limit.max_level
        for idx in range(limit.max_count):
            buildings.append(BuildingInstance(btype, lvl, f"{btype}_{idx + 1}"))

    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=18_000,
        elixir=0,
        gold_capacity=20_000,
        elixir_capacity=100_000,
        free_builders=1,
    )

    choices = plan_upgrades(state, gd)
    assert choices[0].building_type == "cannon"
    assert choices[0].target_level == 4


def test_next_upgrades_default_loader_and_validation_errors() -> None:
    gd = load_game_data()
    valid_state = VillageState(
        town_hall_level=1,
        buildings=(),
        gold=500,
        elixir=500,
        gold_capacity=2_500,
        elixir_capacity=2_500,
        free_builders=1,
    )
    assert next_upgrades(valid_state) == plan_upgrades(valid_state, gd)

    with pytest.raises(ValueError, match="Unsupported town_hall_level"):
        plan_upgrades(
            VillageState(99, (), 0, 0, 100, 100, 1),
            gd,
        )

    with pytest.raises(ValueError, match="Resource amounts must be non-negative"):
        plan_upgrades(
            VillageState(1, (), -1, 0, 100, 100, 1),
            gd,
        )

    with pytest.raises(ValueError, match="Unknown building_type"):
        plan_upgrades(
            VillageState(1, (BuildingInstance("x_bow", 1),), 0, 0, 100, 100, 1),
            gd,
        )

    with pytest.raises(ValueError, match="wall_overflow_threshold"):
        PlannerConfig(wall_overflow_threshold=1.5)

    with pytest.raises(ValueError, match="Duplicate building type"):
        PlannerConfig(priority_groups=(("a", ("cannon",)), ("b", ("cannon",))))
