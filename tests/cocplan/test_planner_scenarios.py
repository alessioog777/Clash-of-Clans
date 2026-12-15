"""Scenario tests for cocplan using constructed Clash of Clans villages."""

from cocdata import GameData, load_game_data
from cocplan import (
    ActiveUpgrade,
    BuildingInstance,
    PlannerConfig,
    VillageState,
    next_upgrades,
    plan_upgrades,
)


def _maxed_village(
    game_data: GameData,
    th_level: int,
    *,
    skip_types: set[str] | None = None,
) -> list[BuildingInstance]:
    """Build a list of all buildings maxed out for ``th_level`` using cocdata limits."""
    limits = game_data.town_hall_limits[th_level].buildings
    buildings: list[BuildingInstance] = []
    for btype, limit in limits.items():
        if btype == "town_hall" or limit.max_count == 0:
            continue
        if skip_types and btype in skip_types:
            continue
        for idx in range(limit.max_count):
            buildings.append(
                BuildingInstance(
                    building_type=btype,
                    level=limit.max_level,
                    instance_id=f"{btype}_{idx + 1}",
                )
            )
    return buildings


def test_fresh_th3_prioritizes_offense_then_collectors_then_defenses() -> None:
    gd = load_game_data()
    # A freshly upgraded TH3 starts with maxed TH2 buildings (no new TH3 buildings yet).
    th2_buildings = _maxed_village(gd, th_level=2)
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(th2_buildings),
        gold=80_000,
        elixir=80_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=2,
    )

    choices = plan_upgrades(state, gd)

    assert choices
    assert all(c.reason.strip() for c in choices)
    # Town Hall 4 must not be suggested while TH3 is fresh.
    assert all(c.building_type != "town_hall" for c in choices)

    # Offense (new Army Camp, Barracks L5, new Laboratory, new Clan Castle) comes first.
    offense_types = {"army_camp", "barracks", "laboratory", "clan_castle"}
    assert choices[0].priority_group == "offense"
    assert choices[0].building_type in offense_types

    # Verify coarse group ordering: offense -> resource -> defense -> storage -> wall.
    group_order = []
    for choice in choices:
        if not group_order or group_order[-1] != choice.priority_group:
            group_order.append(choice.priority_group)
    assert group_order.index("offense") < group_order.index("resource")
    assert group_order.index("resource") < group_order.index("defense")
    assert group_order.index("defense") < group_order.index("storage")
    assert group_order.index("storage") < group_order.index("wall")


def test_fresh_th3_promotes_storage_when_capacity_blocks_next_target() -> None:
    gd = load_game_data()
    th2_buildings = _maxed_village(gd, th_level=2)
    # Only 8,500 Elixir capacity (TH2 max), while Barracks L5 needs 20,000 Elixir.
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(th2_buildings),
        gold=8_000,
        elixir=8_000,
        gold_capacity=8_500,
        elixir_capacity=8_500,
        free_builders=2,
    )

    choices = plan_upgrades(state, gd)

    assert choices
    assert choices[0].building_type == "elixir_storage"
    assert choices[0].priority_group == "storage_bottleneck"
    assert "too small" in choices[0].reason.lower()


def test_nearly_maxed_th5_holds_town_hall_until_last_building_done() -> None:
    gd = load_game_data()
    th5_buildings = _maxed_village(gd, th_level=5)

    # Downgrade one Cannon by 1 level so TH5 is nearly maxed.
    nearly_maxed: list[BuildingInstance] = []
    downgraded = False
    for inst in th5_buildings:
        if inst.building_type == "cannon" and not downgraded:
            nearly_maxed.append(
                BuildingInstance(
                    building_type="cannon",
                    level=inst.level - 1,
                    instance_id=inst.instance_id,
                )
            )
            downgraded = True
        else:
            nearly_maxed.append(inst)

    state_almost = VillageState(
        town_hall_level=5,
        buildings=tuple(nearly_maxed),
        gold=800_000,
        elixir=800_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=2,
    )

    choices_almost = next_upgrades(state_almost, game_data=gd)
    assert len(choices_almost) == 1
    assert choices_almost[0].building_type == "cannon"
    assert choices_almost[0].target_level == 6
    assert all(c.building_type != "town_hall" for c in choices_almost)

    # Once every TH5 building is maxed, Town Hall 6 is recommended.
    state_maxed = VillageState(
        town_hall_level=5,
        buildings=tuple(th5_buildings),
        gold=800_000,
        elixir=800_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=2,
    )
    choices_maxed = next_upgrades(state_maxed, game_data=gd)
    assert len(choices_maxed) == 1
    assert choices_maxed[0].building_type == "town_hall"
    assert choices_maxed[0].current_level == 5
    assert choices_maxed[0].target_level == 6
    assert choices_maxed[0].cost == gd.buildings["town_hall"].get_level(6).cost
    assert "maxed" in choices_maxed[0].reason.lower()

    # Disabling max_before_town_hall allows Town Hall 6 even while Cannon is still L5.
    rush_cfg = PlannerConfig(max_before_town_hall=False)
    choices_rush = next_upgrades(state_almost, game_data=gd, config=rush_cfg)
    assert any(c.building_type == "town_hall" and c.target_level == 6 for c in choices_rush)


def test_full_storage_with_one_free_builder_dumps_overflow_to_wall_first() -> None:
    gd = load_game_data()
    # TH5 village with 100% full gold storage, 1 free builder, 1 busy builder,
    # upgradeable Cannons and Walls.
    buildings = _maxed_village(gd, th_level=5, skip_types={"cannon", "wall"})
    buildings.extend(
        [
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 5, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 4, f"wall_{i}") for i in range(1, 101))

    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=1_000_000,
        elixir=500_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
        active_upgrades=(
            ActiveUpgrade(
                building_type="cannon",
                target_level=6,
                remaining_seconds=1_800,
                instance_id="cannon_1",
            ),
        ),
    )

    choices = plan_upgrades(state, gd)

    assert len(choices) >= 2
    # Instant wall spend comes first to drain capped gold without locking the last builder.
    assert choices[0].building_type == "wall"
    assert choices[0].build_time_seconds == 0
    assert choices[0].priority_group == "wall_overflow"
    assert "without occupying" in choices[0].reason.lower()

    # The remaining idle Cannon (cannon_2, NOT busy cannon_1) is right after.
    assert choices[1].building_type == "cannon"
    assert choices[1].instance_id == "cannon_2"
    assert choices[1].target_level == 6


def test_nothing_affordable_or_no_free_builder_returns_empty() -> None:
    gd = load_game_data()
    # All buildings placed at level 1 (so no free 0-cost Wall level 1 build remains),
    # and resources are 0.
    th3_limits = gd.town_hall_limits[3].buildings
    buildings = tuple(
        BuildingInstance(btype, 1, f"{btype}_{idx + 1}")
        for btype, limit in th3_limits.items()
        if btype != "town_hall" and limit.max_count > 0
        for idx in range(limit.max_count)
    )

    broke_state = VillageState(
        town_hall_level=3,
        buildings=buildings,
        gold=0,
        elixir=0,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=2,
    )
    assert plan_upgrades(broke_state, gd) == []

    no_builder_state = VillageState(
        town_hall_level=3,
        buildings=buildings,
        gold=100_000,
        elixir=100_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=0,
    )
    assert plan_upgrades(no_builder_state, gd) == []
