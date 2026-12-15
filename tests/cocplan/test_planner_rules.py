"""Rule, configuration, boundary, and edge-case tests for cocplan."""

from dataclasses import replace

import pytest

from cocdata import BuildingLimit, GameData, TownHallLimits, load_game_data
from cocplan import (
    ActiveUpgrade,
    BuildingInstance,
    PlannerConfig,
    VillageState,
    next_upgrades,
    plan_upgrades,
)


def _maxed_buildings(
    gd: GameData,
    th_level: int,
    *,
    skip: set[str] | None = None,
) -> list[BuildingInstance]:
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


def test_town_hall_level_cap_returns_empty_at_highest_defined_th() -> None:
    """At the highest Town Hall defined in GameData, a maxed village has no further upgrade."""
    gd = load_game_data()
    # Build a custom GameData capped at TH5 so this test stays independent of TH9-12 data additions.
    th_def = gd.buildings["town_hall"]
    capped_buildings = dict(gd.buildings)
    capped_buildings["town_hall"] = replace(th_def, levels=th_def.levels[:5])
    capped_limits = {k: v for k, v in gd.town_hall_limits.items() if k <= 5}
    capped_gd = replace(gd, buildings=capped_buildings, town_hall_limits=capped_limits)

    th5_buildings = _maxed_buildings(capped_gd, 5)
    state = VillageState(
        town_hall_level=5,
        buildings=tuple(th5_buildings),
        gold=1_000_000,
        elixir=1_000_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=5,
    )
    assert plan_upgrades(state, capped_gd) == []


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
        free_builders=5,
    )

    choices = plan_upgrades(state, gd)
    assert all(c.building_type != "wizard_tower" for c in choices)
    assert all(c.building_type != "cannon" for c in choices)


def test_town_hall_required_enforced_for_new_build_and_upgrade() -> None:
    """Even if TH limits permit a building/level, town_hall_required on the level is enforced."""
    gd = load_game_data()
    # Construct modified TH1 limits claiming Wizard Tower (L1 requires TH5) and Cannon L3 (TH2)
    # are allowed at TH1, verifying planner still respects level.town_hall_required.
    th1_buildings = dict(gd.town_hall_limits[1].buildings)
    th1_buildings["wizard_tower"] = BuildingLimit(max_count=1, max_level=1)
    th1_buildings["cannon"] = BuildingLimit(max_count=1, max_level=3)
    custom_limits = dict(gd.town_hall_limits)
    custom_limits[1] = TownHallLimits(
        town_hall_level=1,
        buildings=th1_buildings,
        source=gd.town_hall_limits[1].source,
        fetched_at=gd.town_hall_limits[1].fetched_at,
    )
    custom_gd = replace(gd, town_hall_limits=custom_limits)

    state = VillageState(
        town_hall_level=1,
        buildings=(
            BuildingInstance("cannon", 2, "cannon_1"),
            BuildingInstance("gold_mine", 2, "gm_1"),
            BuildingInstance("elixir_collector", 2, "ec_1"),
            BuildingInstance("gold_storage", 1, "gs_1"),
            BuildingInstance("elixir_storage", 1, "es_1"),
            BuildingInstance("army_camp", 1, "ac_1"),
            BuildingInstance("barracks", 3, "brk_1"),
        ),
        gold=200_000,
        elixir=200_000,
        gold_capacity=200_000,
        elixir_capacity=200_000,
        free_builders=2,
    )
    choices = plan_upgrades(state, custom_gd)
    # Neither Wizard Tower (new build L1 requires TH5) nor Cannon L3 (upgrade requires TH2) allowed.
    assert all(c.building_type != "wizard_tower" for c in choices)
    assert all(c.building_type != "cannon" for c in choices)


def test_idle_builder_receives_affordable_fallback_when_top_priority_unaffordable() -> None:
    gd = load_game_data()
    # Army Camp L4 -> L5 costs 250,000 Elixir (unaffordable with 5,000 Elixir);
    # all other offense buildings maxed -> Gold Mine L1 -> L2 (300 Elixir) keeps builder busy.
    buildings = _maxed_buildings(gd, 5, skip={"army_camp", "gold_mine", "wall"})
    buildings.extend(
        [
            BuildingInstance("army_camp", 4, "camp_1"),
            BuildingInstance("army_camp", 5, "camp_2"),
            BuildingInstance("army_camp", 5, "camp_3"),
            BuildingInstance("gold_mine", 1, "mine_1"),
            BuildingInstance("gold_mine", 10, "mine_2"),
            BuildingInstance("gold_mine", 10, "mine_3"),
            BuildingInstance("gold_mine", 10, "mine_4"),
            BuildingInstance("gold_mine", 10, "mine_5"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 5, f"wall_{i}") for i in range(1, 101))

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=0,
        elixir=5_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
    )

    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices
    ] == [("gold_mine", "mine_1", 1, 2, 300, "elixir")]


def test_active_upgrades_exclude_busy_buildings_and_in_progress_new_builds() -> None:
    gd = load_game_data()
    # TH3 allows 1 Mortar. If a Mortar (0 -> 1) is already under construction
    # and Cannon L3 is upgrading to L4, neither may be proposed again.
    buildings = _maxed_buildings(gd, 3, skip={"mortar", "cannon"})
    buildings.extend(
        [
            BuildingInstance("cannon", 3, "cannon_1"),
            BuildingInstance("cannon", 3, "cannon_2"),
        ]
    )
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=50_000,
        elixir=50_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=2,
        active_upgrades=(
            ActiveUpgrade("mortar", target_level=1, remaining_seconds=900),
            ActiveUpgrade("cannon", target_level=4, remaining_seconds=600, instance_id="cannon_1"),
        ),
    )

    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices
    ] == [("cannon", "cannon_2", 3, 4, 16_000, "gold")]


def test_no_town_hall_choice_while_town_hall_upgrade_is_active() -> None:
    gd = load_game_data()
    th5_buildings = _maxed_buildings(gd, 5)
    state = VillageState(
        town_hall_level=5,
        buildings=tuple(th5_buildings),
        gold=800_000,
        elixir=800_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=2,
        active_upgrades=(ActiveUpgrade("town_hall", target_level=6, remaining_seconds=10_000),),
    )
    assert plan_upgrades(state, gd) == []
    assert plan_upgrades(state, gd, PlannerConfig(max_before_town_hall=False)) == []


def test_storage_bottleneck_disabled_keeps_normal_priority() -> None:
    gd = load_game_data()
    # Highest-priority Elixir target is Army Camp 2->3 (10,000 Elixir > 8,500 capacity).
    # With storage_bottleneck_enabled=False, Elixir Storage is NOT promoted ahead of Gold Mine.
    buildings = _maxed_buildings(gd, 3, skip={"army_camp", "gold_mine", "elixir_storage", "wall"})
    buildings.extend(
        [
            BuildingInstance("army_camp", 2, "camp_1"),
            BuildingInstance("army_camp", 2, "camp_2"),
            BuildingInstance("gold_mine", 4, "gm_1"),
            BuildingInstance("gold_mine", 6, "gm_2"),
            BuildingInstance("gold_mine", 6, "gm_3"),
            BuildingInstance("elixir_storage", 3, "es_1"),
            BuildingInstance("elixir_storage", 3, "es_2"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 3, f"wall_{i}") for i in range(1, 51))

    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=8_000,
        elixir=8_000,
        gold_capacity=100_000,
        elixir_capacity=8_500,
        free_builders=1,
    )

    enabled = plan_upgrades(state, gd, PlannerConfig(storage_bottleneck_enabled=True))
    assert enabled[0].building_type == "elixir_storage"
    assert enabled[0].priority_group == "storage_bottleneck"

    disabled = plan_upgrades(state, gd, PlannerConfig(storage_bottleneck_enabled=False))
    assert disabled[0].building_type == "gold_mine"
    assert disabled[0].current_level == 4
    assert disabled[0].target_level == 5
    assert disabled[0].cost == 3_000
    assert disabled[0].resource == "elixir"
    assert disabled[0].priority_group == "resource"


def test_wall_overflow_before_last_builder_toggle() -> None:
    gd = load_game_data()
    buildings = _maxed_buildings(gd, 5, skip={"cannon", "wall"})
    buildings.extend(
        [
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 6, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 4, f"wall_{i}") for i in range(1, 101))

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=1_000_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
    )

    on_choices = plan_upgrades(state, gd, PlannerConfig(wall_overflow_before_last_builder=True))
    assert [c.building_type for c in on_choices] == ["wall", "cannon"]

    off_choices = plan_upgrades(state, gd, PlannerConfig(wall_overflow_before_last_builder=False))
    assert [c.building_type for c in off_choices] == ["cannon", "wall"]


def test_new_build_prioritized_before_upgrade_of_same_type() -> None:
    gd = load_game_data()
    # TH3 allows 2 Cannons; village has only 1 Cannon (at L1). New build 0->1 must precede 1->2.
    buildings = _maxed_buildings(gd, 3, skip={"cannon"})
    buildings.append(BuildingInstance("cannon", 1, "cannon_1"))
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=10_000,
        elixir=0,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=2,
    )
    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource) for c in choices
    ] == [
        ("cannon", 0, 1, 250, "gold"),
        ("cannon", 1, 2, 1_000, "gold"),
    ]


def test_lowest_level_instance_upgraded_first() -> None:
    gd = load_game_data()
    buildings = _maxed_buildings(gd, 5, skip={"cannon"})
    buildings.extend(
        [
            BuildingInstance("cannon", 5, "cannon_high"),
            BuildingInstance("cannon", 2, "cannon_low"),
            BuildingInstance("cannon", 4, "cannon_mid"),
        ]
    )
    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=200_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=3,
    )
    choices = plan_upgrades(state, gd)
    assert [
        (c.instance_id, c.current_level, c.target_level, c.cost, c.resource) for c in choices
    ] == [
        ("cannon_low", 2, 3, 4_000, "gold"),
        ("cannon_mid", 4, 5, 50_000, "gold"),
        ("cannon_high", 5, 6, 60_000, "gold"),
    ]


def test_custom_priority_groups_config_changes_ranking() -> None:
    gd = load_game_data()
    buildings = _maxed_buildings(gd, 3, skip={"army_camp", "cannon"})
    buildings.extend(
        [
            BuildingInstance("army_camp", 2, "camp_1"),
            BuildingInstance("army_camp", 3, "camp_2"),
            BuildingInstance("cannon", 3, "cannon_1"),
            BuildingInstance("cannon", 4, "cannon_2"),
        ]
    )
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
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
            ("town_hall", ("town_hall",)),
            ("wall", ("wall",)),
        )
    )
    choices = plan_upgrades(state, gd, defense_first)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in choices
    ] == [
        ("cannon", 3, 4, 16_000, "gold", "defense"),
        ("army_camp", 2, 3, 10_000, "elixir", "offense"),
    ]


def test_require_max_walls_toggle_allows_town_hall_with_low_walls() -> None:
    gd = load_game_data()
    buildings = _maxed_buildings(gd, 4, skip={"wall"})
    buildings.extend(BuildingInstance("wall", 1, f"wall_{i}") for i in range(1, 76))

    state = VillageState(
        town_hall_level=4,
        buildings=tuple(buildings),
        gold=200_000,
        elixir=200_000,
        gold_capacity=500_000,
        elixir_capacity=500_000,
        free_builders=2,
    )

    default_choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource)
        for c in default_choices
    ] == [("wall", 1, 2, 1_000, "gold")]

    cfg = PlannerConfig(require_max_walls_before_town_hall=False)
    relaxed_choices = plan_upgrades(state, gd, cfg)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource)
        for c in relaxed_choices
    ] == [
        ("town_hall", 4, 5, 150_000, "gold"),
        ("wall", 1, 2, 1_000, "gold"),
    ]


def test_wall_level_5_can_be_upgraded_with_elixir_when_gold_is_empty() -> None:
    gd = load_game_data()
    buildings = _maxed_buildings(gd, 5, skip={"wall"})
    buildings.extend(BuildingInstance("wall", 4, f"wall_{i}") for i in range(1, 101))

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
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices
    ] == [("wall", "wall_1", 4, 5, 20_000, "elixir")]


def test_wall_overflow_does_not_starve_top_timed_upgrade() -> None:
    gd = load_game_data()
    # Gold is 90% full (18,000 / 20,000). Cannon 3->4 costs 16,000; Wall 2->3 costs 5,000.
    # Spending 5,000 on Wall would drop Gold to 13,000 (< 16,000), so Cannon stays #1.
    buildings = _maxed_buildings(gd, 3, skip={"cannon", "wall"})
    buildings.extend(
        [
            BuildingInstance("cannon", 3, "cannon_1"),
            BuildingInstance("cannon", 4, "cannon_2"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 2, f"wall_{i}") for i in range(1, 51))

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
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource) for c in choices
    ] == [("cannon", 3, 4, 16_000, "gold")]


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
        plan_upgrades(VillageState(99, (), 0, 0, 100, 100, 1), gd)

    with pytest.raises(ValueError, match="gold must be a non-negative integer"):
        plan_upgrades(VillageState(1, (), -1, 0, 100, 100, 1), gd)

    with pytest.raises(ValueError, match=r"Unknown building_type in village: 'not_a_building'"):
        plan_upgrades(
            VillageState(1, (BuildingInstance("not_a_building", 1),), 0, 0, 100, 100, 1),
            gd,
        )

    with pytest.raises(ValueError, match="wall_overflow_threshold"):
        PlannerConfig(wall_overflow_threshold=1.5)

    with pytest.raises(ValueError, match="Duplicate building type"):
        PlannerConfig(priority_groups=(("a", ("cannon",)), ("b", ("cannon",))))
