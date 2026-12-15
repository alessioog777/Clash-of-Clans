"""Additional targeted tests for review round 3 on cocplan (PR #13)."""

from cocdata import load_game_data
from cocplan import ActiveUpgrade, BuildingInstance, VillageState, plan_upgrades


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


def test_b3_wall_dropped_when_both_primary_and_alt_resources_exhausted() -> None:
    """When higher-priority upgrades spend both Elixir and Gold, Wall does not fall back."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"gold_mine", "cannon", "wall"})
    buildings.extend(
        [
            BuildingInstance("gold_mine", 9, "gm_1"),
            BuildingInstance("gold_mine", 10, "gm_2"),
            BuildingInstance("gold_mine", 10, "gm_3"),
            BuildingInstance("gold_mine", 10, "gm_4"),
            BuildingInstance("gold_mine", 10, "gm_5"),
            BuildingInstance("cannon", 5, "cannon_1"),
            BuildingInstance("cannon", 6, "cannon_2"),
            BuildingInstance("cannon", 6, "cannon_3"),
        ]
    )
    buildings.extend(BuildingInstance("wall", 4, f"wall_{i}") for i in range(1, 101))

    # Gold Mine 9->10 spends 75,000 Elixir (10,000 left < 20,000 for Wall);
    # Cannon 5->6 spends 60,000 Gold (10,000 left < 20,000 for Wall).
    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=70_000,
        elixir=85_000,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=2,
    )
    choices = plan_upgrades(state, gd)
    assert [
        (c.building_type, c.instance_id, c.current_level, c.target_level, c.cost, c.resource)
        for c in choices
    ] == [
        ("gold_mine", "gm_1", 9, 10, 75_000, "elixir"),
        ("cannon", "cannon_1", 5, 6, 60_000, "gold"),
    ]


def test_b1_active_upgrade_without_id_prefers_exact_level_over_unknown_level() -> None:
    """With one level=None and one exact-level building, ActiveUpgrade without id claims exact."""
    gd = load_game_data()
    buildings = _maxed_buildings(5, skip={"cannon"})
    # Place the unknown-level Cannon BEFORE the exact-level Cannon to ensure pass order wins.
    buildings.extend(
        [
            BuildingInstance("cannon", None, "cannon_unknown"),
            BuildingInstance("cannon", 5, "cannon_exact"),
            BuildingInstance("cannon", 6, "cannon_maxed"),
        ]
    )
    state = VillageState(
        town_hall_level=5,
        buildings=tuple(buildings),
        gold=200_000,
        elixir=0,
        gold_capacity=1_000_000,
        elixir_capacity=1_000_000,
        free_builders=1,
        active_upgrades=(ActiveUpgrade("cannon", target_level=6, remaining_seconds=600),),
    )
    # Exact-level cannon_exact is claimed as busy; cannon_unknown cannot be upgraded -> empty.
    assert plan_upgrades(state, gd) == []
