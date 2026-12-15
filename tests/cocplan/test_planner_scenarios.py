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


def test_fresh_th3_exact_top_choices_with_two_builders() -> None:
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

    # With 2 free builders: 2 timed offense upgrades (new Army Camp + Army Camp 2->3),
    # plus instant 0s upgrades that do not tie up a builder (Clan Castle rebuild & walls).
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in choices
    ] == [
        ("army_camp", 0, 1, 200, "elixir", "offense"),
        ("army_camp", 2, 3, 10_000, "elixir", "offense"),
        ("clan_castle", 0, 1, 10_000, "elixir", "offense"),
        ("wall", 0, 1, 0, "gold", "wall"),
        ("wall", 2, 3, 5_000, "gold", "wall"),
    ]
    assert all(c.reason.strip() for c in choices)


def test_fresh_th3_coarse_group_order_with_ample_builders() -> None:
    gd = load_game_data()
    # One pending upgrade per coarse group at TH3 so exact priority ordering is verified.
    buildings = _maxed_village(
        gd,
        th_level=3,
        skip_types={"army_camp", "gold_mine", "cannon", "gold_storage", "wall"},
    )
    buildings.extend(
        [
            BuildingInstance("army_camp", 2, "camp_1"),
            BuildingInstance("army_camp", 3, "camp_2"),
            BuildingInstance("gold_mine", 5, "gm_1"),
            BuildingInstance("gold_mine", 6, "gm_2"),
            BuildingInstance("gold_mine", 6, "gm_3"),
            BuildingInstance("cannon", 3, "cannon_1"),
            BuildingInstance("cannon", 4, "cannon_2"),
            BuildingInstance("gold_storage", 5, "gs_1"),
            BuildingInstance("gold_storage", 6, "gs_2"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 2, f"wall_{i}") for i in range(1, 51))

    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=50_000,
        elixir=50_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=5,
    )

    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in choices
    ] == [
        ("army_camp", 2, 3, 10_000, "elixir", "offense"),
        ("gold_mine", 5, 6, 7_000, "elixir", "resource"),
        ("cannon", 3, 4, 16_000, "gold", "defense"),
        ("gold_storage", 5, 6, 12_000, "elixir", "storage"),
        ("wall", 2, 3, 5_000, "gold", "wall"),
    ]


def test_fresh_th3_promotes_storage_when_capacity_blocks_next_target() -> None:
    gd = load_game_data()
    # TH3 with both Army Camps at L2 (highest-priority Elixir target is Army Camp 2->3 = 10,000),
    # while Elixir capacity is only 8,500 -> Elixir Storage must be promoted to #1.
    buildings = _maxed_village(gd, th_level=2)
    buildings.append(BuildingInstance("army_camp", 2, "army_camp_2"))
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=8_000,
        elixir=8_000,
        gold_capacity=8_500,
        elixir_capacity=8_500,
        free_builders=2,
    )

    choices = plan_upgrades(state, gd)

    assert choices[0].building_type == "elixir_storage"
    assert choices[0].current_level == 0
    assert choices[0].target_level == 1
    assert choices[0].cost == 300
    assert choices[0].resource == "gold"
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
            nearly_maxed.append(BuildingInstance("cannon", 5, inst.instance_id))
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
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices_almost
    ] == [("cannon", 5, 6, 60_000, "gold")]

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
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in choices_maxed
    ] == [("town_hall", 5, 6, 500_000, "gold", "town_hall")]
    assert "maxed" in choices_maxed[0].reason.lower()

    # Disabling max_before_town_hall allows Town Hall 6 alongside the last Cannon.
    rush_cfg = PlannerConfig(max_before_town_hall=False)
    choices_rush = next_upgrades(state_almost, game_data=gd, config=rush_cfg)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource) for c in choices_rush
    ] == [
        ("cannon", 5, 6, 60_000, "gold"),
        ("town_hall", 5, 6, 500_000, "gold"),
    ]


def test_full_storage_with_one_free_builder_dumps_overflow_to_wall_first() -> None:
    gd = load_game_data()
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

    assert [
        (
            c.building_type,
            c.instance_id,
            c.current_level,
            c.target_level,
            c.cost,
            c.resource,
            c.priority_group,
        )
        for c in choices
    ] == [
        ("wall", "wall_1", 4, 5, 20_000, "gold", "wall_overflow"),
        ("cannon", "cannon_2", 5, 6, 60_000, "gold", "defense"),
    ]
    assert "without occupying" in choices[0].reason.lower()


def test_nothing_affordable_or_no_free_builder_returns_empty() -> None:
    gd = load_game_data()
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
