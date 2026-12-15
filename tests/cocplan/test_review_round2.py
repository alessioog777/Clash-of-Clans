"""Tests for review round 2 (Parts B, C, D, E) on cocplan."""

from dataclasses import replace

import pytest

from cocdata import BuildingLimit, TownHallLimits, load_game_data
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


def test_b1_unknown_level_matches_active_upgrade_with_and_without_instance_id() -> None:
    """A building with level=None may match an ActiveUpgrade both with and without instance_id."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"cannon"})
    buildings.extend(
        [
            BuildingInstance("cannon", None, "cannon_1"),
            BuildingInstance("cannon", 5, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )

    state_with_id = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=200_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
        active_upgrades=(
            ActiveUpgrade("cannon", target_level=6, remaining_seconds=600, instance_id="cannon_1"),
        ),
    )
    choices_with_id = plan_upgrades(state_with_id, gd)
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices_with_id
    ] == [("cannon", "cannon_2", 5, 6, 60_000, "gold")]

    buildings_only_unknown = _maxed_buildings(5, skip={"cannon"})
    buildings_only_unknown.extend(
        [
            BuildingInstance("cannon", None, "cannon_1"),
            BuildingInstance("cannon", 4, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )
    state_no_id = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings_only_unknown),
        gold=200_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
        active_upgrades=(ActiveUpgrade("cannon", target_level=6, remaining_seconds=600),),
    )
    choices_no_id = plan_upgrades(state_no_id, gd)
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices_no_id
    ] == [("cannon", "cannon_2", 4, 5, 50_000, "gold")]


def test_b2_active_upgrade_order_independence() -> None:
    """Reordering ActiveUpgrades (with vs without instance_id) must succeed and give same plan."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"cannon"})
    buildings.extend(
        [
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 5, "cannon_2"),
            BuildingInstance("cannon", 4, "cannon_3"),
        ]
    )

    u_no_id = ActiveUpgrade("cannon", target_level=6, remaining_seconds=600)
    u_with_id = ActiveUpgrade(
        "cannon", target_level=6, remaining_seconds=300, instance_id="cannon_1"
    )

    state_a = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=200_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
        active_upgrades=(u_no_id, u_with_id),
    )
    state_b = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=200_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
        active_upgrades=(u_with_id, u_no_id),
    )

    choices_a = plan_upgrades(state_a, gd)
    choices_b = plan_upgrades(state_b, gd)
    assert choices_a == choices_b
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices_a
    ] == [("cannon", "cannon_3", 4, 5, 50_000, "gold")]


def test_b3_wall_falls_back_to_alt_resource_when_higher_priority_spends_primary() -> None:
    """When Cannon consumes Gold, a L4->L5 Wall falls back to Elixir instead of being dropped."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"cannon", "wall"})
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
        gold=70_000,
        elixir=50_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=1,
    )
    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices
    ] == [
        ("cannon", "cannon_1", 5, 6, 60_000, "gold"),
        ("wall", "wall_1", 4, 5, 20_000, "elixir"),
    ]
    assert "elixir" in choices[1].reason.lower()


def test_d11_storage_bottleneck_ranks_above_all_normal_groups() -> None:
    """A storage bottleneck outranks offense (the highest normal priority group)."""
    gd = load_game_data()
    # TH3: Army Camp 2->3 needs 10,000 Elixir (> 8,500 cap -> bottleneck),
    # while Barracks 3->4 (offense!) costs 5,000 Elixir and IS affordable.
    buildings = _maxed_buildings(3, skip={"army_camp", "barracks", "elixir_storage"})
    buildings.extend(
        [
            BuildingInstance("army_camp", 2, "camp_1"),
            BuildingInstance("army_camp", 2, "camp_2"),
            BuildingInstance("barracks", 3, "brk_1"),
            BuildingInstance("elixir_storage", 3, "es_1"),
            BuildingInstance("elixir_storage", 3, "es_2"),
        ]
    )
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=8_000,
        elixir=8_000,
        gold_capacity=100_000,
        elixir_capacity=8_500,
        free_builders=2,
    )
    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in choices
    ] == [
        ("elixir_storage", 3, 4, 3_000, "gold", "storage_bottleneck"),
        ("elixir_storage", 3, 4, 3_000, "gold", "storage_bottleneck"),
    ]

    # With 3 builders, Barracks (offense) comes right after the 2 bottleneck storages.
    choices_3 = plan_upgrades(replace(state, free_builders=3), gd)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in choices_3
    ] == [
        ("elixir_storage", 3, 4, 3_000, "gold", "storage_bottleneck"),
        ("elixir_storage", 3, 4, 3_000, "gold", "storage_bottleneck"),
        ("barracks", 3, 4, 5_000, "elixir", "offense"),
    ]


def test_e13_cost_above_balance_but_within_capacity_is_not_bottleneck() -> None:
    """When top target costs more than current balance but <= capacity, no bottleneck triggers."""
    gd = load_game_data()
    # Army Camp 2->3 costs 10,000 Elixir. Balance is 5,000 (< 10,000), capacity is 100,000 (>= 10k).
    buildings = _maxed_buildings(3, skip={"army_camp", "gold_mine", "elixir_storage"})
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
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=8_000,
        elixir=5_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=1,
    )
    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in choices
    ] == [("gold_mine", 4, 5, 3_000, "elixir", "resource")]


def test_e14_none_capacity_disables_bottleneck_and_overflow_paired_with_known_capacity() -> None:
    """Paired checks: capacity=None disables bottleneck and overflow where known capacity fires."""
    gd = load_game_data()

    # Pair 1: Storage bottleneck fires with elixir_capacity=8_500, off with elixir_capacity=None.
    bn_buildings = _maxed_buildings(3, skip={"army_camp", "gold_mine", "elixir_storage"})
    bn_buildings.extend(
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
    bn_known = VillageState(
        town_hall_level=3,
        buildings=tuple(bn_buildings),
        gold=8_000,
        elixir=8_000,
        gold_capacity=100_000,
        elixir_capacity=8_500,
        free_builders=1,
    )
    bn_none = replace(bn_known, elixir_capacity=None)

    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in plan_upgrades(bn_known, gd)
    ] == [("elixir_storage", 3, 4, 3_000, "gold", "storage_bottleneck")]
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in plan_upgrades(bn_none, gd)
    ] == [("gold_mine", 4, 5, 3_000, "elixir", "resource")]

    # Pair 2: Wall overflow fires with gold_capacity=1_000_000, off with gold_capacity=None.
    ov_buildings = _maxed_buildings(5, skip={"cannon", "wall"})
    ov_buildings.extend(
        [
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 6, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )
    ov_buildings.extend(BuildingInstance("wall", 4, f"wall_{i}") for i in range(1, 101))
    ov_known = VillageState(
        town_hall_level=5,
        buildings=tuple(ov_buildings),
        gold=1_000_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
    )
    ov_none = replace(ov_known, gold_capacity=None)

    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in plan_upgrades(ov_known, gd)
    ] == [
        ("wall", 4, 5, 20_000, "gold", "wall_overflow"),
        ("cannon", 5, 6, 60_000, "gold", "defense"),
    ]
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in plan_upgrades(ov_none, gd)
    ] == [
        ("cannon", 5, 6, 60_000, "gold", "defense"),
        ("wall", 4, 5, 20_000, "gold", "wall"),
    ]


def test_e15_active_upgrade_by_instance_id_marks_second_building_leaving_first() -> None:
    """When the second building in state.buildings is upgrading by id, the first stays free."""
    gd = load_game_data()
    buildings = _maxed_buildings(3, skip={"cannon"})
    buildings.extend(
        [
            BuildingInstance("cannon", 3, "cannon_first"),
            BuildingInstance("cannon", 3, "cannon_second"),
        ]
    )
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=50_000,
        elixir=0,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=1,
        active_upgrades=(
            ActiveUpgrade(
                "cannon", target_level=4, remaining_seconds=900, instance_id="cannon_second"
            ),
        ),
    )
    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices
    ] == [("cannon", "cannon_first", 3, 4, 16_000, "gold")]


def test_e16_th3_maxed_except_missing_mortar_suggests_only_new_mortar() -> None:
    """A TH3 village maxed except for a missing Mortar recommends only building the Mortar."""
    gd = load_game_data()
    buildings = _maxed_buildings(3, skip={"mortar"})
    state = VillageState(
        town_hall_level=3,
        buildings=tuple(buildings),
        gold=80_000,
        elixir=80_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=2,
    )
    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in choices
    ] == [("mortar", 0, 1, 5_000, "gold", "defense")]


def test_e17_town_hall_max_level_limit_alone_blocks_upgrade() -> None:
    """Custom GameData capping Cannon max_level at 5 on TH5 blocks L5->L6 despite TH req 5."""
    gd = load_game_data()
    th5_map = dict(gd.town_hall_limits[5].buildings)
    th5_map["cannon"] = BuildingLimit(max_count=3, max_level=5)
    custom_limits = dict(gd.town_hall_limits)
    custom_limits[5] = TownHallLimits(
        town_hall_level=5,
        buildings=th5_map,
        source=gd.town_hall_limits[5].source,
        fetched_at=gd.town_hall_limits[5].fetched_at,
    )
    custom_gd = replace(gd, town_hall_limits=custom_limits)

    buildings = _maxed_buildings(5, skip={"cannon"})
    buildings.extend(
        [
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 5, "cannon_2"),
            BuildingInstance("cannon", 5, "cannon_3"),
        ]
    )
    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=800_000,
        elixir=800_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=2,
    )
    choices = plan_upgrades(state, custom_gd)
    assert all(c.building_type != "cannon" for c in choices)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource) for c in choices
    ] == [("town_hall", 5, 6, 500_000, "gold")]


def test_e18_town_hall_omitted_from_custom_priority_groups_ranks_last() -> None:
    """If custom priority_groups omit town_hall, Town Hall ranks after all listed groups."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"cannon", "wall"})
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
        gold=700_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=3,
    )
    custom_cfg = PlannerConfig(
        max_before_town_hall=False,
        priority_groups=(
            ("defense", ("cannon",)),
            ("wall", ("wall",)),
        ),
    )
    choices = plan_upgrades(state, gd, custom_cfg)
    assert [
        (c.building_type, c.current_level, c.target_level, c.cost, c.resource, c.priority_group)
        for c in choices
    ] == [
        ("cannon", 5, 6, 60_000, "gold", "defense"),
        ("wall", 4, 5, 20_000, "gold", "wall"),
        ("town_hall", 5, 6, 500_000, "gold", "town_hall"),
    ]


def test_c7_matching_or_unknown_town_hall_building_instance_accepted() -> None:
    """A town_hall entry in state.buildings is valid when level matches TH or is None."""
    gd = load_game_data()
    state_match = VillageState(
        town_hall_level=3,
        buildings=(BuildingInstance("town_hall", 3, "th_1"),),
        gold=1_000,
        elixir=1_000,
        gold_capacity=100_000,
        elixir_capacity=100_000,
        free_builders=1,
    )
    assert plan_upgrades(state_match, gd)

    state_unknown = replace(state_match, buildings=(BuildingInstance("town_hall", None, "th_1"),))
    assert plan_upgrades(state_unknown, gd)


def test_c8_validate_config_direct_checks() -> None:
    """Invalid resource key, duplicate group name, and empty group are rejected."""
    gd = load_game_data()
    state = VillageState(1, (), 500, 500, 2_500, 2_500, 1)

    with pytest.raises(ValueError, match="Invalid resource key in storage_by_resource"):
        PlannerConfig(storage_by_resource=(("gems", "gold_storage"),))  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="Duplicate group name in priority_groups"):
        PlannerConfig(priority_groups=(("offense", ("army_camp",)), ("offense", ("barracks",))))

    with pytest.raises(ValueError, match="must not be empty"):
        PlannerConfig(priority_groups=(("empty_group", ()),))

    # Also verify validate_config itself catches mutated/bypassed configs.
    from cocplan.validation import validate_config

    bypassed_res = object.__new__(PlannerConfig)
    object.__setattr__(bypassed_res, "priority_groups", (("offense", ("army_camp",)),))
    object.__setattr__(bypassed_res, "storage_by_resource", (("gems", "gold_storage"),))
    with pytest.raises(ValueError, match="Invalid resource key in storage_by_resource"):
        validate_config(bypassed_res, gd)
    assert plan_upgrades(state, gd)
